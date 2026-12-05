"""Keyboard-operated repository review with an independent real Git witness."""
import asyncio
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository
from xenteck.workspace import Workspace

try:
    from textual.widgets import Button, Input, Select, Static, TabbedContent
    from xenteck.repository_panel import RepositoryPanel
    from xenteck.tui import Cockpit, SlashCommands
except ImportError:
    Cockpit = None


_GIT = shutil.which("git")


@unittest.skipUnless(Cockpit is not None and _GIT, "requires Textual and trusted Git")
class TerminalRepository(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", self.work)
        (self.work / "input.txt").write_text("private baseline input")
        (self.work / ".env").write_text("private baseline configuration")
        self.left = self.git.commit(self.work, ("input.txt", ".env"), "Fixture base")
        self.git.call(self.work, "switch", "--quiet", "-c", "review")
        (self.work / "input.txt").write_text("private changed input")
        (self.work / ".env").write_text("private changed configuration")
        self.right = self.git.commit(self.work, ("input.txt", ".env"), "Fixture change")
        self.workspace = Workspace(self.work)
        self.repo = Repository(self.workspace, _GIT)
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("private task prompt", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, repository=self.repo)

    def snapshot(self):
        return {str(path.relative_to(self.work)): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.work.rglob("*") if path.is_file()}

    def text(self, selector):
        return str(self.app.query_one(selector, Static).render())

    async def navigate(self, pilot):
        await pilot.press("f2", *"/repo", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "repository-tab")
        self.assertIs(self.app.focused, self.app.query_one(RepositoryPanel))

    async def action(self, pilot, selector, *, wait=True):
        control = self.app.query_one(selector, Button)
        self.assertFalse(control.disabled)
        control.focus()
        await pilot.pause()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
        await pilot.pause()

    async def choose(self, pilot, selector, position, expected):
        control = self.app.query_one(selector, Select)
        control.focus()
        await pilot.pause()
        await pilot.press("enter", "home", *(["down"] * position), "enter")
        await pilot.pause()
        self.assertEqual(control.selection, expected)

    async def select_pair(self, pilot):
        await self.choose(pilot, "#repo-left", 1, "fixture")
        await self.choose(pilot, "#repo-right", 2, "review")

    async def test_keyboard_review_is_explicit_and_does_not_change_git_or_tasks(self):
        before = self.snapshot()
        ledger = (self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task))
        with (patch.object(self.repo, "branches", wraps=self.repo.branches) as observe,
              patch.object(self.repo, "changed_paths", wraps=self.repo.changed_paths) as inspect):
            async with self.app.run_test(size=(104, 34)) as pilot:
                draft = self.app.query_one("#prompt", Input)
                draft.value = "Unsubmitted operator draft"
                await self.navigate(pilot)
                await pilot.press("f5")
                self.app.refresh_views()
                observe.assert_not_awaited()
                inspect.assert_not_awaited()
                await self.action(pilot, "#repo-list")
                observe.assert_awaited_once()
                self.assertIn("HEAD: attached", self.text("#repo-branches"))
                self.assertIn(self.left, self.text("#repo-branches"))
                self.assertIn(self.right, self.text("#repo-branches"))
                self.assertIsNone(self.app.query_one("#repo-left", Select).selection)
                self.assertIsNone(self.app.query_one("#repo-right", Select).selection)
                self.assertTrue(self.app.query_one("#repo-inspect", Button).disabled)
                await self.select_pair(pilot)
                observe.assert_awaited_once()
                inspect.assert_not_awaited()
                await self.action(pilot, "#repo-inspect")
                inspect.assert_awaited_once_with("fixture", "review", self.left, self.right)
                self.assertIn("modified: input.txt", self.text("#repo-paths"))
                self.assertIn("1 protected or unrepresentable path", self.text("#repo-paths"))
                for sensitive in (".env", "private", str(self.work)):
                    self.assertNotIn(sensitive, self.text("#repo-paths"))
                self.app.query_one("#repo-right", Select).value = "fixture"
                await pilot.pause()
                self.assertEqual(self.text("#repo-paths"), "")
                inspect.assert_awaited_once()
                self.assertEqual(draft.value, "Unsubmitted operator draft")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task)), ledger)
        print("Real Textual repository review required explicit Git reads and preserved checkout and task state")

    async def test_moved_ref_and_replaced_git_directory_invalidate_inventory(self):
        async with self.app.run_test(size=(104, 34)) as pilot:
            await self.navigate(pilot)
            await self.action(pilot, "#repo-list")
            await self.select_pair(pilot)
            self.git.call(self.work, "update-ref", "refs/heads/fixture", self.right, self.left)
            await self.action(pilot, "#repo-inspect")
            self.assertEqual(self.text("#repo-branches"), "")
            self.assertIn("List branches again", self.text("#repo-message"))
            self.assertNotIn(self.left, self.text("#repo-message"))
            await pilot.pause(0.25)
            await self.action(pilot, "#repo-list")
            self.assertIsNone(self.app.query_one("#repo-left", Select).selection)
            await self.select_pair(pilot)
            # Same refs and objects, different Git-directory identity.
            original = self.root / "previous-git"
            self.repo.gitdir.rename(original)
            shutil.copytree(original, self.repo.gitdir)
            with patch.object(self.repo, "changed_paths", wraps=self.repo.changed_paths) as inspect:
                await self.action(pilot, "#repo-inspect")
                inspect.assert_not_awaited()
            self.assertEqual(self.text("#repo-selection"), "")
            self.assertEqual(self.text("#repo-branches"), "")
            self.assertTrue(self.app.query_one("#repo-inspect", Button).disabled)

    async def test_selection_changes_while_reading_discard_old_results(self):
        started, release = asyncio.Event(), asyncio.Event()
        real = self.repo.changed_paths

        async def hold(*pair):
            value = await real(*pair)
            started.set()
            await release.wait()
            return value

        async with self.app.run_test(size=(104, 34)) as pilot:
            await self.navigate(pilot)
            await self.action(pilot, "#repo-list")
            await self.select_pair(pilot)
            with patch.object(self.repo, "changed_paths", side_effect=hold) as inspect:
                await self.action(pilot, "#repo-inspect", wait=False)
                async with asyncio.timeout(5):
                    await started.wait()
                right = self.app.query_one("#repo-right", Select)
                right.value = "fixture"
                await pilot.pause()
                right.value = "review"
                await pilot.pause()
                release.set()
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                inspect.assert_awaited_once()
                self.assertEqual(self.text("#repo-paths"), "")
                self.assertIn("Selections changed", self.text("#repo-message"))
                self.assertFalse(self.app.query_one("#repo-inspect", Button).disabled)

    async def test_repository_pane_is_opt_in_and_cannot_bind_another_checkout(self):
        app = Cockpit(self.ledger, self.engine, self.workspace)
        async with app.run_test(size=(96, 31)) as pilot:
            self.assertFalse(app.query("#repository-tab"))
            await pilot.press("f2", *"/repo", "enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, SlashCommands)
            self.assertIn("--show-repository",
                          str(app.screen.query_one("#command-guide", Static).render()))
        other = self.root / "not-this-checkout"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "original cockpit workspace"):
            Cockpit(self.ledger, self.engine, self.workspace,
                    repository=Repository(Workspace(other), _GIT))
