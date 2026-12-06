"""Exercise explicit, pinned Python tracing from the real terminal cockpit."""
import asyncio
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.python_dependencies import dependency_walk
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Select, Static
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class TerminalSourceTrace(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source = root / "project"
        self.src = self.source / "src"
        self.src.mkdir(parents=True)
        self.files = {
            self.src / "main.py": 'import job # private source text\n__import__("private dynamic argument")\n',
            self.src / "job.py": 'import calc\nraise RuntimeError("must never execute")\n',
            self.src / "calc.py": 'import final\n',
            self.src / "final.py": '# not expanded\n',
        }
        for path, text in self.files.items():
            path.write_text(text)
        self.work = Workspace(self.source)
        self.ledger, engine = build_runtime(root / "ledger.sqlite", self.work)
        self.app = Cockpit(self.ledger, engine, self.work)

    async def open_source(self, pilot):
        await pilot.click("#--content-tab-source-tab")
        await pilot.pause()

    async def select(self, pilot):
        self.app.query_one("#import-module", Input).value = "job"
        await pilot.pause()
        button = self.app.query_one("#find-importers", Button)
        button.focus()
        await pilot.press("enter")
        await pilot.pause()
        self.app.query_one("#import-candidate", Select).value = 0
        await pilot.pause()

    def view(self):
        return str(self.app.query_one("#source-trace", Static).render())

    async def trace(self, pilot):
        button = self.app.query_one("#trace-source", Button)
        async with asyncio.timeout(8):
            while button.disabled or button.has_class("-active"):
                await pilot.pause(.02)
        button.focus()
        await pilot.press("enter")

    async def wait_text(self, pilot, text):
        async with asyncio.timeout(8):
            while text not in self.view():
                await pilot.pause(.02)

    async def test_explicit_keyboard_walk_starts_from_search_pin_and_only_shows_metadata(self):
        async with self.app.run_test(size=(100, 35)) as pilot:
            with patch("xenteck.tui.dependency_walk", wraps=dependency_walk) as read:
                await self.open_source(pilot)
                await self.select(pilot)
                self.assertTrue(self.app.query_one("#trace-source", Button).disabled)
                root = self.app.query_one("#trace-import-root", Input)
                root.value = "src"
                self.app.refresh_views()
                await pilot.pause()
                read.assert_not_called()
                await self.trace(pilot)
                await self.wait_text(pilot, "unexpanded edges: 1")
                for label in ('Depth 0: "src/main.py"', 'Depth 1: "src/job.py"', 'Depth 2: "src/calc.py"',
                              '"src/final.py" [depth_frontier]', '[not_resolved]'):
                    self.assertIn(label, self.view())
                for private in ("private source text", "private dynamic argument", "must never execute"):
                    self.assertNotIn(private, self.view())
                read.assert_called_once()
                self.assertEqual(read.call_args.args[1:3], ("src/main.py", "src"))
                self.assertEqual(read.call_args.args[4], 2)
                self.assertEqual(read.call_args.kwargs["expected_workspace"], self.work.identity())
                await pilot.press("f5")
                await pilot.pause()
                self.assertEqual(self.view(), "")
                read.assert_called_once()
        self.assertEqual(self.ledger.list(workspace=self.work.identity()), [])
        self.assertEqual({p: p.read_text() for p in self.source.rglob("*.py")}, self.files)
        print("Real Textual traced one pinned Python selection without running or editing source")

    async def test_stale_source_and_unconfined_root_clear_instead_of_returning_a_graph(self):
        async with self.app.run_test(size=(100, 35)) as pilot:
            await self.open_source(pilot)
            await self.select(pilot)
            root = self.app.query_one("#trace-import-root", Input)
            root.value = ".."
            await self.trace(pilot)
            await self.wait_text(pilot, "Trace unavailable")
            self.assertNotIn("Depth 0", self.view())
            root.value = "src"
            (self.src / "main.py").write_text("import job # changed bytes\n")
            await self.trace(pilot)
            await self.wait_text(pilot, "Trace unavailable")
            self.assertNotIn("Depth 0", self.view())

    async def test_never_show_an_inflight_result_after_leaving_the_tab(self):
        entered, release, finished = Event(), Event(), Event()

        def blocking(*args, **kwargs):
            entered.set()
            try:
                if not release.wait(6):
                    raise ValueError("test did not release trace")
                return dependency_walk(*args, **kwargs)
            finally:
                finished.set()

        async with self.app.run_test(size=(100, 35)) as pilot:
            await self.open_source(pilot)
            await self.select(pilot)
            self.app.query_one("#trace-import-root", Input).value = "src"
            await pilot.pause()
            with patch("xenteck.tui.dependency_walk", side_effect=blocking) as read:
                try:
                    await self.trace(pilot)
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    await pilot.click("#--content-tab-task-tab")
                    await pilot.pause()
                    await self.open_source(pilot)
                finally:
                    release.set()
                self.assertTrue(await asyncio.to_thread(finished.wait, 2))
                await pilot.pause()
                self.assertNotIn("Depth 0", self.view())
                self.assertEqual(self.view(), "")
                read.assert_called_once()
