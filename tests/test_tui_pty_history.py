"""Drive the opt-in local PTY fixture history through the real cockpit."""
import asyncio
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.pty_evidence import LifecycleEvidence, read_evidence
from xenteck.workspace import Workspace

try:
    from textual.widgets import Static, TabbedContent
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalPtyHistory(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.work = self.root / "workspace"
        self.work.mkdir()
        (self.work / "README.md").write_text("fixture")
        self.path = self.root / "saved"
        self.writer = LifecycleEvidence(self.path)
        self.workspace = Workspace(self.work)
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("private prompt", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, pty_history=self.path)

    def text(self, part):
        return str(self.app.query_one(f"#pty-history-{part}", Static).render())

    async def panel(self, pilot, name="/pty-history"):
        await pilot.press("f2", *name, "enter")
        await pilot.pause()

    async def inspect(self, pilot, *, wait=True):
        button = self.app.query_one("#pty-inspect")
        for _ in range(50):
            if not button.disabled and not button.has_class("-active"):
                break
            await asyncio.sleep(0.04)
        self.assertFalse(button.disabled or button.has_class("-active"))
        button.focus()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
            await pilot.pause()

    def snapshot(self):
        return [(p, p.read_bytes(), p.stat().st_mtime_ns) for directory in (self.path, self.work)
                for p in sorted(directory.iterdir())]

    async def test_explicit_keyboard_review_separates_partial_and_finished_without_process(self):
        states = ["created", "running", "exited", "not_listed"]
        self.writer.observed(states[0])
        before = self.snapshot()
        ledger = (self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task))
        with (patch("xenteck.pty_panel.read_evidence", wraps=read_evidence) as read,
              patch("subprocess.Popen", side_effect=AssertionError("unexpected child")),
              patch("socket.create_connection", side_effect=AssertionError("unexpected connection"))):
            async with self.app.run_test(size=(120, 35)) as pilot:
                await self.panel(pilot)
                self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "pty-history-tab")
                await pilot.press("f5")
                self.app.refresh_views()
                read.assert_not_called()
                await self.inspect(pilot)
                self.assertIn("Incomplete record", self.text("summary"))
                self.assertIn("created", self.text("summary"))
                self.assertEqual(self.snapshot(), before)
                for state in states[1:]:
                    self.writer.observed(state)
                self.writer.finish({"outcome": "state_preserved", "input_records": 2, "container_removed": True,
                                    "separate_client_states": states})
                saved = self.snapshot()
                await self.inspect(pilot)
                self.assertIn("created → running → exited → not_listed", self.text("summary"))
                self.assertIn("owner recorded a state-preserving run and cleanup", self.text("summary"))
                self.assertIn("No process was contacted", self.text("status"))
                self.assertNotIn(self.writer.run, self.text("summary"))
                self.assertNotIn(str(self.root), self.text("summary") + self.text("status"))
                self.assertEqual(self.snapshot(), saved)
                await pilot.press("f5")
                self.assertEqual(self.text("summary"), "")
                self.assertEqual(read.call_count, 2)
        self.assertEqual((self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task)), ledger)
        print("Real Textual reviewed saved Bash lifecycle history without contacting or controlling a process")

    async def test_replaced_directory_is_refused_before_reading_entries(self):
        async with self.app.run_test(size=(120, 35)) as pilot:
            await self.panel(pilot)
            self.path.rename(self.path.with_name("prior"))
            LifecycleEvidence(self.path)
            with patch("xenteck.pty_panel.read_evidence") as read:
                await self.inspect(pilot)
                read.assert_not_called()
            self.assertEqual(self.text("summary"), "")
            self.assertIn("unavailable, invalid, or changed", self.text("status"))

    async def test_absent_opt_in_and_invalid_private_record(self):
        app = Cockpit(self.ledger, self.engine, self.workspace)
        async with app.run_test(size=(120, 35)):
            self.assertFalse(app.query("#pty-history-tab"))
        (self.path / "00-begun.json").chmod(0o644)
        async with self.app.run_test(size=(120, 35)) as pilot:
            await self.panel(pilot)
            await self.inspect(pilot)
            self.assertEqual(self.text("summary"), "")
            self.assertIn("unavailable, invalid, or changed", self.text("status"))

    async def test_inflight_result_cleared_by_navigation(self):
        started, release = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            result = read_evidence(*args, **kwargs)
            started.set()
            if not release.wait(8):
                raise RuntimeError("test synchronization timeout")
            return result

        async with self.app.run_test(size=(120, 35)) as pilot:
            await self.panel(pilot)
            with patch("xenteck.pty_panel.read_evidence", side_effect=delayed):
                await self.inspect(pilot, wait=False)
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 4))
                    await self.panel(pilot, "/task")
                    self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "task-tab")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await self.panel(pilot)
                self.assertEqual(self.text("summary"), "")
