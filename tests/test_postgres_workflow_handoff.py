"""Verify operator handoffs on native PostgreSQL, with local endpoint refusal controls."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import test_workflow_handoff
from xenteck import workflow_handoff as handoff

try:
    import psycopg
except ImportError:
    psycopg = None


@unittest.skipIf(psycopg is None, "requires the optional PostgreSQL client")
class PostgresEndpointControls(unittest.TestCase):
    def test_tcp_ambient_and_non_socket_refused_before_connection(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            socket_dir = root / "local"
            socket_dir.mkdir()
            dsn = f"dbname=fixture host={socket_dir} user=fixture"
            with patch.object(psycopg, "connect") as connect:
                for choice in (
                    "dbname=fixture host=127.0.0.1 user=fixture",
                    "dbname=fixture host=192.0.2.1 user=fixture",
                    dsn + " hostaddr=127.0.0.1",
                    dsn + " service=external",
                    dsn + " port=65536",
                ):
                    with self.subTest(choice=choice), self.assertRaises(ValueError):
                        handoff.bound_inspector(root / "graphs", postgres_dsn=choice)
                for variable, value in (("PGHOSTADDR", "192.0.2.1"), ("PGSERVICE", "outside")):
                    with patch.dict(os.environ, {variable: value}), self.assertRaisesRegex(ValueError, "ambient"):
                        handoff.bound_inspector(root / "graphs", postgres_dsn=dsn)
                (socket_dir / ".s.PGSQL.5432").touch()
                with self.assertRaisesRegex(ValueError, "not one Unix socket"):
                    handoff.bound_inspector(root / "graphs", postgres_dsn=dsn)
                with self.assertRaisesRegex(ValueError, "outside"):
                    handoff.bound_inspector(root, postgres_dsn=dsn)
                connect.assert_not_called()


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires disposable PostgreSQL")
class NativePostgresHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        from xenteck.postgres import PostgresLedger
        folder = cls.enterClassContext(TemporaryDirectory(prefix="xtph-"))
        server = pgserver.get_server(Path(folder) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")
        cls.ledger = PostgresLedger(cls.dsn, migrate=True)

    def setUp(self):
        self.fixture = test_workflow_handoff.WorkflowHandoff()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp(ledger=self.ledger)

    def cli(self, *, root=None, success=True):
        env = dict(os.environ, XENTECK_POSTGRES_DSN=self.dsn)
        result = subprocess.run(
            [sys.executable, "-B", "-m", "xenteck.cli", "workflow-handoff",
             self.fixture.key, "downstream", "--workspaces", str(root or self.fixture.graphs), "--postgres"],
            env=env, capture_output=True, text=True, timeout=12,
        )
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        self.assertNotIn(self.dsn, result.stdout + result.stderr)
        if not success:
            self.assertEqual(result.stdout, "")
            self.assertIn("Handoff unavailable", result.stderr)
            return None
        self.assertEqual(result.stderr, "")
        for private in (self.fixture.data, "Private source prompt", str(self.fixture.root), "result.txt"):
            self.assertNotIn(private, result.stdout)
        return json.loads(result.stdout)

    def test_cli_before_after_and_tampered_bytes(self):
        self.fixture.finish_upstream()
        before = self.fixture.graph.inspect(self.fixture.key)
        pending = self.cli()
        item = {"name": "upstream.txt", "bytes": len(self.fixture.data.encode()),
                "sha256": sha256(self.fixture.data.encode()).hexdigest()}
        self.assertEqual(pending["inputs"], [item | {"observation": "absent"}])
        self.assertFalse(pending["seed_recorded"])
        self.assertFalse(self.fixture.snapshot.exists())
        self.assertEqual(self.fixture.graph.inspect(self.fixture.key), before)
        self.fixture.finish_consumer()
        before = self.fixture.graph.inspect(self.fixture.key)
        staged = self.cli()
        self.assertFalse(staged["authorizes_execution"])
        self.assertTrue(staged["seed_recorded"])
        self.assertEqual(staged["inputs"], [item | {"observation": "matched"}])
        self.assertEqual(self.fixture.graph.inspect(self.fixture.key), before)
        self.fixture.snapshot.write_text("changed byte evidence")
        self.cli(success=False)
        self.assertEqual(self.fixture.snapshot.read_text(), "changed byte evidence")
        print("Real PostgreSQL handoff CLI distinguished absent, exact and tampered staged inputs", flush=True)

    def test_refuses_copied_scope_and_newly_committed_state(self):
        self.fixture.finish_upstream()
        copy = self.fixture.root / "copied"
        shutil.copytree(self.fixture.graphs, copy)
        self.cli(root=copy, success=False)
        original_observe = handoff._observe

        def advance(directory, expected, *, require_complete):
            result = original_observe(directory, expected, require_complete=require_complete)
            # Commit a change from a distinct synthetic test operator connection.
            with self.ledger.transaction() as db:
                db.execute("UPDATE workflow_node SET status='FAILED', artifact=NULL, artifact_digest=NULL "
                           "WHERE workflow_id=? AND label='upstream'", (self.fixture.key,))
            return result

        with patch.object(handoff, "_observe", side_effect=advance):
            with self.assertRaisesRegex(ValueError, "changed during inspection"):
                handoff.inspect(self.fixture.key, "downstream", self.fixture.graphs, postgres_dsn=self.dsn)
        self.assertFalse(self.fixture.snapshot.exists())

    def test_reader_uses_server_enforced_read_only_transaction(self):
        self.fixture.finish_upstream()
        from xenteck.postgres import PostgresConnection
        execute = PostgresConnection.execute
        read_modes = []

        def verify(db, statement, params=()):
            if statement == handoff._POSTGRES:
                read_modes.append(execute(db, "SHOW transaction_read_only").fetchone()["transaction_read_only"])
                if len(read_modes) == 2:
                    # A server-side native refusal, inside this actual connection.
                    with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction):
                        execute(db, "DELETE FROM xenteck_runtime.workflow_edge WHERE workflow_id=?", (self.fixture.key,))
                    raise ValueError("test write blocked")
            return execute(db, statement, params)

        with patch.object(PostgresConnection, "execute", verify), self.assertRaisesRegex(ValueError, "test write blocked"):
            handoff.inspect(self.fixture.key, "downstream", self.fixture.graphs, postgres_dsn=self.dsn)
        self.assertEqual(read_modes, ["on", "on"])
        self.assertEqual(self.cli()["prerequisites"], [{"label": "upstream", "status": "COMPLETE"}])
        print("Real PostgreSQL handoff transaction refused a write in the observed read connection", flush=True)
