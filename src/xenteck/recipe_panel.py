"""Deliberate preview of a single private recipe, with no execution controls."""
from textual import on, work
from textual.containers import VerticalScroll
from textual.widgets import Button, Static

from .test_recipe import preview_bound_recipe


class RecipePreview(VerticalScroll):
    DEFAULT_CSS = """
    RecipePreview { height: 1fr; padding: 0 1; }
    RecipePreview Static { height: auto; }
    """
    _GUIDE = "Choose Preview recipe to review the configured test selection. Nothing is run or approved."

    def __init__(self, path, workspace, identity):
        super().__init__()
        self.path = path
        self.workspace = workspace
        self.identity = identity
        self._generation = 0
        self._busy = False

    def compose(self):
        yield Button("Preview recipe", id="recipe-preview", variant="primary")
        yield Static(self._GUIDE, id="recipe-message", markup=False)
        yield Static("", id="recipe-result", markup=False)

    def clear_preview(self):
        self._generation += 1
        self.query_one("#recipe-result", Static).update("")
        self.query_one("#recipe-message", Static).update(self._GUIDE)

    @on(Button.Pressed, "#recipe-preview")
    def inspect(self, event):
        event.stop()
        if self._busy:
            return
        self.clear_preview()
        self._busy = True
        event.button.disabled = True
        self.query_one("#recipe-message", Static).update("Reading the private recipe and computing its snapshot…")
        self._read(self._generation)

    @work(group="recipe-preview")
    async def _read(self, generation):
        try:
            result = await preview_bound_recipe(self.path, self.workspace, self.identity)
        except (OSError, ValueError, RuntimeError):
            result = None
        finally:
            self._busy = False
        if not self.is_mounted:
            return
        self.query_one("#recipe-preview", Button).disabled = False
        if generation != self._generation:
            return
        message = self.query_one("#recipe-message", Static)
        if result is None:
            message.update("Recipe unavailable, invalid, or changed. Check the private file and original workspace, then preview again.")
            return
        message.update("Read-only snapshot. This preview does not approve or run tests.")
        lines = [f"Image digest: {result['image_digest']}", f"Snapshot SHA-256: {result['snapshot']}",
                 f"Timeout: {result['timeout']:g} seconds", f"Selected Python files ({len(result['paths'])}):",
                 *(f"  {path}" for path in result["paths"])]
        self.query_one("#recipe-result", Static).update("\n".join(lines))
