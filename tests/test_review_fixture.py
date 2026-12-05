"""API witness for the synthetic two-edit browser fixture (no browser dependency)."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    from fastapi.testclient import TestClient
    from scripts.review_fixture import CASE, TOKEN, fixture_app
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "requires optional API and test dependencies")
class ReviewFixtureTests(unittest.TestCase):
    def test_two_distinct_reviews_and_real_file_oracle(self):
        with TemporaryDirectory() as temp, TestClient(fixture_app(Path(temp)), base_url="http://127.0.0.1") as client:
            headers = {"Authorization": "Bearer " + TOKEN}
            self.assertEqual(client.get("/_fixture/observations").status_code, 401)
            created = client.post("/tasks", json={"prompt": CASE.prompt, "allow_file_write": True}, headers=headers)
            self.assertEqual(created.status_code, 201)
            task_id = created.json()["id"]
            route = f"/tasks/{task_id}"

            def observe():
                return client.get("/_fixture/observations", headers=headers).json()

            hashes = []
            for i, (name, old, new) in enumerate(zip(CASE.changed, CASE.base, CASE.fixed, strict=True)):
                pending = client.post(f"{route}/resume", headers=headers).json()
                self.assertEqual(pending["state"], "WAITING_APPROVAL")
                card = pending["approval"]
                self.assertEqual(card["name"], "file.patch")
                self.assertEqual(card["arguments"], {"path": name, "old": old, "new": new,
                                                     "expected_sha256": sha256(old.encode()).hexdigest()})
                self.assertEqual(observe()["files"][name], "baseline")
                self.assertEqual(len(observe()["applied"]), i)
                hashes.append(card["operation"])
                result = client.post(f"{route}/approval", json={"operation": hashes[-1], "decision": "allow"},
                                     headers=headers)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(observe()["files"][name], "baseline")
            self.assertNotEqual(*hashes)
            for _ in range(2):
                self.assertEqual(client.post(f"{route}/resume", headers=headers).json()["state"], "COMPLETE")
            self.assertEqual(observe(), {"task": task_id, "files": {name: "expected" for name in CASE.changed},
                                         "other_files_unchanged": True, "approved": hashes, "applied": hashes,
                                         "completions": 1})
