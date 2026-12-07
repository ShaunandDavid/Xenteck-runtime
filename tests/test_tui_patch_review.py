"""Private Git patch metadata and one-path pages require explicit operator actions."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_repository import GIT, git, initialize
from xenteck.cli import build_runtime
from xenteck.patch_import import import_patch
from xenteck.repository import Repository
from xenteck.workspace import Workspace

try:
    from textual import events
    from textual.widgets import Select, Static, TabbedContent
    from xenteck import review_view
    from xenteck.tui import Cockpit, ReviewSelection, main
except ImportError:
    Cockpit = None


@unittest.skipUnless(GIT and Cockpit is not None, "requires local Git and optional Textual")
class TerminalPatchReview(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        source = self.root / "source"
        source.mkdir()
        self.a = source / "a.txt"
        self.b = source / "b.txt"
        self.a.write_text("old a\n")
        self.b.write_text("old b\n")
        initialize(source)
        self.head = git(source, "rev-parse", "HEAD").strip().decode()
        self.a.write_text("FIRST [bold] \x1b \u202e\n" + "data " * 100 + "SECOND_PAGE\n")
        self.b.write_text("PRIVATE_OTHER_DIFF\n")
        raw = git(source, "diff", "--no-ext-diff", "--no-color", "--full-index", "--", "a.txt", "b.txt")
        self.a.write_text("old a\n")
        self.b.write_text("old b\n")
        candidate = self.root / "patch.diff"
        candidate.write_bytes(raw)
        candidate.chmod(0o600)
        self.bundle = self.root / "review.json"
        self.workspace = Workspace(source)
        self.repo = Repository(self.workspace, GIT)
        result = await import_patch(self.repo, candidate, self.bundle, self.head, sha256(raw).hexdigest(),
                                    ["a.txt", "b.txt"])
        self.selection = ReviewSelection(str(self.bundle), result["bundle_sha256"])
        self.ledger, self.engine = build_runtime(self.root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("unchanged task", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, repository=self.repo, patch_review=self.selection)
        self.index = (source / ".git/index").read_bytes()

    def text(self, area="text"):
        return str(self.app.query_one("#patch-"+area, Static).render())

    async def open(self, pilot):
        await pilot.press("f2", *"/patch-review", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one(TabbedContent).active, "patch-tab")

    async def act(self, pilot, label, *, wait=True):
        control = self.app.query_one("#patch-"+label)
        for _ in range(30):
            if not control.has_class("-active"):
                break
            await asyncio.sleep(0.04)
        control.focus()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
            await pilot.pause()

    async def select(self, pilot, path):
        control = self.app.query_one("#patch-file", Select)
        control.focus()
        control.value = path
        await pilot.pause()

    async def test_explicit_metadata_and_escaped_pages_keep_original_git_and_tasks_unchanged(self):
        before = self.ledger.events(self.task), self.bundle.read_bytes()
        with patch("xenteck.review_view.inspect", wraps=review_view.inspect) as observe:
            async with self.app.run_test(size=(102, 30)) as pilot:
                await self.open(pilot)
                self.app.refresh_views()
                observe.assert_not_called()
                await self.act(pilot, "verify")
                self.assertIn("Verified 2 changed files", self.text("status"))
                self.assertEqual(self.text(), "")
                await self.select(pilot, "a.txt")
                self.assertEqual(observe.call_count, 1)
                await self.act(pilot, "first")
                self.assertIn("FIRST [bold]", self.text())
                self.assertIn(r"\u001b", self.text())
                self.assertIn(r"\u202e", self.text())
                self.assertNotIn("SECOND_PAGE", self.text())
                self.assertNotIn("PRIVATE_OTHER_DIFF", self.text())
                await self.act(pilot, "next")
                self.assertIn("SECOND_PAGE", self.text())
                await self.act(pilot, "prev")
                self.assertIn("FIRST [bold]", self.text())
                await self.select(pilot, "b.txt")
                self.assertEqual(self.text(), "")
                await self.act(pilot, "first")
                self.assertIn("PRIVATE_OTHER_DIFF", self.text())
                self.assertNotIn("FIRST", self.text())
                self.app.post_message(events.AppBlur())
                await pilot.pause()
                self.assertEqual(self.text(), "")
                self.assertEqual(observe.call_count, 5)
        self.assertEqual((self.ledger.events(self.task), self.bundle.read_bytes()), before)
        self.assertEqual(git(self.repo.root, "rev-parse", "HEAD").strip().decode(), self.head)
        self.assertEqual((self.repo.root / ".git/index").read_bytes(), self.index)
        self.assertEqual(self.a.read_text(), "old a\n")
        self.assertEqual(self.b.read_text(), "old b\n")
        print("Real Textual opened only explicitly selected pages of an exact Git patch review without changing Git or tasks")

    async def test_changed_bundle_and_clean_baseline_refuse_to_reveal_stale_text(self):
        async with self.app.run_test(size=(102, 30)) as pilot:
            await self.open(pilot)
            await self.act(pilot, "verify")
            await self.select(pilot, "a.txt")
            await self.act(pilot, "first")
            raw = self.bundle.read_bytes()
            self.bundle.write_bytes(raw + b" ")
            await self.act(pilot, "next")
            self.assertEqual(self.text(), "")
            self.assertIn("unavailable or changed", self.text("status"))
            self.bundle.write_bytes(raw)
            await self.act(pilot, "verify")
            await self.select(pilot, "a.txt")
            self.b.write_text("drift in another selected file\n")
            await self.act(pilot, "first")
            self.assertEqual(self.text(), "")
            self.assertIn("unavailable or changed", self.text("status"))

    async def test_delayed_page_cannot_restore_review_after_reload(self):
        ready, unblock = asyncio.Event(), asyncio.Event()
        original = review_view.inspect

        async def slow(*args, **kw):
            result = await original(*args, **kw)
            ready.set()
            await unblock.wait()
            return result

        async with self.app.run_test(size=(102, 30)) as pilot:
            await self.open(pilot)
            await self.act(pilot, "verify")
            await self.select(pilot, "a.txt")
            with patch("xenteck.review_view.inspect", side_effect=slow):
                await self.act(pilot, "first", wait=False)
                try:
                    await asyncio.wait_for(ready.wait(), 4)
                    await pilot.press("f5")
                finally:
                    unblock.set()
                await self.app.workers.wait_for_complete()
                self.assertEqual(self.text(), "")

    async def test_default_omits_review_and_cli_refuses_bad_pin_before_state(self):
        app = Cockpit(self.ledger, self.engine, self.workspace, repository=self.repo)
        async with app.run_test():
            self.assertFalse(app.query("#patch-tab"))
        with patch("xenteck.tui.build_runtime") as runtime, patch("sys.stderr"), patch("xenteck.tui.os.umask"):
            argv = ["--workspace", str(self.workspace.root), "--db", "unused",
                    "--patch-review", str(self.bundle), "not-a-pin"]
            for extra in ([], ["--show-repository"]):
                with self.assertRaises(SystemExit) as invalid:
                    main(argv + extra)
                self.assertEqual(invalid.exception.code, 2)
            runtime.assert_not_called()
