"""Database-level audit window and coherent console summary on both ledgers."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime, status
from xenteck.ledger import TERMINAL_AUDIT_ROWS
from xenteck.skill_context import EVENT as SKILL_EVENT
from xenteck.workspace import Workspace


class SnapshotScenarios:
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        work = self.root / "work"
        work.mkdir()
        (work / "input.txt").write_text("synthetic project file")
        self.work = Workspace(work)
        self.identity = self.work.identity()
        self.ledger, self.engine = self.runtime()

    def snapshot(self, task):
        return self.ledger.terminal_snapshot(task, self.identity)

    async def pending(self):
        task = self.ledger.create("synthetic console task", workspace=self.identity,
                                  scopes=("files:read", "files:write"))
        self.assertEqual((await self.engine.run(task))["state"], "WAITING_APPROVAL")
        return task, status(self.ledger, task)["approval"]["operation"]

    def test_bounded_sql_tail_redacts_before_decode_and_refuses_other_scope(self):
        task = self.ledger.create("synthetic", workspace=self.identity)
        other = self.ledger.create("other", workspace="fixture:other")
        with self.ledger.transaction() as db:
            db.execute("""INSERT INTO event(task_id,seq,kind,payload,created) VALUES(?,?,?,?,?)""",
                       (task, 2, "old_invalid_fixture", "not JSON and must not be decoded", time()))
            for i in range(90):
                self.ledger._append(db, task, "fixture_note", {"index": i})
            self.ledger._append(db, task, SKILL_EVENT, {"private_fixture": "not returned"})
        with patch.object(self.ledger, "_visible_event", wraps=self.ledger._visible_event) as decode:
            summary, events = self.snapshot(task)
            self.assertEqual(decode.call_count, TERMINAL_AUDIT_ROWS)
            self.assertIsNone(decode.call_args.args[0]["payload"])
            self.assertEqual(len(events), TERMINAL_AUDIT_ROWS)
            self.assertEqual([e["seq"] for e in events], list(range(54, 94)))
            self.assertEqual(events[-1]["payload"], {"private": True})
            self.assertNotIn("private_fixture", str(events))
            self.assertEqual(summary, {"id": task, "profile": "fixture", "state": "NEW",
                                       "turns": 0, "prompt": "synthetic"})
            with self.assertRaises(KeyError):
                self.snapshot(other)
            with self.assertRaises(ValueError):
                self.ledger.terminal_snapshot(task, "")
            self.assertEqual(decode.call_count, TERMINAL_AUDIT_ROWS)

    async def test_concurrent_approval_cannot_cross_the_scoped_read_snapshot(self):
        task, operation = await self.pending()
        latest = self.ledger._latest_operator_event

        def concurrent(db, key, kind):
            payload = latest(db, key, kind)
            self.ledger.approve(task, operation, "allow", "synthetic reviewer")
            return payload

        with patch.object(self.ledger, "_latest_operator_event", side_effect=concurrent):
            old, tail = self.snapshot(task)
        self.assertEqual(old["state"], "WAITING_APPROVAL")
        self.assertEqual(old["approval"], {"name": "file.write", "operation": operation})
        self.assertNotIn("arguments", old["approval"])
        self.assertNotIn("approval", {e["kind"] for e in tail})
        current, recent = self.snapshot(task)
        self.assertEqual(current["approval_state"], "allow")
        self.assertNotIn("approval", current)
        self.assertIn("approval", {e["kind"] for e in recent})
        self.assertFalse((self.work.root / "result.txt").exists())
        print(f"Real {self.backend} terminal snapshot stayed consistent across a concurrent approval")

    async def test_terminal_summary_survives_a_longer_audit_tail(self):
        task, operation = await self.pending()
        self.ledger.approve(task, operation, "allow", "synthetic reviewer")
        self.assertEqual((await self.engine.run(task))["state"], "COMPLETE")
        want = status(self.ledger, task)["answer"]
        with self.ledger.transaction() as db:
            for i in range(41):
                self.ledger._append(db, task, "fixture_after", {"index": i})
        summary, tail = self.snapshot(task)
        self.assertEqual(summary["answer"], want)
        self.assertEqual(summary["state"], "COMPLETE")
        self.assertEqual(len(tail), TERMINAL_AUDIT_ROWS)
        self.assertEqual({event["kind"] for event in tail}, {"fixture_after"})
        self.assertEqual((self.work.root / "result.txt").read_text(), "fixture complete\n")

    def test_reader_transaction_is_read_only(self):
        with self.ledger._operator_snapshot_connection() as db:
            if self.backend == "SQLite":
                self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            else:
                self.assertEqual(db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"], "on")
                self.assertEqual(db.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"],
                                 "repeatable read")


class SQLiteSnapshot(SnapshotScenarios, unittest.IsolatedAsyncioTestCase):
    backend = "SQLite"

    def runtime(self):
        return build_runtime(self.root / "ledger.sqlite", self.work)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires disposable PostgreSQL")
class PostgresSnapshot(SnapshotScenarios, unittest.IsolatedAsyncioTestCase):
    backend = "PostgreSQL"

    def runtime(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        server = pgserver.get_server(self.root / "pg", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        PostgresLedger(dsn, migrate=True)
        return build_runtime(None, self.work, postgres_dsn=dsn)
