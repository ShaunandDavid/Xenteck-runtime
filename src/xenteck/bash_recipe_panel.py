"""Local, nonauthorizing review of one exact private saved Bash recipe."""
import asyncio
from dataclasses import dataclass
import json

from textual import events, on, work
from textual.containers import VerticalScroll
from textual.widgets import Button, Static, TabbedContent

from . import bash_job, bash_recipe
from .local_paths import _path


@dataclass(frozen=True)
class BashRecipeSelection:
    path: str
    sha256: str

    def __post_init__(self):
        _path(self.path)  # Validate spelling only; no file access at startup.
        if not bash_recipe._pin(self.sha256):
            raise ValueError("Supply the exact saved Bash recipe SHA-256.")


class BashRecipePanel(VerticalScroll):
    DEFAULT_CSS = """
    BashRecipePanel { height: 1fr; padding: 0 1; }
    BashRecipePanel Static { height: auto; }
    """
    _GUIDE = "Choose Preview to check one exact saved recipe. Nothing is executed."

    def __init__(self, selection, workspace, identity):
        super().__init__()
        self.selection, self.workspace, self.identity = selection, workspace, identity
        self._generation = 0
        self._reading = False

    def compose(self):
        yield Button("Preview", id="bash-recipe-preview", variant="primary")
        yield Static(self._GUIDE, id="bash-recipe-status", markup=False)
        yield Static("", id="bash-recipe-result", markup=False)

    def clear_preview(self):
        self._generation += 1
        self.query_one("#bash-recipe-status", Static).update(self._GUIDE)
        self.query_one("#bash-recipe-result", Static).update("")

    def _visible(self):
        return (self.screen is self.app.screen
                and self.screen.query_one("#panels", TabbedContent).active == "bash-recipe-tab"
                and self.screen.focused is self.query_one("#bash-recipe-preview", Button))

    @on(events.DescendantBlur)
    def _on_preview_blur(self):
        self.call_after_refresh(self._clear_if_unfocused)

    def _clear_if_unfocused(self):
        if self.is_mounted and not self._visible():
            self.clear_preview()

    @on(Button.Pressed, "#bash-recipe-preview")
    def preview(self, event):
        event.stop()
        if self._reading or not self._visible():
            return
        self.clear_preview()
        self._reading = True
        self.query_one("#bash-recipe-status", Static).update("Checking the saved recipe and selected files…")
        self._read(self._generation)

    def _validate(self):
        if self.workspace.identity() != self.identity:
            raise ValueError("Original workspace changed.")
        report = asyncio.run(bash_recipe.preview(self.workspace, self.selection.path, bash_job._review,
                                                 recipe_pin=self.selection.sha256))
        if self.workspace.identity() != self.identity:
            raise ValueError("Original workspace changed.")
        return report

    @work(group="bash-recipe-preview")
    async def _read(self, generation):
        try:
            report = await asyncio.to_thread(self._validate)
        except (OSError, ValueError):
            report = None
        finally:
            self._reading = False
        if not self.is_mounted or self._generation != generation or not self._visible():
            return
        status = self.query_one("#bash-recipe-status", Static)
        if report is None:
            status.update("Preview unavailable. Check the saved recipe pin, private location and current inputs.")
            return
        contract = report["run_contract"]
        payload = {"script": contract["script"], "files": contract["files"],
                   "timeout_seconds": contract["timeout"], "image": contract["image"],
                   "recipe_run_sha256": report["recipe_run_sha256"]}
        status.update("Preview only. No execution or approval. Review and authorize separately.")
        self.query_one("#bash-recipe-result", Static).update(json.dumps(payload, indent=2, ensure_ascii=True))
