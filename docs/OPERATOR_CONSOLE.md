# Loopback operator console

The React/Vite console serves from the runtime itself. It is not hosted or deployed and should not be port-forwarded or exposed publicly. It requires an operator token for task/workflow data and actions, keeps the token in the current tab's memory, and does not store it in cookies, URLs or browser storage. Closing, reloading, or locking the console clears the token from the app. Static assets contain no secrets or user state and only load same-origin resources.

From the repository on a local development system:

```bash
(cd web && npm ci --ignore-scripts && npm run build)
uv sync --locked --all-extras
scratch="$(mktemp -d)"
mkdir -p "$scratch/work" "$scratch/workflow-workers"
printf 'fixture input\n' > "$scratch/work/input.txt"
export XENTECK_OPERATOR_TOKEN="$(uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uv run --locked --extra api python -m xenteck.api \
  --db "$scratch/state.sqlite" --workspace "$scratch/work" \
  --workflow-root "$scratch/workflow-workers" --workflow-profiles examples/workflow-profiles.json \
  --console-dir web/dist
```

Open the console on the same machine at `http://127.0.0.1:8765/console/`. In the console, open a task or workflow, run a bounded step, review any proposed operation and explicitly approve or deny it. The operation fingerprint is bound to the exact task and input. Inspect the persisted audit history separately from the model's summary.

Browser CI covers a desktop task and the mobile-width workflow controls. Android device pairing, a production private proxy and multi-operator permissions are not established by this local fixture.

## Rehearse the two-file approval path

From a working development checkout, build the console, then use the existing Playwright setup:

```sh
cd web
npm run build
npx playwright test tests/review.spec.js
```

This starts a disposable loopback-only test service, not a provider profile in your live runtime. It starts a known pricing task, confirms the exact pending patch, locks the console, closes that browser context, and unlocks in a fresh phone-sized Chromium context. The operator approves each exact patch separately and resumes. An independent test witness reads both actual fixture files and the persisted audit: neither edit happened before approval, both final files match, unrelated files stayed unchanged, and exactly one completion was recorded. CI publishes that witness under `fixture-browser-review`.

The browser is emulated. A desktop Chromium run does not establish physical Android-to-Windows, private routing, or cellular access. This fixture does not open a remote listener or simulate an API/server restart.

## Find a past task

Under **Task history**, search by the first four or more characters of its ID,
profile, or state. A blank search pages through the current workspace. Results
show when the task was created, its current state and turn count, and the latest
queue record if one exists. Select a task to open its existing inspector. Use
**Older results** to continue with the same filters.

The authenticated `GET /task-history` route additionally accepts `created_since`
(whole Unix seconds), `limit` (1–50), and its own `cursor`. Results are ordered by
creation time and task ID. For a given search, newer tasks are excluded from later
pages, but state and queue metadata are current and can change between requests.
Only the configured server workspace is searched. Each result carries `usage`: the
totals of the task's model calls (`model_calls`, `seconds`, `prompt_tokens`,
`output_tokens`, `tokens_complete`), or null for a task that has not called its model;
a token count the model server did not report is null. `GET /tasks/{id}` carries the
same totals once the task has called its model. This route never returns task
instructions, audit payloads, answers, approval details or worker leases. No search
state is stored in the browser. On PostgreSQL, apply the current schema migrations
before opening the console.

The [terminal cockpit History tab](TERMINAL.md#search-task-history) also supports
explicit task ID, profile and state filters over the same workspace-scoped query.
Its cursor is local to that cockpit; it does not select or resume tasks.

## Explain what a workflow is waiting for

Open **Workflows**, select a saved workflow, then choose **Explain progress**.
The snapshot shows each node's recorded status through its scheduling reason
and lists prerequisite states. It distinguishes a dependency wait, an
approval pause, a future due time, at-capacity work, and a node eligible on
the next valid tick. Eligibility does not promise the worker will select it
or that a fresh policy or approval check will pass.

The authenticated `GET /workflows/{id}/progress` uses the same bounded
workspace-bound projection as the [workflow CLI](WORKFLOWS.md#explain-what-a-saved-workflow-is-waiting-for)
and does not accept a different workspace or database. The snapshot omits
task identifiers, prompts, file names, audit bodies and approval data. It does
not run, resume, or approve anything and is not polled. Refresh, switching
workflows or tabs, and locking clear the snapshot; choose **Explain progress**
again to read current state. There is no browser persistence.

## Jump to a section

While unlocked, open **Jump to section** beneath the tabs. With a keyboard,
focus it and press Enter, Tab to a destination, then press Enter. In Tasks,
you can jump to the instructions, history search field, or inspector heading.
In Workflows, you can jump to the plan when enabled, workflow history, or
inspector heading. Escape closes the chooser and returns focus to its summary.

A jump only moves focus. Searching, listing a task's details, and making
approval decisions still require their own actions. Draft input, history
filters and the review checkbox stay as they were.

### Extract one table from a trusted local preview

From `web`, with the locked Playwright Chromium already installed:

```bash
npm run preview:inspect -- http://127.0.0.1:3000/docs --extract-table reference --wait-for "Table ready"
```

Select one visible table by its literal lowercase HTML ID. The page must expose
one header row, a rectangular body, and no merged or hidden cells. The command
returns up to 24 rows and six columns, with the preview origin/path, document
digest, table ID, and an integrity digest for each numbered row. JavaScript can
render the rows before capture; `--wait-for` specifies a visible readiness cue.
Surrounding prose, HTML, links and form values are not collected.

This mode accepts no query string, redirects, clicks or screenshots. It allows
only the selected document and same-origin scripts/stylesheets. A denied
request, malformed table or failed page stops extraction without partial rows.
Dynamically fetched documents are unsupported in this mode. After reading the
table, the command sends one request of its own from an isolated world of the
page and judges the page only once that request has come back, so a request the
page sent before it is counted first; the command answers it itself and it never
reaches the preview. A page whose own Content-Security-Policy forbids same-origin
connections (`connect-src 'none'`) is therefore refused in this mode. Use only trusted
local preview code: neither a digest nor headless rendering authenticates the
source, and this is not a general browser sandbox or scraping interface.

### Resume a task audit stream

An authenticated local API client can reconnect to `GET /tasks/{key}/events`
with `Last-Event-ID` set to the last `id:` value it fully processed. The
`?after=` cursor is an alternative; a valid header takes precedence. A stream
returns ascending events strictly after the cursor. It drains committed events
from a new, paused-for-approval or finished task before closing. Each page contains
up to 64 events, and each connection is capped at 50 page reads; a client can reconnect
after that budget or a disconnect. An empty response means no newer visible
events were delivered, not that the task ran or received approval.

In the console, choose **View task audit** to start from the beginning.
Once that read finishes or is interrupted after a complete event, choose
**Continue audit** to read only newer events for that task. The panel keeps
up to 200 displayed events. Switching tasks, locking, encountering an expired
session or reloading clears the panel and its cursor. No audit requests
run automatically, and neither the cursor nor the events go into browser storage.

### Read tool activity in terminal Audit

In the local terminal cockpit, select a task, open **Audit**, then
enable **Tool activity only**. The filter projects the same latest
40 audit events that the ordinary panel already loaded. It shows
record numbers, validated tool labels, and recorded requests,
dispatches, results and denials. If a denial did not record a tool
name, the view leaves it unnamed. It does not show prompts, tool
arguments, result bodies, or approval identifiers.

No additional ledger read is triggered by toggling this filter. It
stays on when you change tasks, but only shows observations from the
new selection. The ordinary audit is still available by turning it
off. A request or dispatch does not mean there was a result; an empty
window does not mean no work happened. This is not live process status.

The terminal's regular refresh reads its selected summary and latest
40 audit rows from one scoped, read-only database snapshot. Long tasks
do not download or decode their whole history on each refresh. A
decision that lands during a refresh appears on a subsequent refresh.
The **Review** action still checks the actual pending operation.
