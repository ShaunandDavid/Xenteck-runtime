"""Keyboard-operated commands are navigation, not an execution surface."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from xenteck.cli import build_runtime
from xenteck.workspace import Workspace

try:
    from textual.containers import VerticalScroll
    from textual.widgets import Input, Static, TabbedContent, TabPane
    from xenteck.tui import ApprovalScreen, Cockpit, SlashCommands
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires optional Textual")
class CockpitCommands(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.work = base / "workspace"
        self.work.mkdir()
        (self.work / "input.txt").write_text("synthetic terminal fixture")
        self.workspace = Workspace(self.work)
        self.ledger, self.engine = build_runtime(base / "state.sqlite", self.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace)

    async def open(self, pilot):
        await pilot.press("f2")
        await pilot.pause()
        self.assertIsInstance(self.app.screen, SlashCommands)
        self.assertEqual(self.app.focused.id, "slash-command")

    async def command(self, pilot, value):
        await self.open(pilot)
        await pilot.press(*value, "enter")
        await pilot.pause()

    def guide(self):
        return str(self.app.screen.query_one("#command-guide", Static).render())

    async def test_keyboard_help_navigation_and_focus_preserve_prompt_and_ledger(self):
        async with self.app.run_test(size=(96, 31)) as pilot:
            original = self.app.query_one("#prompt", Input)
            original.value = "keep this draft"
            before = self.ledger.list()
            await self.command(pilot, "/help")
            for expected in ("/task", "/audit", "/queue", "/source", "/review", "do not run or approve"):
                self.assertIn(expected, self.guide())
            self.assertNotIn("/workflows", self.guide())
            await pilot.press("escape")
            self.assertNotIsInstance(self.app.screen, SlashCommands)
            panels = self.app.query_one("#panels", TabbedContent)
            for command, tab in (("/audit", "audit-tab"), ("/queue", "queue-tab"), ("/task", "task-tab")):
                await self.command(pilot, command)
                self.assertEqual(panels.active, tab)
                self.assertIs(self.app.focused, self.app.query_one(f"#{tab}", TabPane).query_one(VerticalScroll))
            with patch("xenteck.tui.python_importers") as source_scan:
                await self.command(pilot, "/source")
                self.assertEqual(panels.active, "source-tab")
                self.assertEqual(self.app.focused.id, "import-module")
                source_scan.assert_not_called()
            await self.command(pilot, "/prompt")
            self.assertIs(self.app.focused, original)
            self.assertEqual(original.value, "keep this draft")
            await self.command(pilot, "/select")
            self.assertEqual(self.app.focused.id, "tasks")
            self.assertEqual(self.ledger.list(), before)
        print("Real Textual shortcuts navigated from the keyboard without creating tasks or decisions")

    async def test_unknown_and_disabled_commands_are_redacted_and_never_become_prompts(self):
        async with self.app.run_test(size=(80, 25)) as pilot:
            await self.open(pilot)
            for command, expected in (
                    ("/approve private-fixture-value", "Unknown command"),
                    ("/task extra-private-fixture-value", "without arguments"),
                    ("/workflows", "--workflow-root"),
                    ("/pending", "--show-pending-review")):
                entry = self.app.screen.query_one("#slash-command", Input)
                entry.value = command
                await pilot.press("enter")
                await pilot.pause()
                self.assertIn(expected, self.guide())
                self.assertNotIn("private-fixture-value", self.guide())
                self.assertEqual(entry.value, "")
            await pilot.press("escape")
            await self.command(pilot, "/review")
            self.assertIn("No review is available",
                          str(self.app.query_one("#feedback", Static).render()))
            self.assertEqual(self.app.query_one("#prompt", Input).value, "")
            self.assertFalse(self.app.query("#workflow-tab"))
            self.assertFalse(self.app.query("#pending-tab"))
            self.assertEqual(self.ledger.list(), [])

    async def test_review_focus_never_opens_or_decides_and_optional_navigation_never_inspects(self):
        task = self.ledger.create("synthetic review", workspace=self.engine.workspace,
                                  scopes=("files:read", "files:write"))
        row = await self.engine.run(task)
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        before = self.ledger.events(task)
        workflow, pending = Mock(), Mock()
        self.app = Cockpit(self.ledger, self.engine, self.workspace,
                           observe_workflow=workflow, observe_pending=pending)
        async with self.app.run_test(size=(104, 36)) as pilot:
            await self.command(pilot, "/workflows")
            panels = self.app.query_one("#panels", TabbedContent)
            self.assertEqual(panels.active, "workflow-tab")
            self.assertEqual(self.app.focused.id, "workflow-id")
            await self.command(pilot, "/pending")
            self.assertEqual(panels.active, "pending-tab")
            self.assertEqual(self.app.focused.id, "pending-task-id")
            with patch.object(self.app, "_preview", wraps=self.app._preview) as preview:
                await self.command(pilot, "/review")
                self.assertNotIsInstance(self.app.screen, ApprovalScreen)
                self.assertEqual(self.app.focused.id, "review")
                preview.assert_not_awaited()
                self.assertEqual(self.ledger.events(task), before)
                await pilot.press("enter")
                await pilot.pause()
                self.assertIsInstance(self.app.screen, ApprovalScreen)
                preview.assert_awaited_once()
                await pilot.press("f2")
                self.assertIsInstance(self.app.screen, ApprovalScreen)
                await pilot.press("escape")
                await pilot.pause()
            workflow.assert_not_called()
            pending.assert_not_called()
            self.assertEqual(self.ledger.events(task), before)
            self.assertFalse((self.work / "result.txt").exists())
