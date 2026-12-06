"""Real disposable PostgreSQL recurrence and migration checks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest

from xenteck.recurring import ANSWER, PROFILE
from xenteck.state import State
from xenteck.workspace import Workspace


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires live PostgreSQL fixture")
class PostgresRecurrence(unittest.TestCase):
    def setUp(self):
        import pgserver
        self.root = Path(self.enterContext(TemporaryDirectory()))
        server = pgserver.get_server(self.root / "db", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        self.dsn = server.get_uri(database="postgres")
        self.workspace = self.root / "disposable-work"
        self.workspace.mkdir()
        self.identity = Workspace(self.workspace).identity()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        self.env["XENTECK_POSTGRES_DSN"] = self.dsn

    def cli(self, *args, ok=True, workspace=None, env=None):
        result = subprocess.run(
            [sys.executable, "-m", "xenteck.cli", "--postgres", "--workspace",
             str(workspace or self.workspace), *map(str, args)],
            env=self.env if env is None else env, timeout=15, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def test_live_clients_migrate_v5_and_race_then_reopen_one_exact_task(self):
        import psycopg
        from xenteck.postgres import MIGRATIONS, PostgresLedger
        # Build the actual previous schema and seed ordinary active state before upgrading.
        with psycopg.connect(self.dsn) as conn:
            conn.execute("CREATE SCHEMA xenteck_runtime")
            conn.execute("SET search_path TO xenteck_runtime,pg_catalog")
            conn.execute("CREATE TABLE schema_version(singleton INTEGER PRIMARY KEY,version INTEGER NOT NULL)")
            conn.execute("INSERT INTO schema_version VALUES(1,5)")
            for version in range(1, 6):
                conn.execute(MIGRATIONS[version])
            conn.execute("""INSERT INTO task(id,state,profile,max_turns,prompt,workspace,scopes,created)
                            VALUES('ordinary','NEW','fixture',8,'ordinary fixture',%s,'[]',0)""", (self.identity,))
            conn.execute("""INSERT INTO job(id,task_id,due,max_attempts,state,attempts,lease,lease_until)
                            VALUES('ordinary-job','ordinary',0,1,'RUNNING',1,'synthetic-lease',1)""")
        self.assertIn("migration", self.cli("recurring", "work-once", ok=False))
        self.assertEqual(self.cli("migrate"), {"schema": "ready"})
        self.assertEqual(self.cli("migrate"), {"schema": "ready"})
        self.sample = self.workspace / "witness.txt"
        self.sample.write_bytes(b"unchanged")
        now = int(time())
        created = self.cli("recurring", "create", now - 125, now + 600, 60, "--approve-fixture")
        key = created["id"]
        other = self.root / "other"
        other.mkdir()
        self.assertIn("not found", self.cli("recurring", "tick", key, workspace=other, ok=False))
        self.assertEqual(self.cli("recurring", "work-once", workspace=other), {"job": None})

        with ThreadPoolExecutor(max_workers=2) as pool:
            records = list(pool.map(lambda _: self.cli("recurring", "tick", key), range(2)))
        self.assertEqual([r["outcome"] for r in records].count("enqueued"), 1)
        self.assertTrue(all(r["outcome"] in {"enqueued", "not_due", "previous_open"} for r in records))
        tick = next(r for r in records if r["outcome"] == "enqueued")
        self.assertEqual({r["task_id"] for r in records}, {tick["task_id"]})
        self.assertEqual({r["job_id"] for r in records}, {tick["job_id"]})
        self.assertGreaterEqual(tick["slot"], now - 5)
        self.assertEqual((tick["slot"] - created["starts"]) % 60, 0)
        self.assertEqual(self.cli("recurring", "work-once"), {"job": tick["job_id"], "outcome": "DONE"})
        self.assertEqual(self.cli("recurring", "work-once"), {"job": None})

        ledger = PostgresLedger(self.dsn)
        task = ledger.get(tick["task_id"])
        self.assertEqual((task["state"], task["profile"], task["scopes"]), ("COMPLETE", PROFILE, "[]"))
        events = ledger.events(task["id"])
        self.assertEqual([e["payload"] for e in events if e["kind"] == "recurring_fixture_tick"],
                         [{"schedule": key, "slot": tick["slot"], "job": tick["job_id"]}])
        self.assertEqual([e["payload"]["content"] for e in events if e["kind"] == "assistant"], [ANSWER])
        self.assertFalse(any(e["kind"].startswith("tool_") for e in events))
        stored = self.cli("recurring", "inspect", key)
        self.assertEqual((stored["task_id"], stored["job_id"], stored["slot"]),
                         (task["id"], tick["job_id"], tick["slot"]))
        self.assertEqual(len(ledger.list(self.identity)), 2)
        self.assertEqual(ledger.get("ordinary")["state"], "NEW")
        jobs = {j["id"]: j for j in State(ledger).jobs(self.identity)}
        self.assertEqual(set(jobs), {"ordinary-job", tick["job_id"]})
        self.assertEqual(jobs["ordinary-job"]["state"], "RUNNING")
        self.assertEqual(jobs[tick["job_id"]]["state"], "DONE")
        self.assertEqual(list(self.workspace.iterdir()), [self.sample])
        self.assertEqual(self.sample.read_bytes(), b"unchanged")
        print("Live PostgreSQL v5 migrated; two clients enqueued one slot and a separate worker verified it")

    def test_two_live_polls_share_one_selected_slot_and_leave_other_recurrence_pending(self):
        from xenteck.postgres import PostgresLedger
        ledger = PostgresLedger(self.dsn, migrate=True)
        now = int(time())
        other = self.cli("recurring", "create", now - 5, now + 35, 60, "--approve-fixture")["id"]
        untouched = self.cli("recurring", "tick", other)
        selected = self.cli("recurring", "create", now - 4, now + 36, 60, "--approve-fixture")["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.cli("recurring", "poll", selected, "--run-seconds", 3,
                                                       "--poll-seconds", 0.2), range(2)))
        self.assertEqual(sum(len(r["enqueued_slots"]) for r in results), 1)
        self.assertEqual(sum(len(r["work_results"]) for r in results), 1)
        final = self.cli("recurring", "inspect", selected)
        self.assertEqual(ledger.get(final["task_id"])["state"], "COMPLETE")
        self.assertEqual(ledger.get(untouched["task_id"])["state"], "NEW")
        before = ledger.events(final["task_id"])
        reopened = self.cli("recurring", "poll", selected, "--run-seconds", 1)
        self.assertEqual((reopened["stopped"], reopened["enqueued_slots"], reopened["work_results"]),
                         ("slots_exhausted", [], []))
        self.assertEqual(ledger.events(final["task_id"]), before)
        print("Live PostgreSQL pollers consumed one selected interval across processes without touching another schedule")

    def test_rejects_nonlocal_and_ambient_connection_overrides(self):
        from xenteck.postgres import PostgresLedger
        ledger = PostgresLedger(self.dsn, migrate=True)
        args = ("recurring", "create", int(time()), int(time()) + 180, 60, "--approve-fixture")
        remote = self.env | {"XENTECK_POSTGRES_DSN": "host=192.0.2.1 dbname=fixture user=fixture"}
        self.assertIn("local PostgreSQL", self.cli(*args, env=remote, ok=False))
        self.assertIn("unset inherited", self.cli(*args, env=self.env | {"PGHOSTADDR": "192.0.2.1"}, ok=False))
        self.assertIn("unset inherited", self.cli(*args, env=self.env | {"PGSERVICE": "not-enrolled"}, ok=False))
        with closing(ledger.connect()) as db:
            self.assertEqual(db.execute("SELECT count(*) AS count FROM recurring_fixture_v1").fetchone()["count"], 0)
        self.assertEqual(ledger.list(), [])
