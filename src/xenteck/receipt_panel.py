"""Explicit comparison of two names from the current offline receipt inventory."""
from asyncio import to_thread
import re

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Select, Static, TabbedContent

from .execution_receipt import compare_receipts, receipt_store_identity, search_receipts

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


def _bound_store(store, workspace, identity):
    if workspace.identity() != identity:
        raise ValueError("workspace identity changed")
    root = workspace.root.resolve(strict=True)
    if store.is_relative_to(root) or root.is_relative_to(store):
        raise ValueError("receipt store overlaps the workspace")
    return receipt_store_identity(store)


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
        return _bound_store(self.store, self.workspace, self.identity)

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


class ReceiptSearch(VerticalScroll):
    """Explicit read-only receipt search with no automatic reads or replay."""

    DEFAULT_CSS = """
    ReceiptSearch Horizontal { height: auto; }
    ReceiptSearch Static { height: auto; }
    ReceiptSearch #receipt-search-outcome { width: 1fr; }
    """
    GUIDE = "Enter a full snapshot SHA-256 or choose an outcome. Blank filters search all saved receipts."
    LIMIT = 12

    def __init__(self, store, workspace, identity):
        super().__init__()
        self.store, self.workspace, self.identity = store, workspace, identity
        self._generation = 0
        self._busy = False
        self._next = None
        self._last_filters = (None, None)

    def compose(self):
        yield Input(placeholder="Exact snapshot SHA-256 (optional)", id="receipt-search-snapshot", max_length=128)
        with Horizontal():
            yield Select([("Any outcome", ""), *((label, state) for state, label in _STATE.items())],
                         allow_blank=False, value="", id="receipt-search-outcome")
            yield Button("Search", id="receipt-search-start")
            yield Button("Next page", id="receipt-search-next", disabled=True)
        yield Static(self.GUIDE, id="receipt-search-message", markup=False)
        yield Static("", id="receipt-search-result", markup=False)

    def _filters(self):
        snapshot = self.query_one("#receipt-search-snapshot", Input).value.strip() or None
        state = self.query_one("#receipt-search-outcome", Select).selection or None
        return snapshot, state

    def _visible(self):
        return self.app.query_one("#panels", TabbedContent).active == "receipt-search-tab"

    def _message(self, message):
        self.query_one("#receipt-search-message", Static).update(message)

    def _result(self, result):
        self.query_one("#receipt-search-result", Static).update(result)

    def _sync(self):
        self.query_one("#receipt-search-start", Button).disabled = self._busy
        self.query_one("#receipt-search-next", Button).disabled = self._busy or self._next is None

    def clear_page(self):
        self._generation += 1
        self._next = None
        self._result("")
        self._message(self.GUIDE)
        self._sync()

    def load_recipe_snapshot(self, snapshot):
        """Carry a verified preview into a new manual search; do not read the store."""
        if not re.fullmatch(r"[0-9a-f]{64}", snapshot):
            raise ValueError("invalid recipe snapshot")
        field = self.query_one("#receipt-search-snapshot", Input)
        field.value = snapshot
        self.query_one("#receipt-search-outcome", Select).value = ""
        self._last_filters = (snapshot, None)
        self.clear_page()
        self._message("Recipe snapshot selected. Press Search to find saved outcomes, or choose an outcome first.")
        return field

    @on(Input.Changed, "#receipt-search-snapshot")
    @on(Select.Changed, "#receipt-search-outcome")
    def change_filters(self):
        filters = self._filters()
        if filters != self._last_filters:
            self._last_filters = filters
            self.clear_page()

    @on(Input.Submitted, "#receipt-search-snapshot")
    @on(Button.Pressed, "#receipt-search-start, #receipt-search-next")
    def inspect(self, event):
        event.stop()
        if self._busy or not self._visible():
            return
        filters = self._filters()
        self._last_filters = filters
        snapshot, state = filters
        if snapshot and not re.fullmatch(r"[0-9a-f]{64}", snapshot):
            self.clear_page()
            self._message("Enter all 64 lowercase hexadecimal characters of the snapshot SHA-256.")
            return
        if snapshot and state == "unknown":
            self.clear_page()
            self._message("Unknown receipts have no verified snapshot. Remove the snapshot filter or choose another outcome.")
            return
        advance = isinstance(event, Button.Pressed) and event.button.id == "receipt-search-next"
        cursor, anchor, offset = None, None, 0
        if advance:
            if self._next is None or self._next[0] != filters:
                return
            _, cursor, anchor, offset = self._next
        self.clear_page()
        self._busy = True
        self._sync()
        self._message("Reading saved receipt summaries…")
        self._read(filters, cursor, anchor, offset, self._generation)

    def _search(self, filters, cursor, anchor):
        current = _bound_store(self.store, self.workspace, self.identity)
        if anchor is not None and current != anchor:
            raise ValueError("receipt store changed")
        result = search_receipts(self.store, snapshot=filters[0], state=filters[1],
                                 limit=self.LIMIT, cursor=cursor, expected_store=current)
        if result["source"] != "local_receipts_only" or _bound_store(self.store, self.workspace, self.identity) != current:
            raise ValueError("receipt store changed")
        return result, current

    @work(group="receipt-search")
    async def _read(self, filters, cursor, anchor, offset, generation):
        try:
            result, anchor = await to_thread(self._search, filters, cursor, anchor)
        except (OSError, ValueError, RuntimeError):
            result = None
        finally:
            self._busy = False
        if not self.is_mounted:
            return
        if self._visible() and generation == self._generation and self._filters() == filters:
            if result is None:
                self._message("Search unavailable or receipts changed. Check the private store, then start a new search.")
            else:
                rows = result["receipts"]
                count = result["matching"]
                showing = f"Showing {offset + 1}–{offset + len(rows)} of {count}." if rows else "No matching receipts."
                unknown = result["unclassified"]
                self._message(f"{showing} Unclassified in store: {unknown}. Saved metadata only.")
                lines = []
                for row in rows:
                    outcome = _STATE[row["state"]]
                    if "exit_code" in row:
                        outcome += f" (exit {row['exit_code']})"
                    when = row.get("started_at", "").replace("T", " ").removesuffix("+00:00")
                    lines.append(f"{row['receipt']} • {outcome}" + (f" • {when} UTC" if when else ""))
                self._result("\n".join(lines))
                if result["next_cursor"] is not None:
                    self._next = filters, result["next_cursor"], anchor, offset + len(rows)
        self._sync()
