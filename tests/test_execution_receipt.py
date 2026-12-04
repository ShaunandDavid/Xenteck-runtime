"""Private test-run receipts survive separate invocations without keeping output."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.execution_receipt import ExecutionReceipt, read_receipt
from xenteck.project_tests import ProjectTests, observe_incomplete
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "a" * 64
FILE = "tests/test_demo.py"


class ReceiptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "project" / "tests").mkdir(parents=True)
        self.workspace = Workspace(self.root / "project")
        (self.workspace.root / FILE).write_text("raise RuntimeError('test fixture is never run on the host')\n")
        self.runner = ProjectTests("/usr/bin/false", str(self.root / "no-socket"), IMAGE, timeout=20)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", *map(str, args)],
                              capture_output=True, text=True, timeout=8)

    def test_status_reopens_incomplete_then_exact_metadata_and_refuses_overwrite(self):
        folder = self.root / "receipt"
        receipt = ExecutionReceipt(folder, self.workspace, "b" * 64)
        self.assertEqual(json.loads(self.cli("status", folder).stdout)["state"], "incomplete")
        text = "private output 🚀"
        receipt.observe(text)
        receipt.finish("cancelled")
        result = json.loads(self.cli("status", folder).stdout)
        self.assertEqual((result["state"], result["exit_code"]), ("cancelled", 130))
        self.assertEqual(result["observed_utf8_bytes"], len(text.encode()))
        self.assertEqual(result["observed_utf8_sha256"], hashlib.sha256(text.encode()).hexdigest())
        self.assertTrue(all(text not in p.read_text() for p in folder.iterdir()))
        with self.assertRaises(FileExistsError):
            receipt.finish("passed")
        self.assertEqual(read_receipt(folder), result)
        target = folder / "result.json"
        target.unlink()
        target.symlink_to(folder / "start.json")
        self.assertEqual(self.cli("status", folder).returncode, 2)

    async def test_real_cli_records_missing_daemon_as_error_without_host_fallback(self):
        folder = self.root / "receipt"
        snapshot = (await self.runner.snapshot(self.workspace, [FILE]))[1]
        base = ("--workspace", self.workspace.root, "--docker", "/usr/bin/false",
                "--socket", self.runner.socket, "--image", IMAGE, "--receipt-dir", folder)
        wrong = self.cli(*base, "--approve", "c" * 64, FILE)
        self.assertEqual(wrong.returncode, 2)
        self.assertFalse(folder.exists())
        failed = self.cli(*base, "--stream", "--approve", snapshot, FILE)
        self.assertEqual(failed.returncode, 2, failed.stderr)
        self.assertIn("socket", json.loads(failed.stdout)["message"])
        status = json.loads(self.cli("status", folder).stdout)
        self.assertEqual((status["snapshot"], status["state"], status["observed_utf8_bytes"]),
                         (snapshot, "error", 0))

    async def test_observation_uses_exact_container_and_never_replays(self):
        endpoint = self.root / "fixture.sock"
        folder = self.root / "receipt"
        receipt = ExecutionReceipt(folder, self.workspace, "b" * 64)
        command, capture = self.root / "docker-fixture", self.root / "invoked.json"
        identity = "f" * 64
        projected = self.root / "projection.json"
        projected.write_text(json.dumps([identity, "/xenteck-" + receipt.run_id, "running", "project-tests"]))
        command.write_text(
            f"#!{sys.executable}\nfrom pathlib import Path\nimport sys, json\n"
            f"Path({str(capture)!r}).write_text(json.dumps(sys.argv[1:]))\n"
            f"print(Path({str(projected)!r}).read_text())\n")
        command.chmod(0o700)
        args = ("status", folder, "--observe-docker", "--socket", endpoint, "--docker", command)

        before = json.loads(self.cli(*args).stdout)
        self.assertEqual(before["backend_observation"], {"state": "unbound"})
        self.assertFalse(capture.exists())

        async def observe():
            return await observe_incomplete(folder, read_receipt(folder), str(command), str(endpoint))

        receipt.bind(identity, "a" * 64)
        with patch("xenteck.project_tests.socket_identity", return_value="a" * 64):
            self.assertEqual(await observe(), {"state": "observed", "container_state": "running"})
            arguments = json.loads(capture.read_text())
            self.assertEqual(arguments[:4], [f"--host=unix://{endpoint}", "container", "inspect", "--format"])
            self.assertEqual(arguments[-1], identity)
            projected.write_text(json.dumps([identity, "/different-name", "running", "project-tests"]))
            self.assertEqual(await observe(), {"state": "unknown", "reason": "identity_mismatch"})
        capture.unlink()
        with patch("xenteck.project_tests.socket_identity", return_value="b" * 64):
            self.assertEqual(await observe(), {"state": "unknown", "reason": "endpoint_changed"})
        self.assertFalse(capture.exists())
        receipt.finish("error")
        self.assertEqual(await observe(), {"state": "not_required"})
        self.assertFalse(capture.exists())

    def test_refuses_untrusted_receipt_directory(self):
        public = self.root / "public"
        public.mkdir(mode=0o755)
        public.chmod(0o755)
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        for path in (self.workspace.root / "receipt", public / "receipt", link / "receipt"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                ExecutionReceipt(path, self.workspace, "d" * 64)
            self.assertFalse(path.exists())
