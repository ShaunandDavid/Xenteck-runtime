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

    def __init__(self, path, workspace, identity, *, receipt_search=None):
        super().__init__()
        self.path = path
        self.workspace = workspace
        self.identity = identity
        self.receipt_search = receipt_search
        self._generation = 0
        self._busy = False
        self._reviewed = None

    def compose(self):
        yield Button("Preview recipe", id="recipe-preview", variant="primary")
        if self.receipt_search is not None:
            yield Button("Use snapshot in receipt search", id="recipe-to-receipts", disabled=True)
        yield Static(self._GUIDE, id="recipe-message", markup=False)
        yield Static("", id="recipe-result", markup=False)

    def clear_preview(self):
        self._generation += 1
        self._reviewed = None
        self.query_one("#recipe-result", Static).update("")
        self.query_one("#recipe-message", Static).update(self._GUIDE)
        self._sync()

    def _sync(self):
        self.query_one("#recipe-preview", Button).disabled = self._busy
        for button in self.query("#recipe-to-receipts"):
            button.disabled = self._busy or self._reviewed is None

    @on(Button.Pressed, "#recipe-preview")
    def inspect(self, event):
        event.stop()
        if self._busy:
            return
        self.clear_preview()
        self._busy = True
        self._sync()
        self.query_one("#recipe-message", Static).update("Reading the private recipe and computing its snapshot…")
        self._read(self._generation)

    @on(Button.Pressed, "#recipe-to-receipts")
    def transfer(self, event):
        event.stop()
        if self._busy or self._reviewed is None:
            return
        self._busy = True
        self._sync()
        self.query_one("#recipe-message", Static).update("Rechecking the exact snapshot before opening receipt search…")
        self._read(self._generation, expected=self._reviewed)

    @work(group="recipe-preview")
    async def _read(self, generation, *, expected=None):
        try:
            result = await preview_bound_recipe(self.path, self.workspace, self.identity)
        except (OSError, ValueError, RuntimeError):
            result = None
        finally:
            self._busy = False
        if not self.is_mounted:
            return
        self._sync()
        if generation != self._generation:
            return
        message = self.query_one("#recipe-message", Static)
        if expected is not None:
            if result != expected:
                self.clear_preview()
                message.update("Inputs changed or became unavailable. Preview the recipe again before searching.")
            elif not self.receipt_search(expected["snapshot"]):
                self.clear_preview()
                message.update("Recipe handoff cancelled. Preview the recipe again before searching.")
            return
        if result is None:
            message.update("Recipe unavailable, invalid, or changed. Check the private file and original workspace, then preview again.")
            return
        message.update("Read-only snapshot. This preview does not approve or run tests.")
        lines = [f"Image digest: {result['image_digest']}", f"Snapshot SHA-256: {result['snapshot']}",
                 f"Timeout: {result['timeout']:g} seconds", f"Selected Python files ({len(result['paths'])}):",
                 *(f"  {path}" for path in result["paths"])]
        if "cases" in result:
            lines.extend([f"Exact unittest methods ({len(result['cases'])}):",
                          *(f"  {case}" for case in result["cases"])])
        self.query_one("#recipe-result", Static).update("\n".join(lines))
        self._reviewed = result
        self._sync()
