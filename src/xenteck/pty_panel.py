"""Explicit offline review of one bound Bash lifecycle rehearsal."""
import asyncio

from textual import on, work
from textual.containers import VerticalScroll
from textual.widgets import Button, Static

from .pty_evidence import bind_evidence, read_evidence


class PtyHistory(VerticalScroll):
    DEFAULT_CSS = """
    PtyHistory { height: 1fr; padding: 0 1; }
    PtyHistory Static { height: auto; }
    """
    _GUIDE = "Choose Inspect saved run to read fixed Bash fixture history. This is not current process status."

    def __init__(self, path, workspace, workspace_identity):
        super().__init__()
        self.path = path
        self.workspace = workspace
        self.workspace_identity = workspace_identity
        try:
            self.identity = bind_evidence(path, workspace)
        except (OSError, ValueError, RuntimeError):
            self.identity = None
        self._generation = 0

    def compose(self):
        yield Button("Inspect saved run", id="pty-inspect", variant="primary")
        yield Static(self._GUIDE, id="pty-history-status", markup=False)
        yield Static("", id="pty-history-summary", markup=False)

    def clear_preview(self):
        self._generation += 1
        self.query_one("#pty-history-status", Static).update(self._GUIDE)
        self.query_one("#pty-history-summary", Static).update("")

    def _snapshot(self):
        if self.identity is None or self.workspace.identity() != self.workspace_identity:
            raise ValueError("original selection unavailable")
        if bind_evidence(self.path, self.workspace) != self.identity:
            raise ValueError("original selection changed")
        history = read_evidence(self.path, identity=self.identity)
        if self.workspace.identity() != self.workspace_identity:
            raise ValueError("original workspace changed")
        return history

    @on(Button.Pressed, "#pty-inspect")
    def inspect(self, event):
        event.stop()
        if event.button.disabled:
            return
        self.clear_preview()
        event.button.disabled = True
        self.query_one("#pty-history-status", Static).update("Reading the saved fixture history…")
        self._inspect(self._generation)

    @work(group="pty-history")
    async def _inspect(self, generation):
        try:
            report = await asyncio.to_thread(self._snapshot)
        except (OSError, ValueError, RuntimeError):
            report = None
        if not self.is_mounted:
            return
        self.query_one("#pty-inspect", Button).disabled = False
        if generation != self._generation:
            return
        status = self.query_one("#pty-history-status", Static)
        if report is None:
            status.update("Saved history unavailable, invalid, or changed. Check the original selection and restart the cockpit.")
            return
        status.update("Historical fixture evidence only. No process was contacted.")
        observations = " → ".join(report["observations"]) or "none saved"
        outcome = ("Fixture owner recorded a state-preserving run and cleanup."
                   if report["state"] == "verified" else "Incomplete record; no finished result was saved.")
        self.query_one("#pty-history-summary", Static).update(f"Saved observations: {observations}\n{outcome}")
