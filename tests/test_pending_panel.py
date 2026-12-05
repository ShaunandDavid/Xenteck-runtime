import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.ledger import LIVE_REVIEW_SCOPE
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Static
    from xenteck.pending_panel import pending_observer
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class PendingPanel(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        (self.root / "workspace").mkdir()
        self.workspace = Workspace(self.root / "workspace")
        self.db = self.root / "operator.sqlite"
        self.ledger, self.engine = build_runtime(self.db, self.workspace)
        self.db.chmod(0o600)

    def app(self, observe=None):
        return Cockpit(self.ledger, self.engine, self.workspace, observe_pending=observe)

    def seeded(self, workspace=None, approvals=1):
        key = self.ledger.create("PRIVATE_NOTICE_PROPOSAL", workspace=workspace or self.workspace.identity(),
                                 scopes=() if approvals == 0 else ("files:write", LIVE_REVIEW_SCOPE))
        for target in ("PLANNING", "RUNNING"):
            self.ledger.change(self.ledger.get(key), target=target)
        self.ledger.change(self.ledger.get(key), target="WAITING_APPROVAL",
                           records=(("tool_pending", {"operation": "a" * 64, "name": "file.write",
                                                       "arguments": {"path": "PRIVATE_SOURCE_LOCATOR"}}),),
                           prepare_approval="a" * 64 if approvals else None)
        if approvals > 1:
            self.ledger.change(self.ledger.get(key), prepare_approval="b" * 64)
        return key

    async def idle(self, app, pilot):
        async with asyncio.timeout(5):
            while app.query_one("#pending-inspect", Button).disabled:
                await pilot.pause(0.02)

    async def test_terminal_pending_panel_is_absent_without_opt_in(self):
        app = self.app()
        async with app.run_test(size=(100, 34)) as pilot:
            await pilot.press("f5")
            self.assertFalse(app.query("#pending-tab"))

    async def test_terminal_pending_panel_inspects_real_workspace_only_on_click(self):
        item = self.seeded()
        crossed = self.seeded(workspace=self.workspace.identity() + ":other")
        real = pending_observer(self.workspace, db_path=self.db)
        calls = []
        def read(task):
            calls.append(task)
            return real(task)
        app = self.app(read)
        before = self.ledger.events(item)
        async with app.run_test(size=(108, 36)) as pilot:
            await pilot.click("#--content-tab-pending-tab")
            await pilot.press("f5")
            app.refresh_views()
            await pilot.pause()
            self.assertEqual(calls, [])
            self.assertEqual(str(app.query_one("#pending-details", Static).render()), "")
            await pilot.click("#pending-inspect")
            await self.idle(app, pilot)
            details = str(app.query_one("#pending-details", Static).render())
            self.assertEqual(calls, [""])
            self.assertIn(item, details)
            self.assertIn("fresh review required", details)
            self.assertIn("cannot approve or resume", details)
            for private in (crossed, "PRIVATE_NOTICE_PROPOSAL", "PRIVATE_SOURCE_LOCATOR", "a" * 64, str(self.db)):
                self.assertNotIn(private, details)
            self.assertEqual([button.id for button in app.query_one("#pending-tab").query(Button)], ["pending-inspect"])
        self.assertEqual(self.ledger.events(item), before)
        self.assertEqual(self.ledger.decision(item, "a" * 64), "pending")

    async def test_terminal_pending_panel_separates_partial_ambiguity_empty_and_unavailable(self):
        item = self.seeded(approvals=2)
        for _ in range(20):
            self.seeded(approvals=0)
        real = pending_observer(self.workspace, db_path=self.db)
        def read(task):
            if task == "f" * 32:
                raise ValueError("PRIVATE_BACKEND_ERROR")
            return real(task)
        app = self.app(read)
        async with app.run_test(size=(110, 36)) as pilot:
            await pilot.click("#--content-tab-pending-tab")
            await pilot.click("#pending-inspect")
            await self.idle(app, pilot)
            details = app.query_one("#pending-details", Static)
            message = app.query_one("#pending-message", Static)
            self.assertIn(item, str(details.render()))
            self.assertIn("Multiple live rows", str(details.render()))
            self.assertIn("Partial list", str(details.render()))
            field = app.query_one("#pending-task-id", Input)
            field.value = "0" * 32
            await pilot.pause()
            await pilot.click("#pending-inspect")
            await self.idle(app, pilot)
            self.assertIn("No matching waiting tasks", str(details.render()))
            field.value = "f" * 32
            await pilot.pause()
            await pilot.click("#pending-inspect")
            await self.idle(app, pilot)
            self.assertEqual(str(details.render()), "")
            self.assertIn("unavailable", str(message.render()))
            self.assertNotIn("PRIVATE_BACKEND_ERROR", str(message.render()))

    async def test_terminal_pending_panel_discards_previous_selection_during_delayed_read(self):
        old, new = self.seeded(), self.seeded()
        real = pending_observer(self.workspace, db_path=self.db)
        started, release = Event(), Event()
        self.addCleanup(release.set)

        def read(task):
            if task == old:
                data = real(task)
                started.set()
                if not release.wait(4):
                    raise ValueError("fixture worker did not release")
                return data
            return real(task)

        app = self.app(read)
        async with app.run_test(size=(108, 36)) as pilot:
            await pilot.click("#--content-tab-pending-tab")
            field = app.query_one("#pending-task-id", Input)
            field.value = old
            await pilot.pause()
            await pilot.click("#pending-inspect")
            try:
                async with asyncio.timeout(3):
                    while not started.is_set():
                        await pilot.pause(0.02)
                field.value = new
                await pilot.pause()
            finally:
                release.set()
            await self.idle(app, pilot)
            details = app.query_one("#pending-details", Static)
            self.assertEqual(str(details.render()), "")
            await pilot.click("#pending-inspect")
            await self.idle(app, pilot)
            self.assertIn(new, str(details.render()))
            self.assertNotIn(old, str(details.render()))

    async def test_terminal_pending_binding_refuses_replaced_store_without_query(self):
        real = pending_observer(self.workspace, db_path=self.db)
        self.db.rename(self.root / "previous.sqlite")
        self.db.write_text("synthetic wrong store")
        self.db.chmod(0o600)
        with patch("xenteck.pending_panel.observe") as query:
            with self.assertRaisesRegex(ValueError, "changed"):
                real("")
            query.assert_not_called()

    async def test_terminal_pending_opt_in_refuses_missing_sqlite_without_creation(self):
        missing = self.root / "not-created.sqlite"
        result = subprocess.run(
            [sys.executable, "-m", "xenteck.tui", "--workspace", str(self.workspace.root),
             "--db", str(missing), "--show-pending-review"], capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("existing private SQLite store", result.stderr)
        self.assertFalse(missing.exists())
