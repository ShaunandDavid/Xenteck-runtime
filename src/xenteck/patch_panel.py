"""Opt-in cockpit view of an exact multi-file Git review."""
import json
from rich.text import Text

from textual import events, on, work
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Select, Static, TabbedContent

from . import review_view

_GUIDE = "Select Verify review to list changed files; no content opens automatically."


class PatchPanel(VerticalScroll):
    DEFAULT_CSS = """
    PatchPanel { height: 1fr; padding: 0 1; }
    PatchPanel Horizontal { height: auto; }
    PatchPanel Static { height: auto; }
    PatchPanel Button { width: 1fr; min-width: 8; }
    """

    def __init__(self, repository, selection):
        super().__init__()
        self.repository, self.selection = repository, selection
        self._generation = 0
        self._busy = False
        self._allowed = ()
        self._offset = self._next = None

    def compose(self):
        yield Button("Verify review", id="patch-verify", variant="primary")
        yield Select([], prompt="Choose one verified path", id="patch-file")
        with Horizontal():
            yield Button("Read first", id="patch-first")
            yield Button("Previous", id="patch-prev")
            yield Button("Next", id="patch-next")
        yield Static(_GUIDE, id="patch-status", markup=False)
        yield Static("", id="patch-text", markup=False)

    def _write(self, part, text):
        self.query_one("#patch-" + part, Static).update(text)

    def _active(self):
        return (self.is_mounted and self.screen is self.app.screen
                and self.app.query_one("#panels", TabbedContent).active == "patch-tab")

    def _focused(self):
        focused = self.screen.focused
        return self._active() and focused is not None and (focused is self or self in focused.ancestors)

    def clear_review(self):
        if not self.is_mounted:
            return
        self._generation += 1
        self._allowed = ()
        self._offset = self._next = None
        self.query_one("#patch-file", Select).set_options([])
        self._write("status", _GUIDE)
        self._write("text", "")

    @on(events.DescendantBlur)
    def _blur(self):
        self.call_after_refresh(self._clear_if_unfocused)

    def _clear_if_unfocused(self):
        if self.is_mounted and not self._focused():
            self.clear_review()

    @on(Select.Changed, "#patch-file")
    def _choose_path(self, event):
        if event.value != self.query_one("#patch-file", Select).value:
            return
        self._generation += 1
        self._offset = self._next = None
        self._write("text", "")
        if event.value in self._allowed:
            self._write("status", "Choose Read first to open only the selected diff.")

    @on(Button.Pressed)
    def read(self, event):
        event.stop()
        if self._busy or not self._focused():
            return
        path = self.query_one("#patch-file", Select).value
        match event.button.id:
            case "patch-verify":
                path, offset = None, 0
            case "patch-first" if path in self._allowed:
                offset = 0
            case "patch-prev" if path in self._allowed and self._offset:
                offset = self._offset - review_view.PAGE
            case "patch-next" if path in self._allowed and self._next is not None:
                offset = self._next
            case _:
                return
        self._generation += 1
        self._busy = True
        self._write("text", "")
        self._write("status", "Verifying the exact private review…")
        self._read(self._generation, path, offset)

    @work(group="patch-review")
    async def _read(self, generation, path, offset):
        try:
            result = await review_view.inspect(self.repository, self.selection, path=path, offset=offset)
        except (OSError, ValueError, RuntimeError):
            result = None
        finally:
            self._busy = False
        if not self.is_mounted or generation != self._generation or not self._focused():
            return
        if result is None:
            self.clear_review()
            self._write("status", "Review unavailable or changed. Check the exact bundle and clean baseline.")
        elif path is None:
            self._offset = self._next = None
            self._allowed = tuple(row["path"] for row in result["paths"])
            self.query_one("#patch-file", Select).set_options(
                [(Text(json.dumps(value, ensure_ascii=True)), value) for value in self._allowed])
            self._write("status", f"Verified {len(self._allowed)} changed files. Choose a file, then Read first.")
        else:
            self._offset, self._next = offset, result["next"]
            self._write("status", f"Read-only diff · range [{offset}, {result['end']}) of {result['total']}")
            # Preserve line layout while preventing text from rendering controls or Rich markup.
            self._write("text", "\n".join(json.dumps(line, ensure_ascii=True)[1:-1]
                                        for line in result["text"].split("\n")))
