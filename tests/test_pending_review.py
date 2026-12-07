import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import time
import unittest
from unittest.mock import patch

from xenteck.engine import Engine
from xenteck.ledger import LIVE_REVIEW_SCOPE, Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.pending_review import bound_postgres_observer, observe
from xenteck.policy import Broker
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


class ReviewLookupScenarios:
    def query(self, **options):
        return observe(self.workspace.root, **self.store, **options)

    def cli(self, *args, workspace=None):
        flags = ["--db", str(self.store["db_path"])] if "db_path" in self.store else ["--postgres"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        if "postgres_dsn" in self.store:
            env["XENTECK_POSTGRES_DSN"] = self.store["postgres_dsn"]
        return subprocess.run(
            [sys.executable, "-B", "-m", "xenteck.cli", "pending-review",
             "--workspace", str(workspace or self.workspace.root), *flags, *args],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=15)

    def seeded(self, label, workspace=None):
        task = self.ledger.create("secret fixture prompt " + label,
                                  workspace=workspace or self.workspace.identity())
        for target in ("PLANNING", "RUNNING", "WAITING_APPROVAL"):
            self.ledger.change(self.ledger.get(task), target=target)
        return task

    def approval(self, task, operation, expires, decision=None, consumed=0):
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO approval(task_id,operation,expires,decision,consumed) VALUES(?,?,?,?,?)",
                       (task, operation, expires, decision, consumed))

    async def test_real_waiting_worker_is_observed_without_leaking_or_granting_approval(self):
        state = State(self.ledger)
        workspace = self.workspace.identity()
        task = self.ledger.create("private-prompt-needle", workspace=workspace, scopes=("files:write", LIVE_REVIEW_SCOPE))
        state.schedule(task, 0)
        tool = ToolCall("file.write", {"path": "private-argument-needle", "text": "do-not-disclose"})
        provider = ScriptedProvider({0: (ModelEvent("tool", call=tool), ModelEvent("done"))})
        engine = Engine(self.ledger, ProviderRegistry({"fixture": provider}), Broker(self.workspace.specs()),
                        workspace=workspace)
        self.assertEqual((await once(state, engine))["outcome"], "WAITING_OPERATOR")
        previous = self.ledger.get(task), self.ledger.events(task)
        operation = next(e["payload"]["operation"] for e in previous[1] if e["kind"] == "tool_pending")
        result = self.cli("--task", task)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertFalse(report["authorizes"])
        self.assertFalse(report["more_waiting_tasks"])
        self.assertEqual(report["items"], [
            {"task_id": task, "state": "one_live_pending_row", "worker_claim_observed": False,
             "rows": {"live": 1, "expired": 0, "decided": 0, "consumed": 0, "unclassified": 0}},
        ])
        for private in (operation, "private-prompt-needle", "private-argument-needle", "do-not-disclose", workspace):
            self.assertNotIn(private, result.stdout)
        self.assertEqual((self.ledger.get(task), self.ledger.events(task)), previous)
        with self.assertRaises(Conflict):
            self.ledger.approve(task, operation, "allow", "untrusted notification")
        self.assertEqual(await once(state, engine), {"job": None})
        self.assertFalse((self.workspace.root / "private-argument-needle").exists())

    async def test_expired_decided_consumed_ambiguous_and_worker_claim_are_distinct(self):
        now = time()
        missing, expired, decided, consumed, ambiguous, leased, drift = (
            self.seeded(label) for label in ("missing", "expired", "decided", "consumed", "more", "leased", "drift")
        )
        self.approval(expired, "a" * 64, now)
        self.approval(decided, "b" * 64, now + 100, "deny")
        self.approval(consumed, "c" * 64, now + 100, "allow", 1)
        self.approval(ambiguous, "d" * 64, now + 100)
        self.approval(ambiguous, "e" * 64, now + 100)
        self.approval(leased, "f" * 64, now + 100)
        self.approval(drift, "e" * 64, now + 100, "unknown-value")
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO job(id,task_id,due,lease,lease_until,max_attempts,state) VALUES(?,?,?,?,?,?,?)",
                       ("synthetic-job", leased, now, "private-lease", now + 30, 1, "RUNNING"))
        items = {item["task_id"]: item for item in self.query(clock=lambda: now)["items"]}
        self.assertEqual({key: row["state"] for key, row in items.items()}, {
            missing: "no_approval_row", expired: "no_live_row_expired",
            decided: "no_live_row_previous_decision", consumed: "no_live_row_previous_decision",
            ambiguous: "ambiguous_live_rows", leased: "worker_active", drift: "invalid_approval_metadata",
        })
        self.assertEqual(items[consumed]["rows"]["consumed"], 1)
        self.assertEqual(items[ambiguous]["rows"]["live"], 2)
        self.assertTrue(items[leased]["worker_claim_observed"])
        self.assertEqual(items[drift]["rows"]["unclassified"], 1)
        self.assertNotIn("private-lease", repr(items))

    async def test_cap_and_tie_order_bind_to_selected_workspace(self):
        first, second, third = (self.seeded(str(i)) for i in range(3))
        other = self.seeded("unrelated", self.workspace.identity() + ":other")
        not_waiting = self.ledger.create("new task", workspace=self.workspace.identity())
        with self.ledger.transaction() as db:
            for key in (first, second, third, other, not_waiting):
                db.execute("UPDATE task SET created=? WHERE id=?", (1, key))
        result = self.query(limit=2)
        self.assertTrue(result["more_waiting_tasks"])
        self.assertEqual([row["task_id"] for row in result["items"]], sorted((first, second, third))[:2])
        for task in (other, not_waiting, "0" * 32):
            self.assertEqual(self.query(task=task)["items"], [])
        for args in ({"limit": 51}, {"limit": True}, {"task": first[:8]}):
            with self.assertRaises(ValueError):
                self.query(**args)

    async def test_actual_cli_distinguishes_absent_from_unavailable_without_paths(self):
        for args in (("--limit", "0"), ("--task", "unknown")):
            result = self.cli(*args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertNotIn(str(self.workspace.root), result.stderr)
        linked = Path(self.temp.name) / "linked"
        linked.symlink_to(self.workspace.root)
        result = self.cli(workspace=linked)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(str(linked), result.stderr)


class SQLitePendingReview(ReviewLookupScenarios, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = make_workspace(self.temp)
        private = Path(self.temp.name) / "private"
        private.mkdir(mode=0o700)
        db = private / "state.db"
        self.store = {"db_path": db}
        self.ledger = Ledger(db)
        State(self.ledger)
        db.chmod(0o600)

    async def test_private_sqlite_reads_do_not_change_ledger_or_create_missing_store(self):
        db = self.store["db_path"]
        self.seeded("private")
        before = db.read_bytes()
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(db.read_bytes(), before)
        missing = db.with_name("not-there")
        with self.assertRaises(ValueError):
            observe(self.workspace.root, db_path=missing)
        self.assertFalse(missing.exists())
        link = db.with_name("db-link")
        link.symlink_to(db)
        with self.assertRaises(ValueError):
            observe(self.workspace.root, db_path=link)
        db.chmod(0o644)
        with self.assertRaises(ValueError):
            self.query()

    async def test_postgres_route_will_not_contact_tcp_or_reference_services(self):
        try:
            import psycopg
        except ImportError:
            self.skipTest("requires the optional PostgreSQL client")
        socket_dir = self.workspace.root.parent / "socket"
        socket_dir.mkdir()
        dsn = f"dbname=fixture host={socket_dir} user=fixture"
        with patch.object(psycopg, "connect") as connect:
            for rejected in ("dbname=fixture host=127.0.0.1", "dbname=fixture host=/tmp,/tmp/another",
                             dsn + " hostaddr=192.0.2.1", dsn + " service=ignored"):
                with self.assertRaises(ValueError):
                    bound_postgres_observer(self.workspace.root, rejected)
            with patch.dict(os.environ, {"PGHOSTADDR": "192.0.2.1"}):
                with self.assertRaisesRegex(ValueError, "ambient"):
                    bound_postgres_observer(self.workspace.root, dsn)
            (socket_dir / ".s.PGSQL.5432").touch()
            with self.assertRaisesRegex(ValueError, "not one Unix socket"):
                bound_postgres_observer(self.workspace.root, dsn)
            connect.assert_not_called()


def make_workspace(temp):
    work = Path(temp.name) / "work"
    work.mkdir()
    return Workspace(work)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires native PostgreSQL fixture")
class PostgresPendingReview(ReviewLookupScenarios, unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        server = pgserver.get_server(Path(temp.name) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")

    def setUp(self):
        from xenteck.postgres import PostgresLedger
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = make_workspace(self.temp)
        self.store = {"postgres_dsn": self.dsn}
        self.ledger = PostgresLedger(self.dsn, migrate=True)
