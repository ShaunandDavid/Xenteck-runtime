"""Explicit terminal comparison of real private receipt files."""
from asyncio import to_thread
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.execution_receipt import ExecutionReceipt, compare_receipts
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Select, Static
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalReceiptComparison(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "workspace"
        self.work.mkdir()
        self.store = self.root / "private-receipts"
        self.store.mkdir(mode=0o700)
        self.workspace = Workspace(self.work)
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("private task text", workspace=self.engine.workspace)
        self.before = self.make_receipt("before", 1, "passed")
        self.after = self.make_receipt("after", 2, "failed")
        self.make_receipt("pending", 3)
        (self.store / "damaged").mkdir(mode=0o700)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, receipt_store=self.store)

    def make_receipt(self, name, day, state=None):
        with patch("xenteck.execution_receipt._now", return_value=f"2026-01-0{day}T01:00:00+00:00"):
            receipt = ExecutionReceipt(self.store / name, self.workspace, "a" * 64)
            receipt.bind("b" * 64, "c" * 64)
            receipt.observe("private captured test output")
            if state:
                receipt.finish(state)
            return receipt

    def snapshot(self):
        return {str(path.relative_to(self.store)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.store.rglob("*") if path.is_file()}

    def text(self, selector):
        return str(self.app.query_one(selector, Static).render())

    async def open(self, pilot):
        await pilot.click("#--content-tab-receipt-tab")
        await pilot.pause()
        self.assertIn("Offline test receipts", self.text("#receipt-view"))

    async def choose(self, pilot, field, position, expected):
        dropdown = self.app.query_one(field, Select)
        dropdown.focus()
        await pilot.pause()
        await pilot.press("enter", "home", *(["down"] * position), "enter")
        await pilot.pause()
        self.assertEqual(dropdown.selection, expected)

    async def pick_outcomes(self, pilot):
        await self.choose(pilot, "#receipt-before", 3, "before")
        await self.choose(pilot, "#receipt-after", 2, "after")

    async def compare(self, pilot, *, wait=True):
        button = self.app.query_one("#receipt-compare", Button)
        self.assertFalse(button.disabled)
        button.focus()
        await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    async def test_explicit_keyboard_comparison_masks_private_fields_and_keeps_state(self):
        receipts = self.snapshot()
        tasks = (self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task))
        with patch("xenteck.receipt_panel.compare_receipts", wraps=compare_receipts) as compare:
            async with self.app.run_test(size=(110, 34)) as pilot:
                await self.open(pilot)
                self.assertTrue(self.app.query_one("#receipt-compare", Button).disabled)
                self.assertIsNone(self.app.query_one("#receipt-before", Select).selection)
                self.app.refresh_views()
                await pilot.press("f5")
                await self.pick_outcomes(pilot)
                compare.assert_not_called()
                await self.compare(pilot)
                compare.assert_called_once_with(self.store, "before", "after")
                result = self.text("#receipt-compare-result")
                for expected in ("Before: before", "Passed (exit 0)", "After: after", "Failed (exit 1)",
                                 "Same recorded snapshot", "Passed to failed", "does not explain the cause"):
                    self.assertIn(expected, result)
                for private in ("private captured", "private task", str(self.store), self.before.run_id,
                                self.after.run_id, "a" * 64, "b" * 64, "c" * 64):
                    self.assertNotIn(private, result)
                await pilot.press("f5")
                self.assertEqual(self.text("#receipt-compare-result"), "")
                self.assertTrue(self.app.query_one("#receipt-compare", Button).disabled)
                compare.assert_called_once()
        self.assertEqual(self.snapshot(), receipts)
        self.assertEqual((self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task)), tasks)
        print("Real Textual compared two offline test receipts without changing receipts or task state")

    async def test_incomplete_and_unknown_are_distinct_and_same_name_is_disabled(self):
        async with self.app.run_test(size=(104, 33)) as pilot:
            await self.open(pilot)
            await self.choose(pilot, "#receipt-before", 1, "pending")
            await self.choose(pilot, "#receipt-after", 1, "pending")
            self.assertTrue(self.app.query_one("#receipt-compare", Button).disabled)
            await self.choose(pilot, "#receipt-after", 4, "damaged")
            await self.compare(pilot)
            result = self.text("#receipt-compare-result")
            self.assertIn("Incomplete (no result saved)", result)
            self.assertIn("Unknown (missing, unreadable or invalid)", result)
            self.assertIn("Outcome: Not comparable", result)
            self.app.query_one("#receipt-after", Select).value = "before"
            await pilot.pause()
            self.assertEqual(self.text("#receipt-compare-result"), "")

    async def test_replaced_store_refuses_comparison_until_inventory_refresh(self):
        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            await self.pick_outcomes(pilot)
            previous = self.root / "previous-receipts"
            self.store.rename(previous)
            shutil.copytree(previous, self.store)
            with patch("xenteck.receipt_panel.compare_receipts", wraps=compare_receipts) as compare:
                await self.compare(pilot)
                compare.assert_not_called()
                self.assertIn("Comparison unavailable", self.text("#receipt-compare-message"))
                self.assertEqual(self.text("#receipt-compare-result"), "")
                self.assertTrue(self.app.query_one("#receipt-compare", Button).disabled)
                await pilot.press("f5")
                await self.pick_outcomes(pilot)
                await self.compare(pilot)
                compare.assert_called_once()

    async def test_refresh_and_reselection_discard_an_inflight_result(self):
        started, release = Event(), Event()

        def hold(*args):
            summary = compare_receipts(*args)
            started.set()
            if not release.wait(6):
                raise RuntimeError("fixture wait timed out")
            return summary

        async with self.app.run_test(size=(110, 34)) as pilot:
            await self.open(pilot)
            await self.pick_outcomes(pilot)
            with patch("xenteck.receipt_panel.compare_receipts", side_effect=hold) as compare:
                try:
                    await self.compare(pilot, wait=False)
                    self.assertTrue(await to_thread(started.wait, 5))
                    await pilot.press("f5")
                    await self.pick_outcomes(pilot)
                    self.assertEqual(self.text("#receipt-compare-result"), "")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                compare.assert_called_once()
                self.assertEqual(self.text("#receipt-compare-result"), "")
                self.assertFalse(self.app.query_one("#receipt-compare", Button).disabled)
