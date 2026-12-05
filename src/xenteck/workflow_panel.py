"""Deliberate, read-only workflow inspection for the local operator cockpit."""
from asyncio import to_thread
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3

from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Static

from .workflow_progress import progress
from .workspace import Workspace


def workflow_observer(root, *, db_path=None, postgres_dsn=None):
    """Bind the original graph root and the already selected store at startup."""
    try:
        graph_root = Workspace(Path(root).resolve(strict=True))
        root_identity = graph_root.identity()
    except (OSError, ValueError, RuntimeError):
        raise ValueError("select the existing original workflow root") from None
    if (db_path is None) == (postgres_dsn is None):
        raise ValueError("select one workflow store")
    path = Path(db_path).absolute() if db_path is not None else None

    def check_root():
        if Workspace(graph_root.root).identity() != root_identity:
            raise ValueError("workflow root changed")

    def observe(key):
        check_root()
        result = progress(key, graph_root.root, db_path=path, postgres_dsn=postgres_dsn)
        check_root()
        return result

    return observe


REASONS = {
    "active": "Active at observation",
    "at_capacity": "Waiting for a free slot",
    "eligible_on_next_valid_tick": "No observed scheduling blocker",
    "expired_attempts_exhausted": "Expired with no attempts left",
    "not_due": "Not due yet",
    "prerequisite_unsuccessful": "A prerequisite did not complete",
    "running_state_unknown": "Running state could not be confirmed",
    "waiting_approval_state": "Task recorded in approval state",
    "waiting_for_operator_resume": "Paused for operator resume",
    "waiting_for_prerequisite": "Waiting for a prerequisite",
    "workflow_cancelled": "Workflow cancelled",
}


def _timestamp(value):
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _details(report):
    lines = [
        f"Observed {_timestamp(report['observed_at'])}",
        f"Due: {_timestamp(report['due'])}  |  Active: {report['active_nodes']} of {report['max_parallel']}",
    ]
    if report["cancelled"]:
        lines.append("Workflow cancelled")
    lines.extend(["Read-only snapshot. Eligibility is not authorization.", ""])
    for node in sorted(report["nodes"], key=lambda n: n["label"]):
        reason = node["reason"]
        explanation = REASONS.get(reason, "Recorded " + node["status"].lower())
        lines.append(f"{node['label']}  [{node['status']}]  {explanation}")
        if node["prerequisites"]:
            parents = sorted(node["prerequisites"], key=lambda p: p["label"])
            lines.append("  Needs: " + ", ".join(f"{p['label']} [{p['status']}]" for p in parents))
    return "\n".join(lines)


class WorkflowProgressPanel(Vertical):
    DEFAULT_CSS = "WorkflowProgressPanel #workflow-id { width: 1fr; }"

    def __init__(self, observe):
        super().__init__()
        self.observe = observe
        self.generation = 0

    def compose(self) -> ComposeResult:
        with Horizontal(classes="actions"):
            yield Input(placeholder="Exact workflow ID", id="workflow-id", max_length=128)
            yield Button("Inspect", id="workflow-inspect")
        yield Static("Enter an exact workflow ID, then select Inspect.", id="workflow-message", markup=False)
        with VerticalScroll():
            yield Static("", id="workflow-details", classes="details", markup=False)

    @on(Input.Changed, "#workflow-id")
    def clear_selection(self):
        self.generation += 1
        self.query_one("#workflow-details", Static).update("")
        self.query_one("#workflow-message", Static).update("Select Inspect to read this workflow.")

    @on(Button.Pressed, "#workflow-inspect")
    def inspect_selection(self, event):
        event.stop()
        key = self.query_one("#workflow-id", Input).value
        message = self.query_one("#workflow-message", Static)
        self.query_one("#workflow-details", Static).update("")
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            message.update("Enter the full 32-character lowercase hexadecimal workflow ID.")
            return
        event.button.disabled = True
        message.update("Reading saved progress…")
        self.read_selection(key, self.generation)

    @work
    async def read_selection(self, key, generation):
        try:
            summary = _details(await to_thread(self.observe, key))
            error = False
        except (OSError, ValueError, sqlite3.Error, RuntimeError):
            summary = ""
            error = True
        finally:
            if self.is_mounted:
                self.query_one("#workflow-inspect", Button).disabled = False

        if (self.is_mounted and self.generation == generation
                and self.query_one("#workflow-id", Input).value == key):
            self.query_one("#workflow-details", Static).update(summary)
            self.query_one("#workflow-message", Static).update(
                "No saved workflow available for this ID and configured root." if error else "Saved progress:")
