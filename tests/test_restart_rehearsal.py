"""Actual service process/backup information and scoped workspace limitations."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

try:
    from fastapi.testclient import TestClient
    from scripts.restart_rehearsal import RehearsalError, require_card
    from scripts.review_fixture import CASE, TOKEN, fixture_app, reopen_fixture, seed_fixture
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "requires API dependencies")
class RestoreRehearsalTests(unittest.TestCase):
    def test_review_oracle_rejects_changed_proposal_even_if_digest_looks_valid(self):
        record = {"state": "WAITING_APPROVAL", "approval": {
            "name": "file.patch", "operation": "0" * 64,
            "arguments": {"path": CASE.changed[0], "old": CASE.base[0],
                          "new": "The wrong change", "expected_sha256": "0" * 64}}}
        with self.assertRaisesRegex(RehearsalError, "review bytes were not exact"):
            require_card(record, 0)

    def test_relocated_workspace_does_not_inherit_pending_authority(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            headers = {"Authorization": "Bearer " + TOKEN}
            url = "http://127.0.0.1"
            with TestClient(fixture_app(root), base_url=url) as api:
                task = api.post("/tasks", json={"prompt": CASE.prompt, "allow_file_write": True},
                                headers=headers).json()["id"]
                self.assertEqual(api.post(f"/tasks/{task}/resume", headers=headers).json()["state"],
                                 "WAITING_APPROVAL")
            separate = root / "different"
            separate.mkdir()
            with TestClient(reopen_fixture(seed_fixture(separate), root / "state.sqlite", TOKEN),
                            base_url=url) as api:
                self.assertEqual(api.get("/tasks", headers=headers).json(), [])
                self.assertEqual(api.get(f"/tasks/{task}", headers=headers).status_code, 404)
                self.assertEqual(api.post(f"/tasks/{task}/resume", headers=headers).status_code, 404)

    @unittest.skipUnless(os.environ.get("XENTECK_RESTART_SOCKET_TEST") == "1", "requires real loopback service subprocesses")
    def test_actual_process_restore_and_second_restart(self):
        result = subprocess.run([sys.executable, "-m", "scripts.restart_rehearsal"], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["api_processes"], 3)
        self.assertTrue(report["restored_sqlite_snapshot"])
        self.assertTrue(report["same_workspace_identity"])
        self.assertEqual(report["identical_reviews_recovered"], 2)
        self.assertEqual(report["reviewed_edits"], 2)
        self.assertEqual(report["completions"], 1)
        self.assertTrue(report["original_ledger_unchanged"])
        self.assertTrue(report["other_files_unchanged"])
        self.assertEqual(report["final_files"], {name: "expected" for name in CASE.changed})
        self.assertNotIn("token", result.stdout.decode())
