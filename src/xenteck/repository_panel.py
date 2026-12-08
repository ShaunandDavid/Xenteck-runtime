"""Deliberate operator-only review over the already scoped local Git reader."""
import stat

from rich.text import Text
from textual import on, work
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Select, Static, TabbedContent

from .repository import RepositoryError


class RepositoryPanel(VerticalScroll):
    DEFAULT_CSS = """
    RepositoryPanel { height: 1fr; padding: 0 1; }
    RepositoryPanel .branch-choices { height: auto; }
    RepositoryPanel .branch-choices Select { width: 1fr; }
    RepositoryPanel Static { height: auto; }
    """
    _GUIDE = "List branches explicitly, then select two pins. This view does not change Git."

    def __init__(self, repository, *, show_file_text=False):
        super().__init__()
        self.repository = repository
        self._pins = {}
        self._anchor = None
        self._busy = False
        self._selection_epoch = 0
        self.show_file_text = show_file_text
        self._file_pair = None
        self._paths = frozenset()
        self._file_epoch = 0

    def compose(self):
        with Horizontal(classes="actions"):
            yield Button("List branches", id="repo-list")
            yield Button("Inspect changed paths", id="repo-inspect", disabled=True)
        with Horizontal(classes="branch-choices"):
            yield Select([], prompt="Choose left branch", id="repo-left", disabled=True)
            yield Select([], prompt="Choose right branch", id="repo-right", disabled=True)
        yield Static(self._GUIDE, id="repo-message", markup=False)
        yield Static("", id="repo-selection", markup=False)
        if self.show_file_text:
            with Horizontal(classes="branch-choices"):
                yield Select([], prompt="Choose a listed changed file", id="repo-file", disabled=True)
                yield Button("Preview committed text", id="repo-preview", disabled=True)
            yield Static("", id="repo-preview-status", markup=False)
            yield Static("", id="repo-preview-text", markup=False)
        yield Static("", id="repo-paths", markup=False)
        yield Static("", id="repo-branches", markup=False)

    def _marker(self):
        repo = self.repository
        if repo.workspace.identity() != repo.identity:
            raise RepositoryError("checkout identity changed")
        meta = repo.gitdir.lstat()
        if not stat.S_ISDIR(meta.st_mode):
            raise RepositoryError("the Git directory changed")
        return meta.st_dev, meta.st_ino

    def _write(self, selector, text):
        self.query_one(selector, Static).update(text)

    def _pair(self):
        left = self.query_one("#repo-left", Select).selection
        right = self.query_one("#repo-right", Select).selection
        if left in self._pins and right in self._pins:
            return left, right, self._pins[left], self._pins[right]
        return None

    def _file_path(self):
        if (not self.show_file_text or self._file_pair is None or self._pair() != self._file_pair
                or self.app.query_one("#panels", TabbedContent).active != "repository-tab"):
            return None
        path = self.query_one("#repo-file", Select).selection
        return path if path in self._paths else None

    def clear_file_review(self):
        """Invalidate content and the explicit path inventory without querying Git."""
        if not self.show_file_text or not self.is_mounted:
            return
        self._file_epoch += 1
        self._file_pair = None
        self._paths = frozenset()
        picker = self.query_one("#repo-file", Select)
        picker.set_options([])
        picker.disabled = True
        self._write("#repo-preview-status", "")
        self._write("#repo-preview-text", "")
        self._sync_actions()

    def _sync_actions(self):
        self.query_one("#repo-list", Button).disabled = self._busy
        self.query_one("#repo-inspect", Button).disabled = self._busy or self._pair() is None
        if self.show_file_text:
            self.query_one("#repo-preview", Button).disabled = self._busy or self._file_path() is None

    def _clear_inventory(self):
        self.clear_file_review()
        self._pins = {}
        self._anchor = None
        self._selection_epoch += 1
        for name in ("#repo-left", "#repo-right"):
            select = self.query_one(name, Select)
            select.set_options([])
            select.disabled = True
        for name in ("#repo-selection", "#repo-paths", "#repo-branches"):
            self._write(name, "")

    @on(Select.Changed, "#repo-left, #repo-right")
    def _changed_selection(self):
        self._selection_epoch += 1
        self.clear_file_review()
        self._write("#repo-paths", "")
        pair = self._pair()
        self._write("#repo-selection", "" if pair is None else
                    f"Left: {pair[0]}  {pair[2]}\nRight: {pair[1]}  {pair[3]}")
        if self._anchor is not None and not self._busy:
            self._write("#repo-message", "Use Inspect changed paths when both branches are selected.")
        self._sync_actions()

    @on(Button.Pressed, "#repo-list")
    def list_branches(self, event):
        event.stop()
        if self._busy:
            return
        self._clear_inventory()
        self._busy = True
        self._write("#repo-message", "Reading local branch metadata…")
        self._sync_actions()
        self._read(None, self._selection_epoch, self._file_epoch)

    @on(Button.Pressed, "#repo-inspect")
    def inspect_paths(self, event):
        event.stop()
        pair = self._pair()
        if self._busy or pair is None:
            return
        self.clear_file_review()
        self._busy = True
        self._write("#repo-paths", "")
        self._write("#repo-message", "Checking selected pins and reading changed paths…")
        self._sync_actions()
        self._read(pair, self._selection_epoch, self._file_epoch)

    @work(group="repository-review")
    async def _read(self, pair, generation, file_generation):
        try:
            anchor = self._marker()
            if pair is not None and anchor != self._anchor:
                raise RepositoryError("Git directory changed")
            if pair is None:
                result = await self.repository.branches()
            else:
                result = await self.repository.changed_paths(*pair)
            if self._marker() != anchor:
                raise RepositoryError("Git directory changed")
        except (OSError, RepositoryError, ValueError):
            result = None
        finally:
            self._busy = False
        if not self.is_mounted:
            return
        if result is None:
            self._clear_inventory()
            self._write("#repo-message", "Repository unavailable or pins changed. Use List branches again; restart if the workspace was replaced.")
        elif pair is None:
            self._anchor = anchor
            self._pins = {branch["name"]: branch["commit"] for branch in result["branches"]}
            options = [(Text(name), name) for name in self._pins]
            for name in ("#repo-left", "#repo-right"):
                select = self.query_one(name, Select)
                select.set_options(options)
                select.disabled = not options
            head = result["head"]
            heading = f"HEAD: {head['state']}  {head['commit']}"
            if head["branch"] is not None:
                heading += f"  ({head['branch']})"
            self._write("#repo-branches", "\n".join(
                [heading, *(f"{name}  {pin}" for name, pin in self._pins.items())]))
            self._write("#repo-message", "Choose the left and right branches." if options else
                        "No local branches to compare.")
        elif generation == self._selection_epoch and pair == self._pair():
            entries = result["paths"]
            omitted = result["omitted_path_count"]
            lines = [f"{len(entries)} visible path(s); {omitted} protected or unrepresentable path(s) omitted."]
            lines.extend(f"{entry['status']}: {entry['path']}" for entry in entries)
            self._write("#repo-paths", "\n".join(lines))
            self._write("#repo-message", "Pinned tree comparison (read-only).")
            if (self.show_file_text and file_generation == self._file_epoch
                    and self.app.query_one("#panels", TabbedContent).active == "repository-tab"):
                self._file_pair = pair
                self._paths = frozenset(e["path"] for e in entries)
                picker = self.query_one("#repo-file", Select)
                picker.set_options([(Text(e["path"]), e["path"]) for e in entries])
                picker.disabled = not entries
        else:
            self._write("#repo-message", "Selections changed. Use Inspect changed paths again.")
        self._sync_actions()


    @on(Select.Changed, "#repo-file")
    def _path_changed(self):
        if self._file_pair is None:
            return
        self._file_epoch += 1
        self._write("#repo-preview-status", "")
        self._write("#repo-preview-text", "")
        self._sync_actions()

    @on(Button.Pressed, "#repo-preview")
    def _preview_selected(self, event):
        event.stop()
        path = self._file_path()
        if self._busy or path is None:
            return
        self._busy = True
        self._write("#repo-preview-text", "")
        self._write("#repo-preview-status", "Reading selected committed text…")
        self._sync_actions()
        self._read_file(self._file_pair, path, self._file_epoch)

    @work(group="repository-review")
    async def _read_file(self, pair, path, generation):
        try:
            if generation != self._file_epoch or path != self._file_path() or pair != self._file_pair:
                return
            anchor = self._marker()
            if anchor != self._anchor:
                raise RepositoryError("Git directory changed")
            result = await self.repository.branch_file(*pair, path)
            if self._marker() != anchor or result["path"] != path:
                raise RepositoryError("Git directory or selection changed")
        except (OSError, RepositoryError, ValueError):
            result = None
        finally:
            self._busy = False
            if self.is_mounted:
                self._sync_actions()
        if (not self.is_mounted or generation != self._file_epoch
                or path != self._file_path() or pair != self._file_pair):
            return
        if result is None:
            self.clear_file_review()
            self._write("#repo-preview-status", "Committed text unavailable. Inspect changed paths again.")
            return
        completeness = "truncated" if result["truncated"] else "complete"
        status = str(result["status"]).replace("_", " ")
        left, right = result["left_mode"] or "absent", result["right_mode"] or "absent"
        self._write("#repo-preview-status", f"{path}: {status}; {left} → {right}; {completeness}.")
        self._write("#repo-preview-text", result["preview"] or "No text difference to display.")
