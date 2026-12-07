"""Opt-in private pending approval observations for the terminal cockpit."""
from asyncio import to_thread
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Static

from .execution_receipt import _private_dir
from .pending_review import _private_file, bound_postgres_observer, observe
from .workspace import Workspace

_LIMIT = 20
_ID = re.compile(r"[0-9a-f]{32}", re.ASCII)
_STATES = {
    "invalid_approval_metadata": "Unrecognized approval metadata",
    "ambiguous_live_rows": "Multiple live rows; independently verify the current proposal",
    "worker_active": "One live row; active worker claim observed",
    "one_live_pending_row": "One live pending row; fresh review required",
    "no_live_row_expired": "No live row; expired approvals observed",
    "no_live_row_previous_decision": "No live row; previous decisions observed",
    "no_approval_row": "No approval row for this waiting task",
}
_COUNTS = ("live", "expired", "decided", "consumed", "unclassified")
_UNAVAILABLE = "Pending review unavailable. Check the original workspace and configured local store."


def pending_observer(workspace, *, db_path=None, postgres_dsn=None):
    """Pin the cockpit's existing local store without opening a connection."""
    if (db_path is None) == (postgres_dsn is None):
        raise ValueError("select one existing local review store")
    if postgres_dsn is not None:
        try:
            original = bound_postgres_observer(workspace.root, postgres_dsn)
        except (OSError, ValueError):
            raise ValueError("select the original workspace and an existing local PostgreSQL Unix socket") from None
        return lambda task: original(task, limit=_LIMIT)

    try:
        root = workspace.root
        path = Path(db_path).absolute()
        _private_dir(path.parent)
        if root.resolve(strict=True) != root or path.is_relative_to(root):
            raise ValueError()
        workspace_pin = workspace.identity()
        store_pin = _private_file(path)
    except (OSError, ValueError, RuntimeError):
        raise ValueError("select the original workspace and an existing private SQLite store outside it") from None

    def check():
        if root.resolve(strict=True) != root or Workspace(root).identity() != workspace_pin:
            raise ValueError("workspace changed")
        if _private_file(path) != store_pin:
            raise ValueError("SQLite store changed")

    def inspect(task):
        check()
        data = observe(root, db_path=path, task=task, limit=_LIMIT)
        check()
        return data

    return inspect


def _render(report, selected):
    """Render only our closed allowlist; never interpolate raw adapter errors."""
    if (type(report) is not dict or report.get("mode") != "pending_review_observation"
            or report.get("authorizes") is not False or type(report.get("more_waiting_tasks")) is not bool):
        raise ValueError("unsupported observation")
    now = report.get("observed_at")
    items = report.get("items")
    more = report["more_waiting_tasks"]
    if (type(now) not in (int, float) or not 0 <= now < 253402300800
            or type(items) is not list or len(items) > _LIMIT
            or (selected and (len(items) > 1 or more)) or (more and len(items) != _LIMIT)):
        raise ValueError("invalid observation bounds")
    observed = datetime.fromtimestamp(int(now), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [f"Observed {observed}", "Read-only observation. This view cannot approve or resume work.", ""]
    if not items:
        lines.append("No matching waiting tasks observed.")
    if more:
        lines.append(f"Partial list: showing the oldest {_LIMIT} waiting tasks. Use an exact task ID to narrow it.")
    keys = set()
    for item in items:
        if type(item) is not dict:
            raise ValueError("invalid task observation")
        key, state, counts = (item.get(k) for k in ("task_id", "state", "rows"))
        if (not isinstance(key, str) or not _ID.fullmatch(key) or key in keys or (selected and key != selected)
                or not isinstance(state, str) or state not in _STATES or type(counts) is not dict
                or type(item.get("worker_claim_observed")) is not bool
                or any(type(counts.get(k)) is not int or not 0 <= counts[k] <= 1_000_000_000 for k in _COUNTS)):
            raise ValueError("invalid task observation")
        keys.add(key)
        lines.append(f"{key}  {_STATES[state]}")
        if item["worker_claim_observed"] and state != "worker_active":
            lines.append("  Active worker claim observed")
        lines.append("  " + " | ".join(f"{name}: {counts[name]}" for name in _COUNTS))
    return "\n".join(lines)


class PendingReviewPanel(Vertical):
    DEFAULT_CSS = "PendingReviewPanel #pending-task-id { width: 1fr; }"

    def __init__(self, inspect):
        super().__init__()
        self._inspect = inspect
        self._generation = 0
        self._last_field = ""
        self._busy = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="actions"):
            yield Input(placeholder="Exact task ID (optional)", id="pending-task-id", max_length=64)
            yield Button("Inspect", id="pending-inspect")
        yield Static("Select Inspect to read this workspace's pending approvals.",
                     id="pending-message", markup=False)
        with VerticalScroll():
            yield Static("", id="pending-details", classes="details", markup=False)

    def _key(self):
        return self.query_one("#pending-task-id", Input).value.strip()

    def clear_observation(self):
        self._generation += 1
        if self.is_mounted:
            self.query_one("#pending-details", Static).update("")
            self.query_one("#pending-message", Static).update("Select Inspect to read this selection.")

    @on(Input.Changed, "#pending-task-id")
    def selection_changed(self, event):
        if event.value.strip() != self._key() or self._key() == self._last_field:
            return
        self._last_field = self._key()
        self.clear_observation()

    @on(Button.Pressed, "#pending-inspect")
    def inspect_selection(self, event):
        event.stop()
        if self._busy:
            return
        task = self._key()
        self._last_field = task
        self._generation += 1
        self.query_one("#pending-details", Static).update("")
        message = self.query_one("#pending-message", Static)
        if task and not _ID.fullmatch(task):
            message.update("Enter the full 32-character lowercase hexadecimal task ID, or leave it blank.")
            return
        self._busy = True
        event.button.disabled = True
        message.update("Reading pending approvals…")
        self._read_selection(task, self._generation)

    @work(group="pending-review")
    async def _read_selection(self, task, generation):
        try:
            summary = _render(await to_thread(self._inspect, task), task)
            message = "Pending approvals snapshot:"
        except (OSError, ValueError, sqlite3.Error, RuntimeError):
            summary, message = "", _UNAVAILABLE
        finally:
            self._busy = False
            if self.is_mounted:
                self.query_one("#pending-inspect", Button).disabled = False
        if self.is_mounted and self._generation == generation and self._key() == task:
            self.query_one("#pending-details", Static).update(summary)
            self.query_one("#pending-message", Static).update(message)
