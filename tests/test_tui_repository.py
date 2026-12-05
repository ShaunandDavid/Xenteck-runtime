"""Keyboard-operated repository review with an independent real Git witness."""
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
    from textual.widgets import Button, Input, Select, Static, TabbedContent
    from textual.widgets.select import InvalidSelectValueError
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
        async with asyncio.timeout(4):
            while control.has_class("-active"):
                await pilot.pause(0.02)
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
                self.assertFalse(self.app.query("#repo-file"))
                self.assertFalse(self.app.query("#repo-preview"))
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


    def enable_committed_text(self):
        self.app = Cockpit(self.ledger, self.engine, self.workspace, repository=self.repo,
                           show_repository_text=True)

    async def read_file_list(self, pilot):
        await self.action(pilot, "#repo-inspect")
        self.assertFalse(self.app.query_one("#repo-file", Select).disabled)
        self.assertTrue(self.app.query_one("#repo-preview", Button).disabled)

    async def test_committed_text_requires_distinct_keyboard_action_and_preserves_state(self):
        (self.work / "input.txt").write_text("[red] literal committed text [/red]\n")
        self.right = self.git.commit(self.work, ("input.txt",), "Commit markup fixture")
        (self.work / "input.txt").write_text("uncommitted sentinel")
        self.enable_committed_text()
        before = self.snapshot()
        ledger = (self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task))
        with patch.object(self.repo, "branch_file", wraps=self.repo.branch_file) as preview:
            async with self.app.run_test(size=(112, 38)) as pilot:
                await self.navigate(pilot)
                await self.action(pilot, "#repo-list")
                await self.select_pair(pilot)
                await self.read_file_list(pilot)
                picker = self.app.query_one("#repo-file", Select)
                with self.assertRaises(InvalidSelectValueError):
                    picker.value = ".env"
                await self.choose(pilot, "#repo-file", 1, "input.txt")
                self.app.refresh_views()
                preview.assert_not_awaited()
                self.assertEqual(self.text("#repo-preview-text"), "")
                await self.action(pilot, "#repo-preview")
                preview.assert_awaited_once_with("fixture", "review", self.left, self.right, "input.txt")
                self.assertIn("[red] literal committed text [/red]", self.text("#repo-preview-text"))
                self.assertNotIn("uncommitted sentinel", self.text("#repo-preview-text"))
                self.assertNotIn("configuration", self.text("#repo-preview-text"))
                self.assertIn("complete.", self.text("#repo-preview-status"))
                await pilot.press("f5")
                await pilot.pause()
                self.assertEqual(self.text("#repo-preview-text"), "")
                self.assertTrue(picker.disabled)
                preview.assert_awaited_once()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.ledger.list(), self.ledger.get(self.task), self.ledger.events(self.task)), ledger)
        print("Real Textual previewed only the explicit pinned committed file without changing checkout or tasks",
              flush=True)

    async def test_committed_text_discards_inflight_results_across_navigation(self):
        self.enable_committed_text()
        started, release = asyncio.Event(), asyncio.Event()
        real = self.repo.branch_file

        async def hold(*args):
            result = await real(*args)
            started.set()
            await release.wait()
            return result

        with patch.object(self.repo, "branch_file", side_effect=hold) as preview:
            async with self.app.run_test(size=(112, 38)) as pilot:
                await self.navigate(pilot)
                await self.action(pilot, "#repo-list")
                await self.select_pair(pilot)
                await self.read_file_list(pilot)
                await self.choose(pilot, "#repo-file", 1, "input.txt")
                await self.action(pilot, "#repo-preview", wait=False)
                try:
                    async with asyncio.timeout(5):
                        await started.wait()
                    await pilot.press("f2", *"/task", "enter")
                    await pilot.pause()
                    await self.navigate(pilot)
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(self.text("#repo-preview-text"), "")
                self.assertEqual(self.text("#repo-preview-status"), "")
                self.assertTrue(self.app.query_one("#repo-preview", Button).disabled)
                preview.assert_awaited_once()

    async def test_committed_text_marks_partial_output_and_refuses_unsupported_blob(self):
        (self.work / "a-binary").write_bytes(b"\0private")
        (self.work / "larger").write_text("".join(f"{i} " + "x" * 80 + "\n" for i in range(300)))
        self.right = self.git.commit(self.work, ("a-binary", "larger"), "Commit unsupported and long fixtures")
        self.enable_committed_text()
        async with self.app.run_test(size=(112, 38)) as pilot:
            await self.navigate(pilot)
            await self.action(pilot, "#repo-list")
            await self.select_pair(pilot)
            await self.read_file_list(pilot)
            await self.choose(pilot, "#repo-file", 3, "larger")
            await self.action(pilot, "#repo-preview")
            self.assertIn("truncated.", self.text("#repo-preview-status"))
            self.assertIn("+0 xxx", self.text("#repo-preview-text"))
            await self.choose(pilot, "#repo-file", 1, "a-binary")
            self.assertEqual(self.text("#repo-preview-text"), "")
            await self.action(pilot, "#repo-preview")
            self.assertEqual(self.text("#repo-preview-text"), "")
            self.assertEqual(self.text("#repo-preview-status"),
                             "Committed text unavailable. Inspect changed paths again.")

    def test_committed_text_opt_in_requires_metadata_view(self):
        with self.assertRaisesRegex(ValueError, "requires the Repository view"):
            Cockpit(self.ledger, self.engine, self.workspace, show_repository_text=True)
        result = subprocess.run(
            [sys.executable, "-m", "xenteck.tui", "--workspace", str(self.work),
             "--db", str(self.root / "must-not-create.sqlite"), "--show-repository-text"],
            capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("--show-repository-text requires --show-repository", result.stderr)
        self.assertFalse((self.root / "must-not-create.sqlite").exists())

    async def test_committed_text_refuses_replaced_git_directory_before_blob_read(self):
        self.enable_committed_text()
        async with self.app.run_test(size=(112, 38)) as pilot:
            await self.navigate(pilot)
            await self.action(pilot, "#repo-list")
            await self.select_pair(pilot)
            await self.read_file_list(pilot)
            await self.choose(pilot, "#repo-file", 1, "input.txt")
            original = self.root / "old-git"
            self.repo.gitdir.rename(original)
            shutil.copytree(original, self.repo.gitdir)
            with patch.object(self.repo, "branch_file", wraps=self.repo.branch_file) as preview:
                await self.action(pilot, "#repo-preview")
                preview.assert_not_awaited()
            self.assertEqual(self.text("#repo-preview-text"), "")
            self.assertEqual(self.text("#repo-preview-status"),
                             "Committed text unavailable. Inspect changed paths again.")
