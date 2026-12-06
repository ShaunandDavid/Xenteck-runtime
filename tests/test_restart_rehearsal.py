"""Actual service process/backup information and scoped workspace limitations."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

try:
    from fastapi.testclient import TestClient
    from scripts.restart_rehearsal import RehearsalError, copy_snapshot, pin, private_bytes, require_card, process
    from xenteck.ledger import AUDIT_PAGE_SIZE, Ledger
    from xenteck.workspace import Workspace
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

    def test_snapshot_publication_never_replaces_a_destination(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = b"SQLite format 3\x00" + b"inert publication test"
            source, dest = root / "source.sqlite", root / "destination.sqlite"
            private_bytes(source, data)
            private_bytes(dest, b"existing destination")
            with self.assertRaisesRegex(RehearsalError, "new snapshot path"):
                copy_snapshot(source, dest, pin(data))
            self.assertEqual(dest.read_bytes(), b"existing destination")
            self.assertEqual(set(root.iterdir()), {source, dest})

    def test_snapshot_publication_does_not_open_aliased_or_special_sources(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = b"SQLite format 3\x00" + b"inert publication test"
            origin, alias, dest = root / "origin", root / "alias", root / "destination"
            private_bytes(origin, data)
            alias.symlink_to(origin)
            with self.assertRaisesRegex(RehearsalError, "read private snapshot"):
                copy_snapshot(alias, dest, pin(data))
            alias.unlink()
            os.link(origin, alias)
            with self.assertRaisesRegex(RehearsalError, "bounded private file"):
                copy_snapshot(alias, dest, pin(data))
            alias.unlink()
            os.mkfifo(alias, 0o600)
            with self.assertRaisesRegex(RehearsalError, "bounded private file"):
                copy_snapshot(alias, dest, pin(data))
            self.assertFalse(dest.exists())
            self.assertEqual(set(root.iterdir()), {origin, alias})

    @unittest.skipUnless(os.environ.get("XENTECK_RESTART_SOCKET_TEST") == "1", "requires real loopback service subprocesses")
    def test_actual_process_restore_and_second_restart(self):
        result = subprocess.run([sys.executable, "-m", "scripts.restart_rehearsal"], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["api_processes"], 3)
        self.assertTrue(report["restored_sqlite_snapshot"])
        self.assertTrue(report["same_workspace_identity"])
        self.assertTrue(report["portable_snapshot_verified"])
        self.assertEqual(report["rejected_snapshots_before_publish"], 2)
        self.assertEqual(report["workspace_refusals"], 2)
        self.assertEqual(report["workspace_probe_processes"], 2)
        self.assertEqual(report["identical_reviews_recovered"], 2)
        self.assertEqual(report["reviewed_edits"], 2)
        self.assertEqual(report["completions"], 1)
        self.assertTrue(report["original_ledger_unchanged"])
        self.assertTrue(report["other_files_unchanged"])
        self.assertEqual(report["final_files"], {name: "expected" for name in CASE.changed})
        self.assertNotIn("token", result.stdout.decode())
        self.assertNotIn("pending.sqlite", result.stdout.decode())
        print("Portable SQLite snapshot recovered the exact review and refused damaged, stale and foreign-workspace controls")


@unittest.skipIf(TestClient is None, "requires API dependencies")
@unittest.skipUnless(os.environ.get("XENTECK_RESTART_SOCKET_TEST") == "1", "requires real loopback service subprocess")
class AuditStreamLoopbackTests(unittest.TestCase):
    def test_disconnect_resume_pause_and_complete_across_real_http_connections(self):
        # Capture only the ephemeral bound fixture port, not credentials.
        from scripts import restart_rehearsal
        ready_ports = []
        real_request = restart_rehearsal.review_request

        def observe(port, token, route, *a, **kw):
            if route == "/health":
                ready_ports.append(port)
            return real_request(port, token, route, *a, **kw)

        @contextmanager
        def stream(port, endpoint, last=None, *, expected=200):
            headers = {"Authorization": "Bearer " + token}
            if last is not None:
                headers["Last-Event-ID"] = str(last)
            with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as client:
                client.request("GET", endpoint, headers=headers)
                response = client.getresponse()
                self.assertEqual(response.status, expected)
                if expected == 200:
                    self.assertEqual(response.getheader("Cache-Control"), "no-store")
                    self.assertTrue(response.getheader("Content-Type").startswith("text/event-stream"))
                yield response

        def frame(response):
            first = response.readline(1024)
            if not first:
                return None
            self.assertTrue(first.startswith(b"id: "))
            self.assertEqual(response.readline(64), b"event: audit\n")
            data = response.readline(8192)
            self.assertTrue(data.startswith(b"data: "))
            row = json.loads(data[6:])
            self.assertEqual(int(first[4:]), row["seq"])
            self.assertEqual(response.readline(8), b"\n")
            return row

        def drain(response):
            rows = []
            for _ in range(AUDIT_PAGE_SIZE * 2 + 16):
                row = frame(response)
                if row is None:
                    return rows
                rows.append(row)
            self.fail("stream failed to drain within its known fixture size")

        token = "D" * 48
        with TemporaryDirectory(prefix="xenteck-restart-rehearsal-") as folder:
            root = Path(folder)
            ident = Workspace(seed_fixture(root)).identity()
            db = Ledger(root / "original.sqlite")
            task = db.create("synthetic audit", workspace=ident)
            other = db.create("out-of-scope audit", workspace="separate-workspace")
            db.change(db.get(task), target="PLANNING")
            fixtures = [("fixture", {"n": n}) for n in range(AUDIT_PAGE_SIZE + 4)]
            db.change(db.get(task), target="RUNNING", records=fixtures)
            endpoint = f"/tasks/{task}/events"

            with patch.object(restart_rehearsal, "review_request", observe), process(root, "original.sqlite", token):
                port = ready_ports[-1]
                with stream(port, endpoint) as response:
                    first = [frame(response), frame(response)]
                self.assertEqual([item["seq"] for item in first], [1, 2])
                with stream(port, endpoint, first[-1]["seq"]) as response:
                    next_event = frame(response)
                    self.assertEqual(next_event["seq"], 3)
                    db.change(db.get(task), target="WAITING_APPROVAL")
                    pause = first + [next_event] + drain(response)
                self.assertEqual(pause, db.events(task))
                self.assertEqual(pause[-1]["payload"]["to"], "WAITING_APPROVAL")
                db.change(db.get(task), target="RUNNING")
                with stream(port, endpoint, pause[-1]["seq"]) as response:
                    running = frame(response)
                    self.assertEqual(running["payload"]["to"], "RUNNING")
                    db.change(db.get(task), target="VERIFYING")
                    db.change(db.get(task), target="COMPLETE")
                    after_pause = [running] + drain(response)
                self.assertEqual(pause + after_pause, db.events(task))
                self.assertEqual(after_pause[-1]["payload"]["to"], "COMPLETE")
                with stream(port, endpoint, after_pause[-1]["seq"]) as response:
                    self.assertIsNone(frame(response))
                with stream(port, f"/tasks/{other}/events", 1, expected=404), stream(
                        port, endpoint, "invalid", expected=422):
                    pass
        print("Real loopback audit clients resumed in order through committed pause and completion without replay")
