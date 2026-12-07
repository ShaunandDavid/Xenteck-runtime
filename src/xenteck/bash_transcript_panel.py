"""Operator-only paged review of one exact completed Bash capture."""
import asyncio
from dataclasses import dataclass
import json

from textual import events, on, work
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Static

from . import bash_job, bash_recipe, bash_transcript
from .local_paths import _path


@dataclass(frozen=True)
class TranscriptSelection:
    receipt: str
    capture: str
    receipt_pin: str
    capture_pin: str

    def __post_init__(self):
        if not all(bash_recipe._pin(pin) for pin in (self.receipt_pin, self.capture_pin)):
            raise ValueError("Supply exact SHA-256 pins for both saved files.")
        for source in (self.receipt, self.capture):
            _path(source)  # Validate spelling only. Do not read at startup.


class BashTranscriptPanel(VerticalScroll):
    DEFAULT_CSS = """
    BashTranscriptPanel { height: 1fr; padding: 0 1; }
    BashTranscriptPanel Horizontal { height: auto; }
    BashTranscriptPanel Static { height: auto; }
    BashTranscriptPanel Button { width: 1fr; min-width: 8; }
    """
    _GUIDE = "Choose Read first to reveal one escaped page of verified saved output."
    _PAGE = 256

    def __init__(self, selection, workspace, identity):
        super().__init__()
        self.selection, self.workspace, self.identity = selection, workspace, identity
        self._generation = 0
        self._offset = self._next = None
        self._reading = False

    def compose(self):
        with Horizontal():
            yield Button("Read first", id="transcript-first", variant="primary")
            yield Button("Previous", id="transcript-prev")
            yield Button("Next", id="transcript-next")
        yield Static(self._GUIDE, id="transcript-status", markup=False)
        yield Static("", id="transcript-text", markup=False)

    def clear_page(self):
        self._generation += 1
        self._offset = self._next = None
        self.query_one("#transcript-status", Static).update(self._GUIDE)
        self.query_one("#transcript-text", Static).update("")

    def verify_page(self, offset):
        if self.workspace.identity() != self.identity:
            raise ValueError("Original workspace changed.")
        selection = self.selection
        page = bash_transcript.inspect(
            self.workspace, selection.receipt, selection.capture, selection.receipt_pin,
            bash_job._DOCKER_IMAGE_IDS, bash_job._OUTPUT,
            transcript_pin=selection.capture_pin, offset=offset, limit=self._PAGE,
        )
        if self.workspace.identity() != self.identity:
            raise ValueError("Original workspace changed.")
        return page

    def _has_focus(self):
        focused = self.screen.focused
        return self.screen is self.app.screen and focused is not None and (
            focused is self or self in focused.ancestors
        )

    @on(events.DescendantBlur)
    def _on_page_blur(self):
        self.call_after_refresh(self._clear_if_unfocused)

    def _clear_if_unfocused(self):
        if self.is_mounted and not self._has_focus():
            self.clear_page()

    @on(Button.Pressed)
    def read(self, event):
        event.stop()
        if self._reading:
            return
        match event.button.id:
            case "transcript-first":
                offset = 0
            case "transcript-prev" if self._offset:
                offset = max(0, self._offset - self._PAGE)
            case "transcript-next" if self._next is not None:
                offset = self._next
            case _:
                return
        self.clear_page()
        self._reading = True
        self.query_one("#transcript-status", Static).update("Verifying the pinned saved files…")
        self._read_page(self._generation, offset)

    @work(group="bash-transcript")
    async def _read_page(self, generation, offset):
        try:
            page = await asyncio.to_thread(self.verify_page, offset)
        except (OSError, ValueError, RuntimeError):
            page = None
        self._reading = False
        if not self.is_mounted or generation != self._generation:
            return
        if not self._has_focus():
            self.clear_page()
            return
        status = self.query_one("#transcript-status", Static)
        if page is None:
            status.update("Saved output unavailable, invalid, or changed. Check both exact files.")
            return
        self._offset, self._next = page["offset"], page["next_offset"]
        payload = page["text"]
        position = f"range [{offset}, {offset + len(payload)}) of {page['output_codepoints']}"
        status.update(f"Saved output only • exit {page['exit_code']} • {position} • " +
                      ("more available" if self._next is not None else "end of output"))
        self.query_one("#transcript-text", Static).update(json.dumps(payload, ensure_ascii=True))
