import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from time import time
from unittest.mock import patch

from xenteck.ledger import Ledger
from xenteck.state import State
from xenteck.task_handoff import observe
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


class TaskHandoff(unittest.TestCase):
    def setUp(self):
        permissions = os.umask(0o077)
        self.addCleanup(os.umask, permissions)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "workspace"
        self.repo.mkdir()
        self.store = self.root / "state.sqlite"
        self.ledger = Ledger(self.store)
        self.now = time()
        self.queue = State(self.ledger, clock=lambda: self.now)
        self.scope = Workspace(self.repo).identity()

    def task(self, *states):
        key = self.ledger.create("private prompt needle", scopes={"files:write"}, workspace=self.scope)
        for state in states:
            self.ledger.change(self.ledger.get(key), target=state)
        return key

    def call(self, *args, store=None, workspace=None):
        return subprocess.run(
            [sys.executable, "-B", "-m", "xenteck.cli", "task-handoff",
             "--workspace", str(workspace or self.repo), "--db", str(store or self.store), *args],
            env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), cwd=self.root,
            capture_output=True, text=True, timeout=20,
        )

    def observation(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_actual_reopen_uses_selected_order_and_rejects_task_drift(self):
        queued = self.task()
        job = self.queue.schedule(queued, self.now - 1)
        review = self.task("PLANNING", "RUNNING", "WAITING_APPROVAL")
        omitted = self.task()
        with self.ledger.transaction() as db:
            self.ledger._append(db, review, "tool_pending", {"operation": "private operation needle"})
            db.execute("INSERT INTO approval(task_id,operation,expires) VALUES(?,?,?)",
                       (review, "private operation needle", self.now + 600))
        before = self.store.read_bytes()
        preview = self.call(review, queued)
        initial = self.observation(preview)
        pin = initial["observation_sha256"]
        self.assertFalse(initial["authorizes"])
        self.assertFalse(initial["rechecked"])
        self.assertEqual(initial["items"], [
            {"task_id": review, "state": "WAITING_APPROVAL", "turns": 0, "queue": None,
             "next_view": "pending_review"},
            {"task_id": queued, "state": "NEW", "turns": 0, "next_view": "queue_status",
             "queue": {"state": "PENDING", "timing": "due", "attempts": 0, "max_attempts": 3}},
        ])
        for private in (omitted, self.scope, str(self.store), job, "files:write", "private prompt needle",
                        "private operation needle"):
            self.assertNotIn(private, preview.stdout)
        self.assertEqual(self.store.read_bytes(), before)
        self.ledger.change(self.ledger.get(omitted), target="PLANNING")
        reopened = self.observation(self.call(review, queued, "--expect", pin))
        self.assertEqual(reopened, initial | {"rechecked": True})
        for args in ([queued, review], [review]):
            crossed = self.call(*args, "--expect", pin)
            self.assertEqual((crossed.returncode, crossed.stdout), (2, ""))
        self.ledger.change(self.ledger.get(queued), target="PLANNING")
        stale = self.call(review, queued, "--expect", pin)
        self.assertEqual((stale.returncode, stale.stdout), (2, ""))
        self.assertIn("Handoff changed", stale.stderr)
        print("Real CLI reopened the exact selected SQLite task handoff without exposing private data or granting authority")

    def test_real_queue_clock_crossing_invalidates_and_changes_next_view(self):
        task = self.task("PLANNING", "RUNNING")
        self.queue.schedule(task, self.now - 1)
        lease = self.queue.claim(60, workspace=self.scope)
        previous = observe(self.repo, self.store, [task], clock=lambda: self.now)
        self.assertEqual(previous["items"][0]["next_view"], "worker_status")
        self.assertNotIn(lease["lease"], repr(previous))
        with self.assertRaisesRegex(ValueError, "Handoff changed"):
            observe(self.repo, self.store, [task], expect=previous["observation_sha256"],
                    clock=lambda: self.now + 60)
        next_report = observe(self.repo, self.store, [task], clock=lambda: self.now + 60)
        self.assertEqual(next_report["items"][0]["next_view"], "queue_recovery_review")
        self.assertEqual(next_report["items"][0]["queue"]["timing"], "lease_elapsed")
        self.assertEqual(self.queue.jobs(self.scope)[0]["state"], "RUNNING")

    def test_all_or_nothing_store_binding_and_rejects_links(self):
        selected = self.task()
        skipped = self.ledger.create("foreign", workspace=self.scope + ":other")
        initial = self.observation(self.call(selected))
        clone = self.root / "clone.sqlite"
        shutil.copyfile(self.store, clone)
        link = self.root / "linked"
        link.symlink_to(self.repo, target_is_directory=True)
        missing = self.root / "not-created.sqlite"
        alias = self.root / "db-symlink.sqlite"
        alias.symlink_to(self.store)
        for args, kwargs in (([selected, skipped], {}), ([selected, "0" * 32], {}),
                             ([selected, selected], {}), ([selected[:8]], {}),
                             ([selected, "--expect", initial["observation_sha256"]], {"store": clone}),
                             ([selected], {"workspace": link}), ([selected], {"store": alias}),
                             ([selected], {"store": missing})):
            with self.subTest(args=args, kwargs=kwargs):
                out = self.call(*args, **kwargs)
                self.assertEqual((out.returncode, out.stdout), (2, ""))
                self.assertNotIn(selected, out.stderr)
                self.assertNotIn(str(self.root), out.stderr)
        self.assertFalse(missing.exists())

    def test_enforces_closed_projection_and_detects_unverifiable_store(self):
        key = self.task()
        malformed = self.root / "malformed.sqlite"
        from contextlib import closing
        with closing(sqlite3.connect(malformed)) as db:
            db.executescript("""
                CREATE TABLE private_messages(id,state,turns,revision,workspace);
                CREATE TABLE job(id,state,due,lease_until,attempts,max_attempts,task_id);
                CREATE VIEW task AS SELECT * FROM private_messages;
            """)
            db.execute("INSERT INTO private_messages VALUES(?,?,?,?,?)", (key, "NEW", 0, 0, self.scope))
            db.commit()
        out = self.call(key, store=malformed)
        self.assertEqual((out.returncode, out.stdout), (2, ""))
        with self.ledger.transaction() as db:
            db.execute("UPDATE task SET state=? WHERE id=?", ("untrusted terminal escape\x1b", key))
        out = self.call(key)
        self.assertEqual((out.returncode, out.stdout), (2, ""))
        self.assertNotIn("untrusted", out.stderr)
        with patch("xenteck.task_handoff.sqlite3.connect") as connect:
            with self.assertRaisesRegex(ValueError, "twelve"):
                observe(self.repo, self.store, [f"{i:032x}" for i in range(13)])
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
