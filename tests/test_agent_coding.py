"""Broker integration with a recording backend double; native witness runs separately in CI."""
from hashlib import sha256
import json
import shutil
import subprocess
import sys
import unittest

try:
    import cryptography
except ImportError:
    cryptography = None

from xenteck import agent_coding as rehearsal


class RecordingBackend:
    timeout = 1

    async def snapshot(self, workspace, paths):
        files = {p: (await workspace.read(p)).encode() for p in paths}
        hashes = {p: sha256(data).hexdigest() for p, data in files.items()}
        digest = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        return hashes, digest, files

    async def run_tests(self, workspace, paths, expected):
        _, actual, files = await self.snapshot(workspace, paths)
        if actual != expected:
            raise AssertionError("passed bytes differ")
        fixed = all(files[p].startswith(rehearsal._FIXED[p].encode()) for p in rehearsal._CASE.changed)
        return {"snapshot": actual, "exit_code": 0 if fixed else 1,
                "output": "Ran 3 tests\n\n" + ("OK\n" if fixed else "FAILED (failures=1)\n")}


class WrongEvidence(RecordingBackend):
    async def run_tests(self, workspace, paths, expected):
        return (await super().run_tests(workspace, paths, expected)) | {"snapshot": "0" * 64}


@unittest.skipUnless(cryptography and shutil.which("git") and sys.platform == "linux",
                     "requires Git, Linux and the optional approval extra")
class AgentCodingTests(unittest.TestCase):
    def test_broker_drives_job_with_real_git_ledger_processes_and_signatures(self):
        self.assertEqual(rehearsal.run(shutil.which("git"), RecordingBackend()), {
            "schema": 1, "scripted_model": True, "live_human_authentication": False,
            "worker_processes": 6, "pending_reopened": True, "stale_refused": True,
            "test_exit_codes": [1, 0, 0], "false_claim_exit_codes": [1, 1],
            "false_completion_refused": True, "exact_protected_publications": 1,
            "original_unchanged": True,
        })

    def test_runner_evidence_cannot_claim_a_different_snapshot(self):
        with self.assertRaisesRegex(ValueError, "did not reach review"):
            rehearsal.run(shutil.which("git"), WrongEvidence())

    def test_cli_does_not_allow_user_workspace_or_skip_real_backend(self):
        for args in ((), ("--image", "unused", "--workspace", "/not-the-fixture")):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, "-m", "xenteck.agent_coding", *args],
                                        capture_output=True, text=True, timeout=8)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
