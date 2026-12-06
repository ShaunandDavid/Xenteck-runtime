"""The bounded poller can only advance its exact approved fixture schedule."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest

from xenteck.ledger import Conflict, Ledger
from xenteck.recurring import ANSWER, Recurrence, poll_selected
from xenteck.state import State
from xenteck.workspace import Workspace


class RecurrencePoll(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.files = self.root / "files"
        self.files.mkdir()
        self.db = self.root / "private.sqlite"
        self.now = 1000
        self.workspace = Workspace(self.files).identity()

    def reopen(self):
        return Recurrence(State(Ledger(self.db), clock=lambda: self.now), self.workspace)

    def cli(self, *argv, workspace=None, code=0):
        out = subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(self.db),
                              "--workspace", str(workspace or self.files), "recurring", *map(str, argv)],
                             capture_output=True, text=True, timeout=12)
        self.assertEqual(out.returncode, code, out.stderr)
        if code:
            self.assertEqual(out.stdout, "")
        else:
            return json.loads(out.stdout)

    def poll(self, repeat, key):
        return asyncio.run(poll_selected(repeat, key, run_seconds=1, interval=0.2))

    def test_real_cli_restarts_recover_selected_slot_without_matching_other_pending_jobs(self):
        now = int(time())
        other = self.cli("create", now - 5, now + 35, 60, "--approve-fixture")["id"]
        unrelated = self.cli("tick", other)
        target = self.cli("create", now - 4, now + 36, 60, "--approve-fixture")["id"]
        pending = self.cli("tick", target)  # Separate process stops after enqueueing, before consuming.
        first = self.cli("poll", target, "--run-seconds", 1, "--poll-seconds", 0.2)
        self.assertEqual(first["enqueued_slots"], [])
        self.assertEqual(first["work_results"], [{"slot": pending["slot"], "outcome": "DONE"}])
        self.assertEqual(first["stopped"], "slots_exhausted")
        second = self.cli("poll", target, "--run-seconds", 1)
        self.assertEqual((second["enqueued_slots"], second["work_results"]), ([], []))
        self.assertEqual(self.cli("inspect", target)["task_id"], pending["task_id"])
        ledger = Ledger(self.db)
        self.assertEqual(ledger.get(unrelated["task_id"])["state"], "NEW")
        self.assertEqual(ledger.get(pending["task_id"])["state"], "COMPLETE")
        events = ledger.events(pending["task_id"])
        self.assertEqual([e["payload"]["content"] for e in events if e["kind"] == "assistant"], [ANSWER])
        self.assertFalse(any(e["kind"].startswith("tool_") for e in events))
        print("Independent bounded pollers recovered one exact recurring slot and left another schedule untouched")

    def test_next_distinct_slot_after_reopen_never_touches_ordinary_jobs(self):
        repeat = self.reopen()
        ledger = repeat.state.ledger
        ordinary = ledger.create("unrelated operator task", workspace=self.workspace)
        ordinary_job = repeat.state.schedule(ordinary, self.now, workspace=self.workspace)
        key = repeat.add(1000, 1100, 60, approve_fixture=True)["id"]
        first = self.poll(repeat, key)
        self.assertEqual(first["enqueued_slots"], [1000])
        self.assertEqual(first["stopped"], "run_window")
        self.now = 1060
        second = self.poll(self.reopen(), key)
        self.assertEqual(second["enqueued_slots"], [1060])
        self.assertEqual(second["work_results"], [{"slot": 1060, "outcome": "DONE"}])
        self.assertEqual(second["stopped"], "slots_exhausted")
        jobs = {row["id"]: row["state"] for row in repeat.state.jobs(self.workspace)}
        self.assertEqual(jobs.pop(ordinary_job), "PENDING")
        self.assertEqual(sorted(jobs.values()), ["DONE", "DONE"])

    def test_pause_expiry_cancellation_and_foreign_workspace_refuse_claims(self):
        repeat = self.reopen()
        paused = repeat.add(1000, 1100, 60, approve_fixture=True)["id"]
        pending = repeat.tick(paused)
        repeat.change(paused, "pause")
        self.assertIsNone(repeat.claim_selected(paused, 60))
        self.assertEqual(self.poll(self.reopen(), paused)["stopped"], "paused")
        repeat.change(paused, "cancel")
        self.assertEqual(self.poll(self.reopen(), paused)["stopped"], "cancelled")
        self.assertEqual(repeat.state.ledger.get(pending["task_id"])["state"], "NEW")
        foreign = self.root / "other"
        foreign.mkdir()
        with self.assertRaisesRegex(Conflict, "not found"):
            self.poll(Recurrence(repeat.state, Workspace(foreign).identity()), paused)
        expired = repeat.add(1000, 1010, 60, approve_fixture=True)["id"]
        old = repeat.tick(expired)
        self.now = 1010
        self.assertIsNone(repeat.claim_selected(expired, 60))
        self.assertEqual(self.poll(self.reopen(), expired)["stopped"], "expired")
        self.assertEqual(repeat.state.ledger.get(old["task_id"])["state"], "NEW")

    def test_foreign_slot_provenance_refused_even_with_identical_fixture_and_scope(self):
        repeat = self.reopen()
        a, b = (repeat.add(1000, 1040, 60, approve_fixture=True)["id"] for _ in range(2))
        repeat.tick(a)
        other = repeat.tick(b)
        with repeat.state.ledger.transaction() as db:
            db.execute("UPDATE recurring_fixture_v1 SET task_id=?,job_id=? WHERE id=?",
                       (other["task_id"], other["job_id"], a))
        with self.assertRaisesRegex(Conflict, "provenance"):
            self.poll(repeat, a)
        self.assertEqual(repeat.state.ledger.get(other["task_id"])["state"], "NEW")

    def test_expired_claim_not_replayed_after_a_worker_dies(self):
        repeat = self.reopen()
        key = repeat.add(1000, 1058, 60, approve_fixture=True)["id"]
        repeat.tick(key)
        lease = repeat.claim_selected(key, 2)
        self.assertIsNotNone(lease)
        self.assertIsNone(repeat.claim_selected(key, 2))
        self.now = 1003
        view = self.poll(self.reopen(), key)
        self.assertEqual((view["stopped"], view["work_results"]), ("slots_exhausted", []))
        with closing(repeat.state.ledger.connect()) as db:
            record = db.execute("SELECT state,attempts FROM job WHERE id=?", (lease["id"],)).fetchone()
        self.assertEqual(tuple(record), ("EXHAUSTED", 1))

    def test_invalid_windows_and_unapproved_schedule_do_not_tick(self):
        repeat = self.reopen()
        key = repeat.add(1000, 1100, 60, approve_fixture=True)["id"]
        with self.assertRaises(ValueError):
            asyncio.run(poll_selected(repeat, key, run_seconds=301, interval=1))
        with self.assertRaises(ValueError):
            asyncio.run(poll_selected(repeat, key, run_seconds=1, interval=float("nan")))
        self.cli("poll", "0" * 32, "--run-seconds", 1, code=2)
        self.assertEqual(repeat.state.jobs(self.workspace), [])
