"""Deliberate, read-only task history for the local terminal cockpit."""
from datetime import datetime, timezone
import re
from secrets import token_bytes
from sqlite3 import Error as SQLiteError

from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Input, Select, Static

from .task_history import STATES, page

try:
    from psycopg import Error as PostgresError
except ImportError:
    _DATABASE_ERRORS = (SQLiteError,)
else:
    _DATABASE_ERRORS = (SQLiteError, PostgresError)

_PAGE_SIZE = "10"
_INITIAL = "Enter optional filters, then press Enter in a text field or choose Search."


def _label(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "unavailable"


def _row(row):
    created = datetime.fromtimestamp(row["created"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    task = _label(row["id"], r"[0-9a-f]{32}")
    profile = _label(row["profile"], r"[A-Za-z0-9_.-]{1,64}")
    state = _label(row["state"], r"[A-Z_]{1,32}")
    queue = _label(row["queue_state"], r"[A-Z_]{1,32}") if row["queue_state"] is not None else "none"
    attempts = row["queue_attempts"] if type(row["queue_attempts"]) is int else "—"
    turns = row["turns"] if type(row["turns"]) is int else "—"
    text = f"{task}  {state}\n{created}  profile: {profile}  turns: {turns}  queue: {queue}  attempts: {attempts}"
    usage = row.get("usage")
    if type(usage) is dict:
        def shown(value, suffix=""):
            return f"{value}{suffix}" if type(value) in {int, float} else "unknown"
        text += (f"\nmodel calls: {shown(usage.get('model_calls'))}  time: {shown(usage.get('seconds'), ' s')}"
                 f"  tokens in: {shown(usage.get('prompt_tokens'))}  out: {shown(usage.get('output_tokens'))}")
    return text


class TaskHistoryPanel(VerticalScroll):
    DEFAULT_CSS = """
    TaskHistoryPanel { height: 1fr; padding: 0 1; }
    TaskHistoryPanel .history-controls { height: auto; }
    TaskHistoryPanel .history-controls Input, TaskHistoryPanel Select { width: 1fr; }
    TaskHistoryPanel #history-results { height: auto; }
    """

    def __init__(self, ledger, workspace, identity):
        super().__init__()
        self.ledger, self.workspace, self.identity = ledger, workspace, identity
        self._secret = token_bytes(32)
        self._cursor = None
        self._filters = None
        self._number = 0

    def compose(self) -> ComposeResult:
        with Horizontal(classes="history-controls"):
            yield Input(placeholder="Task ID prefix (4+ hex)", id="history-prefix", max_length=33)
            yield Input(placeholder="Exact profile", id="history-profile", max_length=65)
        yield Select([("Any state", ""), *((state, state) for state in sorted(STATES))],
                     value="", allow_blank=False, id="history-state")
        with Horizontal(classes="history-controls"):
            yield Button("Search", id="history-search", variant="primary")
            yield Button("Next page", id="history-next", disabled=True)
        yield Static(_INITIAL, id="history-message", markup=False)
        yield Static("", id="history-results", markup=False)

    def _query(self):
        return (
            self.query_one("#history-prefix", Input).value,
            self.query_one("#history-profile", Input).value,
            self.query_one("#history-state", Select).value,
        )

    def _clear(self, message):
        self._cursor = self._filters = None
        self._number = 0
        self.query_one("#history-next", Button).disabled = True
        self.query_one("#history-message", Static).update(message)
        self.query_one("#history-results", Static).update("")

    @on(Input.Changed, "#history-prefix, #history-profile")
    @on(Select.Changed, "#history-state")
    def filter_changed(self):
        if self._filters is not None and self._filters != self._query():
            self._clear("Filters changed. Search again.")

    @on(Input.Submitted, "#history-prefix, #history-profile")
    @on(Button.Pressed, "#history-search")
    def search(self, event):
        event.stop()
        self._read(self._query(), "", 1)

    @on(Button.Pressed, "#history-next")
    def next_page(self, event):
        event.stop()
        current = self._query()
        if self._filters != current:
            self._clear("Filters changed. Search again.")
        elif self._cursor:
            self._read(current, self._cursor, self._number + 1)

    def _read(self, filters, cursor, number):
        prefix, profile, state = filters
        try:
            if self.workspace.identity() != self.identity:
                raise RuntimeError()
            result = page(self.ledger, workspace=self.identity, secret=self._secret,
                          task_prefix=prefix, profile=profile, state=state,
                          cursor=cursor, limit=_PAGE_SIZE)
            if self.workspace.identity() != self.identity:
                raise RuntimeError()
            lines = [_row(row) for row in result["items"]]
        except (ValueError, TypeError, OverflowError):
            self._clear("History could not be displayed. Check filters and start a new search.")
            return
        except (OSError, RuntimeError, *_DATABASE_ERRORS):
            self._clear("History is unavailable for this workspace. Check the workspace and state store.")
            return
        if filters != self._query():
            self._clear("Filters changed. Search again.")
            return
        self._cursor, self._filters, self._number = result["next"], filters, number
        details = f"Page {number}: {len(lines)} {'task' if len(lines) == 1 else 'tasks'}"
        self.query_one("#history-message", Static).update(
            details + (" • More results" if self._cursor else " • End of results"))
        self.query_one("#history-results", Static).update("\n\n".join(lines))
        self.query_one("#history-next", Button).disabled = not self._cursor
