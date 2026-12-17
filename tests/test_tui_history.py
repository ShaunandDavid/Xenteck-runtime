"""Drive the real Textual task-history view over disposable databases."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

try:
    from textual.css.query import NoMatches
    from textual.widgets import Button, Input, Select, Static, TabbedContent
    from xenteck.tui import Cockpit
    from xenteck.tui_history import page
except ImportError:
    Cockpit = None

from xenteck.cli import build_runtime
from xenteck.state import State
from xenteck.workspace import Workspace


class HistoryTerminalScenarios:
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "workspace"
        self.other = self.root / "other"
        self.work.mkdir()
        self.other.mkdir()
        self.workspace = Workspace(self.work)
        self.foreign = Workspace(self.other).identity()
        self.ledger, self.engine = self.runtime()
        self.app = Cockpit(self.ledger, self.engine, self.workspace)

    def task(self, profile="terminal-history", *, workspace=None):
        task = self.ledger.create("synthetic private prompt", profile=profile,
                                  workspace=workspace or self.engine.workspace)
        with self.ledger.transaction() as db:
            db.execute("UPDATE task SET created=? WHERE id=?", (1700000000, task))
        return task

    async def navigate(self, pilot):
        await pilot.press("f2", *"/history", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one("#panels", TabbedContent).active, "history-tab")
        self.assertEqual(self.app.focused.id, "history-prefix")

    def rendered(self, element):
        return str(self.app.query_one(element, Static).render())

    def ids(self, candidates):
        body = self.rendered("#history-results")
        return [key for key in candidates if key in body]

    async def test_keyboard_keyset_page_filters_no_side_effects(self):
        tasks = sorted([self.task() for _ in range(22)], reverse=True)
        queued, cancelled = tasks[0], self.task()
        foreign = self.task(workspace=self.foreign)
        different_profile = self.task(profile="different")
        State(self.ledger).schedule(queued, 0, workspace=self.engine.workspace)
        self.ledger.cancel(cancelled)
        with self.ledger.transaction() as db:
            self.ledger._append(db, queued, "tool_result", {"content": "synthetic opaque payload"})
        all_tasks = tasks + [foreign, different_profile, cancelled]
        before = {key: (self.ledger.get(key), self.ledger.events(key)) for key in all_tasks}
        async with self.app.run_test(size=(100, 34)) as pilot:
            initial_task = self.app.selected
            with patch("xenteck.tui_history.page", wraps=page) as read:
                await self.navigate(pilot)
                await pilot.press("f5")
                self.app.refresh_views()
                read.assert_not_called()
                self.assertEqual(self.rendered("#history-results"), "")
                self.app.query_one("#history-profile", Input).value = "terminal-history"
                self.app.query_one("#history-state", Select).value = "NEW"
                await pilot.pause()
                read.assert_not_called()
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(read.call_count, 1)
                self.assertEqual(self.ids(all_tasks), tasks[:10])
                self.assertIn("Page 1: 10 tasks", self.rendered("#history-message"))
                self.assertIn("queue: PENDING", self.rendered("#history-results"))
                for private in ("synthetic private prompt", "synthetic opaque payload",
                                self.engine.workspace, read.call_args.kwargs["secret"].hex()):
                    self.assertNotIn(private, self.rendered("#history-results"))
                self.app.query_one("#history-next", Button).focus()
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(read.call_count, 2)
                self.assertTrue(read.call_args.kwargs["cursor"])
                self.assertEqual(self.ids(all_tasks), tasks[10:20])
                self.assertIn("Page 2: 10 tasks", self.rendered("#history-message"))
                next_button = self.app.query_one("#history-next", Button)
                self.assertIs(self.app.focused, next_button)
                # Textual ignores repeated presses during its button flash.
                await pilot.pause(next_button.active_effect_duration + 0.05)
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(self.ids(all_tasks), tasks[20:])
                self.assertIn("Page 3: 2 tasks", self.rendered("#history-message"))
                self.assertTrue(self.app.query_one("#history-next", Button).disabled)
                await self.navigate(pilot)
                self.assertEqual(read.call_count, 3)
                await pilot.press(*foreign[:16])
                self.assertEqual(self.rendered("#history-results"), "")
                self.assertTrue(self.app.query_one("#history-next", Button).disabled)
                await pilot.press("enter")
                await pilot.pause()
                self.assertEqual(read.call_count, 4)
                self.assertEqual(read.call_args.kwargs["cursor"], "")
                self.assertIn("Page 1: 0 tasks", self.rendered("#history-message"))
                self.assertEqual(self.app.selected, initial_task)
            self.assertEqual(before, {key: (self.ledger.get(key), self.ledger.events(key)) for key in all_tasks})
        print("Real Textual task history paged one workspace without reading payloads or changing tasks")

    async def test_a_refresh_that_fires_while_the_cockpit_closes_is_dropped(self):
        # Hosted CI (push runs 49847995430 and 49986563771, postgres job): the once-a-second refresh
        # fired after the workspace was replaced while the screen was being taken down, and its
        # notice found no #feedback. Remove it as teardown does, then tick.
        self.task()
        async with self.app.run_test(size=(96, 31)) as pilot:
            await pilot.pause()
            self.work.rename(self.root / "previous")
            self.work.mkdir()
            await self.app.query_one("#feedback").remove()
            with self.assertRaises(NoMatches):  # the error those runs reported
                self.app.refresh_views()
            self.app._tick()  # the timer's own call drops it
            await pilot.pause()

    async def test_workspace_replacement_and_bad_filter_clear_old_results(self):
        task = self.task()
        async with self.app.run_test(size=(96, 31)) as pilot:
            await self.navigate(pilot)
            await pilot.press("enter")
            await pilot.pause()
            self.assertIn(task, self.rendered("#history-results"))
            entry = self.app.query_one("#history-prefix", Input)
            entry.value = "private bad filter"
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(self.rendered("#history-results"), "")
            self.assertNotIn("private bad filter", self.rendered("#history-message"))
            self.assertIn("Check filters", self.rendered("#history-message"))
            entry.value = ""
            self.work.rename(self.root / "previous")
            self.work.mkdir()
            with patch("xenteck.tui_history.page", wraps=page) as read:
                await pilot.press("enter")
                await pilot.pause()
                read.assert_not_called()
            self.assertIn("unavailable for this workspace", self.rendered("#history-message"))
            self.assertEqual(self.rendered("#history-results"), "")
            self.assertTrue(self.app.query_one("#history-next", Button).disabled)


@unittest.skipIf(Cockpit is None, "requires optional Textual")
class SQLiteCockpitHistory(HistoryTerminalScenarios, unittest.IsolatedAsyncioTestCase):
    def runtime(self):
        return build_runtime(self.root / "state.sqlite", self.workspace)


@unittest.skipIf(Cockpit is None or os.environ.get("XENTECK_RUN_POSTGRES_TESTS") != "1",
                 "requires optional Textual and disposable PostgreSQL")
class PostgresCockpitHistory(HistoryTerminalScenarios, unittest.IsolatedAsyncioTestCase):
    def runtime(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        server = pgserver.get_server(self.root / "pg", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        PostgresLedger(dsn, migrate=True)
        return build_runtime(None, self.workspace, postgres_dsn=dsn)
