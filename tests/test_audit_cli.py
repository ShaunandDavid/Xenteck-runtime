"""Real independent foreground audit readers against disposable private stores."""
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck.ledger import AUDIT_PAGE_SIZE, Ledger
from xenteck.skill_context import EVENT as SKILL_EVENT
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, PYTHONPATH=str(ROOT / "src"))


class TaskAuditCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "workspace"
        self.work.mkdir()
        self.alternate = self.root / "alternate"
        self.alternate.mkdir()
        self.db = self.root / "private ? ledger.sqlite"
        self.db.touch(mode=0o600)
        self.ledger = Ledger(self.db)
        self.task = self.ledger.create("private prompt", workspace=Workspace(self.work).identity())

    def command(self, *options, work=None, db=None, task_id=None):
        return [sys.executable, "-B", "-m", "xenteck.cli", "task-audit",
                "--workspace", str(work or self.work), "--db", str(db or self.db),
                task_id or self.task, *options]

    def invoke(self, *args, **kw):
        return subprocess.run(self.command(*args, **kw), env=ENV, capture_output=True, text=True, timeout=12)

    def rows(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertTrue(all(item["type"] == "audit" for item in rows[:-1]))
        self.assertEqual(rows[-1]["type"], "audit_end")
        return rows[:-1], rows[-1]

    def seed(self, count=0):
        self.ledger.change(self.ledger.get(self.task), target="PLANNING")
        follow = [(SKILL_EVENT, {"provenance": "PRIVATE_SKILL_CONTENT"})]
        follow.extend(("fixture", {"counter": i}) for i in range(count))
        self.ledger.change(self.ledger.get(self.task), target="RUNNING", records=follow)

    def test_processes_resume_through_pause_and_completion_without_database_mutation(self):
        self.seed(AUDIT_PAGE_SIZE + 2)
        self.ledger.change(self.ledger.get(self.task), target="WAITING_APPROVAL")
        old_events = self.ledger.events(self.task)
        file_bytes = self.db.read_bytes()
        first, bound = self.rows(self.invoke())
        self.assertEqual(len(first), AUDIT_PAGE_SIZE)
        self.assertEqual(bound["after"], AUDIT_PAGE_SIZE)
        self.assertEqual(bound["reason"], "page_budget")
        self.assertEqual(first[2]["payload"], {"private": True})
        self.assertNotIn("PRIVATE_SKILL_CONTENT", repr(first))
        second, drained = self.rows(self.invoke("--after", str(bound["after"])))
        self.assertEqual(drained["observed_state"], "WAITING_APPROVAL")
        self.assertEqual(drained["reason"], "observed_drained")
        self.assertEqual(first + second, [{"type": "audit", **event} for event in old_events])
        self.assertEqual(self.ledger.events(self.task), old_events)
        self.assertEqual(self.db.read_bytes(), file_bytes)
        for state in ("RUNNING", "VERIFYING", "COMPLETE"):
            self.ledger.change(self.ledger.get(self.task), target=state)
        tail, final = self.rows(self.invoke("--after", str(drained["after"]), "--follow-seconds", "3"))
        self.assertEqual([i["payload"]["to"] for i in tail], ["RUNNING", "VERIFYING", "COMPLETE"])
        self.assertEqual(final["reason"], "observed_drained")
        self.assertEqual(final["observed_state"], "COMPLETE")
        empty, reopened = self.rows(self.invoke("--after", str(final["after"])))
        self.assertEqual(empty, [])
        self.assertEqual(reopened["after"], final["after"])
        self.assertEqual(list(self.work.iterdir()), [])
        print("Independent audit CLI processes resumed exact ordered pages across a committed pause and completion")

    def test_foreground_follow_flushes_events_and_then_exits_on_committed_pause(self):
        self.seed()
        process = subprocess.Popen(self.command("--follow-seconds", "8"), env=ENV,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        try:
            ready, _, _ = select.select([process.stdout], [], [], 6)
            self.assertTrue(ready, "the reader did not flush its first visible event")
            first = json.loads(process.stdout.readline())
            self.assertEqual(first["seq"], 1)
            self.assertIsNone(process.poll())
            self.ledger.change(self.ledger.get(self.task), target="WAITING_APPROVAL")
            output, stderr = process.communicate(timeout=8)
            self.assertEqual(process.returncode, 0, stderr)
            rows = [first] + [json.loads(line) for line in output.splitlines()]
            self.assertEqual(rows[:-1], [{"type": "audit", **item} for item in self.ledger.events(self.task)])
            self.assertEqual(rows[-1]["reason"], "observed_drained")
            self.assertEqual(rows[-1]["observed_state"], "WAITING_APPROVAL")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)

    def test_active_empty_foreground_window_ends_without_fabricating_task_completion(self):
        self.seed()
        last = self.ledger.events(self.task)[-1]["seq"]
        output, outcome = self.rows(self.invoke("--after", str(last), "--follow-seconds", "1"))
        self.assertEqual(output, [])
        self.assertEqual(outcome["after"], last)
        self.assertEqual(outcome["observed_state"], "RUNNING")
        self.assertEqual(outcome["reason"], "window_elapsed")
        self.assertGreater(outcome["reads"], 1)

    def test_immediate_backlog_stops_at_follow_page_budget_and_can_resume(self):
        self.seed(AUDIT_PAGE_SIZE * 8 + 3)
        first, limit = self.rows(self.invoke("--follow-seconds", "5"))
        self.assertEqual([e["seq"] for e in first], list(range(1, AUDIT_PAGE_SIZE * 8 + 1)))
        self.assertEqual((limit["reason"], limit["pages"], limit["reads"]), ("page_budget", 8, 8))
        next_rows, result = self.rows(self.invoke("--after", str(limit["after"])))
        self.assertEqual(result["reason"], "caught_up")
        self.assertEqual(first + next_rows, [{"type": "audit", **e} for e in self.ledger.events(self.task)])

    def test_refuses_missing_linked_or_wrong_workspace_and_never_emits_partial_metadata(self):
        link = self.root / "linked"
        link.symlink_to(self.db)
        missing = self.root / "absent.sqlite"
        for options, choices in [
                ((), {"work": self.alternate}), ((), {"db": link}), ((), {"db": missing}),
                ((), {"task_id": "1" * 32}), (("--after", "-1"), {}),
                (("--follow-seconds", "31"), {})]:
            with self.subTest(options=options, choices=choices):
                result = self.invoke(*options, **choices)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("private prompt", result.stderr)
        self.assertFalse(missing.exists())
        self.assertEqual(self.ledger.get(self.task)["state"], "NEW")
        self.assertEqual(len(self.ledger.events(self.task)), 1)
