"""Qualification checks; actual Docker execution is a separate required CI step."""
import copy
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from scripts import qualify_node_tests as fixture


def _tap(regression=False):
    result = "not ok" if regression else "ok"
    return ("TAP version 13\nok 1 - isolated worker\nok 2 - empty order\n"
            f"{result} 3 - mixed order\n"
            + ("    fixture subtotal regression\n" if regression else "")
            + f"1..3\n# tests 3\n# pass {2 if regression else 3}\n# fail {int(regression)}\n"
            "# cancelled 0\n# skipped 0\n# todo 0\n").encode()


class NodeTestQualification(TestCase):
    def test_pinned_fixture_contains_only_reviewed_inputs(self):
        self.assertEqual(set(fixture._INPUTS), {"Dockerfile", "runner.cjs", "suite.cjs"})
        for name, digest in fixture._INPUTS.items():
            self.assertEqual(sha256((fixture._ROOT / name).read_bytes()).hexdigest(), digest)
        self.assertIn("@" + fixture.BASE, (fixture._ROOT / "Dockerfile").read_text().splitlines()[0])

    def test_requires_exact_distinct_pass_and_regression(self):
        self.assertEqual(fixture._summarize("baseline", _tap(), 0),
                         {"tests": 3, "passed": 3, "failed": 0, "exit_code": 0})
        self.assertEqual(fixture._summarize("regression", _tap(True), 1),
                         {"tests": 3, "passed": 2, "failed": 1, "exit_code": 1})
        for name, raw, code in (
            ("regression", _tap(), 1), ("regression", _tap(True), 0),
            ("regression", _tap(True).replace(b"subtotal", b"other"), 1),
            ("baseline", _tap().replace(b"ok 1", b"not ok 1"), 0),
            ("baseline", _tap().replace(b"# skipped 0", b"# skipped 1"), 0),
            ("baseline", _tap() + b"x" * fixture._LIMIT, 0),
        ):
            with self.subTest(name=name, code=code), self.assertRaises(ValueError):
                fixture._summarize(name, raw, code)

    def test_rejects_mismatched_isolation_image_or_environment(self):
        env = fixture._ENV | {"XENTECK_NODE_TEST_SCENARIO": "baseline"}
        config = {"Env": [f"{k}={v}" for k, v in env.items()], "Entrypoint": fixture._ENTRY,
                  "Cmd": None, "WorkingDir": "/opt/xenteck-node", "User": "65534:65534",
                  "OpenStdin": False, "Tty": False}
        host = {"NetworkMode": "none", "IpcMode": "none", "ReadonlyRootfs": True, "Privileged": False,
                "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"], "PidsLimit": 64,
                "NanoCpus": 1_000_000_000, "Memory": fixture._MEM, "MemorySwap": fixture._MEM,
                "LogConfig": {"Type": "none"}}
        original = {"Id": "c", "Name": "/fixture", "Image": "i", "Mounts": [],
                    "Config": config, "HostConfig": host}
        fixture._verify_container(original, "c", "fixture", "i", "baseline")
        for group, key, value in (
            (None, "Image", "other"), (None, "Mounts", [{"Type": "bind"}]),
            ("HostConfig", "NetworkMode", "bridge"), ("HostConfig", "ReadonlyRootfs", False),
            ("HostConfig", "SecurityOpt", []), ("HostConfig", "CapAdd", ["NET_ADMIN"]),
            ("Config", "Env", config["Env"] + ["FIXTURE_SECRET=synthetic"]),
            ("Config", "Entrypoint", ["/bin/sh"]), ("Config", "User", "0:0"),
        ):
            bad = copy.deepcopy(original)
            (bad if group is None else bad[group])[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                fixture._verify_container(bad, "c", "fixture", "i", "baseline")

    def test_cli_rejects_target_and_no_backend_has_no_fallback(self):
        with patch.object(fixture, "qualify") as qualify, self.assertRaises(SystemExit) as caught:
            fixture.main(["--workspace", "/synthetic"])
        self.assertEqual(caught.exception.code, 2)
        qualify.assert_not_called()
        with (patch.object(fixture, "socket_identity", side_effect=OSError),
              patch.object(fixture, "local_docker") as docker, self.assertRaises(SystemExit) as caught):
            fixture.main([])
        self.assertEqual(caught.exception.code, 2)
        docker.assert_not_called()
