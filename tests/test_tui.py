import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.cli import build_runtime, status
from xenteck.ledger import LIVE_REVIEW_SCOPE
from xenteck.workspace import Workspace

try:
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

    async def test_refresh_ignores_unmounting_dashboard(self):
        async with self.app.run_test(size=(80, 24)):
            await self.app.query_one("#tasks", Select).remove()
            self.app.refresh_views()

    def test_entrypoint_exposes_local_workspace_and_database(self):
        help_text = subprocess.check_output([sys.executable, "-m", "xenteck.tui", "--help"],
                                            env=os.environ, encoding="utf-8", timeout=12)
        self.assertIn("--workspace", help_text)
        self.assertIn("--postgres", help_text)
