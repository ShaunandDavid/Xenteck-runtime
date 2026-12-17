"""Local terminal cockpit over the existing task ledger and approval broker."""
import argparse
from asyncio import to_thread
from contextlib import nullcontext
from difflib import unified_diff
import json
import os
import shutil
from pathlib import Path
from time import time

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult, ScreenStackError
from textual.css.query import NoMatches
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Select, Static, TabbedContent, TabPane

from .bash_recipe_panel import BashRecipePanel, BashRecipeSelection
from .bash_transcript_panel import BashTranscriptPanel, TranscriptSelection
from .cli import add_seat_options, build_runtime, new_task_profile, seat_options, status
from .execution_receipt import review_receipts
from .governed_surface import add_options, selected_gate
from .ledger import LIVE_REVIEW_SCOPE, TERMINAL, Conflict
from .patch_panel import PatchPanel
from .pending_panel import PendingReviewPanel, pending_observer
from .python_dependencies import dependency_walk
from .python_navigation import python_importers
from .receipt_panel import ReceiptComparison, ReceiptSearch
from .recipe_panel import RecipePreview
from .pty_panel import PtyHistory
from .repository import Repository
from .repository_panel import RepositoryPanel
from .review_view import ReviewSelection
from .source_matches import matches as literal_source_matches
from .source_rank import LANGUAGE_SUFFIXES
from .state import State
from .tool_activity import activity_text
from .tui_history import TaskHistoryPanel
from .worktree_panel import WorktreePanel
from .workspace import Workspace
from .workflow_handoff import bound_inspector
from .workflow_panel import WorkflowHandoffPanel, WorkflowProgressPanel, workflow_observer


def _json(value):
    return json.dumps(value, indent=2, ensure_ascii=True)


class ApprovalScreen(ModalScreen[str | None]):
    """Keep the exact task and operation visible until the operator decides."""
    BINDINGS = [Binding("escape", "dismiss_review", "Back")]
    CSS = """
    ApprovalScreen { align: center middle; }
    #review-panel { width: 92%; height: 84%; border: heavy $accent; background: $surface; padding: 1; }
    #review-body { height: 1fr; }
    #review-buttons { height: auto; }
    """
    def __init__(self, task, pending, diff, live_required):
        super().__init__()
        self.review_task, self.pending, self.diff, self.live_required = task, pending, diff, live_required

    def compose(self) -> ComposeResult:
        with Vertical(id="review-panel"):
            yield Static("Review one exact operation", markup=False)
            with VerticalScroll(id="review-body"):
                detail = {"task": self.review_task, "tool": self.pending["name"],
                          "operation": self.pending["operation"], "arguments": self.pending["arguments"]}
                yield Static(_json(detail), id="exact-proposal", markup=False)
                if self.diff:
                    # JSON escaping prevents repository text from emitting terminal controls.
                    yield Static("Diff preview (escaped lines):\n" + _json(self.diff), markup=False)
                if self.live_required:
                    yield Static("This task requires a signed human review. Local allow is disabled.", markup=False)
            with Horizontal(id="review-buttons"):
                yield Button("Allow once", id="allow", variant="success", disabled=self.live_required)
                yield Button("Deny", id="deny", variant="error")
                yield Button("Back", id="back")

    @on(Button.Pressed)
    def decide(self, event):
        decision = event.button.id
        if decision in {"allow", "deny"} and not (decision == "allow" and self.live_required):
            self.dismiss(decision)
        else:
            self.dismiss(None)

    def action_dismiss_review(self):
        self.dismiss(None)


_COMMAND_TABS = {
    "/task": "task-tab", "/audit": "audit-tab", "/queue": "queue-tab",
    "/history": "history-tab", "/source": "source-tab", "/workflows": "workflow-tab", "/pending": "pending-tab",
    "/repo": "repository-tab", "/test-recipe": "recipe-tab", "/pty-history": "pty-history-tab",
    "/find-receipts": "receipt-search-tab", "/worktree": "worktree-tab",
    "/bash-transcript": "bash-transcript-tab", "/patch-review": "patch-tab",
    "/bash-recipe": "bash-recipe-tab",
}
_PANE_INPUTS = {
    "/history": "#history-prefix", "/source": "#import-module",
    "/workflows": "#workflow-id", "/pending": "#pending-task-id",
    "/find-receipts": "#receipt-search-snapshot", "/worktree": "#worktree-path",
}
_COMMAND_FOCUS = {"/prompt": "#prompt", "/select": "#tasks", "/review": "#review"}
_OPTIONAL_GUIDE = {
    "/workflows": "Workflows is not enabled. Start the cockpit with --workflow-root.",
    "/pending": "Pending review is not enabled. Start with --show-pending-review and an existing local store.",
    "/repo": "Repository is not enabled. Start with --show-repository in a trusted checkout.",
    "/worktree": "Worktree review is not enabled. Start with --show-repository --show-worktree-review.",
    "/bash-recipe": "Bash recipe is not enabled. Start with --bash-recipe and the saved file pin.",
    "/bash-transcript": "Bash transcript is not enabled. Start with --bash-transcript and both saved file pins.",
    "/pty-history": "Terminal history is not enabled. Start with --pty-history for one private fixture record.",
    "/test-recipe": "Test recipe is not enabled. Start with --test-recipe for one private saved file.",
    "/find-receipts": "Receipt search is not enabled. Start with --receipt-store for one private directory.",
}


class SlashCommands(ModalScreen[str | None]):
    """A dedicated, deliberately opened navigation field; never a task prompt."""
    BINDINGS = [Binding("escape", "close_commands", "Back")]
    CSS = """
    SlashCommands { align: center middle; }
    #command-dialog {
        width: 90%; max-width: 72; height: 14; max-height: 92%;
        border: heavy $accent; background: $surface; padding: 1;
    }
    #command-guide { height: auto; }
    #command-scroll { height: 1fr; }
    """

    def __init__(self, available):
        super().__init__()
        self.available = frozenset(available)

    def compose(self) -> ComposeResult:
        with Vertical(id="command-dialog"):
            yield Static("Cockpit commands • Esc to close", markup=False)
            yield Input(placeholder="Type /help or a navigation command", id="slash-command", max_length=96)
            with VerticalScroll(id="command-scroll"):
                yield Static(self._help(), id="command-guide", markup=False)

    def _help(self):
        tabs = "  ".join(cmd for cmd in _COMMAND_TABS if cmd in self.available)
        return ("Views: " + tabs + "\n"
                "Focus: /prompt  /select  /review\n"
                "/review only focuses the Review button.\n"
                "Commands do not run or approve tasks.")

    def on_mount(self):
        self.query_one("#slash-command", Input).focus()

    @on(Input.Submitted, "#slash-command")
    def submit_command(self, event):
        event.stop()
        event.input.value = ""
        command = event.value
        if command in self.available:
            self.dismiss(command)
            return
        if command == "/help":
            notice = self._help()
        else:
            notice = _OPTIONAL_GUIDE.get(command, "Unknown command. Use one exact command from /help, without arguments.")
        self.query_one("#command-guide", Static).update(notice)

    def action_close_commands(self):
        self.dismiss(None)


class SourceReview(VerticalScroll):
    """Explicit local lookups only; task refresh and selection never read source."""

    DEFAULT_CSS = """
    SourceReview { height: 1fr; padding: 0 1; }
    SourceReview .source-fields { height: auto; }
    SourceReview .source-fields Input, SourceReview .source-fields Select { width: 1fr; }
    SourceReview #source-line, SourceReview #source-trace { height: auto; }
    SourceReview .source-literal-next { display: none; }
    SourceReview .source-literal-next.visible { display: block; }
    """

    def __init__(self, workspace, identity):
        super().__init__()
        self.workspace = workspace
        self.identity = identity
        self.candidates = []
        self.result_query = None
        self._trace_generation = 0
        self._literal_generation = 0
        self._literal_next = None
        self._literal_busy = False

    def compose(self) -> ComposeResult:
        with Horizontal(classes="source-fields"):
            yield Select([("Python importers", "imports"), ("Ranked source text", "rank"),
                          ("Exact literal sites", "literal")],
                         value="imports", allow_blank=False, id="source-mode")
            yield Select([("All source file types", "all"), *(
                (label.title(), label) for label in sorted(LANGUAGE_SUFFIXES)
            )], value="all", allow_blank=False, disabled=True, id="source-language")
        with Horizontal(classes="source-fields"):
            yield Input(placeholder="Python module (e.g. billing.rates)", max_length=180, id="import-module")
            yield Input(value=".", placeholder="Workspace directory", max_length=240, id="import-directory")
            yield Button("Find importers", id="find-importers", variant="primary")
        yield Button("Next sites", id="next-source-sites", disabled=True, classes="source-literal-next")
        yield Static("Search this workspace for absolute Python import spellings.",
                     id="source-message", markup=False)
        yield Select([], prompt="Choose a candidate", id="import-candidate")
        yield Button("Open exact line", id="open-import", disabled=True)
        yield Static("", id="source-line", markup=False)
        with Horizontal(classes="source-fields"):
            yield Input(placeholder="Python import root (e.g. src or .)", max_length=240, id="trace-import-root")
            yield Button("Trace dependencies", id="trace-source", disabled=True)
        yield Static("", id="source-trace", markup=False)

    def _check_workspace(self):
        if self.workspace.identity() != self.identity:
            raise ValueError("source workspace changed")

    def _query(self):
        mode = self.query_one("#source-mode", Select).value
        language = self.query_one("#source-language", Select).value
        raw = self.query_one("#import-module", Input).value
        query = raw if mode == "literal" else raw.strip()
        directory = self.query_one("#import-directory", Input).value.strip()
        return mode, language, query, directory

    def _clear(self):
        self._literal_generation += 1
        self._literal_next = None
        self.query_one("#next-source-sites", Button).disabled = True
        self.candidates = []
        self.result_query = None
        self.query_one("#import-candidate", Select).set_options([])
        self.query_one("#open-import", Button).disabled = True
        self.query_one("#source-line", Static).update("")
        self.clear_trace()

    @on(Input.Changed, "#import-module, #import-directory")
    @on(Select.Changed, "#source-mode, #source-language")
    def input_changed(self):
        self._clear()
        mode = self._query()[0]
        self.query_one("#source-language", Select).disabled = mode == "imports"
        self.query_one("#next-source-sites", Button).set_class(mode == "literal", "visible")
        self.query_one("#import-module", Input).placeholder = {
            "rank": "Source words (e.g. invoice tax)",
            "literal": "Exact text (case and spaces matter)",
            "imports": "Python module (e.g. billing.rates)",
        }[mode]
        label = {"literal": "Find exact sites", "rank": "Find matches", "imports": "Find importers"}[mode]
        self.query_one("#find-importers", Button).label = label
        self.query_one("#source-message", Static).update(f"{label} to search with these fields.")

    def leave_literal_source(self):
        if self._query()[0] == "literal":
            self._clear()
            self.query_one("#source-message", Static).update("Find exact sites to start a new search.")

    @on(Button.Pressed, "#next-source-sites")
    def next_literal_page(self, event):
        event.stop()
        if self.result_query == self._query() and self._literal_next is not None:
            self._start_literal(*self._literal_next)

    def _start_literal(self, after=0, expect=None):
        if self._literal_busy or self.app.query_one("#panels", TabbedContent).active != "source-tab":
            return
        self._clear()
        self._literal_busy = True
        self.query_one("#find-importers", Button).disabled = True
        self.query_one("#source-message", Static).update("Checking exact source sites…")
        self._run_literal(self._literal_generation, self._query(), after, expect, self.app.screen)

    @work(group="literal-source-page")
    async def _run_literal(self, generation, query, after, expect, screen):
        _, language, literal, directory = query
        report = None
        try:
            self._check_workspace()
            report = await to_thread(literal_source_matches, self.workspace, directory, literal,
                                     language=None if language == "all" else language,
                                     after=after, expect=expect)
            self._check_workspace()
        except (OSError, ValueError):
            report = None
        finally:
            self._literal_busy = False
            self.query_one("#find-importers", Button).disabled = False
        if generation != self._literal_generation or query != self._query():
            return
        if self.app.screen is not screen or screen.query_one("#panels", TabbedContent).active != "source-tab":
            self.leave_literal_source()
            return
        message = self.query_one("#source-message", Static)
        if report is None:
            message.update("Source scan changed or is unavailable. Find exact sites again."
                           if after else "Search unavailable. Check exact text (1–128 printable characters), "
                           "the language filter and the confined workspace directory.")
            return
        self.result_query = query
        self.candidates = report["matches"]
        self.query_one("#import-candidate", Select).set_options([
            (Text(f'{_json(item["path"])}:{item["line"]}:{item["column"]}'), index)
            for index, item in enumerate(self.candidates)
        ])
        count = report["visible_sites"]
        shown = (f"Sites {after + 1}–{after + len(self.candidates)} of {count} observed."
                 if count else "No exact sites observed.")
        notices = {
            "file_limit": "file limit",
            "walk_limit": "directory scan limit",
            "site_limit": "site limit",
            "unavailable_input": "unavailable input",
        }
        reasons = ", ".join(notices[reason] for reason in report["incomplete_reasons"])
        message.update(f"{shown} Partial scan: {reasons}." if reasons else shown)
        if report["next_after"] is not None:
            self._literal_next = report["next_after"], report["snapshot_sha256"]
            self.query_one("#next-source-sites", Button).disabled = False

    def _selected_line(self, selected):
        if self.result_query != self._query() or type(selected) is not int or not 0 <= selected < len(self.candidates):
            return None
        item = self.candidates[selected]
        return item if item["line"] is not None else None

    @on(Select.Changed, "#import-candidate")
    def candidate_changed(self, event):
        self.query_one("#open-import", Button).disabled = self._selected_line(event.value) is None
        self.query_one("#source-line", Static).update("")
        self.clear_trace()

    def _trace_selection(self):
        item = self._selected_line(self.query_one("#import-candidate", Select).value)
        root = self.query_one("#trace-import-root", Input).value.strip()
        if self._query()[0] != "literal" and item is not None and root and item["path"].endswith(".py"):
            return item, root
        return None

    @on(Input.Changed, "#trace-import-root")
    def clear_trace(self):
        self._trace_generation += 1
        self.query_one("#source-trace", Static).update("")
        self.query_one("#trace-source", Button).disabled = self._trace_selection() is None

    @on(Button.Pressed, "#trace-source")
    def trace(self, event):
        event.stop()
        self.clear_trace()
        selected = self._trace_selection()
        if selected is not None and self.app.query_one("#panels", TabbedContent).active == "source-tab":
            self._run_trace(self._trace_generation, *selected, self.app.screen)

    @work(exclusive=True, group="python-source-trace")
    async def _run_trace(self, generation, item, root, screen):
        def current():
            if (generation != self._trace_generation or self.app.screen is not screen
                    or screen.query_one("#panels", TabbedContent).active != "source-tab"):
                return False
            selection = self._trace_selection()
            return selection is not None and selection[0] is item and selection[1] == root

        if not current():
            return
        try:
            self._check_workspace()
            view = self.query_one("#source-trace", Static)
            view.update("Tracing the pinned file…")
            report = await to_thread(dependency_walk, self.workspace, item["path"], root, item["sha256"], 2,
                                     expected_workspace=self.identity)
            self._check_workspace()
        except (OSError, ValueError):
            if current():
                self.query_one("#source-trace", Static).update(
                    "Trace unavailable. Check the import root or search again for current source."
                )
            return
        if not current():
            return

        # Only paths and locations are displayed; never excerpts, aliases, or
        # dynamic import arguments. JSON quoting escapes control characters.
        edges = report["imports"]
        nodes = report["nodes"]
        lines = [f'Static candidates: {len(nodes)} files, {len(edges)} import sites, '
                 f'unexpanded edges: {report["frontier"]} (depth limit 2).']
        for node in nodes:
            lines.append(f'  Depth {node["depth"]}: {_json(node["path"])} [{node["state"]}]')
        for edge in edges[:16]:
            target = f' → {_json(edge["target"]["path"])}' if "target" in edge else ""
            marker = edge["disposition"] if "target" in edge else edge["state"]
            cycle = " • observed cycle" if edge["observed_cycle"] else ""
            lines.append(f'  {_json(edge["source"])}:{edge["line"]}{target} [{marker}]{cycle}')
        if len(edges) > 16:
            lines.append("Only the first 16 import sites are shown here. Use dependency-walk for the exact report.")
        view.update("\n".join(lines))

    @on(Button.Pressed, "#find-importers")
    @on(Input.Submitted, "#import-module, #import-directory")
    async def find(self, event):
        event.stop()
        if self._query()[0] == "literal":
            self._start_literal()
            return
        self._clear()
        query = self._query()
        mode, language, value, directory = query
        message = self.query_one("#source-message", Static)
        try:
            self._check_workspace()
            if mode == "rank":
                report = await self.workspace.rank_source(directory, value, None if language == "all" else language)
            else:
                report = await python_importers(self.workspace, directory, value)
            self._check_workspace()
        except (OSError, ValueError):
            label = "search words and language filter" if mode == "rank" else "module name"
            message.update(f"Search unavailable. Check the {label} and confined workspace directory.")
            return
        if query != self._query():
            return
        self.result_query = query
        if mode == "rank":
            # The existing ranker supplies excerpts to the CLI and model tool.
            # The cockpit keeps only the location and content pin, not excerpts.
            self.candidates = [{key: item[key] for key in ("path", "line", "sha256")} for item in report["matches"]]
            options = [
                (Text(f'{_json(item["path"])}:{item["line"]}' if item["line"] is not None
                      else f'{_json(item["path"])} • Filename only'), index)
                for index, item in enumerate(self.candidates)
            ]
            count = len(options)
            details = [f"{count} match{'es' if count != 1 else ''}; ranked by source words and filenames."]
            if report["unreadable_files"]:
                details.append("Some files could not be read.")
        else:
            self.candidates = report["candidates"]
            labels = {"import": "Import", "from_module": "From module",
                      "from_parent_member_candidate": "Ambiguous parent export"}
            options = [(Text(f'{_json(item["path"])}:{item["line"]} • {labels[item["kind"]]}'), index)
                       for index, item in enumerate(self.candidates)]
            count = len(options)
            details = [f"{count} candidate{'s' if count != 1 else ''}; static spellings only."]
            if report["skipped_unparseable"]:
                details.append("Some files could not be read or parsed.")
        self.query_one("#import-candidate", Select).set_options(options)
        if report["truncated"]:
            details.append("Results limited. Narrow the directory.")
        message.update(" ".join(details))

    @on(Button.Pressed, "#open-import")
    async def open_line(self, event):
        event.stop()
        view = self.query_one("#source-line", Static)
        view.update("")
        selected = self.query_one("#import-candidate", Select).value
        item = self._selected_line(selected)
        if item is None:
            return
        screen = self.app.screen
        literal = self._query()[0] == "literal"
        if literal and screen.query_one("#panels", TabbedContent).active != "source-tab":
            return

        def current():
            if literal and (self.app.screen is not screen
                            or screen.query_one("#panels", TabbedContent).active != "source-tab"):
                return False
            return item is self._selected_line(self.query_one("#import-candidate", Select).value)

        try:
            self._check_workspace()
            line = await self.workspace.source_line(item["path"], str(item["line"]), item["sha256"])
            self._check_workspace()
        except (OSError, ValueError):
            if current():
                self._clear()
                self.query_one("#source-message", Static).update("Source changed or is unavailable. Search again.")
            return
        if current():
            view.update(_json({"path": line["path"], "line": line["line"], "text": line["text"]}))


class Cockpit(App[None]):
    TITLE = "XenTeck Coding Cockpit"
    BINDINGS = [
        Binding("f2", "slash_commands", "Commands", priority=True),
        Binding("f5", "reload_view", "Refresh", priority=True),
        Binding("ctrl+q,ctrl+c", "safe_quit", "Quit", priority=True),
    ]
    CSS = """
    #body { padding: 0 1; height: 1fr; }
    #prompt, #tasks { margin-bottom: 1; }
    .actions { height: auto; }
    .actions Button { margin-right: 1; min-width: 10; }
    #feedback { height: auto; min-height: 1; color: $accent; }
    #panels { height: 1fr; border-top: solid $accent; }
    .details { padding: 0 1; }
    """
    def __init__(self, ledger, engine, workspace, *, profile="fixture", require_live_review=False,
                 receipt_store=None, observe_workflow=None, observe_pending=None, repository=None,
                 test_recipe=None, show_repository_text=False, pty_history=None, observe_handoff=None,
                 show_worktree_review=False, bash_transcript=None, patch_review=None, bash_recipe=None):
        super().__init__()
        self.ledger, self.engine, self.workspace, self.profile = ledger, engine, workspace, profile
        self.state = State(ledger)
        self.require_live_review = require_live_review
        self.receipt_store = Path(receipt_store) if receipt_store is not None else None
        self.observe_workflow = observe_workflow
        self.observe_handoff = observe_handoff
        self.observe_pending = observe_pending
        if repository is not None and (repository.root != workspace.root or repository.identity != engine.workspace):
            raise ValueError("Repository view requires the original cockpit workspace")
        if show_repository_text and repository is None:
            raise ValueError("Committed text preview requires the Repository view")
        if show_worktree_review and repository is None:
            raise ValueError("Worktree review requires the Repository view")
        if patch_review is not None and repository is None:
            raise ValueError("Patch review requires the original trusted checkout")
        self.patch_review = patch_review
        self.repository = repository
        self.show_worktree_review = show_worktree_review
        self.show_repository_text = show_repository_text
        self.test_recipe = Path(test_recipe) if test_recipe is not None else None
        self.bash_transcript = bash_transcript
        self.bash_recipe = bash_recipe
        self.pty_history = Path(pty_history) if pty_history is not None else None
        self.selected = None
        self._shown = None  # the task #tasks last showed with the app's agreement
        self.active = None
        self._task_options = None
        self._audit_snapshot = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="body"):
            yield Input(placeholder="New task prompt", id="prompt", max_length=4096)
            with Horizontal(classes="actions"):
                yield Checkbox("Permit requested file edits", id="writes")
                yield Button("Run new", id="start", variant="primary")
                yield Button("Queue new", id="queue")
            yield Select([], prompt="Select a task in this workspace", id="tasks")
            with Horizontal(classes="actions"):
                yield Button("Run / resume", id="run")
                yield Button("Review", id="review", variant="primary")
                yield Button("Cancel task", id="cancel", variant="error")
            yield Static("", id="feedback", markup=False)
            with TabbedContent(id="panels"):
                with TabPane("Task", id="task-tab"):
                    with VerticalScroll():
                        yield Static("", id="summary", classes="details", markup=False)
                with TabPane("Audit", id="audit-tab"):
                    yield Checkbox("Tool activity only", id="filter-tool-activity")
                    with VerticalScroll():
                        yield Static("", id="audit", classes="details", markup=False)
                with TabPane("Queue", id="queue-tab"):
                    with VerticalScroll():
                        yield Static("", id="queue-view", classes="details", markup=False)
                if self.receipt_store is not None:
                    with TabPane("Test runs", id="receipt-tab"):
                        with VerticalScroll():
                            yield ReceiptComparison(self.receipt_store, self.workspace, self.engine.workspace)
                            yield Static("", id="receipt-view", classes="details", markup=False)
                    with TabPane("Find receipts", id="receipt-search-tab"):
                        yield ReceiptSearch(self.receipt_store, self.workspace, self.engine.workspace)
                if self.observe_workflow is not None:
                    with TabPane("Workflows", id="workflow-tab"):
                        yield WorkflowProgressPanel(self.observe_workflow)
                if self.observe_handoff is not None:
                    with TabPane("Workflow inputs", id="handoff-tab"):
                        yield WorkflowHandoffPanel(self.observe_handoff)
                if self.observe_pending is not None:
                    with TabPane("Pending review", id="pending-tab"):
                        yield PendingReviewPanel(self.observe_pending)
                with TabPane("History", id="history-tab"):
                    yield TaskHistoryPanel(self.ledger, self.workspace, self.engine.workspace)
                with TabPane("Source", id="source-tab"):
                    yield SourceReview(self.workspace, self.engine.workspace)
                if self.repository is not None:
                    with TabPane("Repository", id="repository-tab"):
                        yield RepositoryPanel(self.repository, show_file_text=self.show_repository_text)
                if self.show_worktree_review:
                    with TabPane("Worktree", id="worktree-tab"):
                        yield WorktreePanel(self.repository)
                if self.test_recipe is not None:
                    with TabPane("Test recipe", id="recipe-tab"):
                        yield RecipePreview(self.test_recipe, self.workspace, self.engine.workspace,
                                            receipt_search=self._open_recipe_receipts if self.receipt_store else None)
                if self.pty_history is not None:
                    with TabPane("Terminal history", id="pty-history-tab"):
                        yield PtyHistory(self.pty_history, self.workspace, self.engine.workspace)
                if self.patch_review is not None:
                    with TabPane("Patch review", id="patch-tab"):
                        yield PatchPanel(self.repository, self.patch_review)
                if self.bash_transcript is not None:
                    with TabPane("Bash transcript", id="bash-transcript-tab"):
                        yield BashTranscriptPanel(self.bash_transcript, self.workspace, self.engine.workspace)
                if self.bash_recipe is not None:
                    with TabPane("Bash recipe", id="bash-recipe-tab"):
                        yield BashRecipePanel(self.bash_recipe, self.workspace, self.engine.workspace)
        yield Footer()

    def on_mount(self):
        self.refresh_views()
        self.set_interval(1.0, self._tick)

    def _tick(self):
        """The once-a-second refresh. It can fire once more while the app is closing and its
        widgets are already gone; that refresh has nothing to show and is dropped."""
        try:
            self.refresh_views()
        except NoMatches:
            pass

    def _notice(self, text):
        cleaned = "".join(ch if ch.isprintable() else " " for ch in str(text))
        self.query_one("#feedback", Static).update(cleaned[:300])

    def _bound(self, key):
        if not key:
            raise ValueError("Select a task first.")
        row = self.ledger.get(key)
        if row["workspace"] != self.engine.workspace:
            raise Conflict("Task belongs to a different workspace.")
        return row

    def refresh_views(self):
        try:
            screen = self.screen
        except ScreenStackError:
            # The timer can outlive the last screen during shutdown.
            return
        if isinstance(screen, (ApprovalScreen, SlashCommands)):
            return
        # An interval may fire while Textual unmounts or remounts the default
        # screen. Do not touch the ledger or partially rendered view then.
        if len(self.query("#tasks, #summary, #audit, #run, #cancel, #review, #queue-view, #filter-tool-activity")) != 8:
            return
        try:
            tasks = self.ledger.list(workspace=self.engine.workspace)
            options = [(f'{row["id"][:8]}  {row["state"]}', row["id"]) for row in tasks]
            selector = self.query_one("#tasks", Select)
            if options != self._task_options:
                self._task_options = options
                selector.set_options(options)
            keys = {key for _, key in options}
            if self.selected not in keys:
                self.selected = options[0][1] if options else None
            # A task the operator picked whose Select.Changed has not reached select_task yet:
            # leave it for select_task instead of putting the old task back over it.
            current = selector.value
            picked = isinstance(current, str) and current in keys and current != self._shown
            if not picked:
                if self.selected is not None and current != self.selected:
                    selector.value = self.selected
                self._shown = self.selected
            self.refresh_selected()
            queue = self.state.jobs(self.engine.workspace, limit=30)
            view = _json(queue) if queue else "No queued jobs in this workspace."
            self.query_one("#queue-view", Static).update(view)
        except (Conflict, KeyError, OSError, ValueError) as exc:
            self._invalidate_selected("The selected task is unavailable.")
            self._notice(f"Could not refresh: {type(exc).__name__}")

    @on(Checkbox.Changed, "#filter-tool-activity")
    def _render_audit(self):
        view = self.query_one("#audit", Static)
        snapshot = self._audit_snapshot
        if self.selected is None:
            view.update("No task selected.")
        elif snapshot is None or snapshot[0] != self.selected:
            view.update("The selected task's audit is unavailable.")
        elif self.query_one("#filter-tool-activity", Checkbox).value:
            view.update(snapshot[2])
        else:
            view.update(snapshot[1])

    def _invalidate_selected(self, note):
        self._audit_snapshot = None
        self.query_one("#summary", Static).update(note)
        self._render_audit()
        for selector in ("#run", "#cancel", "#review"):
            self.query_one(selector, Button).disabled = True

    def refresh_selected(self):
        self._audit_snapshot = None
        if not self.selected:
            self._invalidate_selected("Start or select a task.")
            return
        if self.workspace.identity() != self.engine.workspace:
            raise Conflict("Audit workspace changed.")
        task_status, tail = self.ledger.terminal_snapshot(self.selected, self.engine.workspace)
        summary = task_status.copy()
        if pending := task_status.get("approval"):
            summary["approval"] = {"tool": pending["name"], "operation": pending["operation"],
                                   "details": "Open Review for the exact arguments."}
        lines = []
        for event in tail:
            item = json.dumps(event["payload"], ensure_ascii=True)
            preview = item[:1024] + (" …" if len(item) > 1024 else "")
            lines.append(f'{event["seq"]}  {event["kind"]}\n{preview}')
        if self.workspace.identity() != self.engine.workspace:
            raise Conflict("Audit workspace changed.")
        self.query_one("#summary", Static).update(_json(summary))
        self._audit_snapshot = (self.selected, "\n\n".join(lines), activity_text(tail))
        self._render_audit()
        terminal = task_status["state"] in TERMINAL
        self.query_one("#run", Button).disabled = terminal or bool(self.active)
        self.query_one("#cancel", Button).disabled = terminal
        self.query_one("#review", Button).disabled = "approval" not in task_status

    @on(Select.Changed, "#tasks")
    def select_task(self, event):
        self._clear_private_pages()
        if isinstance(event.value, str):
            self.selected = self._shown = event.value
            try:
                self.refresh_selected()
            except (Conflict, KeyError, OSError, ValueError) as exc:
                self._invalidate_selected("The selected task is unavailable.")
                self._notice(f"Could not refresh: {type(exc).__name__}")

    async def _preview(self, pending):
        args = pending["arguments"]
        if pending["name"] == "file.patch":
            text = "".join(unified_diff(args["old"].splitlines(keepends=True),
                                         args["new"].splitlines(keepends=True), fromfile="before", tofile="after"))
            return {"diff": text[:1600], "truncated": len(text) > 1600}
        if pending["name"] == "file.write":
            try:
                return await self.workspace.diff(args["path"], args["text"])
            except FileNotFoundError:
                return {"note": "New file. Verify its exact contents above."}
            except (OSError, ValueError):
                return {"note": "Existing contents are not available for preview."}
        return None

    def _admission(self):
        gate = self.engine.governance
        return gate.admission() if gate is not None else nullcontext()

    def _commit_review(self, task, operation, decision):
        if not decision:
            return
        try:
            self._bound(task)
            with self._admission():
                self.ledger.approve(task, operation, decision, f"terminal:uid:{os.getuid()}")
            self._notice("Decision recorded. Resume here, or let the local queue worker pick it up.")
        except Conflict:
            self._notice("Decision not recorded. It may be stale or require signed human review.")
        self.refresh_views()

    @on(Button.Pressed)
    async def perform(self, event):
        action = event.button.id
        try:
            if action in {"start", "queue"}:
                prompt = self.query_one("#prompt", Input).value.strip()
                if not prompt:
                    raise ValueError("Enter a task prompt.")
                if action == "start" and self.active:
                    raise Conflict("A task is running here. Queue the next one instead.")
                scopes = ["files:read"]
                if self.require_live_review:
                    scopes.append(LIVE_REVIEW_SCOPE)
                if self.query_one("#writes", Checkbox).value:
                    scopes.append("files:write")
                with self._admission():
                    self.selected = self.ledger.create(prompt, scopes=scopes, workspace=self.engine.workspace,
                                                       profile=self.profile)
                    if action == "queue":
                        self.state.schedule(self.selected, time(), workspace=self.engine.workspace)
                self.query_one("#prompt", Input).value = ""
                self.query_one("#writes", Checkbox).value = False
                if action == "queue":
                    self._notice("Queued. Start the local worker separately to run it.")
                else:
                    self._launch(self.selected)
            else:
                task = self.selected
                row = self._bound(task)
                if action == "run":
                    self._launch(task)
                elif action == "cancel":
                    self.ledger.cancel(task)
                    self._notice("Cancellation recorded.")
                elif action == "review":
                    pending = status(self.ledger, task).get("approval")
                    if not pending:
                        raise Conflict("No pending approval for this task.")
                    diff = await self._preview(pending)
                    self._clear_source_trace()
                    self._clear_worktree_review()
                    self._clear_private_pages()
                    self.push_screen(ApprovalScreen(task, pending, diff, LIVE_REVIEW_SCOPE in json.loads(row["scopes"])),
                                     lambda choice: self._commit_review(task, pending["operation"], choice))
                    return
            self.refresh_views()
        except (Conflict, KeyError, OSError, ValueError) as exc:
            self._notice(str(exc))

    def _launch(self, task):
        if self.active:
            raise Conflict("A task is already running in this cockpit.")
        self.active = task
        self._notice("Running the selected task.")
        self._execute(task)

    @work(group="task")
    async def _execute(self, task):
        try:
            row = await self.engine.run(task)
            self._notice(f'Task state: {row["state"]}')
        except (Conflict, KeyError, OSError, ValueError) as exc:
            self._notice(f"Task could not run: {exc}")
        finally:
            self.active = None
            self.refresh_views()

    def _refresh_receipts(self):
        views = self.query("#receipt-view")
        if self.receipt_store is None or len(views) != 1:
            return
        comparisons = self.query(ReceiptComparison)
        if len(comparisons) != 1:
            return
        view = views.first(Static)
        compare = comparisons.first(ReceiptComparison)
        compare.inventory()
        try:
            marker = compare.marker()
            report = review_receipts(self.receipt_store)
            if compare.marker() != marker:
                raise ValueError("receipt store changed")
        except (OSError, ValueError, RuntimeError):
            view.update("Receipt store unavailable. Use an absolute private directory separate from the workspace with at most 128 entries.")
            return
        compare.inventory(marker, [row["receipt"] for row in report["receipts"]])
        lines = ["Offline test receipts • F5 to refresh",
                 "Incomplete: no saved result. Unknown: unreadable or invalid receipt.",
                 "Neither state proves that a process is still running.", ""]
        if report["receipts"]:
            counts = report["counts"]
            lines.append("  ".join(f"{state}: {count}" for state, count in counts.items() if count))
            lines.append("")
            for row in report["receipts"]:
                when = row.get("started_at", "").replace("T", " ").removesuffix("+00:00")
                outcome = f"  exit {row['exit_code']}" if "exit_code" in row else ""
                timing = f"  {when} UTC" if when else ""
                lines.append(f"{row['state']:10} {row['receipt']}{outcome}{timing}")
            if report["truncated"]:
                lines.extend(("", "Showing the first 12. Use project-tests receipts for up to 24."))
        else:
            lines.append("No receipts found in this store.")
        view.update("\n".join(lines))

    def _clear_recipe(self):
        panels = self.query(RecipePreview)
        if len(panels) == 1:
            panels.first(RecipePreview).clear_preview()

    def _open_recipe_receipts(self, snapshot):
        if isinstance(self.screen, (ApprovalScreen, SlashCommands)):
            return False
        tabs = self.query_one("#panels", TabbedContent)
        if tabs.active != "recipe-tab":
            return False
        field = self.query_one(ReceiptSearch).load_recipe_snapshot(snapshot)
        self.screen.set_focus(None)
        tabs.active = "receipt-search-tab"
        self.screen.set_focus(field)
        return True

    def _clear_private_pages(self):
        for panel in self.query(BashRecipePanel):
            panel.clear_preview()
        for panel in self.query(BashTranscriptPanel):
            panel.clear_page()
        for panel in self.query(PatchPanel):
            panel.clear_review()

    @on(events.AppBlur)
    def _hide_private_pages_on_app_blur(self):
        self._clear_private_pages()

    def _clear_pty_history(self):
        for panel in self.query(PtyHistory):
            panel.clear_preview()

    def _clear_repository_text(self):
        panels = self.query(RepositoryPanel)
        if len(panels) == 1:
            panels.first(RepositoryPanel).clear_file_review()

    def _clear_worktree_review(self):
        for panel in self.query(WorktreePanel):
            panel.clear_review()

    def _clear_receipt_search(self):
        for panel in self.query(ReceiptSearch):
            panel.clear_page()

    def _clear_source_trace(self):
        for panel in self.query(SourceReview):
            panel.clear_trace()

    def _clear_pending_observation(self):
        for panel in self.query(PendingReviewPanel):
            panel.clear_observation()

    @on(TabbedContent.TabActivated, "#panels")
    def on_operator_tab(self, event):
        self._clear_recipe()
        self._clear_pty_history()
        self._clear_private_pages()
        self._clear_repository_text()
        if event.pane.id != "worktree-tab":
            self._clear_worktree_review()
        if event.pane.id != "handoff-tab":
            for panel in self.query(WorkflowHandoffPanel):
                panel.clear_selection()
        if event.pane.id != "pending-tab":
            self._clear_pending_observation()
        if event.pane.id != "source-tab":
            self._clear_source_trace()
            for panel in self.query(SourceReview):
                panel.leave_literal_source()
        if event.pane.id != "receipt-search-tab":
            self._clear_receipt_search()
        if event.pane.id == "receipt-tab":
            self._refresh_receipts()

    def action_slash_commands(self):
        if isinstance(self.screen, (ApprovalScreen, SlashCommands)):
            return
        tabs = {command for command, pane in _COMMAND_TABS.items() if self.query(f"#{pane}")}
        self._clear_source_trace()
        self._clear_pending_observation()
        self._clear_worktree_review()
        self._clear_private_pages()
        self.push_screen(SlashCommands(tabs | set(_COMMAND_FOCUS)), self._navigate_command)

    def _navigate_command(self, command):
        if command is None or isinstance(self.screen, (ApprovalScreen, SlashCommands)):
            return
        if command in _COMMAND_TABS:
            pane = _COMMAND_TABS[command]
            if not self.query(f"#{pane}"):
                return
            panels = self.query_one("#panels", TabbedContent)
            screen = self.screen
            # Release the old pane's focus before hiding it. Textual can
            # otherwise move that focus to a sibling during layout and race a
            # deferred focus request after the slash modal closes.
            if panels.active != pane:
                screen.set_focus(None)
                panels.active = pane
            if field := _PANE_INPUTS.get(command):
                target = self.query_one(field, Input)
            else:
                target = self.query_one(f"#{pane}", TabPane).query_one(VerticalScroll)
            screen.set_focus(target)
        elif command in _COMMAND_FOCUS:
            target = self.query_one(_COMMAND_FOCUS[command])
            if target.disabled:
                self._notice("No review is available. Select a task waiting for approval.")
                return
            target.focus()
            if command == "/review":
                self._notice("Review is focused. Press Enter to open it; no decision has been recorded.")

    def action_reload_view(self):
        self._clear_private_pages()
        self.refresh_views()
        if not isinstance(self.screen, (ApprovalScreen, SlashCommands)):
            panels = self.query("#panels")
            if len(panels) == 1:
                active = panels.first(TabbedContent).active
                if active == "receipt-tab":
                    self._refresh_receipts()
                elif active == "receipt-search-tab":
                    self._clear_receipt_search()
                elif active == "pty-history-tab":
                    self._clear_pty_history()
                elif active == "recipe-tab":
                    self._clear_recipe()
                elif active == "source-tab":
                    self._clear_source_trace()
                elif active == "worktree-tab":
                    self._clear_worktree_review()
                elif active == "repository-tab":
                    self._clear_repository_text()
                elif active == "pending-tab":
                    self._clear_pending_observation()

    def action_safe_quit(self):
        if self.active:
            self._notice("A task is running. Wait for it to settle or cancel the task before quitting.")
        else:
            self.exit()


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    db = parser.add_mutually_exclusive_group(required=True)
    db.add_argument("--db")
    db.add_argument("--postgres", action="store_true")
    parser.add_argument("--workspace", required=True)
    add_options(parser)
    parser.add_argument("--local-model", help="Use an operator-selected, already installed local model")
    add_seat_options(parser)
    parser.add_argument("--require-live-review", action="store_true", help="Require signed review for new tasks")
    parser.add_argument("--receipt-store", help="Opt into offline test receipts from an absolute private directory")
    parser.add_argument("--workflow-root", help="Opt into progress for an existing original graph root")
    parser.add_argument("--show-workflow-handoff", action="store_true",
                        help="Opt into explicit workflow input review for an existing local workflow store")
    parser.add_argument("--show-pending-review", action="store_true",
                        help="Opt into explicit pending review observations for an existing SQLite or local PostgreSQL store")
    parser.add_argument("--show-repository", action="store_true",
                        help="Opt into read-only Git metadata for this explicitly trusted checkout")
    parser.add_argument("--show-repository-text", action="store_true",
                        help="Also allow an explicit committed text preview for a listed path")
    parser.add_argument("--show-worktree-review", action="store_true",
                        help="Allow explicit staged and unstaged text review for one tracked path")
    parser.add_argument("--test-recipe", help="Opt into previewing one absolute private saved test recipe")
    parser.add_argument("--pty-history", help="Opt into one absolute private Bash rehearsal history directory")
    parser.add_argument("--bash-recipe", nargs=2, metavar=("PRIVATE_RECIPE_JSON", "RECIPE_SHA"),
                        help="Opt into read-only review of a saved, exact private Bash recipe")
    parser.add_argument("--bash-transcript", nargs=4, metavar=("RECEIPT", "CAPTURE", "RECEIPT_SHA", "CAPTURE_SHA"),
                        help="Opt into one exact private completed Bash transcript")
    parser.add_argument("--patch-review", nargs=2, metavar=("PRIVATE_REVIEW_JSON", "REVIEW_SHA"),
                        help="Opt into one exact private Git review in the original checkout")
    args = parser.parse_args(argv)
    if args.patch_review and not args.show_repository:
        parser.error("--patch-review requires --show-repository")
    if args.show_repository_text and not args.show_repository:
        parser.error("--show-repository-text requires --show-repository")
    if args.show_worktree_review and not args.show_repository:
        parser.error("--show-worktree-review requires --show-repository")
    if args.show_workflow_handoff and args.workflow_root is None:
        parser.error("--show-workflow-handoff requires --workflow-root and an existing local store")
    try:
        patch_review = ReviewSelection(*args.patch_review) if args.patch_review else None
        transcript = TranscriptSelection(*args.bash_transcript) if args.bash_transcript is not None else None
        bash_recipe = BashRecipeSelection(*args.bash_recipe) if args.bash_recipe is not None else None
        workspace = Workspace(args.workspace)
        dsn = os.environ.get("XENTECK_POSTGRES_DSN") if args.postgres else None
        if args.postgres and not dsn:
            raise ValueError("XENTECK_POSTGRES_DSN is required")
        observe = (workflow_observer(args.workflow_root, db_path=args.db, postgres_dsn=dsn)
                   if args.workflow_root is not None else None)
        inspect_handoff = None
        if args.show_workflow_handoff:
            try:
                inspect_handoff = bound_inspector(args.workflow_root, args.db, postgres_dsn=dsn)
            except (OSError, ValueError):
                raise ValueError("select an existing local workflow handoff store and original graph root") from None
        inspect_pending = (pending_observer(workspace, db_path=args.db, postgres_dsn=dsn)
                           if args.show_pending_review else None)
        git = shutil.which("git") if args.show_repository else None
        if args.show_repository and not git:
            raise ValueError("--show-repository requires trusted local Git")
        repository = Repository(workspace, git) if git is not None else None
        gate = selected_gate(args.governance_config, outside=workspace.root)
        ledger, engine = build_runtime(args.db, workspace, args.local_model, postgres_dsn=dsn, governance=gate,
                                       **seat_options(args))
        Cockpit(ledger, engine, workspace, profile=new_task_profile(engine, args.local_model),
                require_live_review=args.require_live_review, receipt_store=args.receipt_store,
                observe_workflow=observe, observe_pending=inspect_pending, repository=repository,
                test_recipe=args.test_recipe, show_repository_text=args.show_repository_text,
                pty_history=args.pty_history, observe_handoff=inspect_handoff,
                show_worktree_review=args.show_worktree_review, bash_transcript=transcript,
                patch_review=patch_review, bash_recipe=bash_recipe).run()
    except (Conflict, KeyError, OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
