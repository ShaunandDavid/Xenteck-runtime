"""A read-only queue diagnosis must not replace an independent recovery decision."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from xenteck import queue_recovery as recovery
from xenteck.ledger import Ledger
from xenteck.state import State
from xenteck.workspace import Workspace


class QueueRecoveryScenarios:
    def seed(self, *, workspace=None):
        scope = Workspace(workspace or self.workspace).identity()
        task = self.ledger.create("private prompt must not appear", workspace=scope)
        state = State(self.ledger, clock=lambda: time() - 600)
        job = state.schedule(task, 0, workspace=scope)
        self.ledger.change(self.ledger.get(task), target="PLANNING")
        self.ledger.change(self.ledger.get(task), target="RUNNING",
                           records=(("tool_started", {"operation": "a" * 64, "name": "PRIVATE_TOOL"}),))
        self.assertEqual(state.claim(workspace=scope)["id"], job)
        return job, task

    def inspect(self, job, workspace=None, **options):
        return recovery.observe(job, workspace or self.workspace, **self.store, **options)

    def cli(self, job, workspace=None, *, success=True):
        env = os.environ.copy()
        flags = ["--db", str(self.store["db_path"])] if "db_path" in self.store else ["--postgres"]
        if "postgres_dsn" in self.store:
            env["XENTECK_POSTGRES_DSN"] = self.store["postgres_dsn"]
        result = subprocess.run([sys.executable, "-B", "-m", "xenteck.cli", "queue-recovery", *flags,
                                 "--workspace", str(workspace or self.workspace), "--job", job],
                                env=env, capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0 if success else 2, result.stdout + result.stderr)
        for private in ("private prompt", "PRIVATE_TOOL", "a" * 64, str(self.root), "lease_until"):
            self.assertNotIn(private, result.stdout + result.stderr)
        if not success:
            self.assertEqual(result.stdout, "")
            return None
        report = json.loads(result.stdout)
        self.assertFalse(report["authorizes_retry"])
        return report

    def test_real_cli_reports_an_expired_lease_and_unresolved_effect_without_changes(self):
        job, task = self.seed()
        before = self.ledger.events(task)
        state = State(self.ledger)
        jobs = state.jobs(Workspace(self.workspace).identity())
        with closing(self.ledger.connect()) as db:
            token = db.execute("SELECT lease FROM job WHERE id=?", (job,)).fetchone()["lease"]
        observed = self.cli(job)
        self.assertEqual(observed["job"]["lease_observation"], "expired")
        self.assertEqual(observed["job"]["attempts"], 1)
        self.assertEqual(observed["tool_evidence"], {"status": "unresolved_tool_start_observed",
                                                     "examined_events": 1, "history_truncated": False})
        self.assertNotIn(token, json.dumps(observed))
        self.assertEqual(self.ledger.events(task), before)
        self.assertEqual(state.jobs(Workspace(self.workspace).identity()), jobs)
        self.ledger.change(self.ledger.get(task), records=(
            ("tool_result", {"operation": "a" * 64, "content": "private output"}),))
        later = self.cli(job)
        self.assertEqual(later["tool_evidence"]["status"], "no_unresolved_tool_start_observed")
        self.assertFalse(later["authorizes_retry"])
        self.assertNotIn("private output", json.dumps(later))
        print(f"Real {self.backend} recovery CLI distinguished an unresolved tool start without replay or disclosure")

    def test_foreign_jobs_are_indistinguishable_from_missing_and_clock_is_observation_only(self):
        foreign = self.root / "foreign"
        foreign.mkdir()
        other, _ = self.seed(workspace=foreign)
        self.assertIsNone(self.cli(other)["job"])
        self.assertIsNone(self.cli("b" * 32)["job"])
        selected, _ = self.seed()
        self.assertIsNone(self.cli(selected, workspace=foreign)["job"])
        early = self.inspect(selected, clock=lambda: time() - 900)
        self.assertEqual(early["job"]["lease_observation"], "unexpired")
        self.assertFalse(early["authorizes_retry"])

    def test_history_budget_and_wrong_pairing_are_not_reported_as_safe(self):
        scope = Workspace(self.workspace).identity()
        safe_task = self.ledger.create("private", workspace=scope)
        bounded = State(self.ledger).schedule(safe_task, time() + 3600, workspace=scope)
        pairs = [item for n in range(35) for item in (
            ("tool_started", {"operation": f"{n:064x}"}), ("tool_result", {"operation": f"{n:064x}"}))]
        self.ledger.change(self.ledger.get(safe_task), records=pairs)
        report = self.inspect(bounded)["tool_evidence"]
        self.assertEqual(report, {"status": "inconclusive_bounded_history", "examined_events": 64,
                                  "history_truncated": True})
        job, task = self.seed()
        self.ledger.change(self.ledger.get(task), records=(("tool_result", {"operation": "c" * 64}),))
        self.assertEqual(self.inspect(job)["tool_evidence"]["status"], "inconclusive_event_history")


class SQLiteQueueRecovery(QueueRecoveryScenarios, unittest.TestCase):
    backend = "SQLite"

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = self.root / "work"
        self.workspace.mkdir()
        self.db = self.root / "state.sqlite"
        self.ledger = Ledger(self.db)
        State(self.ledger)
        self.db.chmod(0o600)
        self.store = {"db_path": self.db}

    def test_refuses_insecure_store_invalid_job_and_replaced_workspace(self):
        job, _ = self.seed()
        self.cli("bad", success=False)
        self.db.chmod(0o644)
        self.cli(job, success=False)
        self.db.chmod(0o600)
        self.workspace.rename(self.root / "old")
        self.workspace.mkdir()
        self.assertIsNone(self.cli(job)["job"])


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires native PostgreSQL")
class PostgresQueueRecovery(QueueRecoveryScenarios, unittest.TestCase):
    backend = "PostgreSQL"

    @classmethod
    def setUpClass(cls):
        import pgserver
        from xenteck.postgres import PostgresLedger
        folder = cls.enterClassContext(TemporaryDirectory(prefix="xt-pg-job-"))
        server = pgserver.get_server(Path(folder) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")
        cls.ledger = PostgresLedger(cls.dsn, migrate=True)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = self.root / "work"
        self.workspace.mkdir()
        self.store = {"postgres_dsn": self.dsn}

    def test_native_query_cannot_mutate_its_observed_queue_job(self):
        import psycopg
        from xenteck.postgres import PostgresConnection

        job, task = self.seed()
        execute = PostgresConnection.execute

        def verify(db, statement, params=()):
            if statement == recovery._POSTGRES:
                self.assertEqual(execute(db, "SHOW transaction_read_only").fetchone()["transaction_read_only"], "on")
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                    execute(db, "DELETE FROM xenteck_runtime.job WHERE id=?", (job,))
                raise ValueError("synthetic write blocked")
            return execute(db, statement, params)

        with (patch.object(PostgresConnection, "execute", verify),
              self.assertRaisesRegex(ValueError, "synthetic write blocked")):
            self.inspect(job)
        self.assertEqual(self.ledger.get(task)["state"], "RUNNING")
        self.assertEqual(self.inspect(job)["job"]["job_id"], job)
        print("Native PostgreSQL refused mutation inside the queue recovery observation")
