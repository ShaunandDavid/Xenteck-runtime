"""Drive private saved-outcome search using Textual and real receipt files."""
from asyncio import to_thread
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.execution_receipt import ExecutionReceipt, search_receipts
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Select, Static, TabbedContent
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalReceiptSearch(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        path = self.root / "workspace"
        path.mkdir()
        self.workspace = Workspace(path)
        self.store = self.root / "receipts"
        self.store.mkdir(mode=0o700)
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, receipt_store=self.store)

    def create(self, name, second, state, snapshot="a"):
        with patch("xenteck.execution_receipt._now", return_value=f"2026-01-01T00:00:{second:02}+00:00"):
            receipt = ExecutionReceipt(self.store / name, self.workspace, snapshot * 64)
            receipt.bind("c" * 64, "d" * 64)
            receipt.observe("private output")
            if state is not None:
                receipt.finish(state)
        return receipt.run_id

    def files(self):
        return {p.relative_to(self.store): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in self.store.rglob("*") if p.is_file()}

    def text(self, suffix):
        return str(self.app.query_one(f"#receipt-search-{suffix}", Static).render())

    async def open(self, pilot, tab="receipt-search-tab"):
        self.app.query_one("#panels", TabbedContent).active = tab
        await pilot.pause()

    async def press(self, pilot, suffix, wait=True):
        button = self.app.query_one(f"#receipt-search-{suffix}", Button)
        self.assertFalse(button.disabled)
        button.focus()
        if button.has_class("-active"):
            await pilot.pause(button.active_effect_duration + 0.025)
        else:
            await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    async def test_explicit_keyboard_search_and_pagination_show_only_matching_metadata(self):
        runs = [self.create(f"match-{i:02}", i, "failed") for i in range(13)]
        self.create("wrong-snapshot", 44, "failed", snapshot="b")
        self.create("wrong-outcome", 45, "passed")
        (self.store / "corrupt").mkdir(mode=0o700)
        files = self.files()
        state = self.ledger.list()
        with patch("xenteck.receipt_panel.search_receipts", wraps=search_receipts) as search:
            async with self.app.run_test(size=(110, 34)) as pilot:
                await self.open(pilot)
                self.app.refresh_views()
                await pilot.press("f5")
                snapshot = self.app.query_one("#receipt-search-snapshot", Input)
                snapshot.value = "a" * 64
                self.app.query_one("#receipt-search-outcome", Select).value = "failed"
                await pilot.pause()
                search.assert_not_called()
                snapshot.focus()
                await pilot.press("enter")
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                self.assertIn("Showing 1–12 of 13", self.text("message"))
                self.assertIn("Unclassified in store: 1", self.text("message"))
                first = self.text("result")
                self.assertEqual(len(first.splitlines()), 12)
                self.assertTrue(first.startswith("match-12 • Failed (exit 1)"))
                for secret in ("wrong-snapshot", "wrong-outcome", "corrupt", "private output",
                               str(self.store), *runs, *("abcd"[i] * 64 for i in range(4))):
                    self.assertNotIn(secret, first)
                await self.press(pilot, "next")
                self.assertIn("Showing 13–13 of 13", self.text("message"))
                self.assertTrue(self.text("result").startswith("match-00"))
                self.assertTrue(self.app.query_one("#receipt-search-next", Button).disabled)
                self.assertEqual(search.call_count, 2)
                self.assertIsNotNone(search.call_args.kwargs["cursor"])
                self.assertEqual(search.call_args.kwargs["snapshot"], "a" * 64)
                self.assertEqual(search.call_args.kwargs["state"], "failed")
                await self.open(pilot, "task-tab")
                await self.open(pilot)
                self.assertEqual(self.text("result"), "")
                self.assertEqual(search.call_count, 2)
        self.assertEqual(files, self.files())
        self.assertEqual(state, self.ledger.list())
        print("Real Textual searched exact saved test outcomes without logs, Docker, replay, or writes")

    async def test_input_validation_and_unknown_never_matches_a_snapshot(self):
        self.create("incomplete", 1, None)
        (self.store / "unknown-record").mkdir(mode=0o700)
        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            field = self.app.query_one("#receipt-search-snapshot", Input)
            outcome = self.app.query_one("#receipt-search-outcome", Select)
            with patch("xenteck.receipt_panel.search_receipts", wraps=search_receipts) as search:
                field.value = "a" * 65
                await self.press(pilot, "start")
                self.assertIn("64 lowercase", self.text("message"))
                field.value = "a" * 64
                outcome.value = "unknown"
                await self.press(pilot, "start")
                self.assertIn("no verified snapshot", self.text("message"))
                search.assert_not_called()
                field.value = ""
                await self.press(pilot, "start")
                self.assertIn("unknown-record • Unknown", self.text("result"))
                self.assertNotIn("incomplete", self.text("result"))
                field.value = "b" * 64
                outcome.value = "passed"
                await self.press(pilot, "start")
                self.assertIn("No matching receipts", self.text("message"))
                self.assertEqual(self.text("result"), "")

    async def test_new_receipt_invalidates_next_page_until_operator_restarts(self):
        for i in range(13):
            self.create(f"saved-{i:02}", i, "passed")
        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            await self.press(pilot, "start")
            self.create("new-result", 39, "failed")
            await self.press(pilot, "next")
            self.assertIn("receipts changed", self.text("message"))
            self.assertEqual(self.text("result"), "")
            self.assertTrue(self.app.query_one("#receipt-search-next", Button).disabled)
            await self.press(pilot, "start")
            self.assertIn("Showing 1–12 of 14", self.text("message"))
            self.assertIn("new-result • Failed", self.text("result"))

    async def test_return_to_tab_after_inflight_read_never_renders_stale_result(self):
        self.create("stale-row", 0, "passed")
        started, release = Event(), Event()

        def hold(*args, **kwargs):
            result = search_receipts(*args, **kwargs)
            started.set()
            if not release.wait(6):
                raise RuntimeError("fixture timed out")
            return result

        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            with patch("xenteck.receipt_panel.search_receipts", side_effect=hold) as search:
                try:
                    await self.press(pilot, "start", wait=False)
                    self.assertTrue(await to_thread(started.wait, 5))
                    await self.open(pilot, "audit-tab")
                    await self.open(pilot)
                    self.assertEqual(self.text("result"), "")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(self.text("result"), "")
                self.assertNotIn("Reading", self.text("message"))
                search.assert_called_once()
            await self.press(pilot, "start")
            self.assertIn("stale-row", self.text("result"))

    async def test_rebound_workspace_refuses_before_search(self):
        original = self.workspace.root
        original.rename(self.root / "old-workspace")
        original.mkdir()
        with patch("xenteck.receipt_panel.search_receipts", wraps=search_receipts) as search:
            async with self.app.run_test(size=(110, 34)) as pilot:
                await self.open(pilot)
                await self.press(pilot, "start")
                self.assertIn("Search unavailable", self.text("message"))
                self.assertEqual(self.text("result"), "")
                search.assert_not_called()

    async def test_store_replaced_between_selection_and_open_never_reads_the_new_store(self):
        self.create("original-result", 1, "passed")

        def exchange(*args, **kwargs):
            self.store.rename(self.root / "old-store")
            self.store.mkdir(mode=0o700)
            self.create("new-store-result", 2, "passed")
            return search_receipts(*args, **kwargs)

        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            with patch("xenteck.receipt_panel.search_receipts", side_effect=exchange), \
                    patch("xenteck.execution_receipt._bound_record") as read:
                await self.press(pilot, "start")
                self.assertIn("Search unavailable", self.text("message"))
                self.assertEqual(self.text("result"), "")
                read.assert_not_called()
