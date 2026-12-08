"""Fixture-only wheel reproducibility, boundary checks and opt-in Docker evidence."""
import copy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from xenteck import dependency_rehearsal as runner
from xenteck import wheel_fixture as wheel
from xenteck.sandbox import SandboxUnavailable

IMAGE = "python@sha256:" + "1" * 64
IMAGE_ID = "sha256:" + "2" * 64
ID = "3" * 64
NAME = "xenteck-wheel-" + "4" * 32


class OfflineWheel(unittest.IsolatedAsyncioTestCase):
    def test_reproducible_hash_and_inert_closed_contents(self):
        data = wheel.checked_wheel()
        self.assertEqual(wheel.assemble(), data)
        self.assertEqual(sha256(data).hexdigest(), wheel.EXPECTED_SHA256)
        with ZipFile(BytesIO(data)) as archive:
            self.assertEqual(set(archive.namelist()), {
                f"{wheel.MODULE}/__init__.py", f"{wheel.DIST}/METADATA",
                f"{wheel.DIST}/WHEEL", f"{wheel.DIST}/RECORD",
            })
            self.assertEqual(archive.read(f"{wheel.MODULE}/__init__.py"), wheel.SOURCE)
            self.assertNotIn(b"Requires-Dist", archive.read(f"{wheel.DIST}/METADATA"))
            self.assertEqual(len(archive.read(f"{wheel.DIST}/RECORD").splitlines()), 4)

    async def test_drift_or_unpinned_backend_refused_before_endpoint(self):
        with patch.object(runner, "socket_identity") as endpoint:
            with patch.object(wheel, "SOURCE", wheel.SOURCE + b"# drift\n"):
                with self.assertRaisesRegex(ValueError, "hash changed"):
                    await runner.qualify(IMAGE, "/unused/docker")
            for image, exe, sock in (("python:latest", "/unused/docker", runner._SOCKET),
                                     (IMAGE, "docker", runner._SOCKET),
                                     (IMAGE, "/unused/docker", "/tmp/other.sock")):
                with self.assertRaises(ValueError):
                    await runner.qualify(image, exe, socket=sock)
            endpoint.assert_not_called()

    def fixture(self):
        args = runner._command("good", wheel.checked_wheel())
        doc = {
            "Id": ID, "Image": IMAGE_ID, "Name": "/" + NAME, "State": {"Status": "created"}, "Mounts": [],
            "Config": {"User": "65534:65534", "WorkingDir": "/", "Cmd": args,
                       "Entrypoint": [runner._ENTRY], "Labels": {"org.xenteck.purpose": "offline-wheel-fixture"},
                       "Env": [f"{k}={v}" for k, v in runner._ENV.items()]},
            "HostConfig": {"NetworkMode": "none", "IpcMode": "none", "ReadonlyRootfs": True, "Privileged": False,
                           "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"], "PidsLimit": 32,
                           "NanoCpus": 500_000_000, "Memory": 134217728, "MemorySwap": 134217728,
                           "PidMode": "", "LogConfig": {"Type": "none"}, "Tmpfs": {runner._ROOT: runner._TMPFS},
                           "Ulimits": [{"Name": n, "Soft": s, "Hard": h} for n, s, h in
                                       [("cpu", 9, 10), ("nofile", 128, 128), ("core", 0, 0)]]},
        }
        return args, doc

    def test_engine_create_and_inspection_refuse_boundary_changes(self):
        args, doc = self.fixture()
        runner._verify(doc, ID, NAME, IMAGE_ID, args)
        for case in runner._CASES:
            program = runner._command(case, wheel.checked_wheel())[-1]
            compile(program, "<wheel fixture>", "exec")
            for flag in ("--no-index", "--no-deps", "--only-binary=:all:", "--require-hashes"):
                self.assertIn(flag, program)
        command = runner._create(["/usr/bin/docker"], NAME, IMAGE, args)
        for fixed in ("--pull=never", "--network=none", "--read-only", "--user=65534:65534",
                      f"{runner._ROOT}:{runner._TMPFS}"):
            self.assertIn(fixed, command)
        for forbidden in ("--mount", "--volume", "--privileged", "-v"):
            self.assertNotIn(forbidden, command)
        for section, field, replacement in (
            ("HostConfig", "NetworkMode", "bridge"), ("HostConfig", "ReadonlyRootfs", False),
            ("HostConfig", "Privileged", True), ("HostConfig", "Tmpfs", {runner._ROOT: "rw,exec"}),
            ("HostConfig", "Binds", ["/host:/anything"]), ("Config", "Cmd", ["-c", "other"]),
            ("Config", "Env", doc["Config"]["Env"] + ["PIP_INDEX_URL=https://invalid.example"]),
        ):
            changed = copy.deepcopy(doc)
            changed[section][field] = replacement
            with self.subTest(field=field), self.assertRaises(SandboxUnavailable):
                runner._verify(changed, ID, NAME, IMAGE_ID, args)

    async def test_invalid_inspection_never_starts_and_cleanup_is_checked(self):
        _, doc = self.fixture()
        doc["HostConfig"]["NetworkMode"] = "bridge"
        fake = AsyncMock(side_effect=[(0, ID.encode()), (0, json.dumps([doc]).encode()), (0, b""), (0, b"")])
        with patch.object(runner, "_docker", fake), patch.object(runner, "socket_identity", return_value=(1, 2)):
            with self.assertRaisesRegex(SandboxUnavailable, "isolation policy"):
                await runner._one(["docker"], (1, 2), runner._SOCKET, IMAGE, IMAGE_ID, "good", wheel.checked_wheel())
        command_words = [args[0][1] for args in fake.call_args_list[1:]]
        self.assertEqual(command_words, ["inspect", "rm", "ps"])

    def test_cli_accepts_no_package_or_workspace(self):
        for flag in ("--package", "--workspace"):
            run = subprocess.run([sys.executable, "-m", "xenteck.cli", "dependency-rehearsal",
                                  "--image", IMAGE, flag, "/not-allowed"],
                                 capture_output=True, text=True, timeout=8)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("unrecognized arguments", run.stderr)
            self.assertEqual(run.stdout, "")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires the real Docker fixture")
class DockerOfflineWheel(unittest.TestCase):
    def test_fixed_wheel_install_refusals_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            item = root / "caller.txt"
            item.write_bytes(b"unchanged")
            src = Path(__file__).resolve().parents[1] / "src"
            run = subprocess.run([
                sys.executable, "-m", "xenteck.cli", "dependency-rehearsal", "--image",
                os.environ["XENTECK_TEST_SANDBOX_IMAGE"],
            ], cwd=root, env=os.environ | {"PYTHONPATH": str(src), "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, timeout=90)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, "")
            report = json.loads(run.stdout)
            self.assertEqual(report["wheel_sha256"], wheel.EXPECTED_SHA256)
            self.assertIs(report["project_install_enabled"], False)
            self.assertEqual(report["cases"], {
                "good": {"outcome": "installed", "container_removed": True},
                "missing": {"outcome": "missing_refused", "container_removed": True},
                "wrong_hash": {"outcome": "hash_refused", "container_removed": True},
            })
            self.assertEqual(set(root.iterdir()), {item})
            self.assertEqual(item.read_bytes(), b"unchanged")
        print("Real Docker installed one hash-pinned offline wheel, refused wrong hash and missing wheel, and removed all cases")
