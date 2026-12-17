from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import AUDIT_PAGE_SIZE, Conflict
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.state import State
from xenteck.workspace import Workspace

try:
    from xenteck.postgres import PostgresLedger, validated_conninfo
except ImportError:
    PostgresLedger = None


@unittest.skipIf(PostgresLedger is None, "optional PostgreSQL driver not installed")
class ConfigTests(unittest.TestCase):
    def test_only_local_database_and_known_options(self):
        self.assertEqual(validated_conninfo("host=/tmp/private dbname=test")["host"], "/tmp/private")
        for dsn in ("host=database.invalid dbname=test", "host=127.0.0.1 hostaddr=10.0.0.1 dbname=test",
                    "host=localhost dbname=test", "host=127.0.0.1 dbname=test options=-cevil"):
            with self.subTest(dsn=dsn), self.assertRaises(ValueError):
                validated_conninfo(dsn)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1",
                     "run with XENTECK_RUN_POSTGRES_TESTS=1 in a socket-enabled Linux test environment")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        temp = tempfile.TemporaryDirectory(prefix="xtpg-")
        cls.addClassCleanup(temp.cleanup)
        server = pgserver.get_server(Path(temp.name) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")
        cls.ledger = PostgresLedger(cls.dsn, migrate=True)

    def test_migrate_reopen_approval_and_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Workspace(temp)
            provider = ScriptedProvider({
                0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "verified", "text": "fixture"})),
                    ModelEvent("done")),
                1: (ModelEvent("text", "verified"), ModelEvent("done"))
            })
            registry = ProviderRegistry({"fixture": provider})
            task = self.ledger.create("check database persistence", scopes=["files:write"], workspace=workspace.identity())
            engine = Engine(self.ledger, registry, Broker(workspace.specs()), workspace=workspace.identity())
            self.assertEqual(asyncio.run(engine.run(task))["state"], "WAITING_APPROVAL")
            db = PostgresLedger(self.dsn, migrate=True)
            operation = next(e["payload"]["operation"] for e in db.events(task) if e["kind"] == "tool_pending")
            db.approve(task, operation, "allow", "operator")
            engine = Engine(db, registry, Broker(workspace.specs()), workspace=workspace.identity())
            self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
            self.assertEqual((Path(temp) / "verified").read_text(), "fixture")
            with self.assertRaises(Conflict):
                db.approve(task, operation, "allow", "operator")

    def test_long_tasks_pass_the_migrated_turn_check(self):
        from xenteck.ledger import MAX_TURNS
        from xenteck.postgres import SCHEMA_VERSION
        self.assertEqual(SCHEMA_VERSION, 10)  # v10 adds the event link (tamper-evident record)
        key = self.ledger.create("long seat", max_turns=MAX_TURNS, workspace="postgres-turns")
        self.assertEqual(self.ledger.get(key)["max_turns"], MAX_TURNS)
        import psycopg
        with self.assertRaises(psycopg.errors.CheckViolation), self.ledger.transaction() as db:
            db.execute("UPDATE task SET max_turns=? WHERE id=?", (MAX_TURNS + 1, key))
        print("PostgreSQL v9 accepted a 10,000-turn task and its own check refused 10,001")

    def test_audit_page_reopens_postgres_snapshot_without_cross_workspace_events(self):
        scope = "postgres-audit-fixture"
        key = self.ledger.create("old history", workspace=scope)
        self.ledger.change(self.ledger.get(key), target="PLANNING")
        count = AUDIT_PAGE_SIZE + 1
        self.ledger.change(self.ledger.get(key), target="RUNNING",
                           records=[("fixture", {"n": n}) for n in range(count)])
        reader = PostgresLedger(self.dsn)
        state, page, more = reader.audit_page(key, scope, 0)
        self.assertEqual(state, "RUNNING")
        self.assertEqual(len(page), AUDIT_PAGE_SIZE)
        self.assertTrue(more)
        self.ledger.change(self.ledger.get(key), target="CANCELLED")
        state, tail, more = reader.audit_page(key, scope, page[-1]["seq"])
        self.assertEqual(state, "CANCELLED")
        self.assertFalse(more)
        self.assertEqual(page + tail, self.ledger.events(key))
        self.assertEqual(tail[-1]["payload"]["to"], "CANCELLED")
        self.assertEqual(reader.audit_page(key, scope, tail[-1]["seq"]), ("CANCELLED", [], False))
        with self.assertRaises(KeyError):
            reader.audit_page(key, "another-workspace", 0)
        print("Real PostgreSQL audit pages reopened independently through cancellation and preserved workspace scope")

    def test_native_audit_cli_reconnects_to_the_same_read_only_unix_socket(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp) / "workspace"
            work.mkdir()
            key = self.ledger.create("native audit fixture", workspace=Workspace(work).identity())
            base = [sys.executable, "-B", "-m", "xenteck.cli", "task-audit", "--postgres",
                    "--workspace", str(work), key]
            env = dict(os.environ, XENTECK_POSTGRES_DSN=self.dsn,
                       PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
            first = subprocess.run(base, env=env, capture_output=True, timeout=15)
            self.assertEqual(first.returncode, 0, first.stderr)
            rows = [json.loads(line) for line in first.stdout.splitlines()]
            self.assertEqual([e["seq"] for e in rows[:-1]], [1])
            self.ledger.change(self.ledger.get(key), target="CANCELLED")
            second = subprocess.run(base + ["--after", str(rows[-1]["after"])], env=env,
                                    capture_output=True, timeout=15)
            self.assertEqual(second.returncode, 0, second.stderr)
            tail = [json.loads(line) for line in second.stdout.splitlines()]
            self.assertEqual(tail[0]["payload"]["to"], "CANCELLED")
            self.assertEqual(tail[1]["reason"], "observed_drained")
            self.assertEqual(rows[:-1] + tail[:-1], [{"type": "audit", **e} for e in self.ledger.events(key)])
            clone = Path(temp) / "clone"
            clone.mkdir()
            failed = subprocess.run([*base[:7], str(clone), key], env=env, capture_output=True, timeout=15)
            self.assertEqual(failed.returncode, 2)
            self.assertEqual(failed.stdout, b"")
            self.assertIn(b"not available in the selected workspace", failed.stderr)
        print("Native PostgreSQL audit CLI reopened the exact task without replay and refused a different workspace")

    def test_worker_lock_and_stale_revision(self):
        k = self.ledger.create("one worker")
        second = PostgresLedger(self.dsn)
        with self.ledger.worker_lock(k):
            with self.assertRaises(Conflict), second.worker_lock(k):
                self.fail("second worker entered")
        with second.worker_lock(k):
            pass
        old = self.ledger.get(k)
        self.ledger.change(old, target="PLANNING")
        with self.assertRaises(Conflict):
            second.change(old, target="CANCELLED")

    def test_scoped_memory_and_concurrent_job_claim(self):
        state = State(self.ledger)
        note = state.remember("workspace_one", "event:1", "fixture datum")
        self.assertFalse(state.search("workspace_two", "datum"))
        self.assertEqual(state.search("workspace_one", "DATUM")[0]["id"], note)
        self.assertTrue(state.forget("workspace_one", note))
        job = state.schedule(self.ledger.create("queue test"), 0)
        with ThreadPoolExecutor(4) as workers:
            claims = list(workers.map(lambda _: State(PostgresLedger(self.dsn)).claim(), range(4)))
        winners = [claim for claim in claims if claim is not None]
        self.assertEqual([claim["id"] for claim in winners], [job])
        state.finish(job, winners[0]["lease"])
        self.assertIsNone(state.claim())

    def test_inbox_deduplicates_concurrent_delivery(self):
        from xenteck.inbox import Inbox
        secret="synthetic-postgres-webhook-secret"
        delivery="postgres_duplicate_fixture"

        def deliver(_):
            inbox=Inbox(PostgresLedger(self.dsn),secret)
            try:
                inbox.accept(delivery,"operator.signal")
                return True
            except Conflict:
                return False

        with ThreadPoolExecutor(4) as workers:
            winners=list(workers.map(deliver,range(4)))
        self.assertEqual(winners.count(True),1)
        self.assertEqual(sum(r["delivery"]==delivery for r in Inbox(self.ledger,secret).latest()),1)
