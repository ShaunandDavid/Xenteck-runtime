"""Real terminal interactions over a confined synthetic source workspace."""
import asyncio
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.source_matches import matches
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Select, Static
    from xenteck.tui import Cockpit, SourceReview
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class LiteralSourceCockpit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        self.root = root / "workspace"
        self.root.mkdir()
        self.a, self.b = self.root / "a.py", self.root / "b.ts"
        self.a.write_text("é x  x " * 6 + "# PRIVATE_A [red]\n", encoding="utf-8")
        self.b.write_text("// x x PRIVATE_B\n")
        (root / "outside.py").write_text("# x OUTSIDE_TEXT\n")
        (self.root / "alias.py").symlink_to(root / "outside.py")
        self.workspace = Workspace(self.root)
        self.ledger, self.engine = build_runtime(root / "private.sqlite", self.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace)

    def widget(self, name, kind):
        return self.app.query_one("#" + name, kind)

    def rendered(self, name):
        return str(self.widget(name, Static).render())

    async def set_literal(self, pilot, literal=" x "):
        self.assertTrue(await pilot.click("#--content-tab-source-tab"))
        self.widget("source-mode", Select).value = "literal"
        self.widget("import-module", Input).value = literal
        await pilot.pause()

    async def press(self, pilot, name):
        button = self.widget(name, Button)
        async with asyncio.timeout(4):
            while button.disabled or button.has_class("-active"):
                await pilot.pause(0.02)
        button.focus()
        await pilot.press("enter")
        await pilot.pause()

    async def wait_idle(self, pilot):
        async with asyncio.timeout(4):
            while self.widget("find-importers", Button).disabled:
                await pilot.pause(0.02)

    async def select_first(self, pilot):
        self.widget("import-candidate", Select).value = 0
        await pilot.pause()

    async def test_two_pages_metadata_then_open_selected_line(self):
        before = {p: p.read_bytes() for p in (self.a, self.b)}
        async with self.app.run_test(size=(101, 38)) as pilot:
            await self.set_literal(pilot)
            with patch.object(Workspace, "source_line", side_effect=AssertionError("implicit line read")):
                await self.press(pilot, "find-importers")
                await self.wait_idle(pilot)
                self.assertIn("Sites 1–12 of 13", self.rendered("source-message"))
                review = self.app.query_one(SourceReview)
                self.assertEqual([r["column"] for r in review.candidates[:2]], [2, 5])
                self.assertTrue(all(set(row) == {"path", "line", "column", "sha256"}
                                    for row in review.candidates))
                await self.select_first(pilot)
                self.assertNotIn("PRIVATE_A", self.rendered("source-line"))
                await self.press(pilot, "next-source-sites")
                await self.wait_idle(pilot)
                self.assertIn("Sites 13–13 of 13", self.rendered("source-message"))
                self.assertEqual([(r["path"], r["column"]) for r in review.candidates], [("b.ts", 3)])
                self.assertTrue(self.widget("next-source-sites", Button).disabled)
                self.assertTrue(self.widget("open-import", Button).disabled)
                self.assertNotIn("PRIVATE_B", self.rendered("source-line"))
                await self.select_first(pilot)
            await self.press(pilot, "open-import")
            self.assertIn("PRIVATE_B", self.rendered("source-line"))
            await pilot.click("#--content-tab-task-tab")
            await pilot.pause()
            self.assertEqual(review.candidates, [])
            self.assertNotIn("PRIVATE_B", self.rendered("source-line"))
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(self.ledger.list(workspace=self.engine.workspace), [])
        print("Real Textual paged exact repeated literal sites, opened only the chosen pinned line, and cleared it on leaving Source")

    async def test_stale_scan_and_stale_selected_line_clear_prior_page(self):
        async with self.app.run_test(size=(96, 34)) as pilot:
            await self.set_literal(pilot)
            await self.press(pilot, "find-importers")
            await self.wait_idle(pilot)
            self.b.write_text("// x SECRET_NEW\n")
            await self.press(pilot, "next-source-sites")
            await self.wait_idle(pilot)
            self.assertIn("Source scan changed", self.rendered("source-message"))
            self.assertTrue(self.widget("open-import", Button).disabled)
            self.assertTrue(self.widget("next-source-sites", Button).disabled)
            self.assertEqual(self.app.query_one(SourceReview).candidates, [])
            await self.press(pilot, "find-importers")
            await self.wait_idle(pilot)
            await self.select_first(pilot)
            self.a.write_text("# x SECRET_CHANGED\n")
            await self.press(pilot, "open-import")
            self.assertIn("Source changed", self.rendered("source-message"))
            self.assertNotIn("SECRET_CHANGED", self.rendered("source-line"))
            self.assertTrue(self.widget("next-source-sites", Button).disabled)

    async def test_no_implicit_scan_and_filter_reports_partial(self):
        (self.root / "broken.py").write_bytes(b"\x00test")
        async with self.app.run_test(size=(96, 34)) as pilot:
            with patch("xenteck.tui.literal_source_matches", side_effect=AssertionError("implicit scan")) as scan:
                await self.set_literal(pilot)
                self.widget("source-language", Select).value = "python"
                await pilot.press("f5")
                self.app.refresh_views()
                await pilot.pause()
                scan.assert_not_called()
            await self.press(pilot, "find-importers")
            await self.wait_idle(pilot)
            self.assertIn("Sites 1–12 of 12 observed. Partial scan: unavailable input.", self.rendered("source-message"))
            self.assertTrue(self.widget("next-source-sites", Button).disabled)
            self.assertTrue(all(row["path"] == "a.py" for row in self.app.query_one(SourceReview).candidates))
            self.widget("import-directory", Input).value = ".."
            await self.press(pilot, "find-importers")
            await self.wait_idle(pilot)
            self.assertIn("confined workspace directory", self.rendered("source-message"))
            self.assertEqual(self.app.query_one(SourceReview).candidates, [])

    async def test_editing_away_and_back_discards_in_flight_page(self):
        started, release = Event(), Event()

        def scan(*args, **kwargs):
            result = matches(*args, **kwargs)
            started.set()
            if not release.wait(4):
                raise AssertionError("test did not release bounded scan")
            return result

        async with self.app.run_test(size=(96, 34)) as pilot:
            await self.set_literal(pilot)
            with patch("xenteck.tui.literal_source_matches", side_effect=scan) as mocked:
                try:
                    await self.press(pilot, "find-importers")
                    async with asyncio.timeout(4):
                        while not started.is_set():
                            await pilot.pause(0.02)
                    field = self.widget("import-module", Input)
                    field.value = "other query"
                    await pilot.pause()
                    field.value = " x "
                    await pilot.pause()
                finally:
                    release.set()
                await self.wait_idle(pilot)
                mocked.assert_called_once()
            self.assertEqual(self.app.query_one(SourceReview).candidates, [])
            self.assertIn("Find exact sites to search", self.rendered("source-message"))
            self.assertTrue(self.widget("next-source-sites", Button).disabled)
