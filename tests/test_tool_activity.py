"""Closed audit projection and real terminal switching without extra ledger reads."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime
from xenteck.tool_activity import WINDOW, activity_text, observed_tool_activity
from xenteck.workspace import Workspace

try:
    from textual.widgets import Checkbox, Select, Static
    from xenteck.tui import Cockpit
except ImportError:
    Cockpit = None

_OP = "a" * 64


def event(seq, kind, **payload):
    return {"seq": seq, "kind": kind, "payload": payload}


class ToolProjection(unittest.TestCase):
    def test_independent_observations_do_not_disclose_or_infer_a_result(self):
        events = [
            event(1, "tool_pending", name="file.write", operation=_OP, arguments={"text": "PRIVATE SOURCE"}),
            event(2, "tool_started", name="file.write", operation=_OP),
            event(3, "state", to="COMPLETE"),
            event(4, "tool_result", name="file.read", operation=_OP, status="ok", content="PRIVATE OUTPUT"),
            event(5, "tool_denied", reason="not granted by policy"),
            event(6, "tool_denied", name="file.write", reason="not authorized"),
            event(7, "tool_result", name="file.patch", operation=_OP, status="error", code="PRIVATE ERROR"),
        ]
        self.assertEqual(observed_tool_activity(events), ([
            (1, "file.write", "Request recorded"),
            (2, "file.write", "Dispatch recorded"),
            (4, "file.read", "Result recorded: OK"),
            (5, "Tool not named", "Denial recorded"),
            (6, "file.write", "Denial recorded"),
            (7, "file.patch", "Result recorded: error"),
        ], 0))
        text = activity_text(events)
        for excluded in ("PRIVATE", "COMPLETE", _OP, "not authorized"):
            self.assertNotIn(excluded, text)

    def test_a_reviewed_unknown_outcome_is_labelled_and_the_lease_record_stays_out(self):
        events = [
            event(1, "tool_started", name="shell.run", operation=_OP),
            event(2, "tool_lease", operation=_OP, lease="PRIVATE LEASE", generation=0),
            event(3, "tool_result", name="shell.run", operation=_OP, status="unknown", reason="PRIVATE REASON"),
            event(4, "tool_result", name="shell.run", operation=_OP, status="unknown", code="NotAReason"),
        ]
        self.assertEqual(observed_tool_activity(events), ([
            (1, "shell.run", "Dispatch recorded"),
            (3, "shell.run", "Outcome unknown: reviewed by a person"),
        ], 1))
        for excluded in ("PRIVATE", _OP):
            self.assertNotIn(excluded, activity_text(events))

    def test_invalid_and_outside_window_records_are_not_rendered(self):
        events = [event(1, "tool_started", name="old.tool", operation=_OP)]
        events.extend(event(i, "state", to="RUNNING") for i in range(2, WINDOW))
        events.extend([
            event(41, "tool_started", name="file.read\nPRIVATE", operation=_OP),
            event(42, "tool_result", name="file.read", operation=_OP, status="done", content="PRIVATE"),
            event(43, "tool_started", name="file.write", operation=_OP, extra="PRIVATE"),
            event(44, "tool_started", name="file.read", operation=42),
            event(True, "tool_denied", reason="invalid input"),
            event(45, "tool_started", name="file.read", operation=_OP),
            event(45, "tool_started", name="file.write", operation=_OP),
        ])
        self.assertEqual(observed_tool_activity(events), ([(45, "file.read", "Dispatch recorded")], 6))
        self.assertIn("Unrecognized tool records", activity_text(events))
        self.assertNotIn("old.tool", activity_text(events))
        self.assertNotIn("PRIVATE", activity_text(events))
        self.assertIn("No valid tool records", activity_text([event(1, "state", to="RUNNING")]))


@unittest.skipIf(Cockpit is None, "requires the optional terminal extra")
class TerminalToolActivity(unittest.IsolatedAsyncioTestCase):
    async def test_workspace_replacement_clears_the_old_selected_audit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "project"
            path.mkdir()
            work = Workspace(path)
            ledger, engine = build_runtime(root / "ledger.sqlite", work)
            key = ledger.create("synthetic task", workspace=engine.workspace)
            app = Cockpit(ledger, engine, work)
            with patch.object(app, "set_interval"):
                async with app.run_test(size=(100, 32)) as pilot:
                    await pilot.click("#--content-tab-audit-tab")
                    filter_only = app.query_one("#filter-tool-activity", Checkbox)
                    filter_only.focus()
                    await pilot.press("space")
                    await pilot.pause()
                    view = app.query_one("#audit", Static)
                    self.assertIn("No valid tool records", str(view.render()))
                    path.rename(root / "previous")
                    path.mkdir()
                    with patch.object(ledger, "terminal_snapshot", side_effect=AssertionError("replaced workspace")) as read:
                        app.refresh_views()
                        self.assertIn("audit is unavailable", str(view.render()))
                        read.assert_not_called()
                    self.assertEqual(ledger.get(key)["state"], "NEW")

    async def test_keyboard_filters_real_task_only_without_a_new_audit_read(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "project"
            path.mkdir()
            original = path / "input.txt"
            original.write_text("PRIVATE-FILE-CONTENT")
            work = Workspace(path)
            ledger, engine = build_runtime(root / "ledger.sqlite", work)
            reviewed = ledger.create("PRIVATE-FIRST-PROMPT", workspace=engine.workspace,
                                     scopes=("files:read", "files:write"))
            untouched = ledger.create("PRIVATE-SECOND-PROMPT", workspace=engine.workspace)
            other = root / "other"
            other.mkdir()
            foreign = ledger.create("PRIVATE-FOREIGN-PROMPT", workspace=Workspace(other).identity())
            row = await engine.run(reviewed)
            self.assertEqual(row["state"], "WAITING_APPROVAL")
            before = ledger.events(reviewed)
            other_before = ledger.events(untouched)
            app = Cockpit(ledger, engine, work)

            def view():
                return str(app.query_one("#audit", Static).render())

            # Suppress only the normal timer in this test so any unexpected
            # read has to come from toggling the real checkbox.
            with patch.object(app, "set_interval"):
                async with app.run_test(size=(104, 34)) as pilot:
                    picker = app.query_one("#tasks", Select)
                    picker.value = reviewed
                    with patch.object(ledger, "events", side_effect=AssertionError("loaded full audit history")):
                        await pilot.click("#--content-tab-audit-tab")
                        await pilot.pause()
                    self.assertEqual(app.selected, reviewed)
                    self.assertIn("PRIVATE-FILE-CONTENT", view())
                    filter_only = app.query_one("#filter-tool-activity", Checkbox)
                    with patch.object(ledger, "terminal_snapshot", side_effect=AssertionError("filter read the ledger")) as read:
                        filter_only.focus()
                        await pilot.press("space")
                        await pilot.pause()
                        self.assertTrue(filter_only.value)
                        for label in ("file.read", "Result recorded: OK", "file.write", "Request recorded",
                                      "dispatch alone does not establish a result"):
                            self.assertIn(label, view())
                        for omitted in ("PRIVATE", "operation", "arguments", "approval_state"):
                            self.assertNotIn(omitted, view())
                        read.assert_not_called()
                    picker.value = untouched
                    await pilot.pause()
                    self.assertIn("No valid tool records", view())
                    self.assertNotIn("file.read", view())
                    self.assertNotEqual(app.selected, foreign)
                    picker.value = reviewed
                    await pilot.pause()
                    self.assertIn("file.read", view())
                    filter_only.focus()
                    await pilot.press("space")
                    await pilot.pause()
                    self.assertIn("PRIVATE-FILE-CONTENT", view())
            self.assertEqual(ledger.events(reviewed), before)
            self.assertEqual(ledger.events(untouched), other_before)
            self.assertEqual(original.read_text(), "PRIVATE-FILE-CONTENT")
            self.assertFalse((path / "result.txt").exists())
        print("Real Textual filtered observed tool activity without a new audit read, payloads, or task changes")
