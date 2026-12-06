"""Opt-in terminal review of one pinned staged/unstaged Git text path."""
from textual import on, work
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Input, Static, TabbedContent

from .repository import RepositoryError, _valid_path


class WorktreePanel(VerticalScroll):
    DEFAULT_CSS = """
    WorktreePanel { height: 1fr; padding: 0 1; }
    WorktreePanel #worktree-path { width: 1fr; }
    WorktreePanel Static { height: auto; }
    """
    _GUIDE = "Pin local HEAD, enter one tracked relative path, then select Compare file."

    def __init__(self, repository):
        super().__init__()
        self.repository = repository
        self._pin = self._anchor = None
        self._busy = False
        self._epoch = 0

    def compose(self):
        with Horizontal(classes="actions"):
            yield Button("Pin HEAD", id="worktree-pin")
            yield Input(placeholder="Exact tracked path", id="worktree-path", max_length=512)
            yield Button("Compare file", id="worktree-compare", disabled=True)
        yield Static(self._GUIDE, id="worktree-message", markup=False)
        yield Static("", id="worktree-head", markup=False)
        yield Static("", id="worktree-staged", markup=False)
        yield Static("", id="worktree-unstaged", markup=False)

    def _write(self, selector, text):
        self.query_one(selector, Static).update(text)

    def _active(self):
        return (self.is_mounted and self.screen is self.app.screen
                and self.app.query_one("#panels", TabbedContent).active == "worktree-tab")

    def _path(self):
        value = self.query_one("#worktree-path", Input).value
        return value if _valid_path(value) and value.isprintable() else None

    def _sync(self):
        if self.is_mounted:
            self.query_one("#worktree-pin", Button).disabled = self._busy
            self.query_one("#worktree-compare", Button).disabled = (
                self._busy or self._pin is None or self._path() is None)

    def _clear_diff(self):
        self._write("#worktree-staged", "")
        self._write("#worktree-unstaged", "")

    def clear_review(self):
        if not self.is_mounted:
            return
        self._epoch += 1
        self._pin = self._anchor = None
        self._write("#worktree-head", "")
        self._write("#worktree-message", self._GUIDE)
        self._clear_diff()
        self._sync()

    @on(Input.Changed, "#worktree-path")
    def _changed_path(self):
        self._epoch += 1
        self._clear_diff()
        self._write("#worktree-message", self._GUIDE if self._pin is None else
                    "Select Compare file to review this path. No Git changes are made.")
        self._sync()

    @on(Button.Pressed, "#worktree-pin")
    def _request_pin(self, event):
        event.stop()
        if self._busy or not self._active():
            return
        self.clear_review()
        self._busy = True
        self._write("#worktree-message", "Reading local HEAD metadata…")
        self._sync()
        self._read(self._epoch, None, None)

    @on(Button.Pressed, "#worktree-compare")
    def _compare(self, event):
        event.stop()
        path = self._path()
        if self._busy or self._pin is None or path is None or not self._active():
            return
        self._busy = True
        self._clear_diff()
        self._write("#worktree-message", "Comparing the exact path against pinned HEAD…")
        self._sync()
        self._read(self._epoch, self._pin, path)

    @work(group="worktree-review")
    async def _read(self, epoch, pin, path):
        try:
            if epoch != self._epoch or not self._active():
                return
            anchor = self.repository._gitdir_identity()
            if pin is None:
                result = await self.repository.head_pin()
            else:
                if anchor != self._anchor:
                    raise RepositoryError("Git directory changed after pinning HEAD")
                result = await self.repository.worktree_file(pin, path)
                if (result["head_commit"], result["path"]) != (pin, path):
                    raise RepositoryError("Git review selection changed")
            if self.repository._gitdir_identity() != anchor:
                raise RepositoryError("Git directory changed")
        except (OSError, ValueError, RepositoryError):
            result = None
        finally:
            self._busy = False
            self._sync()

        if epoch != self._epoch or not self._active() or (path is not None and self._path() != path):
            return
        if result is None:
            self.clear_review()
            self._write("#worktree-message", "Review unavailable. Pin HEAD again and check the selected tracked path.")
        elif pin is None:
            self._pin, self._anchor = result, anchor
            self._write("#worktree-head", f"Pinned HEAD: {result}")
            self._write("#worktree-message", "Enter one tracked path and select Compare file.")
        else:
            self._write("#worktree-message", "Read-only text preview. ␍ marks a CRLF line ending." +
                        (" The index records intent to add, not a staged file." if result["index_intent_to_add"] else ""))
            self._write("#worktree-staged", self._section(
                "Staged (HEAD → index)", result["staged"], result["head_mode"], result["index_mode"]))
            self._write("#worktree-unstaged", self._section(
                "Unstaged (index → worktree)", result["unstaged"], result["index_mode"], result["working_mode"]))
        self._sync()

    @staticmethod
    def _section(title, layer, old_mode, new_mode):
        status = layer["status"].replace("_", " ")
        limit = " · clipped" if layer["truncated"] else ""
        preview = layer["preview"].replace("\r\n", "␍\n")
        modes = f" · {old_mode or 'absent'} → {new_mode or 'absent'}"
        return f"{title}: {status}{limit}{modes}\n{preview or 'No text difference to display.'}"
