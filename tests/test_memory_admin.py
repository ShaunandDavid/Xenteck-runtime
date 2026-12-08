"""Workspace-bound memory operations and private exports through the CLI."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider
from xenteck.policy import Broker
from xenteck.reference_context import grant
from xenteck.state import State
from xenteck.workspace import Workspace


class OperatorMemoryScenarios:
    def prepare(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.a = self.root / "A"
        self.b = self.root / "B"
        self.a.mkdir()
        self.b.mkdir()

    def cli(self, workspace, *args, ok=True):
        argv = [sys.executable, "-m", "xenteck.cli", *self.backend]
        if workspace is not None:
            argv += ["--workspace", str(workspace)]
        result = subprocess.run(argv + list(args), env=self.env, timeout=12, capture_output=True)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr.decode())
        return json.loads(result.stdout) if ok else result.stderr.decode()

    def seed(self):
        self.key = self.cli(self.a, "remember", "manual", "fixture://manual", "spindle correct fixture")["id"]
        self.other = self.cli(self.b, "remember", "manual", "fixture://other", "spindle other workspace")["id"]
        self.scope = self.cli(self.a, "remember", "other", "fixture://other-scope", "spindle other scope")["id"]
        self.unbound = self.cli(None, "remember", "manual", "fixture://legacy", "spindle legacy datum")["id"]
        self.expired = State(self.ledger, clock=lambda: time.time() - 100).remember(
            "manual", "fixture://expired", "spindle expired datum", 1, workspace=Workspace(self.a).identity())

    def test_cli_list_export_delete_after_restart_does_not_leak(self):
        self.seed()
        meta = self.cli(self.a, "memory-list", "manual")
        self.assertEqual([item["id"] for item in meta["notes"]], [self.key])
        self.assertEqual(meta["notes"][0]["source"], "fixture://manual")
        self.assertNotIn("content", meta["notes"][0])
        self.assertEqual(self.cli(None, "memory-list", "manual", "--unbound")["notes"][0]["id"], self.unbound)
        self.assertEqual([item["id"] for item in self.cli(self.b, "recall", "manual", "spindle")], [self.other])
        self.assertFalse(self.cli(self.b, "forget", "manual", self.key)["deleted"])
        self.assertFalse(self.cli(self.a, "forget", "other", self.key)["deleted"])
        destination = self.root / "export.json"
        report = self.cli(self.a, "memory-export", "manual", str(destination))
        raw = destination.read_bytes()
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
        self.assertEqual(report, {"count": 1, "sha256": sha256(raw).hexdigest()})
        record = json.loads(raw)
        self.assertEqual(record["namespace"], "workspace")
        self.assertEqual([item["content"] for item in record["notes"]], ["spindle correct fixture"])
        self.assertNotIn(str(self.a).encode(), raw)
        self.assertTrue(self.cli(self.a, "forget", "manual", self.key)["deleted"])
        self.assertFalse(self.cli(self.a, "forget", "manual", self.key)["deleted"])
        self.assertEqual(self.cli(self.a, "recall", "manual", "spindle"), [])
        self.assertEqual(self.cli(self.a, "memory-export", "manual", str(self.root / "after.json"))["count"], 0)
        self.assertEqual(destination.read_bytes(), raw)  # Deletion is not retroactive.

    async def test_task_context_uses_exact_workspace_even_when_scope_names_match(self):
        self.seed()
        provider = ScriptedProvider({0: (ModelEvent("text", "Checked references"), ModelEvent("done"))})
        ws = Workspace(self.a).identity()
        task = self.ledger.create("Inspect spindle reference", scopes=(grant("manual"),), workspace=ws)
        engine = Engine(self.ledger, ProviderRegistry({"fixture": provider}), Broker([]), workspace=ws)
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        prompt = provider.observations[0][1]["content"]
        self.assertIn("spindle correct fixture", prompt)
        for forbidden in ("other workspace", "other scope", "legacy datum", "expired datum"):
            self.assertNotIn(forbidden, prompt)
        self.assertFalse(engine.broker.catalog(()))
        memories = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "memory_context"]
        self.assertEqual(memories, [{"ids": [self.key], "turn": 1}])


class SQLiteOperatorMemory(OperatorMemoryScenarios, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.prepare()
        self.path = self.root / "state.sqlite"
        self.env = os.environ.copy()
        self.backend = ["--db", str(self.path)]
        self.ledger = Ledger(self.path)

    def test_pagination_and_export_rejects_overwrite_alias_public_parent_and_oversize(self):
        state = State(self.ledger)
        ws = Workspace(self.a).identity()
        keys = sorted(state.remember("manual", "fixture", "spindle", workspace=ws) for _ in range(3))
        seen = []
        for _ in range(3):
            params = ["--after", seen[-1]] if seen else []
            response = self.cli(self.a, "memory-list", "manual", "--limit", "1", *params)
            seen.append(response["notes"][0]["id"])
        self.assertEqual(seen, keys)
        self.assertIsNone(response["next"])
        self.assertIn("cursor", self.cli(self.a, "memory-list", "manual", "--after", "fake", ok=False))
        self.assertIn("explicit", self.cli(None, "memory-list", "manual", ok=False))
        self.assertIn("not both", self.cli(self.a, "memory-list", "manual", "--unbound", ok=False))
        safe = self.root / "existing"
        safe.write_text("untouched")
        alias = self.root / "alias"
        alias.symlink_to(safe)
        public = self.root / "public"
        public.mkdir()
        public.chmod(0o777)
        for forbidden in (safe, alias, self.a / "within.json", public / "review.json"):
            self.cli(self.a, "memory-export", "manual", str(forbidden), ok=False)
        self.assertEqual(safe.read_text(), "untouched")
        for _ in range(101):
            state.remember("crowded", "fixture", "one note", workspace=ws)
        dest = self.root / "failed"
        self.assertIn("100 active notes", self.cli(self.a, "memory-export", "crowded", str(dest), ok=False))
        self.assertFalse(dest.exists())
        for _ in range(45):
            state.remember("large", "fixture", "\x01" * 16_384, workspace=ws)
        self.assertIn("byte limit", self.cli(self.a, "memory-export", "large", str(dest), ok=False))
        self.assertFalse(dest.exists())

    def test_old_sqlite_notes_are_preserved_only_in_unbound_namespace(self):
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.executescript("""CREATE TABLE memory(id TEXT PRIMARY KEY,scope TEXT NOT NULL,source TEXT NOT NULL,
                             content TEXT NOT NULL,created REAL NOT NULL,expires REAL);
                             CREATE INDEX memory_scope ON memory(scope,created);
                             INSERT INTO memory VALUES('old','manual','legacy','spindle',1,NULL);""")
        self.assertEqual(self.cli(self.a, "memory-list", "manual")["notes"], [])
        self.assertEqual(self.cli(None, "recall", "manual", "spindle")[0]["id"], "old")


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires the PostgreSQL fixture")
class PostgresOperatorMemory(OperatorMemoryScenarios, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        self.prepare()
        server = pgserver.get_server(self.root / "pg", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        self.env = os.environ | {"XENTECK_POSTGRES_DSN": dsn}
        self.backend = ["--postgres"]
        self.ledger = PostgresLedger(dsn, migrate=True)

    def test_v3_postgres_notes_migrate_without_automatic_workspace_grant(self):
        with self.ledger.transaction() as db:
            db.execute("DROP TABLE recurring_fixture_v1")
            db.execute("DROP TABLE workflow_extension")
            db.execute("DROP INDEX memory_workspace_scope")
            db.execute("ALTER TABLE memory DROP COLUMN workspace")
            db.execute("CREATE INDEX memory_scope ON memory(scope,created)")
            db.execute("INSERT INTO memory VALUES('legacy','manual','fixture','spindle old',1,NULL)")
            db.execute("UPDATE schema_version SET version=3")
        self.cli(None, "migrate")
        self.assertEqual(self.cli(self.a, "memory-list", "manual")["notes"], [])
        self.assertEqual(self.cli(None, "recall", "manual", "spindle")[0]["id"], "legacy")
