import base64
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
import tempfile
import unittest

import release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name) / "payload"
        self.output = Path(self.folder.name) / "output"
        self.root.mkdir()
        self.key = Path(self.folder.name) / "signing.pem"
        self.public = Path(self.folder.name) / "signing.pub"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "RSA",
             "-pkeyopt", "rsa_keygen_bits:2048", "-out", str(self.key)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["openssl", "pkey", "-in", str(self.key), "-pubout", "-out", str(self.public)],
            check=True,
            capture_output=True,
        )
        self.previous_env = dict(os.environ)
        os.environ["RUSHBORN_SIGNING_KEY_ID"] = "test-1"
        os.environ["RUSHBORN_SIGNING_PRIVATE_KEY"] = self.key.read_text()
        self.old_min = release.MIN_CHUNK
        self.old_max = release.MAX_CHUNK
        release.MIN_CHUNK = 16
        release.MAX_CHUNK = 64

    def tearDown(self):
        release.MIN_CHUNK = self.old_min
        release.MAX_CHUNK = self.old_max
        os.environ.clear()
        os.environ.update(self.previous_env)
        self.folder.cleanup()

    def build(self, *, extra=[]):
        previous = Path(self.folder.name) / "previous.json"
        previous.write_text(json.dumps({"release": 0}))
        args = SimpleNamespace(
            root=self.root,
            output=self.output,
            product="launcher",
            distribution="main",
            platform="windows-x64",
            version="1.0.0",
            release=7,
            tag="launcher-v1.0.0",
            assets_base="https://github.com/rkpontes/rushborn-distribution/releases/download/launcher-v1.0.0/",
            entrypoint="RushbornLauncher.exe",
            minimum_launcher="1.0.0",
            protocol=None,
            pack_size=128,
            previous=previous,
            extra_asset=extra,
        )
        release.build(args)
        return previous

    def test_build_verifies_packs_and_deduplicates(self):
        payload = (b"prefix-" + release.ANCHOR + b"-suffix") * 8
        (self.root / "RushbornLauncher.exe").write_bytes(payload)
        (self.root / "config").mkdir()
        (self.root / "config" / "servers.json").write_text("{}")
        (self.root / "data").mkdir()
        (self.root / "data" / "same.bin").write_bytes(b"x" * 10)
        (self.root / "data" / "copy.bin").write_bytes(b"x" * 10)
        setup = Path(self.folder.name) / "RushbornSetup.exe"
        setup.write_bytes(b"setup")
        self.build(extra=[setup])

        manifest = json.loads((self.output / "manifest.json").read_bytes())
        data = json.loads(base64.b64decode(manifest["payload"]))
        self.assertEqual(data["platform"], "windows-x64")
        self.assertEqual(data["tag"], "launcher-v1.0.0")
        self.assertEqual(data["objects"]["layout"], "pack")
        self.assertGreaterEqual(len(list(self.output.glob("*.pack"))), 1)
        self.assertTrue((self.output / "checksums.sha256").is_file())
        self.assertTrue((self.output / "RushbornSetup.exe").is_file())

        release.verify(
            SimpleNamespace(
                manifest=self.output / "manifest.json",
                assets=self.output,
                checksums=self.output / "checksums.sha256",
                public_key=self.public,
            )
        )

        files = {entry["path"]: entry for entry in data["files"]}
        self.assertEqual(files["RushbornLauncher.exe"]["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertGreater(len(files["RushbornLauncher.exe"].get("chunks", [])), 1)
        self.assertEqual(files["data/same.bin"]["pack"], files["data/copy.bin"]["pack"])
        self.assertEqual(files["data/same.bin"]["offset"], files["data/copy.bin"]["offset"])

        reconstructed = b""
        for chunk in files["RushbornLauncher.exe"]["chunks"]:
            pack = self.output / chunk["pack"]
            reconstructed += pack.read_bytes()[chunk["offset"]:chunk["offset"] + chunk["size"]]
        self.assertEqual(reconstructed, payload)

        checksums = {}
        for line in (self.output / "checksums.sha256").read_text().splitlines():
            digest, name = line.split("  ", 1)
            checksums[name] = digest
        self.assertIn("manifest.json", checksums)
        self.assertIn("RushbornSetup.exe", checksums)
        self.assertNotIn("checksums.sha256", checksums)

    def test_game_manifest_keeps_protocol_and_distribution(self):
        (self.root / "rushborn.exe").write_bytes(b"game" * 20)
        previous = Path(self.folder.name) / "previous.json"
        previous.write_text(json.dumps({"release": 0}))
        release.build(
            SimpleNamespace(
                root=self.root,
                output=self.output,
                product="game",
                distribution="standard",
                platform="windows-x64",
                version="0.1.0",
                release=3,
                tag="game-v0.1.0",
                assets_base="https://github.com/rkpontes/rushborn-distribution/releases/download/game-v0.1.0/",
                entrypoint="rushborn.exe",
                minimum_launcher="1.0.0",
                protocol=3,
                pack_size=128,
                previous=previous,
                extra_asset=[],
            )
        )
        manifest = json.loads((self.output / "manifest.json").read_bytes())
        data = json.loads(base64.b64decode(manifest["payload"]))
        self.assertEqual(data["product"], "game")
        self.assertEqual(data["distribution"], "standard")
        self.assertEqual(data["protocol"], 3)
        self.assertEqual(data["tag"], "game-v0.1.0")
        release.verify(
            SimpleNamespace(
                manifest=self.output / "manifest.json",
                assets=self.output,
                checksums=self.output / "checksums.sha256",
                public_key=self.public,
            )
        )

    def test_rejects_unsafe_path(self):
        (self.root / "RushbornLauncher.exe").write_bytes(b"launcher")
        (self.root / "bad:name").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.build()

    def test_rejects_unknown_platform(self):
        (self.root / "RushbornLauncher.exe").write_bytes(b"launcher")
        with self.assertRaises(SystemExit):
            release.build(
                SimpleNamespace(
                    root=self.root,
                    output=self.output,
                    product="launcher",
                    distribution="main",
                    platform="linux-x64",
                    version="1.0.0",
                    release=7,
                    tag="launcher-v1.0.0",
                    assets_base="https://example.com/",
                    entrypoint="RushbornLauncher.exe",
                    minimum_launcher="1.0.0",
                    protocol=None,
                    pack_size=128,
                    previous=Path(self.folder.name) / "missing.json",
                    extra_asset=[],
                )
            )

    def test_check_version_rejects_downgrade(self):
        previous = Path(self.folder.name) / "previous.json"
        previous.write_text(json.dumps({"release": 9, "version": "1.2.0"}))
        with self.assertRaises(SystemExit):
            release.check_version(previous, "1.1.9", 10)
        with self.assertRaises(SystemExit):
            release.check_version(previous, "1.2.0", 10)
        release.check_version(previous, "1.2.1", 10)

    def test_check_version_orders_prereleases(self):
        previous = Path(self.folder.name) / "prerelease.json"
        previous.write_text(
            json.dumps({"release": 9, "version": "0.0.1-development.0"})
        )
        with self.assertRaises(SystemExit):
            release.check_version(previous, "0.0.1-development.0", 10)
        with self.assertRaises(SystemExit):
            release.check_version(previous, "0.0.1-development", 10)
        with self.assertRaises(SystemExit):
            release.check_version(previous, "0.0.1-development.0+build.5", 10)
        release.check_version(previous, "0.0.1-development.1", 10)
        release.check_version(previous, "0.0.1-development.10", 10)
        release.check_version(previous, "0.0.1", 10)
        release.check_version(previous, "0.0.2-development.0", 10)
        previous.write_text(json.dumps({"release": 9, "version": "1.0.0-rc.2"}))
        with self.assertRaises(SystemExit):
            release.check_version(previous, "1.0.0-rc.2", 10)
        with self.assertRaises(SystemExit):
            release.check_version(previous, "1.0.0-rc.1", 10)
        release.check_version(previous, "1.0.0-rc.10", 10)
        release.check_version(previous, "1.0.0", 10)

    def test_check_key_matches_public_map(self):
        modulus = subprocess.run(
            ["openssl", "rsa", "-noout", "-modulus"],
            input=self.key.read_bytes(),
            capture_output=True,
            check=True,
        ).stdout.decode().strip().split("=", 1)[1]
        os.environ["RUSHBORN_SIGNING_KEYS"] = json.dumps({
            "main/launcher/test-1": modulus,
            "config/test-1": modulus,
        })
        release.check_key(SimpleNamespace(product="launcher", distribution="main", config=True))
        os.environ["RUSHBORN_SIGNING_KEYS"] = json.dumps({
            "main/launcher/test-1": "00",
        })
        with self.assertRaises(SystemExit):
            release.check_key(SimpleNamespace(product="launcher", distribution="main", config=False))

    def test_sign_config(self):
        config = Path(self.folder.name) / "servers.json"
        signature = Path(self.folder.name) / "servers.json.sig"
        config.write_text('{"schema_version":1}')
        release.sign_config(SimpleNamespace(input=config, output=signature))
        envelope = json.loads(signature.read_text())
        self.assertEqual(envelope["key_id"], "test-1")
        signature_file = Path(self.folder.name) / "signature.bin"
        signature_file.write_bytes(base64.b64decode(envelope["signature"]))
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-verify", str(self.public),
             "-signature", str(signature_file)],
            input=config.read_bytes(),
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
