# XenTeck Independent Agent Runtime

XenTeck is a self-hosted runtime for an AI agent that does real work on machines you control. It separates the model from the runtime: the model proposes each step, the runtime decides which tools it may use, runs them in a room the agent cannot leave, records every step, and stops when a person pulls the hold. Task state and the record survive closing the console or restarting the service.

**Status: working development build, not a v1.0 release.** Work lands on the `claude/runtime-build` branch only after hosted CI passes on the exact commit; `main` stays untouched until independent acceptance. The default model is a deterministic simulated one, so everything here runs without an inference key, model download, GPU or paid service, and there are no OpenAI or Anthropic runtime dependencies. A local model can take the seat through Ollama or an OpenAI-compatible server; real-model quality is not qualified.

## The open seat

The seat is one agent working one task with real tools: a shell with background jobs and input, file tools, search and symbols, Git worktrees and pull requests on a local forge stand-in, allow-listed dependency installs, web search, a controlled browser, MCP peers and skills, memory, child agents and checkpoints. It starts from a [working brief](docs/DECISIONS.md#the-seats-working-brief-and-one-nudge-2026-12-16-run-plan-v7-b1) that names its room, its tools and when to stop.

Sixteen capabilities are measured by the seat itself, through the real engine with a scripted model and the hold enrolled on every row. These scoreboards measure the harness, not any model:

- [The tryout version](docs/TRYOUT.md): a chat window on your own machine for any model you have a key for.
- [Light room scoreboard](docs/SEAT_SCOREBOARD.md): 16 of 16 in hosted CI.
- [Solid room scoreboard](docs/SEAT_SCOREBOARD_SOLID.md): 16 of 16 in hosted CI, over real SSH to a second ordinary account on the same machine. Two real machines are Unverified until a room machine is rented.

## Two rooms

One runtime, two places for the seat's programs to run ([SOLID_ROOM.md](docs/SOLID_ROOM.md)):

- **Light room** (the default): the seat's shell runs in a throwaway Docker container on the operator's machine with no network, a read-only root, no capabilities and an ordinary user; [gVisor](docs/SECURITY.md#gvisor-as-an-optional-seat-runtime-2026-12-16) is optional. See [SANDBOX.md](docs/SANDBOX.md).
- **Solid room**: a separate Linux machine is the room. The seat's shell, file, Git, install, browser and MCP tools run there as an ordinary account, reached over key-pinned SSH. The engine, ledger, hold store and keys stay on the operator's machine (the bench), and the room's shell reaches the network only through the bench's allow-list gateway (the firewall that enforces this on a real machine is in the host guide, Unverified). Set one up with [SEAT_HOST.md](docs/SEAT_HOST.md) Layout C (`xenteck room check|seed|fetch|reset`).

## The hold and the record

- **The hold** ([GOVERNANCE_HOLD.md](docs/GOVERNANCE_HOLD.md)): a durable stop shared by every enrolled worker. Once a hold commits, nothing of the seat runs; the same task resumes after signed clearance. A tool call cut off mid-run waits for a person's signed review instead of failing or running twice, and one signature can review a named list of such calls.
- **The record**: every ledger event carries a link to the one before it. `xenteck evidence verify` names the first broken link, and `xenteck evidence export` writes one task's record signed with the operator's key ([SECURITY.md](docs/SECURITY.md#tamper-evident-record-2026-12-17)).
- **What a finished task may claim**: an operator's [acceptance check](docs/DECISIONS.md#the-acceptance-check-what-a-finished-tasks-record-may-claim-2026-12-16-plan-v7-b2) runs in the seat's own room; only a check that passed records the task as verified. Every model call records its time and, when the server reports them, its token counts.

## What works today

| Area | What you can do |
| --- | --- |
| [Coding](docs/CODING.md) | Find source files, exact text and ranked identifier matches with an optional language filter, digest-pinned source lines, Python declarations and static imports, page through large UTF-8 files, preview diffs, review scoped patches, and independently test a reconstructed candidate. Opt into [reviewed project guidance](docs/CODING.md#review-project-guidance-for-one-task) for an individual coding task. The cross-file demo uses a disposable project and leaves the original checkout alone. [Local Git inspection](docs/REPOSITORY.md) is read-only. A separate [offline GitHub fixture](docs/GITHUB_FIXTURE.md) summarizes simulated PR and workflow states and [inspects one pinned failed job](docs/GITHUB_FIXTURE.md#inspect-an-exact-non-success-job). An optional [operator command](docs/CODING.md#inspect-one-javascript-or-typescript-file) lists top-level JS/TS declarations and static imports using an enrolled local parser. The [mixed-language rehearsal](docs/CODING.md#rehearse-mixed-language-navigation) walks through it on disposable files. [Export exact reviewed files as a private Git bundle](docs/REPOSITORY.md#transfer-selected-review-history-as-a-private-git-bundle). A CLI task can [opt into parse-only Python reference lookup](docs/CODING.md#enable-python-use-lookup-for-one-cli-task). Operators can [trace who imports a pinned Python file](docs/CODING.md#find-who-imports-a-pinned-python-file), including [an exact source and test selection](docs/CODING.md#pin-a-few-files-in-a-large-package). [Find selected TypeScript references](docs/CODING.md#find-references-to-one-reviewed-typescript-symbol). |
| [Operator controls](docs/OPERATOR_CONSOLE.md) and [terminal](docs/TERMINAL.md) | Create, run, inspect, cancel, and review tasks through the CLI, terminal UI, or local web console. Search task and queue summaries by ID, profile, or state. Exact approvals and detailed audits stay in the task inspector. Use **Continue audit** or [the foreground audit CLI](docs/TERMINAL.md#read-one-task-audit-from-the-command-line) to read newer events without replay. Use [Explain progress](docs/OPERATOR_CONSOLE.md#explain-what-a-workflow-is-waiting-for) to see what's blocking a workflow without running it. [Rehearse a fixed review reminder locally](docs/HUMAN_REVIEW.md#rehearse-one-telegram-style-reminder-on-loopback). |
| [Review a disposable file move](docs/CODING.md#perform-or-reverse-the-move-in-a-disposable-copy) | Atomically move or reverse one reviewed file in a private copy without changing the project. |
| [Isolated terminal fixture](docs/SANDBOX.md#qualify-a-fixed-bash-pseudo-terminal) | Exercise a two-turn Bash pseudo-terminal and verify per-run cleanup without accepting commands. Reopen one [private completed Bash capture](docs/TERMINAL.md#read-one-saved-bash-transcript) without contacting the backend. [Run an exact reviewed PowerShell script](docs/SANDBOX.md#run-one-reviewed-powershell-core-script) in the pinned Linux container. |
| [Trusted local preview](docs/PREVIEW.md) | Inspect a local app, capture a private screenshot, activate one exact disposable preview button, inspect a pinned static link, or [save one reviewed local binary artifact](docs/PREVIEW.md#save-one-reviewed-local-artifact). |
| [Local declarative plugins](docs/WORKFLOWS.md#install-a-reviewed-local-declarative-plugin) | Compare upgrades before installing exact versions for explicitly pinned workflows. |
| [Local Markdown skills](docs/LOCAL_SKILLS.md) | Find and review exact project or private global notes, and explicitly attach one to a tool-free simulated task. |
| [Queue](docs/QUEUE.md), [workflows](docs/WORKFLOWS.md), and [memory](docs/MEMORY.md) | Keep durable task state, resume after interruption, run dependent jobs in separate workspaces, and retrieve source-linked notes within an explicitly selected workspace and scope. SQLite and local PostgreSQL support explicit, finite fixture schedules; PostgreSQL leases and synthetic pgvector retrieval have separate integration tests. [Run one explicit foreground fixture batch](docs/WORKFLOWS.md#run-an-explicit-foreground-batch). [Review and admit an exact simulated candidate DAG](docs/WORKFLOWS.md#review-a-candidate-before-admitting-tasks). [Pin a simulated agent identity to one task](docs/WORKFLOWS.md#pin-a-simulated-agent-identity-to-a-standalone-task). |
| [Search](docs/SEARCH.md), [headless preview](docs/PREVIEW.md), and [connectors](docs/CONNECTORS.md) | Use an offline search fixture or a configured local SearXNG instance, inspect or capture a private screenshot of a trusted local app in headless Chromium, enroll and list named connector profiles offline, and call a reviewed local OpenAPI GET, or [observe a simulated Vercel deployment](docs/CONNECTORS.md#observe-one-simulated-vercel-deployment). These are operator features, not a blanket grant of internet, shell, or cloud access to the model. [Reopen a synthetic shared-brain handoff over MCP](docs/MCP.md#reopen-a-synthetic-shared-brain-handoff). |
| [Local media](docs/MEDIA.md) | Inspect local PNG and PCM WAV files and check delivery to a simulated adapter. A trusted FFmpeg build with Flite can actually synthesize a short phrase into a WAV offline. Transcription and image understanding have not been demonstrated. |
| [Local deployment](docs/DEPLOYMENT.md) | Disposable Compose deployment, task recovery across recreation, and an optional anonymous loopback readiness check. |

## What has been verified

- **Two-file review in a phone-sized browser:** locked the console, closed the browser context, unlocked in a fresh session, and recovered the exact pending review. Two separate approvals produced the expected file bytes and one completion. [Chromium CI evidence](https://github.com/ShaunandDavid/Xenteck-runtime/actions/runs/47266264637).
- **Disposable Git review workflow:** commit an approved two-file candidate from a linked worktree, push to a generated local remote, fetch and pull from independent clones, and verify Git refuses divergent updates. [Run the Git rehearsal](docs/REPOSITORY.md#rehearse-a-real-git-review-against-a-disposable-remote).
- **Private offline speech:** [render one exact text file](docs/MEDIA.md#render-one-exact-private-text-file) to a local WAV using an installed FFmpeg/Flite, with no hosted API.
- **Diagnose an interrupted job:** [inspect the saved lease and unresolved tool evidence](docs/QUEUE.md#inspect-an-interrupted-job-before-deciding-what-to-do) without starting a worker or replaying it.
- **Run one focused Python test:** [approve a named unittest case](docs/SANDBOX.md#run-just-the-exact-unittest-methods-you-need) separately from broader discovery.
- **Test a committed baseline:** [stage selected committed files](docs/REPOSITORY.md#prepare-a-committed-baseline-from-a-dirty-checkout) without disturbing local edits, then use a separately approved isolated test run.
- **Pinned Compose images:** [check the exact Node, Python and Nginx inputs](docs/DEPLOYMENT.md#verify-the-compose-image-pins) before building or rehearsing recovery.
- **Compose checkpoint rehearsal:** [exercise a fresh ledger volume](docs/DEPLOYMENT.md#rehearse-checkpoint-recovery-into-a-fresh-compose-state-volume) with synthetic data, a damaged-copy control, and the original workspace volume retained.
- **Restore across three operator processes:** stopped the API with a pending review, reopened a SQLite backup against the same fixture workspace, and independently verified both reviews, both patches, and one completion. [Restore CI evidence](https://github.com/ShaunandDavid/Xenteck-runtime/actions/runs/47273964726). The [offline checkpoint tool](docs/DEPLOYMENT.md#inspect-and-stage-a-private-sqlite-checkpoint) can inspect and stage a private SQLite backup, or [compare one task across two exact backups](docs/DEPLOYMENT.md#compare-two-exact-recovery-points-for-one-task) before a recovery drill.
- **Fixture qualification:** 20 coding cases, 20 tool cases, 10 memory/recovery cases, and 20 defensive permission/approval cases have independent outcome checks and deliberately wrong controls. These are runtime tests under simulated inference, not scores for a real model. See the [qualification commands](docs/QUALIFICATION.md), [coding benchmark](docs/BENCHMARK.md), and [test matrix](docs/TEST_MATRIX.md).

## Try it locally (Linux or Windows WSL2)

To repeat the open seat's scoreboard, build its four-language image, and run the
governance hold drill against a real local model, follow [SEAT_DRILL.md](docs/SEAT_DRILL.md).

The seat's shell runs in a throwaway Docker container on your machine (the
light room). To give the seat a separate Linux machine instead (the solid
room), follow Layout C of [SEAT_HOST.md](docs/SEAT_HOST.md); see
[SOLID_ROOM.md](docs/SOLID_ROOM.md).

In a trusted checkout of the review branch, with Python 3.12 and uv available:

For the quickest smoke test, install only the locked base package. The check
runs offline against generated files and a disposable SQLite ledger.

```bash
uv sync --locked
scratch="$(mktemp -d)"
uv run --offline --locked --no-sync xenteck first-run --scratch-parent "$scratch"
rmdir "$scratch"
```

Look for `fixture_passed`: two reviewed edits applied in the allow control,
none in the deny control, and exact pending reviews survived a SQLite restore.
The command cleans its own scratch child. It does not run project tests or
qualify a model, browser, container or release.

Operators can [review a trusted local MCP tool input schema](docs/MCP.md#review-an-enrolled-stdio-tool-without-invoking-it) without invoking the advertised tool.

The [provider contract](docs/CONTRACTS.md) is shared by direct simulation and the optional local wire adapter. Both use the same tool validation, approval and resume path. The optional
local connection closes on cancellation or timeout; the tests use a synthetic
peer, not an LLM.
SDK integrators can [set a smaller context ceiling per provider
profile](docs/CONTRACTS.md#configure-provider-context-ceilings).

For the broader coding rehearsal (requires local Git):


```bash
uv sync --locked --all-extras
uv run --locked python -m xenteck.rehearsal
```

That runs the two bundled coding exercises and checks their outcomes without needing Docker or a real model. The [coding guide](docs/CODING.md) also shows how to run real project tests from a reconstructed candidate in the optional isolated Docker runner. [Stream approved test output](docs/SANDBOX.md#stream-an-approved-run) as JSON lines, cancel with Ctrl+C, and optionally [inspect a private run receipt](docs/SANDBOX.md#inspect-an-approved-run-after-the-cli-exits) after exit, [list receipts offline](docs/SANDBOX.md#review-receipts-offline), [search saved outcomes](docs/SANDBOX.md#search-saved-test-outcomes), or [compare two test runs](docs/SANDBOX.md#compare-two-recorded-test-runs). The terminal cockpit can [show receipt summaries](docs/TERMINAL.md#review-isolated-test-runs) and [find saved outcomes by exact snapshot](docs/TERMINAL.md#find-saved-test-outcomes). [Saved recipes](docs/SANDBOX.md#save-a-project-test-recipe) remember selected files and optional exact test cases without reusing approvals. To do the approvals yourself, start in a fresh fixture workspace:

```bash
tmp="$(mktemp -d)"
mkdir "$tmp/work"
printf 'fixture input\n' > "$tmp/work/input.txt"
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" \
  start 'Read input.txt and write the fixture result' --allow-file-write
```

Review the returned path and text. If they match what you want, substitute the returned task ID and operation fingerprint:

```bash
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" approve TASK_ID OPERATION_HASH allow
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" resume TASK_ID
cat "$tmp/work/result.txt"
```

Keep the database outside the tool workspace and use synthetic data in demos. For the browser or API, follow the [operator console setup](docs/OPERATOR_CONSOLE.md). The supported listener is local loopback; do not expose the test console or API publicly.

Operators can [inspect unresolved Git index stages](docs/REPOSITORY.md) without changing the checkout. The [Git conflict rehearsal](docs/REPOSITORY.md#rehearse-a-git-conflict) verifies abort, retry, and exact resolution using real Git in disposable worktrees. It never opens an operator repository or contacts GitHub.

For packaging, a fresh offline install and separate-process CLI recovery, run the
[wheel rehearsal](docs/DEPLOYMENT.md#qualify-the-exact-offline-wheel).

In the terminal cockpit's **Source** tab, select a Python search hit and
[trace its pinned local dependencies](docs/CODING.md#trace-dependencies-from-a-terminal-search-hit)
without opening source text or running project code.

In terminal **Audit**, turn on **Tool activity only** for recorded
requests, dispatches, results, and denials without tool payloads. The
terminal refresh reads a bounded audit window, not the full task history.
[Recheck a selected coding-session handoff](docs/QUEUE.md#recheck-a-selected-coding-session-handoff)
with the exact task IDs and a private SQLite store, without reopening task content.
[Combine two exact reviews](docs/REPOSITORY.md#combine-two-reviewed-edit-sets) into a separate bundle, including explicitly selected files when edits touch different baseline lines.

For local scheduled work, the [operator-ticked recurrence fixture](docs/QUEUE.md#operator-ticked-recurrence-fixture-only)
keeps a private SQLite store and deduplicates concurrent ticks.

To diagnose a workflow without resuming it, [inspect a node’s input
handoff](docs/WORKFLOWS.md#inspect-a-workflow-input-handoff) against saved
predecessor artifacts.

Review [staged and unstaged Git changes](docs/REPOSITORY.md#separate-staged-and-unstaged-edits)
for one tracked file from the CLI or the optional [Worktree tab](docs/TERMINAL.md#review-staged-and-unstaged-text) without modifying the checkout.

[Transfer an exact local connector profile](docs/CONNECTORS.md#transfer-a-reviewed-local-profile)
without copying credentials or checking a live service.

## Capability comparison

[Receive a trusted review Git bundle](docs/REPOSITORY.md#receive-a-trusted-xenteck-git-bundle-without-the-source-checkout) into a new private bare repository without the original checkout.

[Review and type-check exact TypeScript files](docs/CODING.md#type-check-an-exact-typescript-selection) with a separate offline checker.

[Observe a simulated Railway deployment](docs/CONNECTORS.md#observe-an-exact-simulated-railway-deployment) with a fixed local GraphQL query.

[Reopen exact private Bash batch output](docs/SANDBOX.md#reopen-a-captured-bash-stream) without starting Docker or rerunning the batch.

The [capability matrix](docs/CAPABILITY_MATRIX.md) compares XenTeck with documented Claude Code, Codex and OpenCode workflows. It separates working code and fixture evidence from real integrations and independent acceptance.

## Before v1.0

- Run end-to-end tasks with an operator-selected local model and measure actual coding quality, speed, and resource use. Model choice is deferred.
- Verify the physical Android-to-Windows approval flow over an authorized private route, including off-network access. Chromium emulation is not that test.
- Complete independent security review, privileged access and credential handling, and full host recovery. Live Telegram and shared MCP-brain approval are not connected.
- Finish and verify broader integrations and remaining runtime features listed in the [work queue](state/TASKS.md). No general shell, production deployment, or vendor cloud access is implied by the demos.

See the [public master plan](docs/MASTER_PLAN.md), [security boundaries](docs/SECURITY.md), and [work queue](state/TASKS.md) for the single integrated release.

[Create a disposable Git workspace](docs/REPOSITORY.md#create-a-disposable-git-workspace) from exact committed files to make and review local commits without inheriting project history, remotes, or hooks.

The [reviewed Bash batch](docs/SANDBOX.md#run-an-exact-reviewed-bash-job) runs one exact script with selected inputs, disposable scratch and optional streamed output on a pinned local Docker backend. [Save a recipe and verify a redacted completion receipt](docs/SANDBOX.md#reuse-a-reviewed-bash-selection).

The [fixed JavaScript test qualification](docs/SANDBOX.md#qualify-fixed-javascript-tests) exercises a passing `node:test` suite and an intentional regression in disposable Docker. It does not run JavaScript from your project. You can [preview and verify an exact project selection](docs/SANDBOX.md#preview-a-projects-javascript-test-selection) without running it. A separate operator command can [run an exact reviewed Node project selection](docs/SANDBOX.md#run-an-exact-reviewed-node-project-selection) in a disposable, networkless container. The same review can bind [one exact offline package](docs/SANDBOX.md#add-one-exact-offline-node-package) without running npm. For interdependent packages, review a [closed offline Node package set](docs/SANDBOX.md#run-a-closed-offline-node-package-set).

An operator can [stage and verify a private JavaScript candidate](docs/SANDBOX.md#hand-off-an-exact-javascript-selection) without executing it, then [prepare a run review](docs/SANDBOX.md#review-a-proposed-javascript-test-run). The [Node staging rehearsal](docs/SANDBOX.md#rehearse-node-candidate-staging) verifies a private candidate from fixed generated files without running JavaScript.

The [fixed Node backend enrollment](docs/SANDBOX.md#qualify-the-fixed-node-backend-identity) binds a synthetic-only image to a local Docker endpoint. A [joint binding rehearsal](docs/SANDBOX.md#rehearse-the-review-and-backend-binding) checks that generated candidate and review against the enrolled identity without running it. The [signed receipt rehearsal](docs/SANDBOX.md#rehearse-a-single-signed-fixture-receipt) exercises the separate review decision without running a candidate. The [isolated staged Node rehearsal](docs/SANDBOX.md#test-the-fixed-staged-esm-candidate) connects exact fixture bytes to a pinned Docker worker. It does not accept a project workspace. The [signed staged Node rehearsal](docs/SANDBOX.md#rehearse-an-exact-signed-staged-node-run) ties that exact synthetic image and context to a one-time approval, a reopened worker and an independently observed Docker start.

[Check one pinned Python file with isolated Ruff](docs/CODING.md#check-one-pinned-python-file-with-ruff) without importing it or applying fixes. [Check Python formatting](docs/CODING.md#check-formatting-without-editing) without writing the formatter's output. [Preflight several selected files](docs/CODING.md#preflight-a-python-file-set) against one exact snapshot.

For Python tests, [verify a private captured stream against its saved receipt](docs/SANDBOX.md#verify-a-captured-test-stream) without Docker or replaying a run.

[Page exact literal occurrences across a workspace](docs/CODING.md#page-exact-literal-occurrences) and open one pinned line without dumping all matching text.

Find [unresolved Python symbol uses](docs/CODING.md#find-python-symbol-uses) across a workspace and open an exact matching source line. This is parse-only navigation, not symbol resolution.

The [isolated session rehearsal](docs/SANDBOX.md#qualify-cancellation-from-a-later-client) tests a later client requesting cancellation without giving that client Docker control.

The [reversible file move rehearsal](docs/REPOSITORY.md#rehearse-an-exact-move-and-reversal) verifies an exact rename and restoration in a generated Git worktree.

[Preview and recheck a proposed file move](docs/CODING.md#preview-one-file-move) without changing the workspace. [Stage reviewed bytes in a new private candidate](docs/CODING.md#stage-the-reviewed-destination-in-private) without applying the move.

In the terminal cockpit, [compare two saved test outcomes](docs/TERMINAL.md#compare-two-saved-test-outcomes) without opening logs or rerunning tests, or [preview a private test recipe and look up its saved outcomes](docs/TERMINAL.md#look-up-results-from-a-recipe) without starting Docker. The CLI can also [compare a saved recipe with a private receipt](docs/SANDBOX.md#compare-a-saved-recipe-with-a-receipt) to tell whether the inputs you have now match a recorded test run. [Review recipe inputs](docs/SANDBOX.md#review-which-local-python-inputs-a-recipe-may-be-missing) for static hints about local Python files you may have left out.

Use [the Git branch view](docs/REPOSITORY.md#inspect-a-trusted-git-checkout) to check local branch tips and attached or detached HEAD without changing the checkout. [Compare two pinned tips](docs/REPOSITORY.md#compare-two-local-branch-tips) to see exact commit counts on either side, or [preview changed paths](docs/REPOSITORY.md#preview-changed-paths-between-pinned-tips) without exposing contents. For a specific change, [preview one committed text file](docs/REPOSITORY.md#preview-one-committed-text-file) without switching branches. To find when a file changed, [trace its literal path on one pinned branch](docs/REPOSITORY.md#trace-one-file-on-a-pinned-branch). The [opt-in terminal Repository tab](docs/TERMINAL.md#review-local-git-paths) offers the same metadata review, with a [separate opt-in for committed text](docs/TERMINAL.md#preview-committed-text-separately).

In the web console, [Jump to section](docs/OPERATOR_CONSOLE.md#jump-to-a-section) moves focus without opening tasks or sending requests.

Press **F2** in the terminal cockpit to [jump to a view with slash commands](docs/TERMINAL.md#jump-to-a-view-with-the-keyboard). Commands do not run tasks or decide reviews. Use [History](docs/TERMINAL.md#search-task-history) to filter and page through saved task summaries without opening them.

[Rank exact local source sites using synthetic vectors](docs/CODING.md#rank-explicit-source-sites-with-synthetic-vectors) without selecting a model or changing lexical search.

The [two-file coding rehearsal](docs/CODING.md#inspect-the-source-to-test-rehearsal-evidence) records the exact source sites and checks that isolated tests use the reviewed candidate.

The [fixed Bash PTY rehearsal](docs/SANDBOX.md#observe-the-fixed-bash-session-from-a-second-process) can verify session status from a separate process without reconnecting or sending commands. A separate [one-shot continuation fixture](docs/SANDBOX.md#continue-one-fixed-bash-turn-from-another-local-client) lets a second local client request the next fixed turn while the original operator process stays attached.

The optional terminal [Bash recipe preview](docs/SANDBOX.md#reuse-a-reviewed-bash-selection) verifies a pinned saved selection and shows current input hashes without executing it.

The Bash fixture can also [save a private, offline-readable lifecycle history](docs/SANDBOX.md#reopen-private-bash-fixture-history-offline) without saving terminal output.

[Find candidate importers of a Python module](docs/CODING.md#find-candidate-importers-of-a-python-module) without loading project packages.

The terminal cockpit's [Source tab](docs/CODING.md#find-source-words-in-the-terminal-cockpit) pages exact literal sites, finds ranked source matches or Python imports, and opens pinned lines without copying a hash.

[Recheck a materialized Git candidate](docs/REPOSITORY.md#check-a-materialized-candidate-after-reopening-it) against the original review without printing source text or changing Git.

[Preview isolated Python tests for a verified Git candidate](docs/REPOSITORY.md#preview-isolated-python-tests-against-a-verified-candidate) without starting Docker or running code.
The operator reviews that snapshot separately before running the selected files in the existing pinned container.
The [local Compose status command](docs/DEPLOYMENT.md#inspect-a-disposable-compose-project) reports Docker health without reading logs or tokens.
[Preview workflow dependencies](docs/WORKFLOWS.md#preview-a-dependency-plan-offline) before creating tasks or a database.
The [curated MCP client](docs/MCP.md#enrolled-reference-discovery-on-paginated-peers) can find enrolled references on later catalog pages.

[Explain saved workflow progress](docs/WORKFLOWS.md#explain-what-a-saved-workflow-is-waiting-for) without starting tasks or changing their state.

The [terminal Workflows tab](docs/TERMINAL.md#inspect-saved-workflow-progress) offers the same read-only view when explicitly enabled. The optional [Workflow inputs tab](docs/TERMINAL.md#inspect-saved-workflow-inputs) checks one exact node’s staged handoff in SQLite or local Unix-socket PostgreSQL without running it.

[Qualify one offline Python dependency](docs/SANDBOX.md#qualify-a-fixed-offline-python-wheel) in disposable Docker, without installing it on the host.

[Inspect Python dependency declarations](docs/SANDBOX.md#preview-python-dependency-declarations) and exact pins without resolving or installing packages.

[Compare exact runtime pins against local Python lock metadata](docs/SANDBOX.md#compare-runtime-pins-with-a-local-python-lock) without touching artifacts.

[Check one local wheel against its lock digest](docs/SANDBOX.md#check-one-explicit-local-wheel) without opening the archive or installing it.

[Rehearse a dependency-bound Python test](docs/SANDBOX.md#rehearse-a-project-test-that-needs-the-wheel) with real missing-dependency and regression controls.
[Rehearse a two-wheel dependency chain](docs/SANDBOX.md#rehearse-a-transitive-python-dependency-chain) to check offline setup, a missing transitive wheel, and a real test regression.

### Diagnose a captured CI step locally

On Linux/WSL2, select a private operator-owned directory (mode `0700`)
with one regular captured log (mode `0600`). Use `unittest` for plain,
uncolored CPython 3.12 `TextTestRunner` output, or `actions-step` for one
separately captured timestamped GitHub Actions step (not an entire job).
The command does not fetch a capture.

```sh
xenteck ci-log-diagnose --evidence-root /absolute/private/evidence \
  --log tests.log --format unittest
```

Add `--expect-sha256` with the digest of a previously reviewed capture
to reject changed bytes. The report gives only the digest, test counts,
and 1-based summary/result/exit-marker line numbers. It distinguishes a
unittest failure from a nonzero step exit with no supported test summary.
A passing test summary and nonzero exit are reported together, not as
a passing step. Command exit `0` means recognized evidence, not tests
passed; `2` means refused, `3` stale, `4` unknown. No raw output, paths, or
stack traces are exported. This observes text only: absence of a marker
is not proof of a zero exit, and a digest does not authenticate a run.
See the [CPython runner format](https://github.com/python/cpython/blob/3.12/Lib/unittest/runner.py)
and [Actions script handler](https://github.com/actions/runner/blob/0ebdf9e83d51b0ab8c168a4869954466f3e2e88f/src/Runner.Worker/Handlers/ScriptHandler.cs).

### Qualify the bundled PowerShell Core fixture

On Linux amd64 with local Docker, preload the exact image below. The
qualifier never pulls an image itself, runs a host shell, or accepts
a project script. Both checks run in short-lived, networkless nonroot
containers with no host mounts. The report separates the pipeline
result, the deliberate stopping error, and cleanup.

```sh
image=mcr.microsoft.com/dotnet/sdk@sha256:ff4cfb62e462e1799984ddf29592e9ace7594fe66e1608367d358827653a5c54
docker pull --platform linux/amd64 "$image"
xenteck powershell-rehearsal --image "$image"
```

This is Linux PowerShell Core 7.6.10, not native Windows PowerShell,
an interactive terminal or a generalized script runner. Microsoft
[documents PowerShell in its .NET SDK images](https://learn.microsoft.com/en-us/powershell/scripting/install/powershell-in-docker?view=powershell-7.6).

### Qualify background work in a Bash terminal

With the same preloaded, digest-pinned Python image used by the Bash PTY
fixture, run:

```sh
python -m xenteck.pty_rehearsal --image "$XENTECK_TEST_SANDBOX_IMAGE" --background-jobs
```

The terminal remains responsive while a fixed worker is active. Three
separate disposable sessions check normal completion, cooperative
cancellation and refusal of an unsupported request. The same owner
reaps the child and Docker cleanup is checked before returning evidence.
This does not expose a general shell, child PID controls, or reattach.

### Find a pending approval locally

When a reminder says work is waiting, open the trusted local terminal
independently. Select the original workspace and its existing private
store:

```sh
xenteck pending-review --workspace /absolute/workspace --db /private/state.db
```

Use `--task TASK_ID` for one exact task, `--limit` for a bounded list,
or `--postgres` for an existing local Unix-socket store. The command
reports observed live, expired, decided, consumed and ambiguous approval
rows, plus whether a worker had an active claim. It does not open the
proposal, sign, approve or resume a task. A listed task still needs
fresh review in the trusted operator interface.

To see the same metadata in the terminal cockpit, start it with
`--show-pending-review` and an existing private SQLite or local
Unix-socket PostgreSQL store. Open **Pending review** and select
**Inspect**. Leave the task ID blank for the oldest twenty waiting tasks,
or enter one exact ID. Opening the tab or pressing F5 sends no pending
review query. Leaving the tab or refreshing clears its result.
This view never opens a proposal or grants an approval.

The [human-review fixture](docs/HUMAN_REVIEW.md) also rehearses a
durable SQLite or PostgreSQL reminder: two local processes can retry
one queued notice without duplicating its synthetic receipt. It sends nothing
to Telegram or MCP and never replaces a signed decision.

### Capture a local documentation page as inert text

Use an existing private directory (mode `0700`) and an operator-reviewed
`source.json` (mode `0600`) containing `version: 1`, an `origin` such as
`http://127.0.0.1:8080`, a `route` such as `/docs/guide.txt`, and the
independently known `body_sha256`. Review and pin the exact JSON bytes
before capturing:

```sh
xenteck document-capture capture --evidence-root /private/evidence \
  --source source.json --snapshot saved.json --expect-source-sha256 SOURCE_DIGEST
```

Only bounded UTF-8 plain text from that exact anonymous endpoint can
be saved; the command never overwrites the destination. To recheck the
saved bytes offline, change `capture` to `verify` and supply
`--expect-snapshot-sha256` with the captured digest. The JSON file
contains the private text; command output contains only status, digests
and byte count. Treat the text as untrusted and keep the file private.

To quote from the verified snapshot without fetching again, use
`document-capture cite` with both pins and `--line 12`. Optionally add
`--end-line 14` for up to six complete lines. The result contains only
the selected text, its 1-based line numbers and hashes. Each line hash
includes its original LF or CRLF terminator, if present. Oversized,
unavailable or stale lines are refused rather than clipped. Keep the
output private; capture and verify still show metadata only.

The optional terminal cockpit can also inspect [saved Bash rehearsal history](docs/TERMINAL.md#inspect-saved-bash-rehearsal-history), without attaching to or controlling a process.

The [fixed Bash pair rehearsal](docs/SANDBOX.md#rehearse-two-isolated-bash-sessions-at-once) checks isolated session overlap, independent results, and teardown without accepting user commands.

When several workspaces share a task database, pass the original `--workspace`
to inspect, approve, cancel or resume a task, or select a saved private workspace
profile explicitly. See [local task routing](docs/QUEUE.md#use-one-task-database-with-separate-workspaces).

Resumed tasks rebuild a [bounded conversation view](docs/MEMORY.md#bounded-conversation-history-on-resume) from durable events without changing their approvals or audit history.

For a fast compile check without executing Python, use [compile-only source selection](docs/CODING.md#compile-selected-python-files-without-running-them).

Trusted loopback previews can [extract a JavaScript-rendered table](docs/OPERATOR_CONSOLE.md#extract-one-table-from-a-trusted-local-preview) with per-row provenance.

Connector authors can [run a dependency-free MCP stdio example](docs/CONNECTORS.md#build-and-try-a-connector-locally) and see why a changed tool schema blocks a previously reviewed call.

To test offline Python packaging without installing dependencies, see the
[fixed zipapp build and smoke test](docs/ZIPAPP_FIXTURE.md).

Workflow workers [verify predecessor inputs before resuming](docs/WORKFLOWS.md#keep-an-approval-tied-to-its-original-predecessor-inputs), so changed handoff files cannot silently accompany an approved write.

The CLI can [poll one approved recurring fixture](docs/QUEUE.md#run-one-approved-schedule-for-a-bounded-window) for a fixed window, without consuming another schedule's jobs.

The deployment guide includes a [local SSH rehearsal](docs/DEPLOYMENT.md#rehearse-ssh-locally-before-considering-a-remote-host) that checks pinned identity and refusal cases without connecting to a server account.

For code review, [trace local JS/TypeScript import candidates](docs/CODING.md#review-local-jsts-import-candidates) or follow a small dependency trail without evaluating the source or resolving packages.

For workflows using a private pinned extension catalog, [tool lifecycle
notices](docs/WORKFLOWS.md#record-tool-lifecycle-notices) can mark exact
tools in the audit trail without executing a hook script. Waiting and
denied operations do not produce a dispatch marker.

[Combine two disjoint reviewed edit sets](docs/REPOSITORY.md#combine-two-reviewed-edit-sets)
into one private review without modifying either candidate or the source checkout.

The [two-review test rehearsal](docs/REPOSITORY.md#test-the-combined-review)
checks whether the combined candidate fixes failures that neither review fixes alone.

In the web console, open **View task audit**, then **Tool activity only**
to see recorded dispatches and results without opening raw event details.

[Candidate DAGs can pin simulated identities per node](docs/WORKFLOWS.md#select-simulated-agent-identities-per-candidate-node).
The preview exposes identity metadata only; explicit batches reopen the
reviewed revisions without tools or live credentials.

[Extract selected static HTML fields](docs/PREVIEW.md#extract-exact-fields-from-reviewed-html)
from a pinned trusted local page. Chromium reports only those visible
fields and never runs the page's scripts.

[Import a pinned multi-file Git text patch](docs/REPOSITORY.md#import-a-reviewed-git-text-patch)
as a private review. Verify and materialize it separately without changing
the original checkout.

[Page an exact patch review in the terminal cockpit](docs/TERMINAL.md#page-one-exact-private-git-patch-review)
with an explicit file selection and no apply or approval action.

Before startup, [run the local doctor](docs/DEPLOYMENT.md#check-local-cli-terminal-or-api-startup-prerequisites)
to check the workspace, private SQLite paths and surface dependencies
without starting a service or creating state.

[Inspect one reviewed simulated Railway log page](docs/CONNECTORS.md#read-one-reviewed-page-of-simulated-railway-logs)
over anonymous loopback, without disclosing messages or automatically
following the next cursor.

[Qualify offline npm lock installation](docs/SANDBOX.md#qualify-an-offline-npm-lock) on the fixed synthetic fixture, including missing and integrity-failing archives.

[Review a local npm v3 lock](docs/SANDBOX.md#review-a-local-npm-lock-without-installing) and optionally verify its exact private archives without invoking npm.

[Create a linked worktree in a disposable Git snapshot](docs/REPOSITORY.md#create-a-linked-worktree-in-a-disposable-snapshot) without writing to the original checkout.

[Rehearse a Telegram-style reminder and separate signed decision](docs/HUMAN_REVIEW.md#rehearse-the-reminder-and-a-separate-signed-decision) using a disposable local workspace and real loopback HTTP.

### Agent-driven coding acceptance

With Git, Linux, a local Docker daemon and an already loaded digest-pinned
Python 3.12 image:

```bash
image="$(docker image inspect --format '{{index .RepoDigests 0}}' python:3.12-slim)"
uv run --locked --extra approval python -m xenteck.agent_coding --image "$image"
```

The simulated agent investigates a generated failing test, patches two files,
and requests the isolated tests through the broker without an operator doing
the coding. A synthetic signed review covers only publication to a separate
disposable candidate. The run verifies a real worker restart, stale-proof
refusal, one exact publication, an unchanged original and rejection of a false
completion claim. See the [acceptance workflow and known gaps](docs/AGENT_CODING_ACCEPTANCE.md).

### Independent hold

The core runtime can share a durable hold across enrolled local workers,
queued jobs, workflow nodes and recurrence. See [control enrollment, command
boundaries and remaining coverage](docs/GOVERNANCE_HOLD.md). The first local
implementation is not proof of system-wide or remote cancellation.

For an enrolled local deployment, standalone Bash, PowerShell and Python test
runs accept the reviewed governance generation; named connector calls share
the same gate. The separate `xenteck governance-control` process can read
hold notifications and accept signed commands without resuming work.
See [standalone opt-in and scope](docs/GOVERNANCE_HOLD.md#standalone-execution-and-separate-local-control).
