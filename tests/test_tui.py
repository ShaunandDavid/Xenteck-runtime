import asyncio
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import PropertyMock, patch

from xenteck.cli import build_runtime, status
from xenteck.execution_receipt import ExecutionReceipt
from xenteck.ledger import LIVE_REVIEW_SCOPE
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.workflow import Node, Workflow
from xenteck.workspace import Workspace

try:
    from textual.app import ScreenStackError
    from textual.widgets import Button, Checkbox, Input, Select, Static
    from xenteck.tui import ApprovalScreen, Cockpit, SourceReview
    from xenteck.workflow_panel import workflow_observer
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

    async def workflow_idle(self, pilot):
        async with asyncio.timeout(4):
            while self.app.query_one("#workflow-inspect", Button).disabled:
                await pilot.pause(0.02)

    async def click_workflow_inspect(self, pilot):
        # An enabled button can still ignore clicks during Textual's active
        # effect. Wait for both the read and the input control to be ready.
        button = self.app.query_one("#workflow-inspect", Button)
        async with asyncio.timeout(4):
            while button.disabled or button.has_class("-active"):
                await pilot.pause(0.02)
        self.assertTrue(await pilot.click("#workflow-inspect"))

    async def click_source_action(self, app, pilot, selector):
        # Let reactive input changes settle and do not dispatch a click while
        # Textual's previous press is still active. A pilot hit alone does not
        # prove Button._on_click accepted the click.
        await pilot.pause()
        button = app.query_one(selector, Button)
        async with asyncio.timeout(4):
            while button.disabled or button.has_class("-active"):
                await pilot.pause(0.02)
        self.assertTrue(await pilot.click(selector))
        await pilot.pause()

    def workflow_fixture(self):
        root = self.db.parent / "graphs"
        root.mkdir()
        profiles = ProviderRegistry({
            "fixture": ScriptedProvider({0: (ModelEvent("tool", call=ToolCall("file.write", {
                "path": "result.txt", "text": "PRIVATE_PROPOSED_BYTES",
            })), ModelEvent("done"))}),
        })
        graph = Workflow(self.ledger, root, profiles)
        key = graph.create((
            Node("draft", "PRIVATE_TASK_PROMPT", scopes=("files:read", "files:write")),
            Node("review", "PRIVATE_DEPENDENT_PROMPT", depends_on=("draft",)),
        ), parallel=1, due=0)
        return graph, key, workflow_observer(root, db_path=self.db)

    async def test_terminal_workflow_tab_requires_opt_in(self):
        async with self.app.run_test(size=(100, 32)) as pilot:
            await pilot.press("f5")
            self.assertFalse(self.app.query("#workflow-tab"))

    async def test_terminal_workflow_explicit_inspect_redacted_and_bound(self):
        graph, key, real_observe = self.workflow_fixture()
        self.assertEqual(await graph.run_once(key), {"label": "draft", "status": "WAITING"})
        calls = []
        def observe(selected):
            calls.append(selected)
            return real_observe(selected)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, observe_workflow=observe)
        saved = graph.inspect(key)
        task_id = saved["nodes"][0]["task_id"]
        before = self.ledger.events(task_id)
        async with self.app.run_test(size=(104, 36)) as pilot:
            await pilot.click("#--content-tab-workflow-tab")
            selection = self.app.query_one("#workflow-id", Input)
            summary = self.app.query_one("#workflow-details", Static)
            message = self.app.query_one("#workflow-message", Static)
            # Deliberately lengthen the effect so the test exercises readiness,
            # not the runner's speed between successive clicks.
            self.app.query_one("#workflow-inspect", Button).active_effect_duration = 0.6
            selection.value = key
            await pilot.press("f5")
            await pilot.pause(1.1)
            self.assertEqual(calls, [])
            await self.click_workflow_inspect(pilot)
            await self.workflow_idle(pilot)
            result = str(summary.render())
            self.assertEqual(calls, [key])
            for visible in ("Task recorded in approval state", "review  [PENDING]",
                            "Waiting for a prerequisite", "Needs: draft [WAITING]", "Active: 0 of 1",
                            "Eligibility is not authorization"):
                self.assertIn(visible, result)
            for private in ("PRIVATE_", task_id, "result.txt", str(graph.root),
                            status(self.ledger, task_id)["approval"]["operation"]):
                self.assertNotIn(private, result)
            self.assertEqual(graph.inspect(key), saved)
            self.assertEqual(self.ledger.events(task_id), before)
            self.assertFalse((graph.root / key / "draft" / "result.txt").exists())
            selection.value = key + "0"
            await pilot.pause()
            self.assertNotIn("Needs:", str(summary.render()))
            await self.click_workflow_inspect(pilot)
            self.assertIn("full 32-character", str(message.render()))
            self.assertEqual(calls, [key])
            selection.value = key
            await pilot.pause()
            graph.root.rename(graph.root.with_name("old-graphs"))
            (graph.root / key).mkdir(parents=True)
            await self.click_workflow_inspect(pilot)
            await self.workflow_idle(pilot)
            self.assertNotIn("Needs:", str(summary.render()))
            self.assertIn("No saved workflow available", str(message.render()))
            self.assertEqual(calls, [key, key])
            print("Real Textual repeated explicit workflow inspection with redaction and replaced-root refusal",
                  flush=True)

    async def test_terminal_workflow_inflight_result_clears_when_selection_changes(self):
        graph, key, real_observe = self.workflow_fixture()
        entered, release = Event(), Event()
        def observe(selected):
            report = real_observe(selected)
            entered.set()
            if not release.wait(5):
                raise RuntimeError("PRIVATE_TIMEOUT")
            return report
        self.app = Cockpit(self.ledger, self.engine, self.workspace, observe_workflow=observe)
        async with self.app.run_test(size=(104, 36)) as pilot:
            await pilot.click("#--content-tab-workflow-tab")
            selection = self.app.query_one("#workflow-id", Input)
            selection.value = key
            await self.click_workflow_inspect(pilot)
            try:
                async with asyncio.timeout(4):
                    while not entered.is_set():
                        await pilot.pause(0.02)
                selection.value = "0" * 32
                await pilot.pause()
                selection.value = key
                await pilot.pause()
            finally:
                release.set()
            await self.workflow_idle(pilot)
            summary = self.app.query_one("#workflow-details", Static)
            self.assertNotIn("Needs:", str(summary.render()))
            self.assertIn("Select Inspect", str(self.app.query_one("#workflow-message", Static).render()))
            await self.click_workflow_inspect(pilot)
            await self.workflow_idle(pilot)
            self.assertIn("Needs: draft [PENDING]", str(summary.render()))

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
            # The Select change is queued and updates Run asynchronously.
            # Clicking before both are ready can lose the input.
            button = self.app.query_one("#run", Button)
            async with asyncio.timeout(8):
                while self.app.selected != protected or button.disabled or button.has_class("-active"):
                    await pilot.pause(0.02)
            self.assertTrue(await pilot.click("#run"))
            await self.wait_state("WAITING_APPROVAL")
            await pilot.pause()
            await pilot.click("#review")
            await pilot.pause()
            self.assertTrue(self.app.screen.query_one("#allow", Button).disabled)
            await pilot.click("#deny")
            await pilot.pause()
            self.assertEqual(self.ledger.get(protected)["state"], "WAITING_APPROVAL")
            self.assertFalse((self.root / "result.txt").exists())

    async def test_timer_refresh_keeps_a_task_pick_not_yet_handled(self):
        """The 1 s refresh can run after the operator picks a task in #tasks and before
        Select.Changed reaches select_task. It must not put the old task back (that race made
        test_terminal_queue_cancel_scope_and_protected_local_allow time out in hosted CI). A
        selection the app makes itself still reaches the list."""
        first = self.ledger.create("first", workspace=self.engine.workspace)
        second = self.ledger.create("second", workspace=self.engine.workspace)
        async with self.app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            selector = self.app.query_one("#tasks", Select)
            start = self.app.selected
            self.assertIn(start, (first, second))
            picked = first if start == second else second
            selector.value = picked  # the operator's pick; its Changed message is still queued
            self.app.refresh_views()  # the timer runs first
            async with asyncio.timeout(4):
                while self.app.selected != picked:
                    await pilot.pause(0.02)
            for _ in range(3):
                await pilot.pause(0.02)
            self.assertEqual((self.app.selected, selector.value), (picked, picked))

            self.app.selected = start  # as queueing a new task does: the app moves the selection
            self.app.refresh_views()
            await pilot.pause()
            self.assertEqual((self.app.selected, selector.value), (start, start))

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

    async def test_refresh_ignores_a_dashboard_whose_notice_line_is_already_gone(self):
        # Textual removes the dashboard's widgets over several loop turns at shutdown, and the one-second
        # refresh can run in between (hosted CI, postgres job of push run 49847995430: a renamed workspace
        # made the refresh report "Could not refresh: Conflict" and the notice line was gone, NoMatches
        # '#feedback').
        self.ledger.create("fixture task", workspace=self.engine.workspace)
        async with self.app.run_test(size=(80, 24)):
            await self.app.query_one("#feedback", Static).remove()
            self.root.rename(self.root.with_name("previous"))
            self.root.mkdir()  # a different workspace now: a refresh would raise Conflict
            with patch.object(self.ledger, "list", wraps=self.ledger.list) as list_tasks:
                self.app.refresh_views()
            list_tasks.assert_not_called()
            self.assertFalse(self.app.query("#feedback"))
        print("A refresh that would report a problem while Textual had already removed the notice line touched "
              "neither the ledger nor the view")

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

    async def test_operator_opens_exact_import_line_and_refuses_stale_source(self):
        path = self.root / "app.py"
        path.write_text("from billing import rates as legacy  # [red] review only\n")
        async with self.app.run_test(size=(100, 34)) as pilot:
            await pilot.click("#--content-tab-source-tab")
            await pilot.click("#import-module")
            await pilot.press(*list("billing.rates"), "enter")
            await pilot.pause()
            message = self.app.query_one("#source-message", Static)
            self.assertIn("1 candidate;", str(message.render()))
            picker = self.app.query_one("#import-candidate", Select)
            picker.focus()
            await pilot.press("enter", "down", "enter")
            await pilot.pause()
            if picker.value != 0:
                # Move off the blank placeholder on terminal versions which select it first.
                await pilot.press("enter", "down", "enter")
            self.assertEqual(picker.value, 0)
            await pilot.click("#open-import")
            await pilot.pause()
            view = self.app.query_one("#source-line", Static)
            self.assertIn("[red] review only", str(view.render()))
            self.assertIn("app.py", str(view.render()))
            path.write_text("from billing import rates  # replacement\n")
            # Let Textual clear the prior button press before reopening it.
            await pilot.pause(0.35)
            await pilot.press("enter")
            await pilot.pause()
            self.assertIn("Source changed", str(message.render()))
            self.assertNotIn("review only", str(view.render()))
            self.assertNotIn("replacement", str(view.render()))
            self.assertTrue(self.app.query_one("#open-import", Button).disabled)
            self.assertEqual(self.ledger.list(workspace=self.engine.workspace), [])

    async def test_import_review_never_runs_during_polling_or_tab_open_and_rejects_escape(self):
        outside = self.root.parent / "outside.py"
        outside.write_text("import billing.rates  # outside source\n")
        (self.root / "alias.py").symlink_to(outside)
        async with self.app.run_test(size=(90, 28)) as pilot:
            with patch("xenteck.tui.python_importers", side_effect=AssertionError("implicit file search")) as search:
                await pilot.click("#--content-tab-source-tab")
                await pilot.press("f5")
                self.app.refresh_views()
                await pilot.pause()
                search.assert_not_awaited()
            self.app.query_one("#import-module", Input).value = "billing.rates"
            await self.click_source_action(self.app, pilot, "#find-importers")
            message = self.app.query_one("#source-message", Static)
            self.assertIn("0 candidates", str(message.render()))
            directory = self.app.query_one("#import-directory", Input)
            directory.value = ".."
            await self.click_source_action(self.app, pilot, "#find-importers")
            self.assertIn("confined workspace directory", str(message.render()))
            self.assertNotIn("outside source", str(self.app.query_one("#source-line", Static).render()))

    async def test_new_query_clears_match_and_bounded_search_shows_partial_warning(self):
        (self.root / "imports.py").write_text("import billing.rates\n" * 90)
        (self.root / "a_broken.py").write_text("import (\n")
        async with self.app.run_test(size=(96, 32)) as pilot:
            await pilot.click("#--content-tab-source-tab")
            field = self.app.query_one("#import-module", Input)
            field.value = "billing.rates"
            await self.click_source_action(self.app, pilot, "#find-importers")
            message = self.app.query_one("#source-message", Static)
            self.assertIn("Results limited", str(message.render()))
            self.assertIn("could not be read or parsed", str(message.render()))
            picker = self.app.query_one("#import-candidate", Select)
            picker.value = 0
            await pilot.pause()
            self.assertFalse(self.app.query_one("#open-import", Button).disabled)
            field.value = "new.query"
            await pilot.pause()
            self.assertTrue(self.app.query_one("#open-import", Button).disabled)
            self.assertIn("Find importers to search", str(message.render()))

    async def test_ranked_review_finds_two_languages_and_only_opens_exact_line_on_request(self):
        (self.root / "pricing.py").write_text("# ordinary introduction\nInvoiceTax = 2  # [red] Python proof\n")
        (self.root / "pricing.ts").write_text("const invoiceTax = 4; // TypeScript proof\n")
        async with self.app.run_test(size=(102, 35)) as pilot:
            await pilot.click("#--content-tab-source-tab")
            mode = self.app.query_one("#source-mode", Select)
            mode.focus()
            await pilot.press("enter", "down", "enter")
            await pilot.pause()
            self.assertEqual(mode.value, "rank")
            self.assertFalse(self.app.query_one("#source-language", Select).disabled)
            await pilot.click("#import-module")
            await pilot.press(*list("invoice tax"), "enter")
            await pilot.pause()
            review = self.app.query_one(SourceReview)
            message = self.app.query_one("#source-message", Static)
            self.assertIn("2 matches", str(message.render()))
            self.assertEqual([item["path"] for item in review.candidates], ["pricing.py", "pricing.ts"])
            self.assertTrue(all(set(item) == {"path", "line", "sha256"} for item in review.candidates))
            view = self.app.query_one("#source-line", Static)
            picker = self.app.query_one("#import-candidate", Select)
            picker.value = 0
            await pilot.pause()
            self.assertNotIn("Python proof", str(view.render()))
            await self.click_source_action(self.app, pilot, "#open-import")
            self.assertIn("[red] Python proof", str(view.render()))
            self.assertIn('"line": 2', str(view.render()))

            language = self.app.query_one("#source-language", Select)
            language.value = "typescript"
            await pilot.pause()
            self.assertEqual(review.candidates, [])
            self.assertTrue(self.app.query_one("#open-import", Button).disabled)
            self.assertNotIn("Python proof", str(view.render()))
            await self.click_source_action(self.app, pilot, "#find-importers")
            self.assertEqual([item["path"] for item in review.candidates], ["pricing.ts"])
            self.assertEqual(self.ledger.list(workspace=self.engine.workspace), [])

    async def test_ranked_review_requires_explicit_action_rejects_escape_and_hides_filename_only_line(self):
        outside = self.root.parent / "outside.ts"
        outside.write_text("const budget = 1; // outside source\n")
        (self.root / "alias.ts").symlink_to(outside)
        (self.root / "budget.ts").write_text("export const total = 3;\n")
        with patch.object(Workspace, "rank_source", side_effect=AssertionError("implicit lexical source search")) as scan:
            async with self.app.run_test(size=(98, 32)) as pilot:
                await pilot.click("#--content-tab-source-tab")
                self.app.query_one("#source-mode", Select).value = "rank"
                self.app.query_one("#import-module", Input).value = "budget"
                await pilot.press("f5")
                self.app.refresh_views()
                await pilot.pause()
                scan.assert_not_awaited()
        app = Cockpit(self.ledger, self.engine, self.workspace)
        async with app.run_test(size=(98, 32)) as pilot:
            await pilot.click("#--content-tab-source-tab")
            app.query_one("#source-mode", Select).value = "rank"
            app.query_one("#import-module", Input).value = "budget"
            directory = app.query_one("#import-directory", Input)
            directory.value = ".."
            await self.click_source_action(app, pilot, "#find-importers")
            message = app.query_one("#source-message", Static)
            self.assertIn("confined workspace directory", str(message.render()))
            directory.value = "."
            await self.click_source_action(app, pilot, "#find-importers")
            self.assertIn("1 match;", str(message.render()))
            review = app.query_one(SourceReview)
            self.assertEqual([(item["path"], item["line"]) for item in review.candidates], [("budget.ts", None)])
            app.query_one("#import-candidate", Select).value = 0
            await pilot.pause()
            self.assertTrue(app.query_one("#open-import", Button).disabled)
            self.assertNotIn("outside source", str(app.query_one("#source-line", Static).render()))

    async def test_ranked_review_refuses_changed_bytes_and_invalidates_on_mode_switch(self):
        path = self.root / "totals.ts"
        path.write_text("const subtotal = 2; // review anchor\n")
        async with self.app.run_test(size=(100, 34)) as pilot:
            await pilot.click("#--content-tab-source-tab")
            mode = self.app.query_one("#source-mode", Select)
            mode.value = "rank"
            self.app.query_one("#import-module", Input).value = "subtotal"
            await self.click_source_action(self.app, pilot, "#find-importers")
            picker = self.app.query_one("#import-candidate", Select)
            picker.value = 0
            await pilot.pause()
            path.write_text("const subtotal = 8; // newly written\n")
            await self.click_source_action(self.app, pilot, "#open-import")
            view = self.app.query_one("#source-line", Static)
            self.assertNotIn("newly written", str(view.render()))
            self.assertNotIn("review anchor", str(view.render()))
            self.assertIn("Source changed", str(self.app.query_one("#source-message", Static).render()))
            await self.click_source_action(self.app, pilot, "#find-importers")
            picker.value = 0
            await pilot.pause()
            mode.value = "imports"
            await pilot.pause()
            self.assertEqual(self.app.query_one(SourceReview).candidates, [])
            self.assertTrue(self.app.query_one("#open-import", Button).disabled)
            self.assertTrue(self.app.query_one("#source-language", Select).disabled)

    def test_entrypoint_exposes_local_workspace_and_database(self):
        help_text = subprocess.check_output([sys.executable, "-m", "xenteck.tui", "--help"],
                                            env=os.environ, encoding="utf-8", timeout=12)
        self.assertIn("--workspace", help_text)
        self.assertIn("--postgres", help_text)
        self.assertIn("--receipt-store", help_text)
