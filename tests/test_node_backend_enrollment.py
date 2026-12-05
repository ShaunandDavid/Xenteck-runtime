"""Local enrollment contract checks; the actual backend is qualified in Docker CI."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import node_backend_enrollment as backend


_IMAGE = "sha256:" + "a" * 64
_ENDPOINT = "b" * 64


class NodeBackendEnrollment(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.private = Path(tmp.name).resolve()
        self.file = self.private / "backend.json"
        self.policy = backend._policy_digest()
        self.record = backend._record(_IMAGE, _ENDPOINT, self.policy, 1_000)
        self.evidence = {"mode": "networkless_docker_node_test_fixture", "base_digest": backend.worker.BASE,
                         "input_sha256": backend.worker._INPUTS, "scenarios": backend._SCENARIOS,
                         "image_id": _IMAGE}

    def write_record(self, record):
        raw = backend._bytes(record)
        self.file.write_bytes(raw)
        self.file.chmod(0o600)
        return sha256(raw).hexdigest()

    def test_enroll_records_verified_fixed_fixture_and_rechecks_without_launch(self):
        with (patch.object(backend.worker, "socket_identity", return_value=_ENDPOINT),
              patch.object(backend.worker, "qualify", return_value=self.evidence) as qualify,
              patch.object(backend, "_inspect_image") as inspect):
            enrolled = backend.enroll(self.file, clock=lambda: 1_000)
            verified = backend.verify(self.file, enrolled["enrollment_sha256"], clock=lambda: 1_001)
        qualify.assert_called_once_with()
        self.assertEqual(inspect.call_count, 2)
        self.assertEqual(self.file.read_bytes(), backend._bytes(self.record))
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(verified, enrolled | {"status": "fixture_backend_verified"})
        self.assertNotIn("socket_sha256", verified)
        self.assertFalse(verified["operator_execution_enabled"])

    def test_wrong_purpose_policy_or_time_rejected_before_image_inspection(self):
        with patch.object(backend, "_inspect_image") as inspect:
            for patching, now in (
                ({"purpose": "js_ts_syntax_only"}, 1_000),
                ({"policy_sha256": "0" * 64}, 1_000),
                ({"operator_execution_enabled": True}, 1_000),
                ({"image_id": "node:latest"}, 1_000),
                ({}, 999), ({}, 1_900),
            ):
                with self.subTest(patching=patching, now=now):
                    digest = self.write_record(self.record | patching)
                    with self.assertRaises(ValueError):
                        backend.verify(self.file, digest, clock=lambda: now)
            with self.assertRaisesRegex(ValueError, "digest changed"):
                backend.verify(self.file, "0" * 64, clock=lambda: 1_000)
        inspect.assert_not_called()

    def test_changed_endpoint_blocks_docker_and_wrong_image_config_fails(self):
        pin = self.write_record(self.record)
        with (patch.object(backend.worker, "socket_identity", return_value="1" * 64),
              patch.object(backend.worker, "local_docker") as docker):
            with self.assertRaisesRegex(ValueError, "endpoint changed"):
                backend.verify(self.file, pin, clock=lambda: 1_001)
        docker.assert_not_called()
        with (patch.object(backend.worker, "socket_identity", return_value=_ENDPOINT),
              patch.object(backend.worker, "local_docker", return_value=b'[{"Id":"wrong","Os":"linux","Config":{}}]')):
            with self.assertRaisesRegex(ValueError, "image no longer matches"):
                backend.verify(self.file, pin, clock=lambda: 1_001)

    def test_failed_live_fixture_cannot_create_an_enrollment(self):
        with (patch.object(backend.worker, "socket_identity", return_value=_ENDPOINT),
              patch.object(backend.worker, "qualify", return_value=self.evidence | {"scenarios": {}}),
              patch.object(backend, "_inspect_image") as inspect):
            with self.assertRaisesRegex(ValueError, "did not qualify both"):
                backend.enroll(self.file, clock=lambda: 1_000)
        inspect.assert_not_called()
        self.assertFalse(self.file.exists())

    def test_cli_never_accepts_an_operator_workspace_or_image(self):
        base = [sys.executable, "-m", "scripts.node_backend_enrollment"]
        extra = subprocess.run(base + ["enroll", "--output", str(self.file), "--image", _IMAGE],
                               capture_output=True, text=True, timeout=10)
        self.assertEqual(extra.returncode, 2)
        self.assertEqual(extra.stdout, "")
        self.assertFalse(self.file.exists())
