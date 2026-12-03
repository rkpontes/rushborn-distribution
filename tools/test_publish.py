import argparse
import contextlib
import io
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import publish

GAME = "a" * 40
LAUNCHER = "b" * 40
SERVER = "c" * 40
WIRE = "extends RefCounted\n\nconst VERSION := 4\n"
SERVERS = [{"id": "br-1", "name": "Brasil", "region": "BR", "endpoint": "https://play.example.com"}]


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "match_wire.gd").write_text(WIRE)
        (self.root / "servers.json").write_text(json.dumps(SERVERS))
        (self.root / publish.GAME_ASSET).write_bytes(b"game")
        (self.root / publish.LAUNCHER_ASSET).write_bytes(b"launcher")

    def tearDown(self):
        self.folder.cleanup()

    def test_first_release_is_0_1_0_and_ignores_legacy_tags(self):
        self.assertEqual(publish.next_release(["launcher-v0.0.1-development.4", "game-v0.0.1-development.1"]), "0.1.0")

    def test_release_bumps_the_newest_patch(self):
        self.assertEqual(publish.next_release(["v0.1.9", "v0.1.10", "v0.2.0-rc"]), "0.1.11")

    def test_requested_release_must_be_newer(self):
        self.assertEqual(publish.next_release(["v0.1.3"], "0.2.0"), "0.2.0")
        for value in ("0.1.3", "0.1.2", "1.0", "v1.0.0"):
            with self.assertRaises(SystemExit):
                publish.next_release(["v0.1.3"], value)

    def test_plan_reuses_only_unchanged_packages(self):
        previous = {"release": "0.1.0", "game": {"commit": GAME}, "launcher": {"commit": "d" * 40}}
        result = publish.plan(previous, ["v0.1.0"], GAME, LAUNCHER)
        self.assertEqual(result, {"release": "0.1.1", "tag": "v0.1.1", "previous": "0.1.0",
                                  "reuse_game": "true", "reuse_launcher": "false"})
        first = publish.plan(None, [], GAME, LAUNCHER)
        self.assertEqual((first["reuse_game"], first["reuse_launcher"]), ("false", "false"))
        with self.assertRaises(SystemExit):
            publish.plan(None, [], "main", LAUNCHER)

    def test_protocol_has_one_source(self):
        self.assertEqual(publish.protocol(self.root / "match_wire.gd"), 4)
        (self.root / "match_wire.gd").write_text("const VERSION := 4\nconst VERSION := 5\n")
        with self.assertRaises(SystemExit):
            publish.protocol(self.root / "match_wire.gd")

    def test_servers_are_public_and_without_secrets(self):
        self.assertEqual(publish.servers(self.root / "servers.json"), SERVERS)
        invalid = [
            [],
            [{"id": "a", "name": "A", "endpoint": "http://play.example.com"}],
            [{"id": "a", "name": "A", "endpoint": "http://8.8.8.8:9082"}],
            [{"id": "a", "name": "A", "endpoint": "http://127.0.0.2:9082"}],
            [{"id": "a", "name": "A", "endpoint": "https://user:pw@play.example.com"}],
            [{"id": "a", "name": "A", "endpoint": "https://play.example.com", "token": "x"}],
            [{"id": "a", "name": "A", "endpoint": "https://play.example.com", "game_endpoint": "ws://x/game"}],
            [SERVERS[0], SERVERS[0]],
        ]
        for value in invalid:
            (self.root / "bad.json").write_text(json.dumps(value))
            with self.assertRaises(SystemExit, msg=value):
                publish.servers(self.root / "bad.json")

    def test_local_servers_may_use_plain_http(self):
        value = [{"id": "local", "name": "Local", "endpoint": "http://127.0.0.1:9082",
                  "game_endpoint": "ws://127.0.0.1:9080/game"},
                 {"id": "lan", "name": "LAN", "endpoint": "http://192.168.0.10:9082"}]
        (self.root / "local.json").write_text(json.dumps(value))
        self.assertEqual(publish.servers(self.root / "local.json"), value)
        self.assertTrue(all(map(publish.local, value)))
        self.assertFalse(publish.local(SERVERS[0]))

    def test_status_skips_local_servers(self):
        local = {"id": "local", "name": "Local", "endpoint": "http://127.0.0.1:9082"}

        def unreachable(_):
            raise OSError("refused")
        self.assertEqual(publish.check_status([local], 4, GAME, fetch=unreachable, attempts=1), "")
        good = {"online": True, "protocol": 4, "client_revision": GAME, "server_revision": SERVER}
        self.assertEqual(publish.check_status([local, SERVERS[0]], 4, GAME, fetch=lambda _: good, attempts=1), SERVER)

    def test_status_skips_self_hosted_servers(self):
        home = {"id": "br-test", "name": "Teste", "endpoint": "https://test.example.com", "self_hosted": True}
        good = {"online": True, "protocol": 4, "client_revision": GAME, "server_revision": SERVER}
        self.assertEqual(publish.check_status([SERVERS[0], home], 4, GAME,
                                              fetch=lambda url: good if "play" in url else {}, attempts=1), SERVER)
        (self.root / "home.json").write_text(json.dumps([SERVERS[0], home]))
        self.assertEqual(publish.servers(self.root / "home.json")[1], home)
        (self.root / "bad.json").write_text(json.dumps([{**home, "self_hosted": "yes"}]))
        with self.assertRaises(SystemExit):
            publish.servers(self.root / "bad.json")

    def test_status_command_only_writes_github_outputs(self):
        local = [{"id": "local", "name": "Local", "endpoint": "http://127.0.0.1:9082"}]
        (self.root / "local.json").write_text(json.dumps(local))
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            publish.main(["status", "--servers", str(self.root / "local.json"),
                          "--wire", str(self.root / "match_wire.gd"), "--game-commit", GAME])
        self.assertEqual(stdout.getvalue(), "server_commit=\n")
        self.assertIn("No public servers", stderr.getvalue())

    def test_manifest_without_deployed_server(self):
        value = self.manifest(server_commit="")
        self.assertNotIn("server", value)

    def manifest(self, previous="", server_commit=SERVER):
        args = argparse.Namespace(
            release="0.1.1", tag="v0.1.1", repository="rkpontes/rushborn-distribution",
            wire=self.root / "match_wire.gd", game=self.root / publish.GAME_ASSET, game_commit=GAME,
            launcher=self.root / publish.LAUNCHER_ASSET, launcher_commit=LAUNCHER,
            servers=self.root / "servers.json", server_commit=server_commit, output=self.root / "manifest.json",
            previous=previous,
        )
        return publish.manifest(args)

    def test_manifest_records_release_protocol_commits_and_checksums(self):
        value = self.manifest()
        self.assertEqual(json.loads((self.root / "manifest.json").read_text()), value)
        self.assertEqual(value["release"], "0.1.1")
        self.assertEqual(value["protocol"], 4)
        self.assertEqual(value["game"], {
            "url": "https://github.com/rkpontes/rushborn-distribution/releases/download/v0.1.1/Rushborn-Windows.zip",
            "sha256": hashlib.sha256(b"game").hexdigest(), "size": 4, "commit": GAME})
        self.assertEqual(value["launcher"]["commit"], LAUNCHER)
        self.assertEqual(value["server"], {"commit": SERVER})
        self.assertEqual(value["servers"], SERVERS)

    def test_reused_package_must_match_the_previous_checksum(self):
        previous = self.root / "previous.json"
        previous.write_text(json.dumps({"game": {"commit": GAME, "sha256": "0" * 64}}))
        with self.assertRaises(SystemExit):
            self.manifest(previous)
        previous.write_text(json.dumps({"game": {"commit": GAME, "sha256": hashlib.sha256(b"game").hexdigest()}}))
        self.manifest(previous)

    def test_status_requires_protocol_client_and_online(self):
        good = {"online": True, "protocol": 4, "client_revision": GAME, "server_revision": SERVER}
        self.assertEqual(publish.check_status(SERVERS, 4, GAME, fetch=lambda _: good, attempts=1), SERVER)
        for change in ({"protocol": 3}, {"client_revision": "e" * 40}, {"online": False}):
            with self.assertRaises(SystemExit, msg=change):
                publish.check_status(SERVERS, 4, GAME, fetch=lambda _, c=change: {**good, **c}, attempts=1)

        def unreachable(_):
            raise OSError("refused")
        with self.assertRaises(SystemExit):
            publish.check_status(SERVERS, 4, GAME, fetch=unreachable, attempts=2, delay=0)

    def test_status_waits_for_the_new_deployment(self):
        answers = iter([{"online": True, "protocol": 3, "client_revision": "e" * 40, "server_revision": "f" * 40},
                        {"online": True, "protocol": 4, "client_revision": GAME, "server_revision": SERVER}])
        self.assertEqual(publish.check_status(SERVERS, 4, GAME, fetch=lambda _: next(answers), attempts=2, delay=0),
                         SERVER)

    def test_gui_subsystem_patch(self):
        exe = bytearray(512)
        exe[:2] = b"MZ"
        exe[0x3C:0x40] = (0x80).to_bytes(4, "little")
        exe[0x80:0x84] = b"PE\0\0"
        exe[0x98:0x9A] = b"\x0b\x02"
        exe[0x98 + 68:0x98 + 70] = (3).to_bytes(2, "little")
        path = self.root / "RushbornLauncher.exe"
        path.write_bytes(bytes(exe))
        publish.gui_subsystem(path)
        self.assertEqual(int.from_bytes(path.read_bytes()[0x98 + 68:0x98 + 70], "little"), 2)
        path.write_bytes(b"not an exe")
        with self.assertRaises(SystemExit):
            publish.gui_subsystem(path)

    def test_published_servers_file_is_valid_or_explicitly_empty(self):
        value = json.loads((Path(__file__).parents[1] / "servers.json").read_text())
        self.assertIsInstance(value, list)
        if value:
            publish.servers(Path(__file__).parents[1] / "servers.json")


if __name__ == "__main__":
    unittest.main()
