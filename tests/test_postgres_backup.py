import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    import psycopg
    from xenteck.postgres_backup import BackupError, _client_env, _config, _path, backup, restore
except ImportError:
    psycopg = None

from xenteck.engine import Engine
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.workspace import Workspace


@unittest.skipIf(psycopg is None, "requires the PostgreSQL extra")
class BackupBoundary(unittest.TestCase):
    def test_rejects_remote_and_does_not_inherit_client_environment(self):
        with self.assertRaises(ValueError):
            _config("host=remote.invalid dbname=testing user=local")
        config = _config("host=127.0.0.1 dbname=testing user=local password=dummy")
        environment = _client_env(config)
        self.assertEqual(environment["PGPASSWORD"], "dummy")
        self.assertEqual(environment["PGHOST"], "127.0.0.1")
        self.assertNotIn("XENTECK_POSTGRES_DSN", environment)
        self.assertNotIn("HOME", environment)

    def test_archive_parent_must_be_private_and_not_an_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            public = root / "nonprivate"
            public.mkdir(mode=0o755)
            public.chmod(0o755)
            with self.assertRaises(ValueError):
                _path(public / "backup.dump")
            alias = root / "link"
            alias.symlink_to(public, target_is_directory=True)
            with self.assertRaises(ValueError):
                _path(alias / "backup.dump")


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1",
                     "requires a socket-enabled local PostgreSQL fixture")
class RestoreDrill(unittest.TestCase):
    def test_backup_restore_pending_approval_audit_and_vectors(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        from xenteck.state import State
        from xenteck.vector_memory import VectorMemory
        bin_dir = Path(pgserver.__file__).parent / "pginstall/bin"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with pgserver.get_server(root / "cluster", cleanup_mode="stop") as server:
                source_dsn = server.get_uri(database="postgres")
                with psycopg.connect(source_dsn, autocommit=True) as conn:
                    conn.execute("CREATE DATABASE xt_recovery")
                    conn.execute("CREATE DATABASE xt_occupied")
                target_dsn = server.get_uri(database="xt_recovery")
                occupied_dsn = server.get_uri(database="xt_occupied")
                with psycopg.connect(occupied_dsn) as conn:
                    conn.execute("CREATE TABLE keep_existing(id integer)")
                    conn.execute("INSERT INTO keep_existing VALUES (123)")
                source = PostgresLedger(source_dsn, migrate=True)
                workspace_path = root / "workspace"
                workspace_path.mkdir()
                workspace = Workspace(workspace_path)
                provider = ScriptedProvider({
                    0: (ModelEvent("tool", call=ToolCall("file.write",
                            {"path": "restored.txt", "text": "verified after restore\n"})), ModelEvent("done")),
                    1: (ModelEvent("text", "finished"), ModelEvent("done")),
                })
                providers = ProviderRegistry({"fixture": provider})
                task = source.create("Recover pending edit", scopes=("files:write",), workspace=workspace.identity())
                engine = Engine(source, providers, Broker(workspace.specs()), workspace=workspace.identity())
                self.assertEqual(asyncio.run(engine.run(task))["state"], "WAITING_APPROVAL")
                events = source.events(task)
                pending = next(e["payload"]["operation"] for e in events if e["kind"] == "tool_pending")
                state = State(source)
                memory_id = state.remember("private", "fixture", "restore scoped memory")
                vector = VectorMemory(source, install=True)
                self.assertTrue(vector.attach("private", memory_id, "synthetic", [1, 0]))
                scheduled = state.schedule(task, 10)
                artifact = root / "runtime.dump"
                cmd = [sys.executable, "-m", "xenteck.postgres_backup"]
                created = json.loads(subprocess.check_output(
                    cmd + ["backup", str(artifact), "--pg-dump", str(bin_dir / "pg_dump")],
                    env=os.environ | {"XENTECK_POSTGRES_DSN": source_dsn}, timeout=30))
                self.assertEqual(artifact.stat().st_mode & 0o777, 0o600)
                self.assertEqual(artifact.stat().st_size, created["bytes"])
                self.assertTrue(created["pgvector"])
                with self.assertRaises(FileExistsError):
                    backup(source_dsn, artifact, str(bin_dir / "pg_dump"))
                with self.assertRaisesRegex(BackupError, "does not match"):
                    restore(target_dsn, artifact, "xt_recovery", "0" * 64, str(bin_dir / "pg_restore"))
                with self.assertRaisesRegex(BackupError, "fresh empty"):
                    restore(occupied_dsn, artifact, "xt_occupied", created["sha256"], str(bin_dir / "pg_restore"))
                with psycopg.connect(occupied_dsn) as conn:
                    self.assertEqual(conn.execute("SELECT id FROM keep_existing").fetchone(), (123,))
                restored = subprocess.run(
                    cmd + ["restore", str(artifact), "--confirm-db", "xt_recovery", "--approve",
                           created["sha256"], "--pg-restore", str(bin_dir / "pg_restore")],
                    env=os.environ | {"XENTECK_RESTORE_DSN": target_dsn},
                    timeout=30, capture_output=True)
                self.assertEqual(restored.returncode, 0, restored.stdout + restored.stderr)
                self.assertTrue(json.loads(restored.stdout)["verified_schema"])
                opened = PostgresLedger(target_dsn)
                self.assertEqual(opened.events(task), events)
                self.assertEqual(opened.get(task)["state"], "WAITING_APPROVAL")
                self.assertEqual(opened.decision(task, pending), "pending")
                vectors = VectorMemory(opened)
                self.assertEqual(vectors.nearest("private", "synthetic", [1, 0], now=1)[0]["id"], memory_id)
                with closing(opened.connect()) as conn:
                    self.assertEqual(conn.execute("SELECT state FROM job WHERE id=?", (scheduled,)).fetchone()["state"],
                                     "PENDING")
                opened.approve(task, pending, "allow", "recovery-operator")
                resumed = Engine(opened, providers, Broker(workspace.specs()), workspace=workspace.identity())
                self.assertEqual(asyncio.run(resumed.run(task))["state"], "COMPLETE")
                self.assertEqual((workspace_path / "restored.txt").read_text(), "verified after restore\n")
                self.assertEqual(source.get(task)["state"], "WAITING_APPROVAL")
                with self.assertRaisesRegex(BackupError, "fresh empty"):
                    restore(target_dsn, artifact, "xt_recovery", created["sha256"], str(bin_dir / "pg_restore"))

    def test_database_without_vector_restores_only_the_xenteck_schema(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        bin_dir = Path(pgserver.__file__).parent / "pginstall/bin"
        with tempfile.TemporaryDirectory() as tmp, pgserver.get_server(
                Path(tmp) / "cluster", cleanup_mode="stop") as server:
            source_dsn = server.get_uri(database="postgres")
            with psycopg.connect(source_dsn, autocommit=True) as conn:
                conn.execute("CREATE DATABASE xt_plain")
                conn.execute("CREATE TABLE public.not_xenteck(payload text)")
                conn.execute("INSERT INTO public.not_xenteck VALUES ('separate fixture')")
            source = PostgresLedger(source_dsn, migrate=True)
            task = source.create("Plain backup fixture")
            archive = Path(tmp) / "plain.dump"
            document = backup(source_dsn, archive, str(bin_dir / "pg_dump"))
            self.assertIsNone(document["pgvector"])
            target_dsn = server.get_uri(database="xt_plain")
            restore(target_dsn, archive, "xt_plain", document["sha256"], str(bin_dir / "pg_restore"))
            opened = PostgresLedger(target_dsn)
            self.assertEqual(opened.get(task)["prompt"], "Plain backup fixture")
            with psycopg.connect(target_dsn) as conn:
                accidental = conn.execute("SELECT to_regclass('public.not_xenteck')").fetchone()[0]
                self.assertIsNone(accidental)
