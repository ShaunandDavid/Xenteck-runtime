"""Exercise real Ed25519 and SQLite with local Docker image observations doubled."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from scripts import node_backend_enrollment as backend

try:
    from scripts import node_signed_rehearsal as signed
except ImportError:
    signed = None


@unittest.skipIf(signed is None, "requires the approval extra")
class NodeSignedRehearsal(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name).resolve()
        self.enrollment = self.root / "backend.json"
        image, endpoint = "sha256:" + "a" * 64, "b" * 64
        body = backend._record(image, endpoint, backend._policy_digest(), int(time()))
        raw = backend._bytes(body)
        self.enrollment.write_bytes(raw)
        self.enrollment.chmod(0o600)
        self.expected = sha256(raw).hexdigest()

    def test_real_signature_and_reopened_ledger_yield_one_receipt(self):
        with patch.object(backend, "_inspect_image") as inspect, patch.object(backend.worker, "qualify") as launch:
            report = signed.rehearse(self.enrollment, self.expected)
        self.assertEqual(inspect.call_count, 2)
        launch.assert_not_called()
        self.assertEqual(report["receipt_count"], 1)
        self.assertFalse(report["candidate_executed"] or report["operator_execution_enabled"])
        self.assertFalse(report["live_authentication_tested"])
        self.assertEqual(report["checks"], dict.fromkeys((
            "unsigned_binding_refused", "wrong_workspace_refused", "wrong_binding_refused", "wrong_backend_refused",
            "expired_challenge_refused", "review_replay_refused", "reopened_review_replay_refused",
            "consumed_once_after_reopen",
        ), True))

    def test_changed_verified_inputs_after_signing_cannot_publish_receipt(self):
        verify = signed.joint._recheck

        def replace_before_consuming(path, *args, **kwargs):
            path.write_bytes(path.read_bytes() + b" ")
            return verify(path, *args, **kwargs)

        with (patch.object(backend, "_inspect_image"),
              patch.object(signed.joint, "_recheck", side_effect=replace_before_consuming),
              patch.object(signed, "publish", wraps=signed.publish) as publish):
            with self.assertRaisesRegex(ValueError, "follow-up did not complete"):
                signed.rehearse(self.enrollment, self.expected)
        self.assertEqual([entry.args[0].name for entry in publish.call_args_list], ["binding.json"])

    def test_cli_rejects_caller_archive_before_access(self):
        out = subprocess.run([sys.executable, "-m", "scripts.node_signed_rehearsal",
                              "--enrollment", str(self.enrollment), "--expect", self.expected,
                              "--archive", str(self.root / "caller.zip")],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")
