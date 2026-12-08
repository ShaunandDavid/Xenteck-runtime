"""Exact local Bash recipe review in the real terminal cockpit."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from xenteck import bash_job, bash_recipe
from xenteck.cli import build_runtime
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Static, TabbedContent
    from xenteck.tui import BashRecipeSelection, Cockpit, main
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalBashRecipe(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        private, work = root / "private", root / "workspace"
        private.mkdir(mode=0o700)
        work.mkdir()
        (work / "job.sh").write_text("printf PRIVATE_SCRIPT\n")
        self.input = work / "selected.txt"
        self.input.write_text("PRIVATE_PAYLOAD\n")
        self.workspace = Workspace(work)
        self.recipe = private / "job.json"
        result = await bash_recipe.create(self.workspace, self.recipe, "job.sh", ["selected.txt"], 9, bash_job._review)
        self.selection = BashRecipeSelection(str(self.recipe), result["recipe_sha256"])
        self.db = root / "ledger.sqlite"
        self.ledger, self.engine = build_runtime(self.db, self.workspace)
        self.task = self.ledger.create("unchanged", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, bash_recipe=self.selection)

    def show(self, part="result"):
        return str(self.app.query_one(f"#bash-recipe-{part}", Static).render())

    async def open(self, pilot):
        await pilot.press("f2", *"/bash-recipe", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one(TabbedContent).active, "bash-recipe-tab")

    async def preview(self, pilot, *, finish=True):
        button = self.app.query_one("#bash-recipe-preview", Button)
        async with asyncio.timeout(4):
            while button.has_class("-active"):
                await pilot.pause(0.02)
        button.focus()
        await pilot.press("enter")
        if finish:
            await self.app.workers.wait_for_complete()
            await pilot.pause()

    async def test_real_terminal_reopens_pin_without_execution_and_rebinds_current_inputs(self):
        prior = self.ledger.get(self.task), self.ledger.events(self.task), self.recipe.read_bytes()
        direct = await bash_recipe.preview(self.workspace, self.recipe, bash_job._review)
        with (patch("xenteck.bash_recipe.preview", wraps=bash_recipe.preview) as review,
              patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")),
              patch("socket.create_connection", side_effect=AssertionError("unexpected connection"))):
            async with self.app.run_test(size=(96, 36)) as pilot:
                await self.open(pilot)
                self.app.refresh_views()
                await pilot.press("f5")
                review.assert_not_called()
                self.assertEqual(self.show(), "")
                await self.preview(pilot)
                report = json.loads(self.show())
                self.assertEqual(report["recipe_run_sha256"], direct["recipe_run_sha256"])
                self.assertEqual(report["files"], direct["run_contract"]["files"])
                self.assertEqual(report["timeout_seconds"], 9)
                self.assertEqual(report["image"], bash_job.IMAGE)
                self.assertIn("No execution or approval", self.show("status"))
                self.assertNotIn("PRIVATE_", self.show())
                self.assertNotIn(str(self.recipe), self.show())
                self.input.write_text("PRIVATE_CHANGED\n")
                await self.preview(pilot)
                updated = json.loads(self.show())
                self.assertNotEqual(report["recipe_run_sha256"], updated["recipe_run_sha256"])
                self.assertNotIn("PRIVATE_", self.show())
                await pilot.press("f5")
                self.assertEqual(self.show(), "")
                self.assertEqual(review.await_count, 2)
        self.assertEqual(prior, (self.ledger.get(self.task), self.ledger.events(self.task), self.recipe.read_bytes()))
        print("Real Textual previewed one exact saved Bash recipe, reflected changed input pins, and never invoked a backend")

    async def test_replacement_and_public_storage_refused_before_source_reads(self):
        async with self.app.run_test(size=(95, 32)) as pilot:
            await self.open(pilot)
            await self.preview(pilot)
            self.assertIn("recipe_run_sha256", self.show())
            original = self.recipe.read_bytes()
            self.recipe.write_bytes(original.replace(b'"timeout":9', b'"timeout":8'))
            with patch.object(Workspace, "read", side_effect=AssertionError("wrong recipe read any source")):
                await self.preview(pilot)
                self.assertIn("Preview unavailable", self.show("status"))
                self.assertEqual(self.show(), "")
                self.recipe.write_bytes(original)
                self.recipe.parent.chmod(0o755)
                await self.preview(pilot)
                self.assertIn("Preview unavailable", self.show("status"))
                self.assertEqual(self.show(), "")

    async def test_focus_change_discards_delayed_preview(self):
        entered, release = Event(), Event()
        actual = bash_recipe.preview

        async def slow(*args, **kwargs):
            report = await actual(*args, **kwargs)
            entered.set()
            if not release.wait(5):
                raise AssertionError("test did not release preview")
            return report

        async with self.app.run_test(size=(95, 32)) as pilot:
            await self.open(pilot)
            try:
                with patch("xenteck.bash_recipe.preview", side_effect=slow):
                    await self.preview(pilot, finish=False)
                    async with asyncio.timeout(4):
                        while not entered.is_set():
                            await pilot.pause(0.02)
                    await pilot.press("f2")
                    await pilot.press("escape")
            finally:
                release.set()
            await self.app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(self.show(), "")
            self.assertIn("Choose Preview", self.show("status"))

    async def test_cli_accepts_exact_opt_in_without_opening_selected_file(self):
        missing = self.recipe.with_name("not-there.json")
        argv = ["--workspace", str(self.workspace.root), "--db", str(self.db),
                "--bash-recipe", str(missing), self.selection.sha256]
        with (patch("xenteck.tui.Cockpit.run", autospec=True) as start,
              patch("xenteck.bash_recipe._load", side_effect=AssertionError("startup read recipe"))):
            self.assertEqual(main(argv), 0)
            self.assertEqual(start.call_args.args[0].bash_recipe.path, str(missing))
            with self.assertRaises(SystemExit) as bad:
                main([*argv[:-1], "short"])
            self.assertEqual(bad.exception.code, 2)
        self.assertFalse(missing.exists())
