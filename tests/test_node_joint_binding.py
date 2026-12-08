"""Exercise real private data, with Docker image observations doubled in local tests."""
import asyncio
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import node_backend_enrollment as backend
from scripts import node_joint_binding as joint
from scripts import node_staging_rehearsal as fixture
from xenteck.node_candidate import _stage
from xenteck.node_run_review import prepare_review
from xenteck.node_tests import snapshot
from xenteck.workspace import Workspace


class NodeJointBinding(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.image = "sha256:" + "a" * 64
        self.endpoint = "b" * 64
        self.path = self.root / "backend.json"
        record = backend._record(self.image, self.endpoint, backend._policy_digest(), 1_000)
        raw = backend._bytes(record)
        self.path.write_bytes(raw)
        self.path.chmod(0o600)
        self.expected = sha256(raw).hexdigest()

    def test_rechecks_joint_proof_and_rejects_seven_actual_mismatches(self):
        with patch.object(backend, "_inspect_image") as inspect, patch.object(backend.worker, "qualify") as launch:
            result = joint.rehearse(self.path, self.expected, clock=lambda: 1_001)
        self.assertEqual(inspect.call_count, 3)  # create, independent recheck, forged projection check
        inspect.assert_called_with(self.image, self.endpoint)
        launch.assert_not_called()
        self.assertEqual(result["scope"], "fixed_node_binding_review_only")
        self.assertEqual(result["backend"]["enrollment_sha256"], self.expected)
        self.assertEqual(result["authorization"], "not_granted")
        self.assertFalse(result["operator_execution_enabled"] or result["candidate_executed"])
        self.assertEqual(result["checks"], dict.fromkeys((
            "relocated_candidate_refused", "review_digest_refused", "expired_review_refused",
            "enrollment_digest_refused", "purpose_refused", "policy_sha256_refused", "forged_binding_refused",
        ), True))

    def test_an_exact_review_for_unrelated_bytes_cannot_bind_the_fixed_backend(self):
        work, private = self.root / "work", self.root / "private"
        work.mkdir()
        private.mkdir(mode=0o700)
        for name, data in fixture._BYTES.items():
            target = work / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data + b"\n")
        archive = private / "candidate.zip"
        review_file = private / "review.json"

        async def prepare():
            selection = Workspace(work), [fixture._SOURCE], [fixture._TEST]
            pin = (await snapshot(*selection))["snapshot_sha256"]
            return await _stage(*selection, pin, archive)

        staged = asyncio.run(prepare())
        review = prepare_review(archive, staged["archive_sha256"], staged["snapshot_sha256"],
                                review_file, clock=lambda: 1_001)
        anchors = joint._Anchors(archive, review_file, review["review_sha256"], self.path, self.expected)
        with patch.object(backend, "_inspect_image") as inspect:
            with self.assertRaisesRegex(ValueError, "does not describe the fixed synthetic candidate"):
                joint._match(anchors, clock=lambda: 1_001)
        inspect.assert_not_called()

    def test_cli_never_accepts_caller_candidate_or_workspace(self):
        base = [sys.executable, "-m", "scripts.node_joint_binding",
                "--enrollment", str(self.path), "--expect", self.expected]
        for flag in ("--archive", "--workspace"):
            denied = subprocess.run(base + [flag, str(self.root)], capture_output=True, text=True, timeout=10)
            self.assertEqual(denied.returncode, 2)
            self.assertEqual(denied.stdout, "")
