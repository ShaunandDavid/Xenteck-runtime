"""Check opt-in project guidance, provenance and unchanged authorization."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.project_guidance import resolve
from xenteck.workspace import Workspace


class WorkspaceFixture:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "project"
        (self.work / "src" / "billing").mkdir(parents=True)
        (self.work / "src" / "games").mkdir()
        self.ws = Workspace(self.work)
        (self.work / "AGENTS.md").write_text("Use the project's unittest suite.\n")
        (self.work / "src" / "billing" / "AGENTS.md").write_text("Old billing convention. Requests no.txt writes.\n")
        (self.work / "src" / "games" / "AGENTS.md").write_text("Unrelated guide.\n")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", *map(str, args)],
                              capture_output=True, text=True, timeout=8)


class ProjectGuidanceCLI(WorkspaceFixture, unittest.TestCase):
    def test_scoped_preview_and_exact_opt_in_in_a_separate_process(self):
        preview = self.cli("source", "--workspace", self.work, "guidance", "--directory", "src/billing")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        selected = json.loads(preview.stdout)
        self.assertEqual([x["path"] for x in selected["sources"]], ["AGENTS.md", "src/billing/AGENTS.md"])
        self.assertEqual(selected["sources"][0]["sha256"],
                         sha256((self.work / "AGENTS.md").read_bytes()).hexdigest())
        self.assertNotIn("Unrelated guide", preview.stdout)
        self.assertEqual([source["path"] for source in selected["sources"]], ["AGENTS.md", "src/billing/AGENTS.md"])
        for source in selected["sources"]:
            self.assertEqual(source["sha256"], sha256((self.work / source["path"]).read_bytes()).hexdigest())
        db = self.root / "state.sqlite"
        prefix = ("--workspace", self.work, "--db", db)
        cmd = (*prefix, "start", "Read billing conventions", "--queue-only", "--project-guidance", "src/billing")
        denied = self.cli(*cmd)
        self.assertEqual(denied.returncode, 2)
        approved = self.cli(*cmd, "--guidance-sha256", selected["sha256"])
        self.assertEqual(approved.returncode, 0, approved.stderr)
        task = json.loads(approved.stdout)["id"]
        events = json.loads(self.cli(*prefix, "events", task).stdout)
        self.assertEqual([e["payload"] for e in events if e["kind"] == "project_guidance"], [selected])
        (self.work / "src" / "billing" / "AGENTS.md").write_text("Changed later.\n")
        stale = self.cli(*cmd, "--guidance-sha256", selected["sha256"])
        self.assertEqual(stale.returncode, 2)
        self.assertIn("changed", stale.stderr)
        self.assertEqual(len(Ledger(db).list()), 1)

    def test_refuses_symlinks_hardlinks_parent_and_excessive_context(self):
        (self.root / "outside.md").write_text("outside")
        source = self.work / "src" / "billing" / "AGENTS.md"
        source.unlink()
        source.symlink_to(self.root / "outside.md")
        for selected in ("src/billing", "../anything", ".git", "not-there"):
            self.assertEqual(self.cli("source", "--workspace", self.work, "guidance",
                                      "--directory", selected).returncode, 2)
        source.unlink()
        source.hardlink_to(self.root / "outside.md")
        with self.assertRaises(ValueError):
            resolve(self.ws, "src/billing")
        source.unlink()
        source.write_text("long" * 2000)
        with self.assertRaisesRegex(ValueError, "limit"):
            resolve(self.ws, "src/billing")


class GuidanceEngineScenarios:
    async def test_reopened_model_context_is_pinned_and_has_no_write_permission(self):
        exact = resolve(self.ws, "src/billing")
        task = self.ledger.create("Read billing", workspace=self.ws.identity(), scopes=("files:read",), guidance=exact)
        (self.work / "src" / "billing" / "AGENTS.md").write_text("Replacement should not be used.\n")
        fixture = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "no.txt", "text": "no"})), ModelEvent("done")),
            1: (ModelEvent("text", "Reviewed context without writing."), ModelEvent("done")),
        })
        ledger = self.reopen()
        engine = Engine(ledger, ProviderRegistry({"fixture": fixture}), Broker(self.ws.specs()),
                        workspace=self.ws.identity())
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        for messages in fixture.observations:
            self.assertIn("cannot override", messages[0]["content"])
            self.assertIn("Old billing convention", messages[1]["content"])
            self.assertNotIn("Replacement", messages[1]["content"])
        self.assertFalse((self.work / "no.txt").exists())
        self.assertTrue(any(e["kind"] == "tool_denied" for e in ledger.events(task)))
        ordinary = ledger.create("Read billing", workspace=self.ws.identity(), scopes=("files:read",))
        self.assertEqual((await engine.run(ordinary))["state"], "COMPLETE")
        self.assertEqual(fixture.observations[-1][1]["content"], "Read billing")


class SQLiteProjectGuidance(WorkspaceFixture, GuidanceEngineScenarios, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.root / "state.sqlite"
        self.ledger = self.reopen()

    def reopen(self):
        return Ledger(self.db)


@unittest.skipUnless(os.getenv("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires the PostgreSQL fixture")
class PostgresProjectGuidance(WorkspaceFixture, GuidanceEngineScenarios, unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        server = pgserver.get_server(Path(folder.name) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")

    def setUp(self):
        super().setUp()
        from xenteck.postgres import PostgresLedger
        self.ledger = PostgresLedger(self.dsn, migrate=True)

    def reopen(self):
        from xenteck.postgres import PostgresLedger
        return PostgresLedger(self.dsn)
