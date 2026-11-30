#!/usr/bin/env python3
"""Build and verify signed Rushborn Windows x64 releases.

The payload is split with content-defined chunking (CDC). Chunks are stored as
content-addressed objects inside GitHub Release pack assets. A signed manifest
maps every file and chunk to its pack and byte range.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

MIN_CHUNK = 1024 * 1024
MAX_CHUNK = 8 * 1024 * 1024
MAX_PACK = 1024 * 1024 * 1024
ANCHOR = b"\x9d\xcb"
SEMVER = re.compile(
    r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
)
KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
DIGEST = re.compile(r"[a-f0-9]{64}")
PLATFORMS = ("windows-x64",)
PRODUCTS = ("launcher", "game")
DISTRIBUTION = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def encode(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as source:
        while data := source.read(1024 * 1024):
            value.update(data)
    return value.hexdigest()


def split_objects(source):
    """Find content-defined boundaries with a bounded maximum object size."""
    while data := source.read(MAX_CHUNK):
        boundary = len(data)
        cursor = MIN_CHUNK
        while cursor < len(data) - 32:
            anchor = data.find(ANCHOR, cursor)
            if anchor < 0 or anchor + 32 > len(data):
                break
            if hashlib.blake2s(data[anchor:anchor + 32], digest_size=1).digest()[0] & 63 == 0:
                boundary = anchor
                break
            cursor = anchor + len(ANCHOR)
        if boundary < len(data):
            source.seek(boundary - len(data), os.SEEK_CUR)
        yield data[:boundary]


def safe_path(path: PurePosixPath) -> bool:
    if not path.parts or len(path.as_posix()) > 260:
        return False
    for part in path.parts:
        if not re.fullmatch(r"[A-Za-z0-9_.-][A-Za-z0-9_. -]{0,119}", part):
            return False
        if part in {".", ".."} or part.endswith((".", " ")):
            return False
        if re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", part):
            return False
    return True


class Packs:
    """Content-addressed chunks concatenated into a bounded number of assets."""

    def __init__(self, folder: Path, limit: int):
        self.folder = folder
        self.limit = limit
        self.index = 0
        self.handle = None
        self.name = ""
        self.hash = None
        self.size = 0
        self.objects: dict[str, dict[str, object]] = {}
        self.entries: list[tuple[str, str, int]] = []

    def _open(self) -> None:
        self.index += 1
        self.name = f"objects-{self.index:04d}.pack"
        self.handle = (self.folder / self.name).open("wb")
        self.hash = hashlib.sha256()
        self.size = 0

    def add(self, value: str, data: bytes) -> dict[str, object]:
        existing = self.objects.get(value)
        if existing is not None:
            return existing
        if not data:
            raise ValueError("Empty chunks are not stored as objects")
        if len(data) > self.limit:
            raise ValueError("Chunk exceeds the pack size limit")
        if self.handle is None or (self.size and self.size + len(data) > self.limit):
            self.close()
            self._open()
        offset = self.size
        self.handle.write(data)
        self.hash.update(data)
        self.size += len(data)
        entry = {"pack": self.name, "offset": offset, "size": len(data)}
        self.objects[value] = entry
        return entry

    def close(self) -> None:
        if self.handle is None:
            return
        self.handle.close()
        self.entries.append((self.name, self.hash.hexdigest(), self.size))
        self.handle = None


def assemble(root: Path, packs: Packs) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    paths: set[str] = set()
    for path in sorted(root.rglob("*")):
        relative = PurePosixPath(path.relative_to(root).as_posix())
        if path.is_symlink() or not path.is_file():
            if path.is_symlink():
                raise ValueError(f"Symbolic links are not supported: {relative}")
            continue
        if any(part in {".DS_Store", "__MACOSX"} for part in relative.parts):
            continue
        if not safe_path(relative):
            raise ValueError(f"Unsupported release path: {relative}")
        key = relative.as_posix()
        if key.lower() in paths:
            raise ValueError(f"Duplicate release path: {relative}")
        paths.add(key.lower())
        whole = hashlib.sha256()
        chunks: list[tuple[str, bytes, dict[str, object]]] = []
        with path.open("rb") as source:
            for data in split_objects(source):
                value = digest(data)
                whole.update(data)
                chunks.append((value, data, packs.add(value, data)))
        size = path.stat().st_size
        entry: dict[str, object] = {
            "path": key,
            "sha256": whole.hexdigest(),
            "size": size,
            "executable": path.suffix.lower() == ".exe",
        }
        if size:
            if len(chunks) == 1:
                source = chunks[0][2]
                entry["pack"] = source["pack"]
                entry["offset"] = source["offset"]
            else:
                entry["chunks"] = [
                    {"sha256": value, "size": len(data), **source}
                    for value, data, source in chunks
                ]
        entries.append(entry)
    return entries


def signing_key() -> str:
    try:
        key = os.environ["RUSHBORN_SIGNING_PRIVATE_KEY"]
        key_id = os.environ["RUSHBORN_SIGNING_KEY_ID"]
    except KeyError as error:
        raise SystemExit(f"Missing signing configuration: {error.args[0]}") from error
    if not KEY_ID.fullmatch(key_id):
        raise SystemExit("Invalid RUSHBORN_SIGNING_KEY_ID")
    if "PRIVATE KEY" not in key:
        raise SystemExit("RUSHBORN_SIGNING_PRIVATE_KEY must be a PEM private key")
    return key


def sign(payload: bytes, key: str) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "signing.pem"
        path.write_text(key, encoding="ascii")
        path.chmod(0o600)
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", str(path)],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    if result.returncode:
        raise SystemExit(f"Manifest signing failed: {result.stderr.decode(errors='replace').strip()}")
    if not 256 <= len(result.stdout) <= 512:
        raise SystemExit("An RSA 2048-4096 signing key is required")
    return result.stdout


def envelope(payload: bytes, key: str, key_id: str) -> dict[str, str]:
    return {
        "key_id": key_id,
        "payload": base64.b64encode(payload).decode(),
        "signature": base64.b64encode(sign(payload, key)).decode(),
    }


def read_manifest(path: Path) -> dict[str, object] | None:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    if "payload" not in value:
        return value if "version" in value and "release" in value else None
    try:
        return json.loads(base64.b64decode(value["payload"]))
    except (ValueError, TypeError):
        return None


def version_key(value: str) -> tuple:
    core = value.split("+", 1)[0]
    core, _, prerelease = core.partition("-")
    major, minor, patch = (int(part) for part in core.split("."))
    if not prerelease:
        return (major, minor, patch, 1, ())
    identifiers = tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in prerelease.split(".")
    )
    return (major, minor, patch, 0, identifiers)


def check_version(current: Path, version: str, release: int) -> None:
    previous = read_manifest(current)
    if previous is None:
        if current.exists():
            print(f"No signed manifest at {current}; treating it as unpublished.")
        return
    if not SEMVER.fullmatch(str(previous.get("version", ""))):
        raise SystemExit("Current manifest has an invalid version")
    if not SEMVER.fullmatch(version):
        raise SystemExit("Invalid version")
    if version_key(version) <= version_key(str(previous["version"])):
        raise SystemExit(f"Version {version} must be greater than {previous['version']}")
    if release <= int(previous.get("release", 0)):
        raise SystemExit(f"Release {release} is not greater than {previous.get('release', 0)}")


def write_checksums(output: Path, extra: list[Path]) -> None:
    assets: dict[str, Path] = {
        path.name: path for path in output.glob("*.pack") if path.is_file()
    }
    manifest = output / "manifest.json"
    if not manifest.is_file():
        raise SystemExit("manifest.json is missing")
    assets[manifest.name] = manifest
    for path in extra:
        if not path.is_file():
            raise SystemExit(f"Extra asset is missing: {path}")
        target = (output / path.name).resolve()
        if target.name in assets and assets[target.name].resolve() != path.resolve():
            raise SystemExit(f"Extra asset collides with another asset: {target.name}")
        if target != path.resolve():
            target.write_bytes(path.read_bytes())
        assets[target.name] = target
    lines = [f"{file_digest(path)}  {name}" for name, path in sorted(assets.items())]
    (output / "checksums.sha256").write_text("\n".join(lines) + "\n", encoding="ascii")


def build(args: argparse.Namespace) -> None:
    if not SEMVER.fullmatch(args.version):
        raise SystemExit("Invalid semantic version")
    if args.release < 1:
        raise SystemExit("Release must be positive")
    if args.platform not in PLATFORMS:
        raise SystemExit("Only windows-x64 is supported in this stage")
    if args.product == "game" and (not args.protocol or args.protocol < 1):
        raise SystemExit("Game releases require a positive protocol")
    if args.product == "launcher" and args.protocol:
        raise SystemExit("Launcher releases do not carry a protocol")
    if not DISTRIBUTION.fullmatch(args.distribution):
        raise SystemExit("Invalid distribution identifier")
    if args.product == "launcher" and args.distribution != "main":
        raise SystemExit("The launcher distribution identifier is main")
    prefix = "launcher" if args.product == "launcher" else (
        "game" if args.distribution == "standard" else f"game-{args.distribution}"
    )
    expected_tag = f"{prefix}-v{args.version}"
    if args.tag != expected_tag:
        raise SystemExit(f"Tag must be {expected_tag}")
    if not SEMVER.fullmatch(args.minimum_launcher):
        raise SystemExit("Invalid minimum launcher version")
    base = urlsplit(args.assets_base)
    if (base.scheme != "https" or not base.hostname or base.username or
            base.query or base.fragment or not base.path.endswith("/")):
        raise SystemExit("Asset base must be an HTTPS URL ending in /")
    if args.pack_size < 1 or args.pack_size > 2 * 1024 * 1024 * 1024 - 1:
        raise SystemExit("Pack size must be between 1 byte and 2 GiB minus one byte")
    check_version(args.previous, args.version, args.release)
    key = signing_key()
    root = args.root.resolve(strict=True)
    output = args.output.resolve()
    if output == root or output.is_relative_to(root):
        raise SystemExit("Output must be outside the payload directory")
    output.mkdir(parents=True, exist_ok=True)
    for stale in [*output.glob("objects-*.pack"), output / "manifest.json",
                  output / "checksums.sha256"]:
        if stale.is_file():
            stale.unlink()
    packs = Packs(output, args.pack_size)
    try:
        files = assemble(root, packs)
    finally:
        packs.close()
    if not any(
        file["path"] == args.entrypoint and file.get("executable") for file in files
    ):
        raise SystemExit("Missing executable entrypoint")
    payload = encode(
        {
            "schema_version": 2,
            "product": args.product,
            "distribution": args.distribution,
            "platform": args.platform,
            "version": args.version,
            "release": args.release,
            "tag": args.tag,
            "minimum_launcher_version": args.minimum_launcher,
            "entrypoint": args.entrypoint,
            "objects": {"base": args.assets_base, "layout": "pack"},
            "packs": [
                {"name": name, "sha256": value, "size": size}
                for name, value, size in packs.entries
            ],
            "files": files,
            **({"protocol": args.protocol} if args.product == "game" else {}),
        }
    )
    key_id = os.environ["RUSHBORN_SIGNING_KEY_ID"]
    manifest = envelope(payload, key, key_id)
    (output / "manifest.json").write_bytes(encode(manifest))
    write_checksums(output, args.extra_asset)
    print(f"Wrote {len(files)} files and {len(packs.entries)} packs to {output}")


def check_key(args: argparse.Namespace) -> None:
    key = signing_key()
    key_id = os.environ["RUSHBORN_SIGNING_KEY_ID"]
    try:
        keys = json.loads(os.environ["RUSHBORN_SIGNING_KEYS"])
    except (KeyError, json.JSONDecodeError) as error:
        raise SystemExit("RUSHBORN_SIGNING_KEYS must be a JSON object") from error
    if not isinstance(keys, dict):
        raise SystemExit("RUSHBORN_SIGNING_KEYS must be a JSON object")
    result = subprocess.run(
        ["openssl", "rsa", "-noout", "-modulus"],
        input=key.encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode or b"=" not in result.stdout:
        raise SystemExit("Unable to read the RSA private key")
    modulus = result.stdout.decode().strip().split("=", 1)[1].lower()
    entries = [f"{args.distribution}/{args.product}/{key_id}"]
    if args.config:
        entries.append(f"config/{key_id}")
    for entry in entries:
        if str(keys.get(entry, "")).strip().lower() != modulus:
            raise SystemExit(f"RUSHBORN_SIGNING_KEYS has no matching public key for {entry}")
    print(f"Signing key matches {', '.join(entries)}")


def sign_config(args: argparse.Namespace) -> None:
    key = signing_key()
    key_id = os.environ["RUSHBORN_SIGNING_KEY_ID"]
    payload = args.input.read_bytes()
    value = envelope(payload, key, key_id)
    args.output.write_bytes(encode({"key_id": value["key_id"], "signature": value["signature"]}))
    print(f"Signed {args.input} as {args.output}")


def verify(args: argparse.Namespace) -> None:
    raw = json.loads(args.manifest.read_bytes())
    if not isinstance(raw.get("payload"), str) or not isinstance(raw.get("signature"), str):
        raise SystemExit("Manifest envelope is invalid")
    payload = base64.b64decode(raw["payload"])
    signature = base64.b64decode(raw["signature"])
    if args.public_key:
        with tempfile.TemporaryDirectory() as folder:
            sig = Path(folder) / "signature"
            sig.write_bytes(signature)
            result = subprocess.run(
                ["openssl", "dgst", "-sha256", "-verify", str(args.public_key),
                 "-signature", str(sig)],
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        if result.returncode:
            raise SystemExit("Manifest signature is invalid")
    data = json.loads(payload)
    if data.get("schema_version") != 2:
        raise SystemExit("Unsupported schema version")
    if data.get("platform") not in PLATFORMS:
        raise SystemExit("Unsupported platform")
    if data.get("product") not in PRODUCTS:
        raise SystemExit("Unsupported product")
    if data.get("product") == "game" and not data.get("protocol"):
        raise SystemExit("Game manifest is missing the protocol")
    if not KEY_ID.fullmatch(str(raw.get("key_id", ""))):
        raise SystemExit("Invalid key id")
    if args.assets:
        verify_assets(args.assets.resolve(strict=True), data)
    if args.checksums:
        verify_checksums(args.checksums, args.assets)
    print(f"Verified {data['product']} {data['version']} ({data['platform']})")


def verify_assets(folder: Path, data: dict[str, object]) -> None:
    packs: dict[str, Path] = {}
    for item in data.get("packs", []):
        name = str(item["name"])
        path = folder / name
        if not path.is_file():
            raise SystemExit(f"Missing pack: {name}")
        if path.stat().st_size != int(item["size"]) or file_digest(path) != item["sha256"]:
            raise SystemExit(f"Pack hash mismatch: {name}")
        packs[name] = path
    for name in {str(chunk.get("pack")) for file in data["files"] for chunk in file.get("chunks", [])} | {
        str(file.get("pack")) for file in data["files"] if file.get("pack")
    }:
        if name not in packs:
            raise SystemExit(f"Manifest references an unknown pack: {name}")
    for file in data["files"]:
        chunks = file.get("chunks") or []
        whole = hashlib.sha256()
        if chunks:
            for chunk in chunks:
                whole.update(read_range(packs, chunk))
        elif file["size"]:
            whole.update(read_range(packs, file))
        if whole.hexdigest() != file["sha256"]:
            raise SystemExit(f"Payload hash mismatch: {file['path']}")
    print(f"Verified {len(packs)} pack assets")


def read_range(packs: dict[str, Path], entry: dict[str, object]) -> bytes:
    with packs[str(entry["pack"])].open("rb") as source:
        source.seek(int(entry["offset"]))
        value = source.read(int(entry["size"]))
    if len(value) != int(entry["size"]) or digest(value) != entry["sha256"]:
        raise SystemExit(f"Object hash mismatch in {entry['pack']}")
    return value


def verify_checksums(path: Path, folder: Path | None) -> None:
    if folder is None:
        raise SystemExit("--checksums requires --assets")
    for line in path.read_text(encoding="ascii").splitlines():
        expected, name = line.split("  ", 1)
        if file_digest(folder / name) != expected:
            raise SystemExit(f"Checksum mismatch: {name}")
    print("Checksums verified")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)

    build_parser = commands.add_parser("build", help="Build a signed release")
    build_parser.add_argument("--root", type=Path, required=True)
    build_parser.add_argument("--output", type=Path, required=True)
    build_parser.add_argument("--product", choices=PRODUCTS, required=True)
    build_parser.add_argument("--distribution", required=True)
    build_parser.add_argument("--platform", choices=PLATFORMS, default="windows-x64")
    build_parser.add_argument("--version", required=True)
    build_parser.add_argument("--release", type=int, required=True)
    build_parser.add_argument("--tag", required=True)
    build_parser.add_argument("--assets-base", required=True)
    build_parser.add_argument("--entrypoint", required=True)
    build_parser.add_argument("--minimum-launcher", default="1.0.0")
    build_parser.add_argument("--protocol", type=int)
    build_parser.add_argument("--pack-size", type=int, default=MAX_PACK)
    build_parser.add_argument("--previous", type=Path, required=True)
    build_parser.add_argument("--extra-asset", type=Path, action="append", default=[])
    build_parser.set_defaults(handler=build)

    key_parser = commands.add_parser("check-key", help="Compare the private key with the public map")
    key_parser.add_argument("--product", choices=PRODUCTS, required=True)
    key_parser.add_argument("--distribution", required=True)
    key_parser.add_argument("--config", action="store_true")
    key_parser.set_defaults(handler=check_key)

    sign_parser = commands.add_parser("sign-config", help="Sign config/servers.json")
    sign_parser.add_argument("--input", type=Path, required=True)
    sign_parser.add_argument("--output", type=Path, required=True)
    sign_parser.set_defaults(handler=sign_config)

    verify_parser = commands.add_parser("verify", help="Verify a signed release")
    verify_parser.add_argument("--manifest", type=Path, required=True)
    verify_parser.add_argument("--assets", type=Path)
    verify_parser.add_argument("--checksums", type=Path)
    verify_parser.add_argument("--public-key", type=Path)
    verify_parser.set_defaults(handler=verify)

    check_parser = commands.add_parser("check-version", help="Reject downgrades")
    check_parser.add_argument("--manifest", type=Path, required=True)
    check_parser.add_argument("--version", required=True)
    check_parser.add_argument("--release", type=int, required=True)
    check_parser.set_defaults(
        handler=lambda value: check_version(value.manifest, value.version, value.release)
    )
    return result


def main() -> None:
    args = parser().parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
