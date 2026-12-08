"""Textual operator review over a real private SQLite graph and staged files."""
import asyncio
from hashlib import sha256
import subprocess
import sys
from threading import Event
import unittest

import test_workflow_handoff

from xenteck.cli import build_runtime
from xenteck.workflow_handoff import bound_inspector
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Static, TabbedContent
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class TerminalWorkflowHandoff(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = test_workflow_handoff.WorkflowHandoff()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        root = self.fixture.root / "operator"
        root.mkdir()
        self.workspace = Workspace(root)
        self.ledger, self.engine = build_runtime(self.fixture.db, self.workspace)
        self.observe = bound_inspector(self.fixture.graphs, self.fixture.db)

    def app(self, observe=None):
        return Cockpit(self.ledger, self.engine, self.workspace, observe_handoff=observe)

    @staticmethod
    async def tab(app, pilot, name):
        app.query_one("#panels", TabbedContent).active = name
        await pilot.pause()

    async def select(self, app, pilot, *, label="downstream"):
        app.query_one("#handoff-workflow", Input).value = self.fixture.key
        app.query_one("#handoff-node", Input).value = label
        await pilot.pause()

    @staticmethod
    async def press(app, pilot):
        button = app.query_one("#handoff-inspect", Button)
        async with asyncio.timeout(4):
            while button.disabled or button.has_class("-active"):
                await pilot.pause(0.02)
        button.focus()
        await pilot.press("enter")

    @staticmethod
    async def idle(app, pilot):
        button = app.query_one("#handoff-inspect", Button)
        async with asyncio.timeout(4):
            while button.disabled:
                await pilot.pause(0.02)
        await pilot.pause()

    async def test_real_keyboard_observation_before_and_after_staging(self):
        seen = []

        def observe(key, label):
            seen.append((key, label))
            return self.observe(key, label)

        await asyncio.to_thread(self.fixture.finish_upstream)
        previous = self.fixture.graph.inspect(self.fixture.key)
        app = self.app(observe)
        async with app.run_test(size=(118, 36)) as pilot:
            await self.tab(app, pilot, "handoff-tab")
            await self.select(app, pilot, label="downstream/miss")
            await self.press(app, pilot)
            await self.idle(app, pilot)
            self.assertEqual(seen, [])
            await self.select(app, pilot)
            self.assertEqual(seen, [])
            detail = app.query_one("#handoff-details", Static)
            await self.press(app, pilot)
            await self.idle(app, pilot)
            self.assertIn("not staged", str(detail.render()))
            self.assertIn("Seed recorded: no", str(detail.render()))
            self.assertFalse(self.fixture.snapshot.exists())
            self.assertEqual(self.fixture.graph.inspect(self.fixture.key), previous)
            await asyncio.to_thread(self.fixture.finish_consumer)
            previous = self.fixture.graph.inspect(self.fixture.key)
            await self.press(app, pilot)
            await self.idle(app, pilot)
            rendered = str(detail.render())
            self.assertIn("upstream.txt: matched staged bytes", rendered)
            self.assertIn(sha256(self.fixture.data.encode()).hexdigest(), rendered)
            self.assertIn("No approval or execution", rendered)
            for private in (self.fixture.data, "Private source prompt", str(self.fixture.root), "result.txt"):
                self.assertNotIn(private, rendered)
            self.assertEqual(seen, [(self.fixture.key, "downstream")] * 2)
            self.assertEqual(self.fixture.graph.inspect(self.fixture.key), previous)
            self.assertEqual(self.fixture.snapshot.read_bytes(), self.fixture.data.encode())
            self.fixture.snapshot.write_text("operator changed these bytes")
            await self.press(app, pilot)
            await self.idle(app, pilot)
            self.assertIn("Handoff unavailable", str(app.query_one("#handoff-message", Static).render()))
            self.assertNotIn("upstream.txt", str(detail.render()))
            self.assertEqual(self.fixture.snapshot.read_text(), "operator changed these bytes")
        print("Real Textual checked saved workflow inputs without seeding, editing or running a node", flush=True)

    async def test_leaving_tab_and_changing_node_discard_late_results(self):
        entered, release = Event(), Event()

        def observe(key, label):
            result = self.observe(key, label)
            entered.set()
            if not release.wait(8):
                raise RuntimeError("test observation not released")
            return result

        app = self.app(observe)
        async with app.run_test(size=(118, 36)) as pilot:
            await self.tab(app, pilot, "handoff-tab")
            await self.select(app, pilot)
            for change in ("tab", "node"):
                entered.clear()
                release.clear()
                await self.press(app, pilot)
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 4))
                    if change == "tab":
                        await self.tab(app, pilot, "task-tab")
                        await self.tab(app, pilot, "handoff-tab")
                    else:
                        await self.select(app, pilot, label="upstream")
                finally:
                    release.set()
                await self.idle(app, pilot)
                self.assertNotIn("Seed recorded", str(app.query_one("#handoff-details", Static).render()))
                self.assertIn("Select Check inputs", str(app.query_one("#handoff-message", Static).render()))

    async def test_replaced_store_is_refused_before_any_read(self):
        self.fixture.db.rename(self.fixture.db.with_suffix(".old"))
        self.fixture.db.touch(mode=0o600)
        with self.assertRaisesRegex(ValueError, "configured workflow root or store changed"):
            self.observe(self.fixture.key, "downstream")

    async def test_opt_in_and_requires_existing_sqlite_configuration(self):
        app = self.app()
        async with app.run_test() as pilot:
            await pilot.pause()
            self.assertFalse(app.query("#handoff-tab"))
        for options in (
            ["--postgres", "--workflow-root", str(self.fixture.graphs)],
            ["--db", str(self.fixture.db)],
            ["--db", str(self.fixture.db.with_suffix(".missing")), "--workflow-root", str(self.fixture.graphs)],
        ):
            run = await asyncio.to_thread(
                subprocess.run,
                [sys.executable, "-B", "-m", "xenteck.tui", "--workspace", str(self.workspace.root),
                 "--show-workflow-handoff", *options],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(run.returncode, 2, run.stderr)
        self.assertFalse(self.fixture.db.with_suffix(".missing").exists())
