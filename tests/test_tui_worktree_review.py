"""Operator-only Textual window onto separate Git worktree comparison layers."""
import asyncio
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Static, TabbedContent
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None

GIT = shutil.which("git")


@unittest.skipUnless(Cockpit is not None and GIT, "requires Textual and trusted local Git")
class TerminalWorktreeReview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.git = FixtureGit(GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=work", self.work)
        self.path = self.work / "file.py"
        self.path.write_bytes(b"[red]committed[/red]\n")
        (self.work / "neighbor.txt").write_bytes(b"NEIGHBOR TEXT\n")
        (self.work / ".env").write_bytes(b"PRIVATE CONFIG TEXT\n")
        self.tip = self.git.commit(self.work, ("file.py", "neighbor.txt", ".env"), "base")
        self.path.write_bytes(b"staged private delta\n")
        self.git.call(self.work, "add", "--", "file.py")
        self.path.write_bytes(b"working private delta\r\n")
        self.workspace = Workspace(self.work)
        self.repository = Repository(self.workspace, GIT)
        self.db = self.root / "state.sqlite"
        self.ledger, self.engine = build_runtime(self.db, self.workspace)
        self.task = self.ledger.create("unrelated task", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace,
                           repository=self.repository, show_worktree_review=True)

    def snapshot(self):
        return {str(p.relative_to(self.work)): (p.stat().st_mtime_ns, p.read_bytes())
                for p in self.work.rglob("*") if p.is_file()}

    def text(self, selector):
        return str(self.app.query_one(selector, Static).render())

    async def tab(self, pilot):
        await pilot.press("f2", *"/worktree", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "worktree-tab")
        self.assertIs(self.app.focused, self.app.query_one("#worktree-path", Input))

    async def action(self, pilot, selector, *, wait=True):
        control = self.app.query_one(selector, Button)
        self.assertFalse(control.disabled)
        async with asyncio.timeout(4):
            while control.has_class("-active"):
                await pilot.pause(0.02)
        control.focus()
        await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    async def choose(self, pilot, name):
        self.app.query_one("#worktree-path", Input).value = name
        await pilot.pause()

    async def test_keyboard_separates_layers_without_git_or_task_changes(self):
        original = self.snapshot()
        task = self.ledger.get(self.task), self.ledger.events(self.task), self.ledger.list()
        with (patch.object(self.repository, "head_pin", wraps=self.repository.head_pin) as pin,
              patch.object(self.repository, "worktree_file", wraps=self.repository.worktree_file) as compare,
              patch.object(self.repository, "branches", side_effect=AssertionError("no branch enumeration"))):
            async with self.app.run_test(size=(110, 37)) as pilot:
                await self.tab(pilot)
                prompt = self.app.query_one("#prompt", Input)
                prompt.value = "Unsubmitted operator draft"
                await self.choose(pilot, "file.py")
                self.assertTrue(self.app.query_one("#worktree-compare", Button).disabled)
                await pilot.press("f5")
                pin.assert_not_called()
                compare.assert_not_called()
                await self.action(pilot, "#worktree-pin")
                pin.assert_awaited_once_with()
                compare.assert_not_called()
                self.assertIn(self.tip, self.text("#worktree-head"))
                await self.action(pilot, "#worktree-compare")
                compare.assert_awaited_once_with(self.tip, "file.py")
                staged = self.text("#worktree-staged")
                unstaged = self.text("#worktree-unstaged")
                self.assertIn("Staged (HEAD → index): modified", staged)
                self.assertIn("-[red]committed[/red]", staged)
                self.assertIn("+staged private delta", staged)
                self.assertNotIn("working private delta", staged)
                self.assertIn("+working private delta␍", unstaged)
                self.assertNotIn("NEIGHBOR TEXT", staged + unstaged)
                self.assertNotIn("PRIVATE CONFIG TEXT", staged + unstaged)
                self.assertEqual(prompt.value, "Unsubmitted operator draft")
                self.assertEqual(task, (self.ledger.get(self.task), self.ledger.events(self.task), self.ledger.list()))
                self.assertEqual(self.snapshot(), original)
                await pilot.press("f5")
                self.assertNotIn("private delta", self.text("#worktree-unstaged"))
                self.assertTrue(self.app.query_one("#worktree-compare", Button).disabled)
                pin.assert_awaited_once_with()
                compare.assert_awaited_once_with(self.tip, "file.py")
        print("Real Textual showed separate staged and unstaged text for one pinned path without changing Git or tasks",
              flush=True)

    async def test_tab_and_path_changes_discard_late_text(self):
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.repository.worktree_file

        async def compare(pin, path):
            result = await original(pin, path)
            entered.set()
            await release.wait()
            return result

        with patch.object(self.repository, "worktree_file", side_effect=compare):
            async with self.app.run_test(size=(110, 37)) as pilot:
                await self.tab(pilot)
                for action in ("path", "tab", "slash"):
                    entered.clear()
                    release.clear()
                    await self.choose(pilot, "file.py")
                    await self.action(pilot, "#worktree-pin")
                    await self.action(pilot, "#worktree-compare", wait=False)
                    try:
                        await asyncio.wait_for(entered.wait(), timeout=4)
                        if action == "path":
                            await self.choose(pilot, "neighbor.txt")
                        elif action == "tab":
                            tabs = self.app.query_one("#panels", TabbedContent)
                            tabs.active = "task-tab"
                            await pilot.pause()
                            tabs.active = "worktree-tab"
                            await pilot.pause()
                        else:
                            await pilot.press("f2", "escape")
                            await pilot.pause()
                    finally:
                        release.set()
                    await self.app.workers.wait_for_complete()
                    await pilot.pause()
                    self.assertNotIn("private delta", self.text("#worktree-staged"))
                    self.assertNotIn("private delta", self.text("#worktree-unstaged"))

    async def test_stale_pin_and_protected_path_do_not_render(self):
        async with self.app.run_test(size=(110, 37)) as pilot:
            await self.tab(pilot)
            await self.action(pilot, "#worktree-pin")
            await self.choose(pilot, ".env")
            self.assertTrue(self.app.query_one("#worktree-compare", Button).disabled)
            await self.choose(pilot, "file.py")
            self.git.call(self.work, "commit", "--quiet", "-m", "advanced HEAD")
            await self.action(pilot, "#worktree-compare")
            self.assertIn("Review unavailable", self.text("#worktree-message"))
            self.assertNotIn("private delta", self.text("#worktree-staged"))
            self.assertTrue(self.app.query_one("#worktree-compare", Button).disabled)

    async def test_committed_flag_does_not_enable_worktree_and_cli_requires_repo(self):
        no_worktree = Cockpit(self.ledger, self.engine, self.workspace,
                              repository=self.repository, show_repository_text=True)
        async with no_worktree.run_test() as pilot:
            await pilot.pause()
            self.assertFalse(no_worktree.query("#worktree-tab"))
        result = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-B", "-m", "xenteck.tui", "--db", str(self.db),
                             "--workspace", str(self.work), "--show-worktree-review"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires --show-repository", result.stderr)
