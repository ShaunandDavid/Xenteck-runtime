# Local coding cockpit

Run the Textual terminal application from Linux or WSL:

```bash
uv run --locked --extra tui python -m xenteck.tui \
  --db /path/to/private/state.sqlite --workspace /path/to/workspace
```

By default, the cockpit uses the deterministic fixture, not an LLM. For the built-in demonstration, put harmless text in `input.txt` in a disposable workspace, check **Permit requested file edits**, and choose **Run new**. No fixture edit runs until you review the tool request. The fixture is scripted and does not interpret your prompt. An operator can explicitly supply an already installed local-model label when ready; the runtime does not download weights. Use `--extra postgres --postgres` with the existing local database configuration instead of `--db` to use PostgreSQL.

- **Run new** starts the task. **Queue new** waits for the separately launched local worker. Existing tasks from this workspace are selectable.
- **Review** shows the tool name, exact arguments, operation fingerprint and a diff preview where available. **Allow once** or **Deny** records the decision; **Run / resume** continues a nonqueued task. The cockpit cannot grant an approval to a signed-review-only task. `--require-live-review` makes new tasks use that existing restriction.
- **Task**, **Audit**, and **Queue** display the current task, a bounded recent audit tail, and queue state. They poll the local database; F5 refreshes immediately. The exact protected operation is in Review, not a truncated audit preview.
- **Cancel task** requests durable cancellation. Escape closes review without deciding. Ctrl+Q exits when no task is running in the cockpit.

No server, remote connector, or new approval authority is enabled. The trusted local terminal presents sensitive project output; use it only for the intended workspace. Verified by simulated keyboard and mouse input through the real Textual application at standard terminal sizes, not on Shaun's actual Windows terminal or a physical mobile device.

## Jump to a view with the keyboard

Press **F2** (or select **Commands** in the footer), type an exact slash
command, and press Enter. **Esc** closes the command field. The task prompt
stays separate, including any unfinished text.

- `/help` lists the navigation commands available in this cockpit.
- `/task`, `/audit` and `/queue` show the corresponding tab and focus
  its scroll area. `/source` focuses the source search field.
- `/history` focuses the task ID filter without querying the history.
- `/worktree` focuses the exact file field when the separate Worktree view is enabled.
- `/prompt` and `/select` focus the existing prompt and task selector.
- `/review` focuses **Review** when it is available. A separate Enter opens
  the proposal; decisions still require their own action in the review screen.
- `/workflows` and `/pending` switch to those tabs only when already enabled
  at launch. A separate **Inspect** is still required.

There are no arguments, shell commands or shortcuts to start, resume, approve,
deny or cancel a task. Unknown commands show help without repeating the input.
The command field will not open over an active review.

## Search task history

Open **History** or use `/history`. Filter by at least four lowercase
hexadecimal characters of a task ID, exact profile, or state. Choose
**Search** (or press Enter in either text field), then **Next page** as needed.
Results are newest first, ten per page. A new Search starts at the first page.
Editing filters clears the results until you search again; switching tabs,
opening the view and F5 do not query history.

Results show task ID, creation time (UTC), state, profile, turn count, and the
latest saved queue state and attempt count for this workspace. A task that called
its model also shows its model calls, their wall time and the token counts its
model server reported ("unknown" where the server reported none). The view never
selects a task, opens a proposal, or shows prompts, results, or lease tokens.
Use the separate task selector to act on a task. The history cursor lives only
in this cockpit. Rows may change between pages; this is not an audit snapshot.

## Review local Git paths

From a trusted ordinary checkout with a committed HEAD, opt in at launch:

```bash
uv run --locked --extra tui python -m xenteck.tui \
  --db /private/test-state.sqlite --workspace /path/to/trusted/checkout --show-repository
```

Open **Repository** or use **F2** and `/repo`. Choose **List branches** to
read the current HEAD and local branch tips. Select a left and right branch
from that list and choose **Inspect changed paths**. The terminal shows the
exact selected pins and the same visible path statuses and omission count as
the [standalone CLI](REPOSITORY.md#preview-changed-paths-between-pinned-tips).

Opening the tab, navigating to it, F5, and selecting branches do not read Git.
If a branch moves or the Git directory changes, list again. Restart with an
explicitly selected trusted workspace if the whole checkout is replaced.
The tab never displays file contents, switches branches or enables Git for
agents. Keep the checkout free of concurrent writers during review.

### Preview committed text separately

Start the cockpit with both `--show-repository` and
`--show-repository-text` in the original trusted checkout. The first flag
alone stays metadata-only. List branches, select both pins, and choose
**Inspect changed paths**. Select one listed path, then choose **Preview
committed text**. Other paths cannot be entered directly.

The preview shows only the selected committed text difference (not the index
or working tree), with mode and complete/truncated status. It can contain
private committed source. Changing branches or the file clears the preview;
F5 or leaving the tab also clears the file selection, requiring a fresh
explicit changed-path inspection. No action applies a patch or grants an
agent Git access.

### Review staged and unstaged text

Start with `--show-repository --show-worktree-review` in the original
trusted checkout. This is a separate opt-in; `--show-repository-text`
still allows committed text only.

Open **Worktree** or use **F2** and `/worktree`. Select **Pin HEAD**, enter
one exact tracked path, then select **Compare file**. The panel shows
**Staged** (HEAD to index) and **Unstaged** (index to file) separately.
An intent-to-add placeholder is not presented as staged. A visible
`␍` marks an actual CRLF line ending, and clipped previews are labeled.

Navigation, typing and F5 never read Git. Changing the path discards the
old and pending diff; leaving the tab, F5 or opening a command or review
dialog clears the pin and preview. If the checkout changes, repin and
request the comparison explicitly. This is private read-only review,
not staging, patch application or agent access.

## Review isolated test runs

For a dedicated private receipt directory separate from the workspaces:

```bash
uv run --locked --extra tui python -m xenteck.tui \
  --db /private/runtime.sqlite --workspace ./project \
  --receipt-store /private/test-receipts
```

Open **Test runs** to read up to 12 [local test receipt summaries](SANDBOX.md#review-receipts-offline); press **F5** on the tab to refresh. It is absent without `--receipt-store`. The path must be absolute, real, operator-owned, private, and neither inside nor above the selected workspace. The view shows receipt names, saved start times, recorded states and exit codes for completed receipts. Incomplete means no result was saved. Unknown means the receipt was unreadable or invalid. Neither state proves a process is running. The tab never polls a backend, starts or resumes a test, edits receipts, or displays raw output or container identifiers.

### Compare two saved test outcomes

In **Test runs**, choose two distinct names from the currently listed receipts
in **Choose before receipt** and **Choose after receipt**. Then activate
**Compare receipts**. It shows the saved states and exit codes, whether
the records identify the same snapshot or run, and whether two test results
are comparable. An incomplete receipt has no saved result; an unknown one
could not be read or validated.

Opening the tab, refreshing, and choosing a receipt do not run a comparison.
F5 refreshes the inventory and clears both selections and any previous result.
This only compares saved metadata. It does not inspect a running process, show
logs, determine why an outcome changed, or rerun anything.

## Find saved test outcomes

With the same `--receipt-store` option, open **Find receipts** or use F2
and choose `/find-receipts`. Enter the full lowercase snapshot SHA-256 from
a reviewed test preview, choose a recorded outcome, or leave both filters
blank to see saved receipts. Press **Search** (or Enter in the snapshot
field) to read up to 12 matching summaries. Use **Next page** to continue.
If receipt history changes between pages, start a new search instead of
mixing results from different inventories.

An unknown receipt cannot be associated with a snapshot. It can still
appear in a search without a snapshot filter. The unclassified count
describes the whole store, not the requested snapshot. Editing filters,
pressing F5, or leaving the tab clears the result and continuation
without starting another search. This shows saved names, states, start
times and completed exit codes only. It never reads test logs, contacts
Docker, or authorizes a rerun.

## Preview a saved test recipe

Opt in to one existing [private recipe](SANDBOX.md#save-a-project-test-recipe)
for this cockpit workspace:

```bash
uv run --locked --extra tui python -m xenteck.tui \
  --db /private/test-state.sqlite --workspace /path/to/workspace \
  --test-recipe /private/recipes/unit.json
```

Open **Test recipe** (or use **F2**, then `/test-recipe`) and select
**Preview recipe**. It shows the selected relative Python paths, timeout,
immutable image digest, exact unittest methods if saved, and the same
snapshot fingerprint as the recipe CLI.
The preview reads the selected workspace files for hashing, but never
displays their contents or starts Docker or Python tests.

Navigation and F5 do not open the recipe. Changing tabs or pressing F5 clears
the display and discards an in-flight result. A displayed fingerprint is
review information, not approval or proof that the recipe ran.

### Look up results from a recipe

Start the cockpit with both `--test-recipe` and `--receipt-store`.
After **Preview recipe**, choose **Use snapshot in receipt search**.
The cockpit recomputes the snapshot and stops if the selected inputs
have changed. If the preview still matches, it opens **Find receipts**
with that exact snapshot and resets the old outcome filter.

Press **Search** (or Enter) to actually read the saved receipts. The
handoff itself reads no receipts, does not approve or run tests, and
does not change the workspace. A matching saved result describes a
prior run, not the current state of the workspace.

## Inspect saved workflow progress

Opt into **Workflows** with the same local store used to create the graph and
its original workspace root:

```bash
uv run --locked --extra tui python -m xenteck.tui \
  --db /private/runtime.sqlite --workspace ./project \
  --workflow-root /private/graph-workspaces
```

Enter the complete workflow ID and select **Inspect**. The view shows observed
node status, prerequisite status, due time in UTC, active slots and plain
language scheduling reasons. Select **Inspect** again for a fresh snapshot.
Changing the ID clears the result. Opening the tab, waiting and pressing F5
do not read workflow state. You can also use the configured local PostgreSQL
store with `--extra postgres --postgres`.

The tab does not discover workflow IDs or surface private task data. It cannot
run, resume or approve anything. For a scriptable JSON view, use
[`workflow-progress`](WORKFLOWS.md#explain-what-a-saved-workflow-is-waiting-for).

### Inspect saved Bash rehearsal history

Pass `--pty-history /absolute/private/fixture-record` to the terminal cockpit.
Select **Terminal history** (or use `/pty-history`) and activate **Inspect saved
run**. The cockpit reads only the record created by the fixed two-turn Bash
rehearsal. It lists saved observations in order and distinguishes an incomplete
prefix from a run whose owner recorded preserved state and cleanup. The result
is not current process status. F5 or switching tabs clears it without rereading.
The selected directory must be operator-owned, private, and separate from the
workspace. If it is replaced, restart the cockpit with the intended directory.
There is no process attachment, command entry, terminal output or approval in
this view.

## Read one task audit from the command line

```bash
xenteck task-audit --db /private/xenteck.sqlite --workspace /absolute/project TASK_ID
xenteck task-audit --db /private/xenteck.sqlite --workspace /absolute/project TASK_ID --after LAST_SEQ --follow-seconds 10
```

Use the same absolute workspace and exact task ID each time. SQLite requires
an existing private database outside the workspace. With `--postgres`, use
an existing migrated database over the operator-configured local Unix
socket. The legacy `xenteck … events TASK_ID` command is unchanged.

Each output line is one JSON record. Resume with the last audit `seq` you
fully processed, or the final `audit_end.after` if the read finished and
you processed every record. The default reads one page of up to 64 events.
A foreground follow window is optional (up to 30 seconds and eight nonempty
pages). The final record distinguishes an observed drained state, a
caught-up snapshot, the elapsed time window and the output page budget.
This is a private read, not a task runner, approval or delivery receipt.

## Inspect saved workflow inputs

For an existing private SQLite or local Unix-socket PostgreSQL store and original workflow root, add
`--workflow-root /absolute/graphs --show-workflow-handoff` to your terminal
cockpit command. In **Workflow inputs**, enter the full workflow ID and
exact node label, then select **Check inputs**. This does not run the node.

The view distinguishes an expected input that has not been staged from
bytes that match a completed predecessor. It shows names, sizes, digests
and whether seeding was recorded, not artifact contents or paths. A
changed store, scope or staged input makes the check unavailable. Changing
either selector or leaving the tab discards the display and any pending
result. Run **Check inputs** again to refresh; a match is not a decision or
execution permission. PostgreSQL requires `--postgres` and an explicitly
configured Unix-socket DSN in `XENTECK_POSTGRES_DSN`; it never falls back
to TCP. The separate workflow progress view is unchanged.

## Read one saved Bash transcript

Use an operator-captured, [verified private Bash stream](SANDBOX.md#reopen-a-captured-bash-stream)
and its completed receipt. Obtain both SHA-256 pins from the selected
receipt and `bash-job transcript-check` as described there, then start:

```sh
uv run --locked --extra tui python -m xenteck.tui \
  --db "$private/state.sqlite" --workspace "$project" \
  --bash-transcript "$receipt" "$capture" "$receipt_sha" "$transcript_sha"
```

Open **Bash transcript** or type `/bash-transcript` in the F2 navigator.
Choose **Read first**, then **Next** or **Previous**. Each action verifies
the full exact pair before displaying a single page of up to 256 Unicode
code points as ASCII-escaped JSON, with the historical exit code and
displayed range. No automatic reads occur when opening the tab or
refreshing the dashboard. Leaving the panel, switching views or tasks,
opening a dialog, pressing F5, or a terminal focus-loss event clears the
page and discards any pending result. Choose **Read first** to reveal it
again. Invalid or changed evidence clears the output instead of falling
back to an older page.

This is a local viewer, not a terminal attachment. Keep the saved files
and your terminal private. It cannot rerun a recipe, access a process, or
send output to the ledger, audit, model, or web console.

## Page one exact private Git patch review

Open a private canonical review from [patch import](REPOSITORY.md#import-a-reviewed-git-text-patch)
or bundle export in its trusted original checkout:

```sh
xenteck-tui --workspace /trusted/checkout --db /private/state.sqlite \
  --show-repository --patch-review /private/reviews/imported.json "$REVIEW_SHA256"
```

Press **F2** and choose `/patch-review`. **Verify review** rechecks the
bundle, original HEAD, index and selected files, then lists only the
changed paths. Choosing a path does not read a page. Press **Read first**,
**Next** or **Previous** to deliberately recheck and show one bounded
escaped diff page for the selected path. No candidate body, other diff,
or file content appears automatically. Moving focus out of the pane,
leaving the tab, switching tasks, or refreshing clears review state.
An old response cannot restore it after clearing.

The pane invokes local Git for explicit verification, not mutations.
It cannot run a task or apply or approve a patch. Review text is private
and untrusted. If either the bundle or a selected baseline changes,
reopen with a fresh review instead of relying on the old page.
