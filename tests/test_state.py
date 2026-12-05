import tempfile
from pathlib import Path
import unittest

from xenteck.ledger import Ledger, Conflict
from xenteck.state import State


class StateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = Ledger(self.root / "state.sqlite")
        self.now = 100
        self.state = State(self.ledger, lambda: self.now)

    def test_memory_provenance_scope_and_expiration(self):
        key = self.state.remember("first", "job:event:3", "bearing specification", 5)
        self.assertFalse(self.state.search("second", "bearing"))
        self.assertFalse(self.state.forget("second", key))
        row, = State(Ledger(self.ledger.path), lambda: self.now).search("first", "BEARING")
        self.assertEqual(row["source"], "job:event:3")
        self.now += 5
        self.assertFalse(self.state.search("first"))
        self.assertTrue(self.state.forget("first", key))

    def test_jobs_survive_restart_and_expired_lease_cannot_finish(self):
        job_id = self.state.schedule(self.ledger.create("queued"), 102, max_attempts=2)
        self.assertIsNone(self.state.claim())
        self.now = 102
        first = self.state.claim(5)
        self.assertEqual(first["id"], job_id)
        reopened = State(Ledger(self.ledger.path), lambda: self.now)
        self.assertIsNone(reopened.claim())
        self.now = 107
        second = reopened.claim()
        self.assertEqual(second["attempts"], 2)
        self.assertNotEqual(first["lease"], second["lease"])
        with self.assertRaises(Conflict):
            reopened.finish(job_id, first["lease"])
        reopened.finish(job_id, second["lease"])
        self.assertIsNone(reopened.claim())

    def test_backup_restore_reopens_events_memory_and_jobs(self):
        task_id = self.ledger.create("recoverable")
        self.state.remember("restorable", "operator", "a note")
        self.state.schedule(task_id, self.now)
        backup = self.root / "backup.sqlite"
        self.state.backup(backup)
        with self.assertRaises(ValueError):
            self.state.backup(backup)
        reopened = Ledger(backup)
        restored = State(reopened, lambda: self.now)
        self.assertEqual(reopened.events(task_id)[0]["payload"]["to"], "NEW")
        self.assertEqual(restored.search("restorable")[0]["content"], "a note")
        self.assertEqual(restored.claim()["task_id"], task_id)
