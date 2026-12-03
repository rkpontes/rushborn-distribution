"""Small, dependency-free helpers for the Publish Rushborn workflow."""
import argparse
import hashlib
import ipaddress
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

GAME_ASSET = "Rushborn-Windows.zip"
LAUNCHER_ASSET = "Rushborn-Launcher-Windows.zip"
COMMIT = re.compile(r"^[a-f0-9]{40}$")
RELEASE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
TAG = re.compile(r"^v((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))$")
SERVER_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SECRET = re.compile(r"secret|token|password|credential|key", re.I)
SERVER_FIELDS = {"id", "name", "endpoint", "region", "description", "game_endpoint", "self_hosted"}


def fail(message):
    raise SystemExit(f"error: {message}")


def parse_release(value):
    match = RELEASE.fullmatch(value or "")
    if not match:
        fail(f"invalid release version {value!r}; use X.Y.Z")
    return tuple(int(part) for part in match.groups())


def next_release(tags, requested=""):
    """The requested version, or the next patch after the newest vX.Y.Z tag."""
    published = [parse_release(m.group(1)) for m in map(TAG.fullmatch, tags) if m]
    latest = max(published, default=None)
    if requested:
        wanted = parse_release(requested)
        if latest and wanted <= latest:
            fail(f"version {requested} must be newer than {'.'.join(map(str, latest))}")
        return requested
    if not latest:
        return "0.1.0"
    return f"{latest[0]}.{latest[1]}.{latest[2] + 1}"


def protocol(wire):
    found = re.findall(r"(?m)^const VERSION := ([1-9][0-9]*)$", Path(wire).read_text())
    if len(found) != 1:
        fail(f"unable to read the protocol from {wire}")
    return int(found[0])


def servers(path):
    """The public servers list; it must not be empty or carry secrets."""
    value = json.loads(Path(path).read_text())
    if not isinstance(value, list) or not value:
        fail(f"{path} must list at least one server")
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) - SERVER_FIELDS:
            fail(f"invalid server entry {item!r}")
        if any(SECRET.search(name) for name in item):
            fail("server entries must not carry credentials")
        identifier, name, endpoint = item.get("id"), item.get("name"), item.get("endpoint")
        if not isinstance(identifier, str) or not SERVER_ID.fullmatch(identifier) or identifier in seen:
            fail(f"invalid or duplicated server id {identifier!r}")
        if not isinstance(name, str) or not name.strip():
            fail(f"server {identifier} needs a name")
        _endpoint(endpoint, "https", f"server {identifier} endpoint")
        if "game_endpoint" in item:
            _endpoint(item["game_endpoint"], "wss", f"server {identifier} game_endpoint")
        for optional in ("region", "description"):
            if optional in item and not isinstance(item[optional], str):
                fail(f"server {identifier} {optional} must be text")
        if "self_hosted" in item and not isinstance(item["self_hosted"], bool):
            fail(f"server {identifier} self_hosted must be true or false")
        seen.add(identifier)
    return value


def local(entry):
    """127.0.0.1 or private LAN (as the launcher accepts) are development servers CI cannot reach."""
    try:
        address = ipaddress.IPv4Address(urlsplit(entry["endpoint"]).hostname or "")
    except ValueError:
        return False
    return str(address) == "127.0.0.1" or any(address in ipaddress.IPv4Network(network)
                                              for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def self_hosted(entry):
    """Public servers updated by hand (e.g. behind a home tunnel): the workflow neither deploys nor checks them."""
    return entry.get("self_hosted") is True


def _endpoint(value, scheme, label):
    if not isinstance(value, str):
        fail(f"{label} is missing")
    parts = urlsplit(value)
    insecure = {"https": "http", "wss": "ws"}[scheme]
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        fail(f"{label} must be a plain {scheme}:// URL")
    if parts.scheme != scheme and not (parts.scheme == insecure and local({"endpoint": value})):
        fail(f"{label} must use {scheme}:// (plain {insecure}:// only for loopback or private LAN hosts)")


def plan(previous, tags, game_commit, launcher_commit, requested=""):
    for label, commit in (("game", game_commit), ("launcher", launcher_commit)):
        if not COMMIT.fullmatch(commit):
            fail(f"invalid {label} commit {commit!r}")
    release = next_release(tags, requested)
    last = previous or {}
    return {
        "release": release,
        "tag": f"v{release}",
        "previous": last.get("release", ""),
        "reuse_game": str(last.get("game", {}).get("commit") == game_commit).lower(),
        "reuse_launcher": str(last.get("launcher", {}).get("commit") == launcher_commit).lower(),
    }


def package(repository, tag, path, commit, previous=None):
    data = Path(path).read_bytes()
    entry = {
        "url": f"https://github.com/{repository}/releases/download/{tag}/{Path(path).name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "commit": commit,
    }
    if previous and previous.get("commit") == commit and previous.get("sha256") != entry["sha256"]:
        fail(f"reused {Path(path).name} does not match the previous release")
    return entry


def manifest(args):
    previous = json.loads(Path(args.previous).read_text()) if args.previous else {}
    value = {
        "release": args.release,
        "protocol": protocol(args.wire),
        "game": package(args.repository, args.tag, args.game, args.game_commit, previous.get("game")),
        "launcher": package(args.repository, args.tag, args.launcher, args.launcher_commit, previous.get("launcher")),
        "servers": servers(args.servers),
    }
    parse_release(value["release"])
    if args.server_commit:
        if not COMMIT.fullmatch(args.server_commit):
            fail("invalid server commit")
        value["server"] = {"commit": args.server_commit}
    Path(args.output).write_text(json.dumps(value, indent=2) + "\n")
    return value


def fetch_status(endpoint):
    request = Request(endpoint.rstrip("/") + "/v1/status", headers={"accept": "application/json"})
    with urlopen(request, timeout=10) as response:
        body = json.loads(response.read(64 * 1024))
    return body["data"] if isinstance(body, dict) and "data" in body else body


def check_status(entries, wire_protocol, game_commit, fetch=fetch_status, attempts=30, delay=10):
    """Every public server must be online and run the protocol and client being published.

    Returns the server commit, or "" when the list only has local servers."""
    for entry in entries:
        if self_hosted(entry):
            print(f"{entry['id']}: self-hosted, updated by hand; not checked", file=sys.stderr)
    public = [entry for entry in entries if not local(entry) and not self_hosted(entry)]
    if not public:
        print("No public servers: skipping the server check", file=sys.stderr)
        return ""
    revisions = set()
    for entry in public:
        problem = "unreachable"
        for attempt in range(attempts):
            try:
                status = fetch(entry["endpoint"])
                if status.get("protocol") != wire_protocol:
                    problem = f"protocol {status.get('protocol')} != {wire_protocol}"
                elif status.get("client_revision") != game_commit:
                    problem = f"client {status.get('client_revision')} != {game_commit}"
                elif status.get("online") is not True:
                    problem = "offline"
                else:
                    revisions.add(status.get("server_revision"))
                    print(f"{entry['id']}: online, protocol {wire_protocol}, client {game_commit[:12]}", file=sys.stderr)
                    break
            except Exception as error:  # noqa: BLE001 - reported after the retries
                problem = f"unreachable ({error})"
            if attempt + 1 < attempts:
                time.sleep(delay)
        else:
            fail(f"server {entry['id']}: {problem}")
    if len(revisions) != 1 or not all(isinstance(item, str) and COMMIT.fullmatch(item) for item in revisions):
        fail(f"servers report different or invalid revisions: {sorted(map(str, revisions))}")
    return revisions.pop()


def gui_subsystem(path):
    """Mark a Windows console executable as a GUI program (no console window)."""
    data = bytearray(Path(path).read_bytes())
    if data[:2] != b"MZ":
        fail(f"{path} is not a Windows executable")
    header = int.from_bytes(data[0x3C:0x40], "little")
    if data[header:header + 4] != b"PE\0\0":
        fail(f"{path} has no PE header")
    optional = header + 24
    if data[optional:optional + 2] not in (b"\x0b\x01", b"\x0b\x02"):
        fail(f"{path} has an unknown optional header")
    data[optional + 68:optional + 70] = (2).to_bytes(2, "little")
    Path(path).write_bytes(bytes(data))


def outputs(values):
    for key, value in values.items():
        print(f"{key}={value}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("plan")
    p.add_argument("--previous", default="")
    p.add_argument("--tags", required=True, help="file with one release tag per line")
    p.add_argument("--game-commit", required=True)
    p.add_argument("--launcher-commit", required=True)
    p.add_argument("--version", default="")
    p = commands.add_parser("protocol")
    p.add_argument("wire")
    p = commands.add_parser("servers")
    p.add_argument("path")
    p = commands.add_parser("manifest")
    for name in ("release", "tag", "repository", "wire", "game", "game-commit", "launcher",
                 "launcher-commit", "servers", "output"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--server-commit", default="")
    p.add_argument("--previous", default="")
    p = commands.add_parser("status")
    p.add_argument("--servers", required=True)
    p.add_argument("--wire", required=True)
    p.add_argument("--game-commit", required=True)
    p = commands.add_parser("public-servers")
    p.add_argument("path")
    p = commands.add_parser("self-hosted-servers")
    p.add_argument("path")
    p = commands.add_parser("gui-subsystem")
    p.add_argument("path")
    args = parser.parse_args(argv)

    if args.command == "plan":
        previous = json.loads(Path(args.previous).read_text()) if args.previous and Path(args.previous).is_file() else None
        tags = Path(args.tags).read_text().split()
        outputs(plan(previous, tags, args.game_commit, args.launcher_commit, args.version))
    elif args.command == "protocol":
        print(protocol(args.wire))
    elif args.command == "servers":
        servers(args.path)
        print("ok")
    elif args.command == "manifest":
        manifest(args)
    elif args.command == "status":
        outputs({"server_commit": check_status(servers(args.servers), protocol(args.wire), args.game_commit)})
    elif args.command == "self-hosted-servers":
        print(sum(self_hosted(entry) for entry in servers(args.path)))
    elif args.command == "public-servers":
        print(sum(not local(entry) and not self_hosted(entry) for entry in servers(args.path)))
    elif args.command == "gui-subsystem":
        gui_subsystem(args.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
