import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import PropertyMock, patch

from xenteck.cli import build_runtime, status
from xenteck.execution_receipt import ExecutionReceipt
from xenteck.ledger import LIVE_REVIEW_SCOPE
from xenteck.workspace import Workspace

try:
    from textual.app import ScreenStackError
    from textual.widgets import Button, Checkbox, Input, Select, Static
    from xenteck.tui import ApprovalScreen, Cockpit
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class TerminalCockpit(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.root = root / "work"
        self.root.mkdir()
        (self.root / "input.txt").write_text("fixture input")
        self.workspace = Workspace(self.root)
        self.db = root / "private.sqlite"
        self.ledger, self.engine = build_runtime(self.db, self.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace)

    async def wait_state(self, state):
        async with asyncio.timeout(4):
            while not self.app.selected or self.ledger.get(self.app.selected)["state"] != state:
                await asyncio.sleep(0.02)

    async def test_terminal_start_exact_approval_audit_and_resume(self):
        async with self.app.run_test(size=(100, 32)) as pilot:
            # Use the running terminal application's widgets, not a fake ledger or fake UI.
            await pilot.click("#prompt")
            await pilot.press(*list("inspect"))
            await pilot.click("#writes")
            await pilot.click("#start")
            await self.wait_state("WAITING_APPROVAL")
            await pilot.pause()
            self.assertFalse((self.root / "result.txt").exists())
            await pilot.click("#review")
            await pilot.pause()
            self.assertIsInstance(self.app.screen, ApprovalScreen)
            proposal = self.app.screen.query_one("#exact-proposal", Static).render()
            self.assertIn("result.txt", str(proposal))
            self.assertIn(status(self.ledger, self.app.selected)["approval"]["operation"], str(proposal))
            await pilot.click("#allow")
            await pilot.pause()
            self.assertFalse((self.root / "result.txt").exists())
            await pilot.click("#run")
            await self.wait_state("COMPLETE")
            await pilot.pause()
            self.assertEqual((self.root / "result.txt").read_text(), "fixture complete\n")
            await pilot.click("#--content-tab-audit-tab")
            await pilot.pause()
            content = self.app.query_one("#audit", Static).render()
            self.assertIn("terminal:uid:", str(content))
            self.assertIn("tool_result", str(content))

    async def test_terminal_queue_cancel_scope_and_protected_local_allow(self):
        other = self.ledger.create("visible to a different workspace only", workspace="different")
        async with self.app.run_test(size=(80, 24)) as pilot:
            self.app.query_one("#prompt", Input).value = "Queue the fixture"
            await pilot.click("#queue")
            await self.wait_state("NEW")
            queued = self.app.selected
            self.assertNotEqual(queued, other)
            self.assertNotIn(other, [key for _, key in self.app._task_options])
            await pilot.click("#--content-tab-queue-tab")
            await pilot.pause()
            self.assertIn(queued, str(self.app.query_one("#queue-view", Static).render()),
                          (self.app.state.jobs(self.engine.workspace), str(self.app.query_one("#feedback", Static).render())))
            await pilot.click("#cancel")
            await self.wait_state("CANCELLED")

            protected = self.ledger.create("explicitly protected", scopes=("files:read", "files:write", LIVE_REVIEW_SCOPE),
                                           workspace=self.engine.workspace)
            self.app.refresh_views()
            self.app.query_one("#tasks", Select).value = protected
            await pilot.pause()
            await pilot.click("#run")
            await self.wait_state("WAITING_APPROVAL")
            await pilot.pause()
            await pilot.click("#review")
            await pilot.pause()
            self.assertTrue(self.app.screen.query_one("#allow", Button).disabled)
            await pilot.click("#deny")
            await pilot.pause()
            self.assertEqual(self.ledger.get(protected)["state"], "WAITING_APPROVAL")
            self.assertFalse((self.root / "result.txt").exists())

    async def test_modal_stale_approval_cannot_mutate_and_escape_backs_out(self):
        task = self.ledger.create("test stale review", scopes=("files:read", "files:write"),
                                  workspace=self.engine.workspace)
        await self.engine.run(task)
        async with self.app.run_test(size=(88, 30)) as pilot:
            await pilot.click("#review")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            self.assertIsNotNone(status(self.ledger, task).get("approval"))
            await pilot.click("#review")
            await pilot.pause()
            self.ledger.cancel(task)
            await pilot.click("#allow")
            await pilot.pause()
            self.assertEqual(self.ledger.get(task)["state"], "CANCELLED")
            self.assertFalse((self.root / "result.txt").exists())
            self.assertIn("not recorded", str(self.app.query_one("#feedback", Static).render()))

    def test_refresh_ignores_empty_screen_stack_before_ui_or_ledger_access(self):
        with self.assertRaises(ScreenStackError):
            _ = self.app.screen  # Real Textual state before mount or after unmount.
        with (
            patch.object(self.app, "query") as query,
            patch.object(self.ledger, "list") as list_tasks,
            patch.object(self.app.state, "jobs") as jobs,
        ):
            self.app.refresh_views()
        query.assert_not_called()
        list_tasks.assert_not_called()
        jobs.assert_not_called()

    def test_refresh_does_not_swallow_an_unrelated_screen_error(self):
        with patch.object(Cockpit, "screen", new_callable=PropertyMock,
                          side_effect=RuntimeError("unrelated failure")):
            with self.assertRaisesRegex(RuntimeError, "unrelated failure"):
                self.app.refresh_views()

    async def test_refresh_ignores_unmounting_dashboard(self):
        async with self.app.run_test(size=(80, 24)):
            await self.app.query_one("#tasks", Select).remove()
            self.app.refresh_views()

    async def test_receipt_tab_is_opt_in_and_never_polled_automatically(self):
        with patch("xenteck.tui.review_receipts", side_effect=AssertionError("unexpected store read")):
            async with self.app.run_test(size=(92, 28)) as pilot:
                await pilot.press("f5")
                self.assertFalse(self.app.query("#receipt-tab"))
                self.assertFalse(self.app.query("#receipt-view"))

    async def test_receipt_tab_displays_local_outcomes_and_refreshes_only_on_request(self):
        store = self.db.parent / "test-receipts"
        store.mkdir(mode=0o700)
        passing = ExecutionReceipt(store / "pricing-pass", self.workspace, "a" * 64)
        passing.observe("PRIVATE fixture transcript")
        passing.finish("passed")
        pending = ExecutionReceipt(store / "billing-pending", self.workspace, "b" * 64)
        (store / "damaged").mkdir(mode=0o700)
        app = Cockpit(self.ledger, self.engine, self.workspace, receipt_store=store)
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.click("#--content-tab-receipt-tab")
            await pilot.pause()
            view = app.query_one("#receipt-view", Static)
            before = str(view.render())
            for text in ("passed", "pricing-pass", "exit 0", "billing-pending", "incomplete", "unknown",
                         "damaged", "Neither state proves"):
                self.assertIn(text, before)
            self.assertNotIn("PRIVATE", before)
            self.assertNotIn("a" * 64, before)
            self.assertFalse(app.query("#receipt-view Button"))
            pending.finish("cancelled")
            app.refresh_views()  # Same method used by the ordinary one-second refresh.
            self.assertEqual(str(view.render()), before)
            await pilot.press("f5")
            after = str(view.render())
            self.assertIn("cancelled", after)
            self.assertIn("exit 130", after)
            self.assertNotEqual(before, after)

    async def test_receipt_tab_rejects_public_and_in_workspace_stores(self):
        public = self.db.parent / "public"
        public.mkdir()
        public.chmod(0o755)
        internal = self.root / "receipts"
        internal.mkdir(mode=0o700)
        outside = self.db.parent / "outside"
        outside.mkdir(mode=0o700)
        alias = self.db.parent / "alias"
        alias.symlink_to(outside, target_is_directory=True)
        for store in (public, internal, alias, self.db.parent):
            with self.subTest(store=store.name):
                app = Cockpit(self.ledger, self.engine, self.workspace, receipt_store=store)
                async with app.run_test(size=(100, 30)) as pilot:
                    await pilot.click("#--content-tab-receipt-tab")
                    await pilot.pause()
                    message = str(app.query_one("#receipt-view", Static).render())
                    self.assertIn("Receipt store unavailable", message)
                    self.assertNotIn(str(store), message)

    def test_entrypoint_exposes_local_workspace_and_database(self):
        help_text = subprocess.check_output([sys.executable, "-m", "xenteck.tui", "--help"],
                                            env=os.environ, encoding="utf-8", timeout=12)
        self.assertIn("--workspace", help_text)
        self.assertIn("--postgres", help_text)
        self.assertIn("--receipt-store", help_text)
