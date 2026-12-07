"""Preview the real saved recipe with keyboard input and no execution."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.execution_receipt import ExecutionReceipt, search_receipts
from xenteck.project_tests import ProjectTests
from xenteck.test_recipe import preview_bound_recipe
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Select, Static, TabbedContent
    from xenteck.recipe_panel import RecipePreview
    from xenteck.tui import Cockpit, SlashCommands
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalRecipePreview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "workspace"
        self.work.mkdir()
        self.recipe_dir = self.root / "operator"
        self.recipe_dir.mkdir(mode=0o700)
        self.recipe = self.recipe_dir / "selected.json"
        self.source = self.work / "tests" / "test_fixture.py"
        self.source.parent.mkdir()
        self.source.write_text("raise AssertionError('private fixture text must not run or display')\n")
        self.workspace = Workspace(self.work)
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("private task instructions", workspace=self.engine.workspace)
        created = self.cli("create", self.recipe, "--workspace", self.work, "--image",
                           "python@sha256:" + "a" * 64, "--timeout", "17",
                           "tests/test_fixture.py")
        self.assertEqual(created.returncode, 0, created.stderr)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, test_recipe=self.recipe)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.project_tests", "recipe", *map(str, args)],
                              capture_output=True, text=True, timeout=10)

    def text(self, selector):
        return str(self.app.query_one(selector, Static).render())

    async def navigate(self, pilot, command="/test-recipe"):
        field = self.app.query_one("#prompt", Input)
        field.focus()
        await pilot.pause()
        await pilot.press("f2", *command, "enter")
        await pilot.pause()

    async def preview(self, pilot, *, wait=True):
        control = self.app.query_one("#recipe-preview", Button)
        self.assertFalse(control.disabled)
        control.focus()
        await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    def snapshot(self):
        return {str(path.relative_to(self.root)): (path.read_bytes(), path.stat().st_mtime_ns)
                for directory in (self.work, self.recipe_dir)
                for path in directory.rglob("*") if path.is_file()}

    async def test_keyboard_preview_matches_cli_without_spawn_or_state_changes(self):
        expected = self.cli("preview", self.recipe)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        expected = json.loads(expected.stdout)
        before = self.snapshot()
        ledger = (self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task))
        with (patch("xenteck.recipe_panel.preview_bound_recipe", wraps=preview_bound_recipe) as read,
              patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected Docker or shell"))):
            async with self.app.run_test(size=(108, 34)) as pilot:
                self.app.query_one("#prompt", Input).value = "Unsubmitted draft"
                await self.navigate(pilot)
                self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "recipe-tab")
                self.assertIs(self.app.focused, self.app.query_one(RecipePreview))
                await pilot.press("f5")
                self.app.refresh_views()
                read.assert_not_awaited()
                await self.preview(pilot)
                read.assert_awaited_once_with(self.recipe, self.workspace, self.engine.workspace)
                result = self.text("#recipe-result")
                for expected_text in ("tests/test_fixture.py", "17 seconds", "sha256:" + "a" * 64,
                                      expected["snapshot"]):
                    self.assertIn(expected_text, result)
                for protected in ("private fixture", "private task", str(self.root),
                                  expected["manifest"]["files"]["tests/test_fixture.py"]):
                    self.assertNotIn(protected, result)
                self.assertIn("does not approve or run", self.text("#recipe-message"))
                self.assertEqual(self.app.query_one("#prompt", Input).value, "Unsubmitted draft")
                await pilot.press("f5")
                self.assertEqual(self.text("#recipe-result"), "")
                read.assert_awaited_once()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task)), ledger)
        print("Real Textual previewed a private test recipe without executing or changing workspace and task state")

    async def test_foreign_recipe_is_refused_before_opening_recorded_workspace(self):
        other = self.root / "foreign"
        other.mkdir()
        workspace = Workspace(other)
        data = json.loads(self.recipe.read_text())
        self.recipe.write_text(json.dumps(data | {"workspace": str(other),
                                                   "workspace_sha256": sha256(workspace.identity().encode()).hexdigest()}))
        with patch("xenteck.test_recipe.Workspace", side_effect=AssertionError("foreign workspace opened")):
            async with self.app.run_test(size=(102, 33)) as pilot:
                await self.navigate(pilot)
                await self.preview(pilot)
                self.assertIn("Recipe unavailable", self.text("#recipe-message"))
                self.assertNotIn(str(other), self.text("#recipe-message"))
                self.assertEqual(self.text("#recipe-result"), "")

    async def test_recipe_drift_during_snapshot_hides_result(self):
        actual = ProjectTests.snapshot

        async def mutate(runner, workspace, paths):
            report = await actual(runner, workspace, paths)
            changed = self.recipe.with_suffix(".other")
            changed.write_bytes(self.recipe.read_bytes() + b"\n")
            changed.chmod(0o600)
            changed.replace(self.recipe)
            return report

        async with self.app.run_test(size=(102, 33)) as pilot:
            await self.navigate(pilot)
            with patch.object(ProjectTests, "snapshot", mutate):
                await self.preview(pilot)
            self.assertIn("Recipe unavailable", self.text("#recipe-message"))
            self.assertEqual(self.text("#recipe-result"), "")

    async def test_inflight_preview_is_discarded_when_navigating_away(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            summary = await preview_bound_recipe(*args)
            started.set()
            await release.wait()
            return summary

        async with self.app.run_test(size=(108, 34)) as pilot:
            await self.navigate(pilot)
            with patch("xenteck.recipe_panel.preview_bound_recipe", side_effect=delayed) as read:
                await self.preview(pilot, wait=False)
                try:
                    async with asyncio.timeout(5):
                        await started.wait()
                    await self.navigate(pilot, "/task")
                    self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "task-tab")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await self.navigate(pilot)
                self.assertEqual(self.text("#recipe-result"), "")
                read.assert_awaited_once()

    async def test_disabled_preview_does_not_read_recipe(self):
        app = Cockpit(self.ledger, self.engine, self.workspace)
        with patch("xenteck.recipe_panel.preview_bound_recipe", side_effect=AssertionError("unexpected preview")):
            async with app.run_test(size=(104, 34)) as pilot:
                self.assertFalse(app.query("#recipe-tab"))
                await pilot.press("f2", *"/test-recipe", "enter")
                await pilot.pause()
                self.assertIsInstance(app.screen, SlashCommands)
                guide = str(app.screen.query_one("#command-guide", Static).render())
                self.assertIn("--test-recipe", guide)

    def enable_receipt_search(self):
        store = self.root / "receipt-store"
        store.mkdir(mode=0o700)
        self.app = Cockpit(self.ledger, self.engine, self.workspace,
                           test_recipe=self.recipe, receipt_store=store)
        return store

    async def transfer(self, pilot, *, wait=True):
        control = self.app.query_one("#recipe-to-receipts", Button)
        self.assertFalse(control.disabled)
        control.focus()
        await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    async def test_keyboard_recipe_handoff_does_not_search_until_operator_submits(self):
        store = self.enable_receipt_search()
        expected = (await preview_bound_recipe(self.recipe, self.workspace, self.engine.workspace))["snapshot"]
        for name, pin, state in (("exact-saved-run", expected, "passed"), ("unrelated-run", "b" * 64, "failed")):
            receipt = ExecutionReceipt(store / name, self.workspace, pin)
            receipt.observe("hidden test output")
            receipt.finish(state)
        before = self.snapshot()
        rows = self.ledger.events(self.task)
        receipts = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in store.glob("*/*.json")}
        with (patch("xenteck.receipt_panel.search_receipts", wraps=search_receipts) as search,
              patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected Docker or shell"))):
            async with self.app.run_test(size=(108, 34)) as pilot:
                await self.navigate(pilot, "/find-receipts")
                self.app.query_one("#receipt-search-snapshot", Input).value = "b" * 64
                self.app.query_one("#receipt-search-outcome", Select).value = "failed"
                await self.navigate(pilot)
                self.assertTrue(self.app.query_one("#recipe-to-receipts", Button).disabled)
                await self.preview(pilot)
                await self.transfer(pilot)
                self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "receipt-search-tab")
                field = self.app.query_one("#receipt-search-snapshot", Input)
                self.assertIs(self.app.focused, field)
                self.assertEqual(field.value, expected)
                self.assertEqual(self.app.query_one("#receipt-search-outcome", Select).value, "")
                self.assertIn("Recipe snapshot selected", self.text("#receipt-search-message"))
                self.assertEqual(self.text("#receipt-search-result"), "")
                search.assert_not_called()
                await pilot.press("enter")
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                search.assert_called_once()
                self.assertIn("exact-saved-run • Passed", self.text("#receipt-search-result"))
                self.assertNotIn("unrelated-run", self.text("#receipt-search-result"))
                self.assertNotIn("hidden test output", self.text("#receipt-search-result"))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(rows, self.ledger.events(self.task))
        self.assertEqual(receipts, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in store.glob("*/*.json")})
        print("Real Textual carried one rechecked recipe snapshot into an explicit offline receipt search")

    async def test_changed_source_never_copies_old_recipe_snapshot(self):
        self.enable_receipt_search()
        async with self.app.run_test(size=(108, 34)) as pilot:
            await self.navigate(pilot)
            await self.preview(pilot)
            self.source.write_text("selected_value = 2\n")
            await self.transfer(pilot)
            self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "recipe-tab")
            self.assertIn("Inputs changed", self.text("#recipe-message"))
            self.assertTrue(self.app.query_one("#recipe-to-receipts", Button).disabled)
            self.assertEqual(self.text("#recipe-result"), "")
            self.assertEqual(self.app.query_one("#receipt-search-snapshot", Input).value, "")

    async def test_late_recipe_handoff_cannot_navigate_or_fill_a_different_tab(self):
        self.enable_receipt_search()
        started, release = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            summary = await preview_bound_recipe(*args)
            started.set()
            await release.wait()
            return summary

        async with self.app.run_test(size=(108, 34)) as pilot:
            await self.navigate(pilot)
            await self.preview(pilot)
            with patch("xenteck.recipe_panel.preview_bound_recipe", side_effect=delayed):
                await self.transfer(pilot, wait=False)
                try:
                    async with asyncio.timeout(5):
                        await started.wait()
                    await self.navigate(pilot, "/task")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "task-tab")
                self.assertEqual(self.app.query_one("#receipt-search-snapshot", Input).value, "")

    async def test_recipe_only_has_no_receipt_handoff(self):
        async with self.app.run_test(size=(108, 34)) as pilot:
            await self.navigate(pilot)
            await self.preview(pilot)
            self.assertFalse(self.app.query("#recipe-to-receipts"))

    async def test_recipe_handoff_cannot_interrupt_open_command_dialog(self):
        self.enable_receipt_search()
        started, release = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            summary = await preview_bound_recipe(*args)
            started.set()
            await release.wait()
            return summary

        async with self.app.run_test(size=(108, 34)) as pilot:
            await self.navigate(pilot)
            await self.preview(pilot)
            with patch("xenteck.recipe_panel.preview_bound_recipe", side_effect=delayed):
                await self.transfer(pilot, wait=False)
                try:
                    async with asyncio.timeout(5):
                        await started.wait()
                    await pilot.press("f2")
                    await pilot.pause()
                    self.assertIsInstance(self.app.screen, SlashCommands)
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                self.assertIsInstance(self.app.screen, SlashCommands)
                await pilot.press("escape")
                await pilot.pause()
                self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "recipe-tab")
                self.assertIn("handoff cancelled", self.text("#recipe-message"))
                self.assertEqual(self.app.query_one("#receipt-search-snapshot", Input).value, "")

    async def test_keyboard_previews_exact_saved_cases_without_launch_or_discovery(self):
        case = "test_fixture.Example.test_only"
        self.recipe.unlink()
        created = self.cli("create", self.recipe, "--workspace", self.work, "--image",
                           "python@sha256:" + "a" * 64, "--case", case, "tests/test_fixture.py")
        self.assertEqual(created.returncode, 0, created.stderr)
        preview = json.loads(self.cli("preview", self.recipe).stdout)
        before = self.snapshot()
        with patch("asyncio.create_subprocess_exec", side_effect=AssertionError("unexpected Docker or shell")):
            async with self.app.run_test(size=(108, 34)) as pilot:
                await self.navigate(pilot)
                await self.preview(pilot)
                details = self.text("#recipe-result")
                self.assertIn(preview["snapshot"], details)
                self.assertIn(case, details)
                self.assertIn("Exact unittest methods (1)", details)
                self.assertNotIn("private fixture text", details)
        self.assertEqual(self.snapshot(), before)
        print("Real Textual previewed the exact saved unittest cases without launching the runner")
