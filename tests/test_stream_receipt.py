"""Test exact JSONL and metadata matching without Docker or private data."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from xenteck.execution_receipt import ExecutionReceipt
from xenteck.project_tests import MAX_OUTPUT
from xenteck.stream_receipt import verify_stream
from xenteck.workspace import Workspace

_DIGEST = "a" * 64
_TEXT = "marker é\x1b[2J"


class StreamReceiptTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project = self.root / "work"
        project.mkdir()
        self.workspace = Workspace(project)
        self.path = self.root / "fixture.jsonl"
        self.path.touch(mode=0o600)
        self.receipt = ExecutionReceipt(self.root / "receipt", self.workspace, _DIGEST)
        self.receipt.observe(_TEXT)
        self.receipt.finish("failed")
        self.out = {"type": "output", "text": _TEXT}
        self.end = {"type": "result", "exit_code": 1, "snapshot": _DIGEST}

    def records(self, *rows):
        self.path.write_bytes(b"".join((json.dumps(row) + "\n").encode("ascii") for row in rows))

    def verify(self):
        return verify_stream(self.receipt.directory, self.path, max_output=MAX_OUTPUT)

    def test_offline_cli_matches_output_and_failed_terminal_without_disclosure(self):
        self.records({"type": "output", "text": _TEXT[:3]}, {"type": "output", "text": _TEXT[3:]}, self.end)
        before = {p: p.read_bytes() for p in self.receipt.directory.glob("*.json")} | {self.path: self.path.read_bytes()}
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", "verify-stream",
                                 str(self.receipt.directory), str(self.path)],
                                env=os.environ | {"PATH": ""}, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "status": "stream_matches_receipt", "observed_utf8_bytes": len(_TEXT.encode()),
            "exit_code": 1, "receipt_state": "failed", "independent_run_identity_verified": False})
        self.assertNotIn(b"marker", result.stdout)
        self.assertNotIn(_DIGEST.encode(), result.stdout)
        self.assertTrue(all(p.read_bytes() == raw for p, raw in before.items()))

    def test_refuses_missing_changed_and_trailing_records(self):
        for rows in ((self.out,), (self.end,), (self.out | {"text": _TEXT[::-1]}, self.end),
                     (self.end, self.out), (self.out, self.end, self.end),
                     (self.out, self.end | {"exit_code": True}), (self.out, self.end | {"exit_code": 0}),
                     (self.out, self.end | {"snapshot": "b" * 64}),
                     (self.out | {"text": "\ud800"}, self.end),
                     (self.out | {"text": "x" * 241}, self.end)):
            with self.subTest(rows=rows):
                self.records(*rows)
                with self.assertRaises(ValueError):
                    self.verify()
        self.records(self.out, self.end)
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.verify()
        self.path.write_bytes(b'{"type":"output","text":"anything","text":"duplicate"}\n')
        with self.assertRaisesRegex(ValueError, "invalid transcript JSONL"):
            self.verify()

    def test_refuses_links_public_files_oversize_and_incomplete_receipts(self):
        self.records(self.out, self.end)
        incomplete = ExecutionReceipt(self.root / "incomplete", self.workspace, _DIGEST)
        with self.assertRaisesRegex(ValueError, "completed test result"):
            verify_stream(incomplete.directory, self.path, max_output=MAX_OUTPUT)
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private"):
            self.verify()
        self.path.chmod(0o600)
        alias = self.root / "alias"
        alias.hardlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.verify()
        alias.unlink()
        alias.symlink_to(self.path)
        with self.assertRaises(OSError):
            verify_stream(self.receipt.directory, alias, max_output=MAX_OUTPUT)
        with self.path.open("wb") as handle:
            handle.truncate(1_048_577)
        with self.assertRaisesRegex(ValueError, "size"):
            self.verify()
