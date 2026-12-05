"""Explicit comparison of two names from the current offline receipt inventory."""
from asyncio import to_thread

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, Select, Static

from .execution_receipt import compare_receipts, receipt_store_identity

_STATE = {
    "passed": "Passed", "failed": "Failed", "no_tests": "No tests", "error": "Error",
    "cancelled": "Cancelled", "incomplete": "Incomplete (no result saved)",
    "unknown": "Unknown (missing, unreadable or invalid)",
}
_SNAPSHOT = {
    "same_snapshot": "Same recorded snapshot", "different_snapshot": "Different recorded snapshots",
    "conflicting_records": "Conflicting snapshot records", "unknown": "Unknown",
}
_RECORDS = {
    "same_run_id": "Same recorded run (not independent evidence)",
    "different_run_ids": "Different recorded runs", "unknown": "Unknown",
}
_OUTCOME = {
    "same_test_result": "Same test result", "passed_to_failed": "Passed to failed",
    "failed_to_passed": "Failed to passed", "not_comparable": "Not comparable",
}
_GUIDE = "Choose two distinct receipts from this list, then use Compare receipts."


class ReceiptComparison(Vertical):
    DEFAULT_CSS = """
    ReceiptComparison { height: auto; }
    ReceiptComparison .receipt-choices { height: auto; }
    ReceiptComparison .receipt-choices Select { width: 1fr; }
    ReceiptComparison Static { height: auto; }
    """

    def __init__(self, store, workspace, identity):
        super().__init__()
        self.store = store
        self.workspace = workspace
        self.identity = identity
        self._names = frozenset()
        self._anchor = None
        self._generation = 0
        self._busy = False

    def compose(self):
        with Horizontal(classes="receipt-choices"):
            yield Select([], prompt="Choose before receipt", id="receipt-before", disabled=True)
            yield Select([], prompt="Choose after receipt", id="receipt-after", disabled=True)
        yield Button("Compare receipts", id="receipt-compare", disabled=True)
        yield Static(_GUIDE, id="receipt-compare-message", markup=False)
        yield Static("", id="receipt-compare-result", markup=False)

    def marker(self):
        if self.workspace.identity() != self.identity:
            raise ValueError("workspace identity changed")
        workspace = self.workspace.root.resolve(strict=True)
        if self.store.is_relative_to(workspace) or workspace.is_relative_to(self.store):
            raise ValueError("receipt store overlaps the workspace")
        return receipt_store_identity(self.store)

    def _message(self, text):
        self.query_one("#receipt-compare-message", Static).update(text)

    def _result(self, text):
        self.query_one("#receipt-compare-result", Static).update(text)

    def inventory(self, anchor=None, names=()):
        self._anchor = anchor
        self._names = frozenset(names)
        self._generation += 1
        choices = [(Text(name), name) for name in names]
        for field in ("#receipt-before", "#receipt-after"):
            control = self.query_one(field, Select)
            control.set_options(choices)
            control.disabled = len(choices) < 2
        self._result("")
        self._message(_GUIDE if len(choices) >= 2 else "Two listed receipts are required for comparison.")
        self._sync()

    def _pair(self):
        before = self.query_one("#receipt-before", Select).selection
        after = self.query_one("#receipt-after", Select).selection
        if self._anchor is not None and before != after and {before, after} <= self._names:
            return before, after
        return None

    def _sync(self):
        self.query_one("#receipt-compare", Button).disabled = self._busy or self._pair() is None

    @on(Select.Changed, "#receipt-before, #receipt-after")
    def selection_changed(self):
        self._generation += 1
        self._result("")
        if not self._busy and len(self._names) >= 2:
            self._message(_GUIDE)
        self._sync()

    @on(Button.Pressed, "#receipt-compare")
    def inspect(self, event):
        event.stop()
        selected = self._pair()
        if self._busy or selected is None:
            return
        self._busy = True
        self._result("")
        self._message("Reading only the two saved receipt summaries…")
        self._sync()
        self._read(selected, self._anchor, self._generation)

    def _compare(self, selected, anchor):
        if self.marker() != anchor:
            raise ValueError("receipt store changed")
        report = compare_receipts(self.store, *selected)
        if self.marker() != anchor:
            raise ValueError("receipt store changed")
        if report["source"] != "local_receipts_only":
            raise ValueError("unexpected comparison source")
        rows = []
        for side, name in zip(("before", "after"), selected, strict=True):
            row = report[side]
            if row["receipt"] != name:
                raise ValueError("unexpected receipt identity")
            state = _STATE[row["state"]]
            code = row.get("exit_code")
            if type(code) is int:
                state += f" (exit {code})"
            rows.append(f"{side.title()}: {name} — {state}")
        rows.extend((f"Records: {_RECORDS[report['run_relation']]}",
                     f"Snapshot: {_SNAPSHOT[report['snapshot_relation']]}",
                     f"Outcome: {_OUTCOME[report['outcome_comparison']]}",
                     "Saved metadata only. This does not explain the cause, observe a process, or authorize rerunning."))
        return "\n".join(rows)

    @work(group="receipt-compare")
    async def _read(self, selected, anchor, generation):
        try:
            summary = await to_thread(self._compare, selected, anchor)
        except (OSError, ValueError, RuntimeError, KeyError):
            summary = None
        finally:
            self._busy = False
        if not self.is_mounted:
            return
        if generation != self._generation or self._pair() != selected:
            if len(self._names) >= 2:
                self._message(_GUIDE)
        elif summary is None:
            self.inventory()
            self._message("Comparison unavailable. Press F5 to refresh the private inventory.")
        else:
            self._message("Offline receipt comparison:")
            self._result(summary)
        self._sync()
