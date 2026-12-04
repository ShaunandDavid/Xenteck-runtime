"""Exercise the real CLI and deterministic expiry and scope checks."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck.node_candidate import _stage
from xenteck.node_run_review import _bytes, inspect_review, prepare_review
from xenteck.node_tests import SnapshotMismatch, snapshot
from xenteck.workspace import Workspace


class NodeRunReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "project"
        self.work.mkdir()
        (self.work / "module.mjs").write_bytes(b"export const a=7;\n")
        (self.work / "probe.test.mjs").write_bytes(b"throw new Error('never run project contents');\n")
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.archive = self.private / "candidate.zip"
        self.review = self.private / "review.json"
        self.staged = self.stage(self.work, self.archive)

    def stage(self, root, target):
        async def do_stage():
            selection = Workspace(root), ["module.mjs"], ["probe.test.mjs"]
            pin = (await snapshot(*selection))["snapshot_sha256"]
            return await _stage(*selection, pin, target)
        return asyncio.run(do_stage())

    def command(self, *args):
        return subprocess.run([sys.executable, "-S", "-m", "xenteck.cli", "node-tests", *args],
                              capture_output=True, text=True, timeout=10,
                              env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})

    def prepare(self, when=2_000, destination=None):
        return prepare_review(self.archive, self.staged["archive_sha256"], self.staged["snapshot_sha256"],
                              destination or self.review, clock=lambda: when)

    def test_real_cli_prepares_and_inspects_without_starting_backend(self):
        args = ["review-run", "--archive", str(self.archive), "--expect-archive", self.staged["archive_sha256"],
                "--expect-snapshot", self.staged["snapshot_sha256"], "--destination", str(self.review)]
        made = self.command(*args)
        self.assertEqual(made.returncode, 0, made.stderr)
        result = json.loads(made.stdout)
        self.assertEqual(result["status"], "run_review_prepared")
        review = result["review"]
        self.assertFalse(review["execution_enabled"] or review["policy"]["backend_enrolled"])
        self.assertEqual(review["authorization"], "not_granted")
        self.assertEqual(review["policy"]["network"], "none")
        self.assertEqual(review["candidate"]["workspace_sha256"], self.staged["manifest"]["workspace_sha256"])
        self.assertEqual(result["review_sha256"], sha256(self.review.read_bytes()).hexdigest())
        self.assertNotIn("never run project contents", made.stdout)
        self.assertEqual(self.review.stat().st_mode & 0o777, 0o600)
        self.work.rename(self.root / "moved")
        inspected = self.command("inspect-run-review", "--archive", str(self.archive), "--review",
                                 str(self.review), "--expect-review", result["review_sha256"])
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        self.assertEqual(json.loads(inspected.stdout), result | {"status": "run_review_verified_not_authorized"})
        self.assertEqual(self.command(*args).returncode, 2)
        self.assertEqual(self.command("run", "--archive", str(self.archive)).returncode, 2)

    def test_expiry_future_and_different_requests_with_same_bytes(self):
        original = self.prepare()
        original_pin = original["review_sha256"]
        latest = self.prepare(2_000, self.private / "second.json")
        self.assertNotEqual(original_pin, latest["review_sha256"])
        with self.assertRaises(SnapshotMismatch):
            inspect_review(self.archive, self.private / "second.json", original_pin, clock=lambda: 2_001)
        for when in (1_999, 2_600, 3_000):
            with self.subTest(when=when), self.assertRaises(SnapshotMismatch):
                inspect_review(self.archive, self.review, original_pin, clock=lambda: when)
        match = inspect_review(self.archive, self.review, original_pin, clock=lambda: 2_599)
        self.assertFalse(match["review"]["execution_enabled"])

    def test_forged_backend_scope_or_authority_does_not_verify_with_new_checksum(self):
        original = self.prepare()["review"]
        for edits in (
            {"policy": original["policy"] | {"network": "bridge"}},
            {"policy": original["policy"] | {"backend_enrolled": True}},
            {"authorization": "granted", "execution_enabled": True},
            {"candidate": original["candidate"] | {"workspace_sha256": "0" * 64}},
        ):
            with self.subTest(edits=edits):
                raw = _bytes(original | edits)
                self.review.write_bytes(raw)
                with self.assertRaises(ValueError):
                    inspect_review(self.archive, self.review, sha256(raw).hexdigest(), clock=lambda: 2_001)

    def test_wrong_workspace_archive_or_linked_review_fails(self):
        original = self.prepare()
        other = self.root / "other"
        shutil.copytree(self.work, other)
        archive = self.private / "other.zip"
        self.stage(other, archive)
        pin = original["review_sha256"]
        with self.assertRaises(SnapshotMismatch):
            inspect_review(archive, self.review, pin, clock=lambda: 2_001)
        link = self.private / "linked.json"
        link.symlink_to(self.review)
        with self.assertRaises(OSError):
            inspect_review(self.archive, link, pin, clock=lambda: 2_001)
        self.review.chmod(0o644)
        with self.assertRaises(ValueError):
            inspect_review(self.archive, self.review, pin, clock=lambda: 2_001)
