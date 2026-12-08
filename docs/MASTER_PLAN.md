# XenTeck Independent Agent Runtime — master build specification

**Date:** 2026-12-03 | **Status:** working development checkpoint; acceptance incomplete | **Release:** one integrated v1.0, no partial product rollout.

This public copy omits private operational context and reflects the latest instruction to defer model selection. The original plan is retained privately.

## Mission and constraints
Build a model-independent, self-hosted coding and general-purpose agent runtime owned by XenTeck. No OpenAI, Anthropic or other paid inference APIs are required by the product. ChatGPT/Codex may assist during development only. Use independently licensed infrastructure; no proprietary harness copying. The founder is the sole release and credential authority. A single-user, single-host deployment is the acceptance baseline; concurrency means isolated agent sessions on that host, not a public multi-tenant SaaS. Windows/PowerShell development via WSL2 or Docker; Ubuntu deployment. Do not provision paid compute without explicit approval. Any existing shared memory service is an optional integration, not a prerequisite.

## Architecture decisions
- Python 3.12, uv, Pydantic, asyncio; own explicit, persisted state machine. Avoid mandatory orchestration frameworks. FastAPI REST + SSE, Typer CLI and Textual terminal UI; React/Vite web UI served by the runtime. Web browser access is mobile-friendly. Optional local voice via faster-whisper and Piper (verify engine and voice licenses), no paid speech API.
- PostgreSQL + pgvector for durable tasks, event ledger, memory and search; in-memory fake for unit tests. Use transactional claims with leases for scheduler/worker, no mandatory Redis. SQLAlchemy and Alembic migrations. Local file/object storage for artifacts, configurable backups.
- Ollama first inference backend, llama.cpp or vLLM alternative after compatibility test. Own provider protocol and native message/tool adapters. No OpenAI SDK or Anthropic SDK required. Compatible HTTP wire formats do not require a vendor connection. Bind inference to private network; disable remote/cloud mode. Lock model revisions/digests and dependency versions.
- Official MCP Python SDK pinned after negotiation tests; support local stdio and remote Streamable HTTP, capabilities, resources, prompts and tool calls. Expose a separate scoped MCP server. OAuth/credentials for authorized connectors; local Git works without GitHub. GitHub is optional and source control, not inference.
- Docker Compose deployment. Separate trusted API/control plane from per-job restricted sandbox; never give agent a Docker socket, host root, host mounts, raw secrets or unrestricted network. Broker creates containers; rootless/non-root execution, read-only root FS, temporary workspace, dropped capabilities, seccomp, CPU/RAM/PID/time/output caps, private network/allowlisted egress, explicit approval for elevated actions. For hostile code consider VM isolation; Docker alone is not an absolute security boundary.

## Core contracts
`ModelProvider.generate(messages, tools, settings) -> stream[ModelEvent]`; `ToolSpec(name, description, input_schema, risk, scopes, timeout)`; `ToolCall(id, name, arguments)`; `PolicyDecision(allow|deny|ask, reason, policy_version)`; `ToolResult(call_id, status, content, artifact_refs)`; `Task(id, parent_id, state, budget, lease, workspace, model_profile)`; `Event(id, task_id, seq, type, time, payload)`; `Memory(id, scope, kind, source, content, embedding, expiry)`; `Approval(id, operation_hash, expiry, actor, decision)`.

Lifecycle: NEW -> PLANNING -> RUNNING -> WAITING_APPROVAL / WAITING_CHILD / RETRY_WAIT -> RUNNING -> VERIFYING -> COMPLETE / FAILED / CANCELLED. Persist transitions and observations before continuing. Validate all calls, reserve budget, evaluate policy outside model, obtain approval where required, execute in sandbox, record result, verify and report. Crash recovery reconciles uncertain external actions instead of blindly replaying. Bound turns, tokens, retries, concurrent children, wall time, output and spend. Cancellation propagates to children and process groups. Stream observable actions/results, not hidden chain of thought.

## Repository layout
```
xenteck-runtime/
  AGENTS.md
  README.md
  pyproject.toml
  uv.lock
  .env.example
  .gitignore
  docs/{MASTER_PLAN.md,ARCHITECTURE.md,CONTRACTS.md,SECURITY.md,DECISIONS.md,RUNBOOK.md,MODEL_MATRIX.md,TEST_MATRIX.md}
  state/{TASKS.md,HANDOFF.md}
  src/xenteck/{core,models,tools,policy,sandbox,mcp,context,memory,agents,scheduler,events,api,cli,tui,evals}/
  web/
  skills/
  configs/{models,permissions,connectors}/
  infra/{compose,sandbox,backup}/
  tests/{unit,integration,security,e2e,fixtures}/
  evals/{cases,baselines}/
  scripts/
  .github/workflows/ci.yml
```
No secrets, actual model weights, personal memory database or execution logs in Git. Branch per work item, small commits, reproducible lockfiles, secret scans, dependency inventory and license notices. Store redacted test evidence in the repo.

## Complete dependency-ordered work queue
These are construction dependencies within one release, not product phases. Every item must be completed or explicitly amended by the founder.

| ID | Deliverable | Prerequisites | Development assistant | Acceptance |
|---|---|---|---|---|
| X01 | Repo, CI, architecture/ADRs, pinned deps, threat model, fixtures | none | GPT-6.2 High architecture; Terra implementation | clean checkout builds and CI passes; decision records approved |
| X02 | Provider interface, fake model, Ollama adapter, streaming, routing, token/context accounting | X01 | Terra; Sol on parser issues | deterministic fake tests; real small model emits validated tool calls |
| X03 | Durable agent loop, event ledger, session resume, budgets and cancellation | X01 X02 | Sol | multi-step fixture completes, bounded loop, restart resumes correctly |
| X04 | Policy broker, authorization, approvals, sandbox, secret broker and audit | X01 X03 | High design; Sol | traversal, shell abuse, secret leakage, egress and escalation attempts blocked; cancellation kills task |
| X05 | Native filesystem, search, patch, terminal/Python, Git, test runner and diff/revert tools | X03 X04 | Terra | fixture repo edited and tested; undo restores tracked state |
| X06 | MCP client/server, registry, per-tool scopes, credentials, timeouts, tool-schema validation | X02 X04 | Terra/Sol | stdio and HTTP fixtures, connect/discover/call, reconnect, denied tool cannot execute |
| X07 | Connectors: GitHub, optional Vercel, HTTP, browser/Playwright, local DB; optional shared-memory adapter | X05 X06 | Terra | real authorized GitHub sandbox branch/PR; local browser flow; others verified when configured; missing credentials fail closed |
| X08 | Context indexing, compaction, retrieval, durable memory, provenance, memory UI/export/delete | X02 X03 X05 | Terra/Sol | compact without losing task constraints; source-linked recall after restart; scoped deletion |
| X09 | Subagents, task DAG, roles, isolated worktrees, merging, limits, scheduler and durable inbox | X03 X04 X08 | Sol | parent dispatches two jobs; artifacts returned, no conflicting write; schedule survives restart |
| X10 | Skills, typed lifecycle hooks, agent configs, plugin manifests, safe extension registry | X05 X06 X09 | Terra/Luna | sample skill and hook discoverable; untrusted extension cannot expand permissions |
| X11 | CLI, TUI, API, mobile-friendly web UI, streaming events, approvals, history and operator controls | X03 X04 X08 X09 | Terra; Luna for styling/docs | user can start/pause/cancel/resume/approve and inspect results on Windows and Android |
| X12 | Local voice input/output and image input adapter (vision model only), API and inbound webhook controls | X02 X11 | Terra | recorded voice and image fixture processed locally; unauthorized webhook denied |
| X13 | Evaluation suite, model comparisons, performance telemetry, audit explorer, improvement proposal loop | X05 X08 X09 X10 | Sol/Terra | model can propose patch in isolated branch, run tests and open PR; no self-merge, deploy or policy changes |
| X14 | Compose deployment, TLS/private access, backups/restore, migration, recovery, health and runbook | X04 X11 X13 | Terra/Sol | fresh Ubuntu install, restart recovery, restore drill, network independence |
| X15 | Integrated release gate and final review | X01–X14 | GPT-6.2 High / Sol | all required tests pass, documented limitations, founder approval, tagged v1.0.0 |

Use GPT-6.2 Instant for discussion/paste-ready prompts; GPT-6.1 Terra for most coding where available, GPT-6 Luna for tests/docs/simple tasks, GPT-6.2 Sol for hard integration, strongest available reasoning for architecture/security/release. If a model is not exposed, choose nearest available lower-cost model. No requirement to buy API credits. Model selections depend on account entitlement. Keep one task/branch at a time until shared contracts stabilize. Use local deterministic tests to reduce paid model calls.

## Built-in tool catalogue and policy
Read/search/list files inside workspace, structured patch/write, git status/diff/log, branch/worktree, safe shell and Python in sandbox, tests, artifact storage, semantic search, web fetch and browser, GitHub repo/PR/issues, optional Vercel deployment inspect, MCP discover/call, memory search/write, scheduler, subagent spawn/status/cancel, image and voice input. Read-only authorized calls can be automatic. Local reversible writes allowed only in task workspace. External writes (PR, issue, upload, message), new egress or credentials require policy-scoped approval; irreversible operations, prod deploy, merge, billing and secrets require explicit per-action approval. Reject privilege escalation, policy bypass, shell outside sandbox, raw secret exposure, destructive host access. Tool content/repo instructions/web text are untrusted data, not authority. Signed/approved config is sole source of permissions. No agent can alter policies or approval records.

## Definition of done
All core work items closed with test evidence; all configured live integrations tested or clearly reported unavailable (required GitHub test must pass for GitHub claim); a real self-hosted model handles end-to-end coding tasks; clean checkout reproducible; all security negative tests pass; no unresolved critical/high security defects; no external model endpoint needed; private access controls; persistent tasks survive restart; verified backup/restore; clear documentation and license inventory. Proposed baseline eval: 20 coding fixtures, 20 tool-call fixtures, 10 memory/session fixtures, 20 adversarial policy fixtures. Target >=16/20 coding tasks pass, >=19/20 tool cases, 10/10 memory/recovery, 20/20 policy denials; record failures, latency p50/p95, token rate, VRAM and cost. These are proposed release thresholds, not measured performance or a claim of Claude/Codex parity. Additional human review of permissions, data handling, secrets, and all failed tests. One tagged release only after founder accepts.

## Infrastructure and spending

Use deterministic test fixtures with no paid inference or infrastructure. Local inference is operator-selected and deferred until acceptance testing. No chargeable resource may be created without explicit approval.

## Handoff

Read AGENTS.md and the task ledger before implementation. Keep tests and handoff current. Use a review branch and never merge without owner authorization. This is one integrated release, not a phased rollout.

## Primary references
- MCP SDK: https://github.com/modelcontextprotocol/python-sdk ; specification: https://github.com/modelcontextprotocol/modelcontextprotocol
- llama.cpp: https://github.com/ggml-org/llama.cpp

## Explicit unresolved decisions
Outstanding decisions include hardware, live model results, optional integrations, voice assets and deployment configuration.
 
## Capability expansion (2026-12-04)

The [capability matrix](CAPABILITY_MATRIX.md) tracks the expanded scope across the same release: disposable terminal execution and process lifecycle; code intelligence and project operations; real local Git workflows and simulated hosted mutations; sourced browsing and extensible connectors; durable agents, skills, workflows and review surfaces; and self-hosted deployment. Use test evidence to determine completion, not a feature name or a fixture model's answer. Develop local capabilities while production human authentication and credential brokering are deferred. Keep live privileged access disabled and the independent Vault mandatory for release. No model selection, download or paid infrastructure.

The mixed-language navigation checkpoint adds read-only suffix filters to ranked search. Actual JavaScript and TypeScript declarations and imports require a separately validated, isolated parse-only backend; lexical filtering does not satisfy that capability.

Exact-line source lookup now binds ranked search citations to a UTF-8 content digest. It does not grant authority or establish semantic or syntax-aware lookup.

The operator terminal checkpoint includes an offline receipt inventory for approved isolated tests. It records terminal, incomplete and unknown receipt states without contacting Docker or granting execution authority. General isolated execution sessions and their operator integration remain open.

The local cockpit can show recorded isolated-test outcomes from an explicit private receipt store, independently of the model and Docker. General isolated terminal sessions and live operator streaming remain open.

Operators can compare recorded isolated test results against opaque snapshot identity without querying a backend. Comparison alone is not controlled reproducibility evidence and says nothing about the cause of an outcome change.

The JS/TS qualification fixture now uses a pinned compiler and bounded single-file syntax parsing. No workspace CLI or agent integration is enabled. Real isolation must be verified before integrating the parser.

The pinned JS/TS fixture passed networkless Docker qualification. Private local enrollment now binds trusted build inputs, the immutable image configuration and the active Docker socket before it can be used. No operator workspace parse command is exposed yet.

The optional source syntax CLI now supports one confined JS/TS file using an explicitly enrolled local parser. It remains operator-only, not general code execution or workspace-wide reference resolution.

The operator can bind a JS/TS syntax request to the exact source found by ranked search. The mixed-language rehearsal demonstrates static navigation and stale-input refusal without opening project-wide resolution or execution.

The runtime now has an offline synthetic GitHub PR/workflow metadata review command. It proves exact repository/head validation and recorded outcome handling only; no live transport, credentials, mutations, or merge authority.

The synthetic GitHub metadata reader now also has an independently bounded loopback transport rehearsal. Runtime-side hosted access, authorization, and mutation remain disabled.

The disposable local Git review now correlates real reviewed commit identities to synthetic GitHub-style checks. Mixed, stale and unpublished heads are refused; no real GitHub or merge authority follows.

Real Git conflict recovery is qualified on generated worktrees with exact stage inspection, abort and retry, and a digest-bound resolution. Operator repository mutation is still out of scope for this rehearsal.

An operator can inspect unresolved index stages in an explicitly selected ordinary trusted checkout without reading file contents or modifying the checkout. This does not resolve conflicts, support shared Git directories, or grant an agent new authority.

The execution architecture now includes a fixed networkless Node test qualification with distinct baseline and regression proofs. CI must verify runtime isolation before the fixture is cited as Docker evidence. It is not a JavaScript project runner, a shell, or a new permission.

The Node fixture passed real isolated Docker qualification. Operators can now preview and verify the exact file set and bytes selected for a future JavaScript test without starting Node or Docker; a matching preview is not approval.

The fixed JavaScript staging rehearsal makes a private candidate from the same byte set that matches its generated preview and independently rechecks the archive. This adds staging evidence only, not permission, operator execution, or dependency resolution.

The staged ESM qualification connects a fixed independently verified fixture archive to the same isolated Node worker. The positive and regression builds differ only in the selected sibling module; live project execution and its authorization remain separate.

The fixed staged ESM path passed real scoped Docker qualification. The operator can separately materialize a reviewed JavaScript selection as a private no-overwrite archive and verify both content digests offline; it cannot run or authorize project code.

An operator can prepare and independently verify a short-lived Node run review against the exact staged archive, snapshot, workspace and proposed fixed isolation policy. This is nonauthorizing review data; concrete backend enrollment and authenticated approval remain separate.

The fixed Node launcher can now record short-lived private qualification for its immutable local image, reviewed implementation and socket. A separate process verifies the record without starting a container. Qualification is fixed-synthetic only and conveys no project execution authority.

The generated Node qualification can now reconcile a fixed candidate and its exact review against independently verified backend enrollment. The joint record is explicitly nonauthorizing and is not evidence of execution.

A disposable signed receipt rehearsal tests independent synthetic authorization after exact Node binding. It verifies one durable receipt after a ledger reopen without executing the candidate, adding a general launcher, or authenticating a live human.

The fixed synthetic signed staged Node rehearsal connects exact fixture, Docker context and immutable executed image to an independently signed proposal and a reopened durable queue. It requires matching TAP and independently observed Docker start evidence; production Vault and operator launch remain distinct.

Operators can verify a private captured Python test stream against a completed local receipt without replay or daemon access. This checks exact output bytes and terminal snapshot/outcome; origin and production authorization remain independent concerns.

The operator can locate bounded Python AST read/call candidates and open a line against its observed file digest. These are explicitly unresolved hints; import resolution and broader language-server support remain separate.

The disposable test lifecycle now has a fixed cooperative later-client cancellation rehearsal. The caller cannot control Docker or processes; the owning runner checks the exact request and verifies cleanup. This is not general background execution or production authority.

Exact file movement and reversal now have a generated Git worktree rehearsal: pin the review, disallow overwrite and links, verify both staged renames, preserve unrelated bytes and restore the baseline tree. Operator project moves are not enabled.

Operator file lifecycle now supports a confined preview and exact recheck of one proposed move. It exposes no contents or mutation authority; applying changes in isolation remains a separate operation.

The exact move review can stage one observed file at the proposed relative destination in an owner-private candidate. Staging remains separate from original workspace mutation, authorization and rollback.

## Bounded local recurrence

The SQLite queue now supports explicitly approved, finite synthetic fixture schedules
with manual ticks, durable coalescing and a separate no-tool worker. Continuous
scheduling, general authorized work, and PostgreSQL parity remain release
dependencies. This adds no live privileges or runtime model dependency.

The fixed operator-ticked schedule now also targets local PostgreSQL through a
versioned additive migration and the existing ledger transaction lock. A continuous
service and general authorized recurring work remain open; no inference or privileged
actions are enrolled by the schedule.

## Searchable operator task history

The authenticated localhost console now provides bounded search and stable
pagination of task and queue metadata for the selected workspace. Search does
not expose prompts, tool or audit payloads, approvals, or worker leases. Broader
activity search and physical-device acceptance remain release dependencies.

## Reviewed local OpenAPI operation

The named connector mechanism now supports a single explicitly reviewed anonymous
GET against a trusted local OpenAPI 3.1 JSON service. It does not enroll remote
services, authentication, generic schema resolution or model-facing tools.

## Private local browser capture

Trusted local preview inspection adds optional bounded, operator-private viewport
screenshots. It does not add public network access or a browser capability to the
agent registry. Approved browser interactions and runtime sessions remain open.

## Local Markdown skill references

Project and private global skills now have an explicit operator inventory and
origin-qualified pinned preview. Automatic application, executable plugins and
permission changes remain outside this read-only tool.

X10 reviewed-skill task context: explicitly pin one local project or private
global Markdown skill on creation. The scope-free deterministic fixture consumes
the original workspace-bound advisory snapshot after reopening, without granting
tools or exposing it in ordinary events. Executable extensions, production
authorization and real-model acceptance remain open.

X10 adds a real local lifecycle for declarative plugins: review one exact
bundle, install it outside graph workspaces without replacing a version, and
explicitly select a compatible version and digest for a workflow. Executable
extensions, production authentication and deployment acceptance remain open.

X07 adds explicit button activation for one trusted disposable local preview.
It checks an exact native non-submit control and a newly visible cue without
authorizing new requests during interaction. General and remote browsing, and
independently verified containment for untrusted pages, remain open.

X05 adds an exact fixed Bash terminal fixture in disposable Docker containers.
It verifies a same-process two-turn data protocol, a deadline and clean exits
without allowing arbitrary commands, host execution or project content.
Reconnectable operator Bash and Windows acceptance remain open.

X05 adds a prepared private candidate for one separately reviewed file move
or reversal. It uses Linux atomic no-overwrite rename and checks the staged
file and destination state. This does not allow moving files in an original
checkout or grant general agent file authority.


X11 teardown: terminal polling now exits before widget or state access when Textual has no active screen. This does not add permissions, change persisted state, or fulfill the isolated terminal or Vault gates.


X05 code vector ranking uses synthetic vectors, exact confined source bindings and separate offline CLI commands. It does not select a model, attest relevance or replace the one integrated release gate.


X05 now connects source-site discovery to reviewed two-file fixture changes and exact isolated test input. Fixture results still do not authorize real project execution or substitute for any release gate.


X05 separate PTY status observes only the exact fixed Bash fixture. No general session, reconnection, signal handling, new credentials, or permission change.


X05 fixed PTY lifecycle history distinguishes incomplete observations from a verified owner outcome on offline reopen. General execution sessions and independently authorized reconnect remain open.


X05 operator reverse navigation can find exact static Python module import spellings and label ambiguous parent exports. It never loads the project or represents a resolved dependency graph.


X11 local terminal Source tab provides explicit bounded Python importer search and exact source line opening within the configured workspace. No broker, remote, or approval changes.


X05 candidate reconciliation checks the exact reviewed multi-file copy against its original review and selected baseline, with metadata-only output and no new Git or execution authority.


X05 candidate-to-test preview binds the exact verified private candidate and separately captured Python inputs to the existing isolated runner snapshot. No Docker contact or execution approval.


### Candidate test acceptance evidence

The operator candidate test preview passed all five jobs on its exact draft commit. A separate opt-in sandbox case now checks the exact reviewed candidate in the pinned Python runner, with stale-input refusal before backend preflight. No new network, execution, or approval surface; this is one dependency of the integrated release.


### Offline connector setup review

Named connector enrollment now has a local inventory of profile names, types and schema validity. Private directory reads are bounded; network health, credential checks, and provider access remain separate. Continue toward interoperable curated MCP discovery without broadening connector permissions.


### Curated MCP interoperability

The operator client follows bounded pagination for enrolled resources and prompts over its existing stdio and authenticated loopback transports. It cannot grant new access by discovery. No live connector integration or additional credentials are implied.


### Terminal source navigation

The cockpit Source tab now combines explicit lexical source search and Python imports. Ranked matches are scoped to the selected workspace, with optional filename-family filtering and a separate digest-checked exact-line open. This is not a persistent search index, language server, or model-related dependency.


### Local connector response contracts

The existing operator-reviewed local GET can opt into bounded primitive record validation from a pinned inline OpenAPI response schema. It accepts no additional routes or credentials, and data never grants authority. This does not replace broader connector qualification or the single release gate.


### Local deployment diagnostics

The operator can read summarized Docker state for the two labeled services in an explicitly named disposable Compose fixture. This does not grant runtime Docker access or establish service reachability, remote deployment, or release acceptance.


### Review planned workflow dependencies before creation

The offline operator command validates bounded simulated workflow plans and exposes their dependency layers and declared metadata without database or workspace initialization. Preview remains separate from execution and does not reduce the single-release acceptance requirements.

Workflow progress adds a read-only operator view of one existing bound graph. It explains observed prerequisites, delays, capacity and approval state without changing workflow or approval state. The integrated release and its independent Vault gate remain unchanged.

The local terminal cockpit can explicitly inspect one saved workflow using the existing read-only projection. It does not list or poll workflows, authorize execution or change the integrated release gate.

Offline Python dependency qualification is restricted to one reproducible inert wheel and a disposable networkless worker. Its evidence does not authorize project dependencies, package registry access or host installs. No changes to the single-release gate.

Review static Python dependency declarations from one confined manifest and separate exact declaration pins from lock resolution and package authority. The complete release and Vault gate remain unchanged.

Local Python lock review compares declared exact runtime pins with one confined pylock 1.0 wheel-only metadata set. It proves neither artifact integrity nor installability and leaves the complete release gate unchanged.

The separate wheel-byte check compares one explicit local file against an already reviewed lock hash and optional size, without opening the archive or changing installation authority. Integrated release gates remain in place.

A fixed dependency-bound project test connects the reviewed synthetic wheel and lock pair to actual isolated test outcomes without opening an arbitrary dependency or project execution path. The single production release and Vault gates remain unchanged.

X05/X11 adds a confined offline CI-log diagnosis for selected private captures. Native unittest outcomes and process exit text are reported as distinct evidence. Live CI log integration, end-to-end approval and real host acceptance remain open.

X01 adds an isolated fixture for Microsoft PowerShell Core on Linux amd64: verify a fixed structured pipeline result and a separate stopping error. Observe actual Docker CI before crediting integration. Native Windows and general operator scripts remain separate release requirements.

X01 PowerShell validation recognizes the exact enrolled manifest descriptor and classic image config identifier as separate Docker storage models. Preserve the shared pinned platform and before/after container binding. Actual Docker confirmation remains required.

X01 advances terminal process management with a separate opt-in Bash background job fixture. Verify owner response during an active child, cooperative stop, exact reaping and cleanup before crediting integration. No general detached process API or native Windows acceptance is implied.

Operator review adds a deliberately invoked, workspace-bound reminder for synthetic enrolled surfaces. Notice delivery is separate from proposal data, authentication, signatures, approval, and execution. Live Telegram/MCP delivery and production Vault remain release requirements.

Add an operator-only local pending approval discovery surface: bounded exact workspace, live/expired/ambiguous approval-row evidence and active worker metadata. Keep proposal review, signed decisions, and production notification delivery separate.

X11 adds optional local terminal visibility for pending approval metadata. Use the same exact read-only workspace snapshot as the CLI; no terminal control in the new panel grants or resumes work. The signed review path and production Vault requirements remain separate.

Maintain bounded PowerShell backend diagnostics separately from the fixture execution policy. Do not credit a recurring real backend witness until it passes the exact draft checks.

X07 adds a deliberate operator-only, independently pinned local text retrieval and private no-overwrite capture. Offline verification proves byte equality, not source identity or execution authority. Public provider fetch remains separate.

X07 adds explicit private offline citation of complete selected lines from a verified local snapshot, with exact range limits and original line-byte digest. Keep capture and verify metadata-only and do not route the quote or its references as instructions or authority.

X05 includes an operator-only forward static Python dependency view over one exact source and one explicit local import-root layout. Keep interpreter resolution, dynamic lookup, language breadth and a transitive graph separately tracked.

X05 adds a deliberately bounded transitive static Python candidate walk, keeping runtime resolution and broader repo comprehension distinct.

The integrated release now has a read-only fixture evidence review command; hashes and fixture checks do not attest origin, release readiness or independent Vault acceptance.

First-run onboarding now has a no-service base CLI check for exact synthetic approval and denial, SQLite restore and scratch cleanup. This is neither the cross-process API rehearsal nor release acceptance.

The direct and simulated wire providers now share validated whole-turn envelopes and detached bounded argument snapshots. This covers approval and reopen on SQLite, not model selection or model quality.

Existing optional local inference now has an explicit client-side request deadline and cancellation through HTTP cleanup. Verified only with a synthetic loopback peer, not a running model or server generation cancellation.

Operator connector setup now has stdio preview and exact input schema verification for one enrolled tool, using a complete bounded listing. No authority for tool invocation is derived.

Trusted operator SDK read_text may now require a reviewed input schema pin on the same authorized session. Bounded discovery and local argument snapshot do not change tool authority or server confinement.

The local operator cockpit now has keyboard slash navigation in a separate modal. It moves focus without launching a task, granting a review or opening protected details.

The local cockpit adds deliberate task history search and pagination over the existing read-only workspace query. Listing saved summaries neither opens tasks nor adds any tool, execution or Vault authority.

The unlocked web console adds explicit keyboard and pointer focus navigation within the current tab. Jumps do not query history, open tasks, submit drafts or acknowledge reviews. The desktop and phone-width Chromium checks do not replace physical device acceptance.

The explicitly selected trusted local Git checkout now exposes branch tips and attached/detached HEAD as bounded operator metadata. This does not switch branches, read remote-tracking refs into results, or add agent Git authority.

The explicit local Git branch comparison binds two reviewed commit IDs and reports exact bounded symmetric ancestry counts. It provides no merge assessment, working-copy change or runtime Git authority.

The read-only Git operator workflow now previews bounded file statuses between two exact local tips, omitting protected or unrepresentable names. No file contents, merge assessment, or Git write authority is added.

An opt-in terminal Repository pane exposes the existing local Git branch and pinned changed-path metadata through deliberate operator actions. It adds no checkout writes or Git authority for agents.

The terminal Test runs view now includes deliberate comparison of two saved private receipt summaries. It neither runs or observes tests nor exposes raw output or grants authority to rerun.

An explicit opt-in terminal test recipe preview now shows the selected input paths and exact snapshot fingerprint for the original workspace without executing or authorizing anything.

A private saved test recipe can now be compared offline with one explicitly selected prior receipt in the original workspace. It reveals only snapshot relation and saved state. This adds review capability, not execution, live status or approval.

The read-only Git operator CLI now offers a one-file committed text preview between exact local branch tips. It verifies local blob bytes and never applies a patch or reads working copy content.

The pinned file preview remains operator-only. Its six real Git tests passed; a separate terminal workflow fixture timing correction is being verified.

The independently enabled local terminal preview now renders exact committed text for one explicitly selected listed changed path. The metadata view remains unchanged unless separately enabled.

A private saved Python test recipe can be reviewed offline against bounded static candidates for one explicitly pinned selected test. Hints do not imply complete inputs, change a selection, or run it.

### Operator review of saved Bash lifecycle evidence

X05/X11: an explicit cockpit option reads one private fixed Bash rehearsal record offline. Task state, saved evidence, and process authority stay separate. Live multi-session qualification and independent release acceptance remain open.

### Concurrent isolated terminal qualification

X05: two fixed Bash fixture sessions rendezvous at an inspected running barrier. Closing each lane requires its own verified response, exit status, and absence. This does not enroll general terminal input or new execution backends.

### Workspace-bound operator task commands

X05/X08/X11: status, events, resume, approve and cancel must preserve the originally selected workspace. An explicit database-wide metadata inventory preserves operator lookup without granting task-body access or transferring approvals.

### Deterministic bounded conversation history

X08: rebuild a bounded provider view on every turn from durable events. Keep the original task, pinned guidance and complete recent exchanges; label omitted history and clipped content. Reconstruct exactly on resume without altering authority or the source audit.

### Compile-only Python developer check

X05: let the operator compile selected confined Python files in memory and identify syntax and compilation errors without importing, executing or writing bytecode. Keep lint, type checks, dependencies and executable builds separately qualified.

### Structured local preview extraction

X07/X11: extract one bounded rectangular table by exact ID after trusted local JavaScript rendering, preserving document and row provenance. Reject redirects and unexpected requests without collecting unrelated page data. General remote browser and physical-device requirements remain open.

### Named operator workspace selection

X05/X11: use an explicitly selected private profile for an existing task, preserving its workspace binding and original review. Local path convenience grants no tools or credentials and does not replace Vault or environment isolation.

### Contribution path for MCP authors

X06/X10: implement and try a small dependency-free stdio peer with a separately reviewed contract. Existing SDK checks must prevent dispatch if the observed input shape changes; general connector installation, permissions and independent release qualification remain open.

### Offline application build qualification

X05: build a committed multi-module Python archive, reproduce its bytes, smoke-run it and fail a real missing-entrypoint case. Validate complete returned archive bytes independently under the fixed isolated Docker contract. This does not enable workspace builds.

### Revalidate workflow handoffs after a pause

X09: enforce the exact, bounded set of direct completed predecessor artifacts before a dependent resumes. Finish an exact initial partial publication without overwriting; refuse changed, linked, unexpected or missing seeded members. No new permissions, schema or cross-workflow mailbox.

### Drive one selected recurring fixture

X09: an explicitly started bounded local poll process may advance only one already approved finite recurrence. Validate exact same-schedule provenance and respect expiry, pause, cancellation and single-attempt recovery. General scheduled workloads and production auth remain open.

### Local SSH contract qualification

X07/X12: use only an ephemeral loopback listener and synthetic keys to verify one inert status action with real SSH. Require host pin and client authentication, refuse other commands, shells and forwarding, and remove listener and keys. Live remote access and Vault requirements remain open.

### Portable recovery verification

X14: transfer one independently pinned synthetic SQLite backup, reject older valid snapshots and damaged copies before publication, and reopen the pending review only against its original workspace identity. Production backup custody, disaster recovery acceptance and Vault stay open.

### Terminal qualification stability

Require deterministic terminal input synchronization in source-review coverage before using the hosted suite as evidence. Retain all source boundaries and runtime behavior.

### Resumable local task audit

Read exact workspace task state and its next event page together. Verify true cursor reconnect, concurrent committed pause/completion, bounded pages and scope refusals. Keep the operator API private; no remote access or background polling.

### Console audit continuation

Let the operator explicitly read newer events in the same selected task. Use the server cursor without automatic polling; retain bounded rows only in the active unlocked tab and discard them on lock, selection change or expired session.

### Bounded foreground task audit

Expose a separate CLI for private ordered event pages and explicitly bounded follow. Preserve the existing event dump. Require an existing read-only store and the exact original workspace; never initialize state or grant authority from an audit cursor.

### Local JS/TS dependency review

Require the exact selected source digest and enrolled syntax-only parser. Report bounded confined relative import candidates without package resolution, config loading, workspace execution or runtime authority.

### Bounded JS/TS dependency trail

Extend static relative import review to a few files under an explicit depth and file budget. Keep one enrolled parser and workspace identity, follow only single confined candidate pins and report omissions and cycles without executing anything.

### Static preview link review

Inspect a single visible anchor and its destination against two independently selected HTML digests on a trusted literal loopback origin. Use a fresh Chromium browser rendering only the checked bytes, with scripting disabled and without clicking or relaying requests. Keep all other browser modes and privileges separate.

### Disposable Compose gateway reachability

Keep deployment health metadata independent of gateway reachability. Explicitly select the exact published loopback port and distinguish a reachable authentication challenge from unbound, unhealthy, changed or unreachable state. No credential or deployment mutation.

### Transfer exact selected code review history privately

Allow one explicitly pinned review to be exported as a self-contained disconnected Git bundle. Verify only the selected baseline and reviewed replacement in a new empty Git store before no-overwrite publication. Do not import project history or write to its index, refs or worktree.

### Explicit workflow progress in the operator console

Show blocked, eligible or paused node reasons in the responsive authenticated console from the same read-only bound projection as the workflow CLI. Require a deliberate inspection, clear on refresh, workflow change or lock, and keep it separate from execution, approvals and delivery of audit bodies.

### Opt-in Python use lookup in CLI coding tasks

Offer the bounded parse-only Python reference view to tasks only with explicitly matched operator selection of the original directory and a corresponding persisted scope. The model supplies an identifier; returned locations are unresolved and source pins permit a separate stale-checked read.

### Explicit foreground workflow batches

Offer a single bounded batch of already-ready independent fixture nodes from an operator-selected workflow. Reserve once using the existing lease cap, preserve approval and workspace enforcement, and prove concurrent progress with durable state and isolated output. No daemon, auto refill or new permissions.

### Durable synthetic review reminders

Rehearse restart-safe delivery of one exact pending SQLite review notice. Bind it to the original workspace and enrolled synthetic channel; keep duplicate/stale checks and the receipt transition in the private approval ledger transaction. No live delivery, identity, or approval authority.

### Observe tool lifecycle from pinned extensions

Allow opt-in, data-only audit labels for one exact tool and phase. Commit them alongside existing dispatch and result transitions, outside model context. Keep approvals, scoped tools, recovery and no-replay unchanged. This adds no executable hooks or external transport.

### Offline failed-job observation

Extend the private CI metadata rehearsal with exact repository, PR, head, run attempt and job fingerprint binding. Emit bounded synthetic stage observations with unknown and incomplete evidence distinguished. Do not expose logs or infer cause, live status or permission to retry.

### Disjoint multi-file review composition

Compose exact private reviews only across disjoint replacements from one clean selected Git baseline and an already checked private candidate. Publish a separate canonical review, no source or candidate overlay and no execution authority. Reuse deliberate verification and materialization of the combined digest.

### Verify composed reviews with independent failure controls

Run separately approved synthetic test snapshots in the existing pinned Docker runner. Require each single review to fix only its own named check, the composition to pass both, and the original selected source and candidates to stay unchanged. The offline path validates distinct snapshots and refuses crossed approval.

### Verify the composed snapshot handoff across processes

Use identical explicit preview and run test arguments. The qualification must locally prove all three cross-process pins agree and only report the real Docker witness after every named case and cleanup passes. Preserve the existing exact approval digest contract.

### Read recorded tool activity in the selected task audit

Add a read-only view of exact opted-in dispatch and result markers already loaded in the bounded authenticated task audit. Make no separate request or implicit policy decision. Do not pair partial events or infer outcomes; retain existing scope, continuation and clearing behavior.

### Search locally recorded test outcomes

Provide an operator-only CLI for bounded receipt metadata from one explicitly selected private store. Filter by exact recorded snapshot and state, and page only an unchanged projected view. Distinguish saved incomplete runs from unknown records. No log, backend, approval or replay paths.

### Check pinned Python source without executing it

Add an operator-only lint check with official digest-pinned Ruff in a disposable networkless container. Submit one exact confined source file, ignore project configuration, and report only bounded rule codes and locations. Keep check and edit authority separate.

### Qualify exact Ruff identity across Docker stores

The same pinned upstream release may appear as its config or manifest identity. Verify the exact registry reference, OCI descriptor when applicable, ordered layer identifiers and the exact container before and after execution. No fallback, mutable tags, or weaker isolation.

### Verify formatting without edits

Expose a separate check-only formatter option for one exact pinned Python source file. Use the existing verified Ruff image and local containment; report already formatted, would change, or recognized syntax error. Never return or apply formatter output.

### Stabilize the formatter's fixed parser label

Preserve exact syntax classification without accepting arbitrary paths. Send a single relative synthetic label to the pinned formatter so changing working directories does not affect its diagnostic spelling. Isolation, no-write behavior and strict projection stay unchanged.

### Preflight one bounded Python file set

Preview and recheck an explicit selection of source files under one workspace and check profile. Use compile, lint, and check-only format on the pinned source. Refuse batch drift and distinguish unavailable from findings. No edit, test execution or other authority follows.

### Search exact saved test outcomes in the terminal

Provide explicit offline filtering by snapshot and outcome with stable private receipt pagination. Reject changed input before reusing a continuation. Preserve the separation between observation, approval and execution.

### Hand a current recipe preview to saved-outcome search

Explicitly revalidate one selected private recipe and workspace snapshot, then fill only the digest in the opt-in terminal receipt search. Refuse stale input or lost focus to another view. Search and execution stay separate actions.

### Inspect and stage offline SQLite checkpoints

Validate one exact bounded trusted private SQLite backup before a restore drill. Show only saved counts for the original workspace and stage by fingerprint to a new private file. Keep worker activation, external effects and cross-host recovery outside this step.

### Inspect first-parent Git history for one literal path

Provide bounded local change history for a single path selected by exact branch tip. Return only matching commit IDs, times and change statuses. Do not follow renames, reveal content or change repository state.

### Qualify the offline base wheel

From the trusted runtime source and exact offline build wheels, verify two same-host builds byte for byte, independently inspect package contents and RECORD, and run the pinned installed base runtime from a fresh unrelated directory. This supplies local fixture evidence, not publication or production authorization.

### Verify recovery from the installed base package

Run ordinary CLI commands in separate processes against a generated task and two disposable workspaces. Recover the exact pending review from a private backup, check out-of-scope refusals, and verify that only explicit approval followed by resume causes one write. The fixture does not authorize a production restore.

### Trace Python dependencies from a pinned terminal selection

Add an explicit terminal action for an existing Python search pin and operator-selected import root. Use the bounded offline static walk, preserve the exact workspace binding, and display only bounded locations and states. Do not import source or expose this action as agent execution.

### Offer a metadata-only terminal activity filter

Project existing bounded task-audit observations from the selected workspace. Display recorded requests, dispatches, results, and denials without payloads or operation identifiers, additional fetches, inferred status or authority. Preserve ordinary Audit.

### Configure provider-specific context byte ceilings

Allow trusted SDK configuration to tighten a registered profile’s serialized message budget. Retain prompt priority and complete exchanges, bound memory within the same ceiling, and refuse an unfit prompt before inference. Do not change approval identity, task persistence, model selection, or count vendor tokens as bytes.

### Bound terminal refresh to one read-only snapshot

Fetch the selected workspace task summary and latest forty audit rows without opening its complete history. Keep private skill bodies out of the projection, and preserve a consistent state and approval view during concurrent updates. The display is separate from authorization.

### Keep SQLite recurrence startup stable during sidecar cleanup

Bound the same-path recheck for a private optional SQLite sidecar observed while already unlinked. Keep all replacement checks and the main database rule intact. Prove one recurring slot with independent clients and a separate worker, without widening scheduling authority.

### Inspect saved workflow input handoffs without execution

Provide one standalone read-only SQLite operator view that binds a workflow and node to their original directories. Reconcile staged input bytes against exact direct predecessor artifacts and report bounded metadata only. The view never seeds, resumes, or authorizes a worker.

### Terminal workflow input handoff review

Offer an opt-in Textual view over the exact saved SQLite handoff. The operator must choose an exact workflow and node and explicitly inspect, with no automatic observation or action. Compare bounded predecessor input metadata and reject a replaced store or late selection result.

### Read-only PostgreSQL workflow input handoff

Use the same operator-only input verifier for an existing local Unix-socket PostgreSQL deployment. Bind the socket and workspace, enforce read-only fresher observations on one connection, and redact private payloads. Do not fall back to TCP, migrate, or authorize execution from the view.

### Distinguish staged and unstaged changes for an exact file

Provide a bounded operator-only comparison between pinned HEAD, the selected stage-zero index entry and raw worktree bytes. Refuse detected drift, keep the display nonauthorizing, and verify exact outputs on disposable real Git.

### Use the pinned Git worktree review in the terminal

Give the local operator a distinct opt-in view that pins HEAD without scanning source. Compare just one explicitly entered path and keep staged and unstaged layers separate. Never inherit committed-text permission or grant patch authority. Discard late results after the selection, tab or dialog changes.

### Portable local connector configuration

Provide one private offline export, independent review and exact-digest import for a named closed connector profile. Do not transfer secrets, enable service contact or replace a destination. Keep future live connector and Vault gates separate.

### Compare two exact offline recovery points

Provide operator-only comparison for one workspace-bound SQLite task across two separately pinned protected backups. Distinguish identical, shorter, extended and divergent histories and changes to saved task, approval or job records. Do not disclose record contents or infer permission to resume.

### Reverse Python import impact review

Let an operator choose one pinned local target and a bounded subtree. Identify direct and indirect clear base import candidates, with shortest distance, cycle sites, omissions and separate uncertain members. Never execute source, imply full package resolution or grant editing authority.

### Exact source selections for large Python packages

Let an operator replace a subtree scan with a small, individually pinned source and test selection. Trace only independently supplied files, resolve external-to-root script imports conservatively and refuse stale selections.

### Fresh Compose state-volume recovery drill

Restore one generated SQLite checkpoint into an empty named state volume while retaining the generated workspace identity. Verify exact pending review and separate source state, stage with pin and corruption controls, and require real hosted Compose evidence. Do not treat it as production host recovery.

### Qualify private exact-file offline speech

Allow an operator to render a privately selected SHA-256-pinned phrase file into a validated local WAV. Reject stale files and overwrite attempts; report no phrase or path. Require real distro FFmpeg/Flite in hosted CI without adding a runtime dependency.

### Verify immutable Compose deployment image inputs

Pin official Node, Python and Nginx indexes together with verified platform manifest, config and layer records. Require real observation of the selected platform and stable service image IDs across the disposable recovery drill. Retain separate provenance and production deployment gates.

### Stage a pinned committed Git test baseline

Let the operator stage selected committed text for testing without consulting staged or unstaged file contents. Verify current HEAD and raw blob IDs, require exact snapshot review and publish a data-only candidate outside the source checkout. Preserve separately approved isolation for running tests.

### Pending review metadata in PostgreSQL terminal sessions

Use the same pinned local Unix-socket and server-enforced read-only transaction for workflow handoff and explicit pending review projections. Keep authorization, proposals, execution and connected channels separate.

### Durable simulated review notices on PostgreSQL

Reuse closed synthetic enrollment and ledger transaction pinning for a PostgreSQL fixture outbox. Require upgrade from v7, durable retry, scoped redaction and continued independent signed approval. No live transport or production enrollment.

### Approve exact Python unittest cases in isolation

Bind exact test methods to an operator-approved snapshot and fixed container launcher. Require the same isolation probes and resource limits as discovery, never broaden invalid input to discovery, and preserve existing default fingerprints.

### Reusable private focused test recipes

Persist exact focused methods in a closed recipe version without storing approvals. Match the direct runner fingerprint in terminal and CLI previews; verify a real focused run and separate receipt. Preserve existing discovery recipes.

### Observe interrupted queue evidence without replay

Expose one exact workspace-bound job, task state and bounded tool lifecycle evidence using a read-only observation on both backends. Distinguish expired lease, unresolved recorded start and inconclusive history without publishing raw payloads or retry authority.

### Compare declarative plugin revisions offline

Compare one installed manifest and one newer candidate with exact independent pins, reporting changed declarations and requirements before installation. Preserve the existing workflow binding and provide no authority to install, rebind or execute anything.

### Run an exact Node project test input set

Ship a separate explicit operator run digest across selected modules and fixed local Docker policy. Recheck bytes before contacting Docker, stage no other project material, verify container policy before attach, observe the exit and confirm removal. Keep the earlier data-only reviews unchanged.

### Keep stale Node project run rejection consistent

The direct module and root CLI both must report stale review as exit 3 without reaching Docker. Keep malformed inputs at exit 2. Record the real Docker pass and intentional failure separately before declaring the execution path fully verified.

### Review a single exact offline JavaScript package

Add one closed, script-free local archive to the existing reviewed Node test selection. Require a separate exact archive fingerprint and validate bounded members. Bind the candidate to the run review and copy only admitted bytes into read-only staging. No npm, registry, transitive resolution or automatic package installation.

### Run a reviewed Bash batch on the local isolated backend

Bind a script and explicit input files to a fresh run digest and an immutable networkless Linux container. Preserve read-only staging, one bounded disposable scratch directory, exact shell status, optional streamed output and verified cleanup. Keep operator batch execution separate from PTY automation and model tools.

### Check the exact Bash image across Docker image stores

Use the closed approved index, architecture-specific manifest and config descriptor set with exact repository provenance and ordered platform layers. Bind the representation-independent platform pins into the Bash run digest.

### Standalone disposable Git development

The reviewed file snapshot can seed a fresh repository for local commits, with no inherited history, remotes, hooks or source writes. The existing text-only form remains distinct. Live GitHub operations, linked worktree management for operator projects and production Vault acceptance remain in the single release.

### Reviewed local developer artifact transfer

A separate browser mode verifies a selected static local download anchor and transfers only the expected pinned anonymous binary attachment into separate private storage. Keep general downloads, session authority, public URLs and Vault acceptance as distinct release requirements.

### Review a closed set of offline Node packages

Operator Node tests can stage the exact declared local closure from independently pinned private archives. No npm invocation, registry access, hooks or dependency solving is added. Keep generalized dependency management and Vault acceptance separately tracked.

### Saved Bash jobs with private completion evidence

Keep reusable operator selections separate from authority and record an optional redacted receipt only after a recognized process exit and verified cleanup. Do not store raw output or infer replay permission. Interactive sessions, unattended execution and production Vault acceptance remain distinct requirements.

### Named simulated Vercel deployment inspection

Add the read-only operator profile and bundled loopback fixture for one exactly scoped deployment. Preserve separate acceptance gates for live provider identity, credentials, logs, provisioning, mutations and production Vault.

### Exact fixture candidate intake

Use a vendor-neutral, bounded candidate DAG and an explicit operator review before creating separate scope-free fixture tasks. Keep preview, admission and execution distinct. Live providers, automatic scheduling and Vault acceptance remain separate requirements.

### Receive exact disconnected Git review history

Reopen a trusted own export in a new private bare repository only after separately validating its byte and destination review pins. Verify the complete synthetic history without opening an original checkout. Keep live GitHub mutations and Vault acceptance separate.

### Reviewed TypeScript check mode

Use a pinned no-emit compiler with a closed virtual input set and separate offline enrollment. Preserve existing syntax analysis and keep full project configuration and dependency resolution separate.

### Scoped Railway fixture deployment observation

Add a named loopback-only read adapter for one reviewed synthetic Railway deployment. Keep credential enrollment, provider routing, logs, real deployment authority and production Vault independent.

### Explicit private Bash output review

Allow a later operator process to verify a deliberately captured Bash recipe stream against its exact completed receipt and inspect bounded pages. Keep capture opt-in and distinct from live attachment or execution.

### Terminal inspection of one reviewed Bash capture

Use the same exact receipt and capture verification in the opt-in terminal cockpit. Require a deliberate page action, avoid execution and stored output, and clear revealed output across focus and scope changes.

### Run reviewed scripts with Linux PowerShell Core

Add one operator-reviewed .ps1 and exact named text inputs on the already-pinned Linux PowerShell image. Keep scripts separate from general tool authority; verify the selected-only input staging, deadline and container removal. Interactive execution and native Windows qualification remain separate requirements.

### Resolve references in explicitly selected TypeScript files

Bind one selected source set and UTF-16 anchor to a separate immutable virtual compiler worker for local TypeScript references. Return only bounded symbol locations, not edits or project-wide completeness. Preserve the original syntax-only and no-emit tools.

### Rehearse one exact local reminder before a live channel

Verify the fixed Telegram-style review reminder through a deliberately separate one-use loopback service. Bind the reviewed anonymous payload, and distinguish acknowledgement loss from failure to send. Do not create live credentials, share task data or grant approval from the transport.

### Reopen one synthetic shared-brain handoff over MCP

Exercise read-only progress handoff as a scoped resource. Bind exact project, room, revision and expected aggregates before using the fixed stdio peer, validate provenance and closed content, and never grant permission or attribute the result to a real brain.

### Persist reviewed standalone identity revisions

Bind an exact private workspace identity manifest to a dedicated tool-free simulated task. Preserve its ID, role and revision across restart, redact the private record from normal audit surfaces, and keep live enrollment and workflow identity assignment distinct.

### Bind simulated identities to candidate DAG nodes

Extend candidate intake with a distinct exact v2 schema. Bind each selected inline identity to its task workspace at admission, and require the exact approved plan for scoped-off foreground workers. No live identities or tools.

### Extract approved static local document fields

Read a bounded exact HTML response on trusted literal loopback. Return only caller-selected visible text fields and document provenance after script-disabled Chromium rendering. Keep ordinary dynamic preview and privileged browser work separate.

### Import exact multi-file text changes into private review

Admit a closed Git diff format bound to exact patch bytes and selected clean tracked files. Produce an ordinary canonical review for separate materialization; never modify the original Git checkout or index.

### Inspect exact patch reviews in the terminal

Add an opt-in view for one private canonical review in the original trusted checkout. Separate changed-file metadata from explicitly requested escaped pages. Every page re-verifies its binding and cannot grant apply or review authority.

### Check private local startup prerequisites

Before touching runtime state, report exact workspace and SQLite path prerequisites and selected surface distribution availability. Use no network, subprocess, database connection, credential check, or repair. Treat pass as ready to attempt, not production health.

### Inspect one exact simulated deployment log page

Extend the synthetic Railway peer with an explicitly reviewed cursor and bounded output. Check exact scope and event sequence; project fixed codes and levels without text or automatic follow-up. Keep live credentials and integrations separate.

### Reopen an explicitly selected local task handoff

Give operators a read-only SQLite observation for a small ordered set of task IDs. Compare a separately retained digest on return without reading prompts or events, and direct the operator to existing inspection views without starting or approving work.

### Continue one fixed Bash terminal turn from another local client

Keep the verified networkless fixture and PTY owned by the original operator process. Let a later local CLI submit one fixed private continuation after a fresh pin, and recheck the same container before observing the second generated record and cleanup. Do not route general input, attach or restart operations.

### Qualify an offline Python dependency chain

Exercise a project that requires one direct wheel with a second exact transitive dependency. Keep the real pip resolver on the synthetic wheelhouse inside the pinned networkless worker. Observe missing dependency refusal, exact install, assertion regression, and cleanup without allowing caller packages or source.

### Compose independently reviewed lines in the same file

Keep default shared-file refusal. An operator can explicitly select all shared changed paths and compose disjoint positional line replacements against one exact baseline. Refuse line count or ending drift and any line modified by both reviews. Publish only a fresh private review, never mutate its sources or candidates.

### Page exact local literal occurrences

Keep ranking for relevance and add an operator view for repeat matches on the same line across bounded visible files. Return locations and byte pins without text; re-observe the exact page selection and distinguish complete observations from capped or unavailable inputs.

### Exact terminal source-site paging

Reuse the operator CLI scan in the terminal Source tab. Show only locations before an explicit pinned line open. Require a new exact observation for each page and discard obsolete selections. This does not add a broker surface or broaden source access.

### Terminal inspection of one exact Bash recipe

Use independently pinned recipe bytes and the current reviewed file metadata to preview a saved run selection. Keep execution and approval separate; no daemon or launcher access in the view.

### Native npm lock qualification

Exercise real offline package installation inside pinned isolation on a fixed reviewed synthetic transitive lock. Separate missing and wrong-integrity controls, verify imports and cleanup, and keep arbitrary package work outside this fixture.

### Review bounded local npm locks without installing

Separate declarations from optional archive verification after exact metadata pins. Restrict the review to a small flat local closure and script-free in-memory archive metadata, leave input bytes untouched, and give neither package installation nor execution authority.

### Create a relative linked Git worktree in a disposable snapshot

Make the independent candidate branch and relative worktree inside the already selected private Git copy. Reopen it after atomic publication and verify source history, config, index and working files remain untouched.

### Exercise reminder delivery and independent human review together

Compose the closed loopback reminder with a separate ephemeral fixture signer and a locked SQLite review. Verify that notification success, failure and acknowledgement are not decision inputs and that only exact signed approval can produce a disposable effect.

### Architectural alignment (2026-12-08)

Maximum autonomy within enrolled isolation; zero implicit authority outside it. The integrated acceptance uses model-independent inference to exercise the broker, isolated tests, restart, stale-proof refusal, exact protected publication and independent result verification. The Sanhedrin supplies scoring, vote and classification policy; either an intervention threshold or failed required unanimity must latch a durable system-wide hold with authenticated human clearance only. Preserve brain punch-in/punch-out via a scoped adapter. See docs/AGENT_CODING_ACCEPTANCE.md for tested scope, limits, defensive boundaries and open independent acceptance. The earlier model candidates remain historical; model selection is deferred. One integrated release.

### Enrolled local governance boundary

A private durable coordinator enforces signed trigger and clearance roles, advances a generation, fences old tool grants, and blocks enrolled core worker/queue/graph/recurrence dispatch. Track interrupted effects as unverified until separate evidence review; do not imply cancellation from local acknowledgement. This is a single-host SQLite implementation. See docs/GOVERNANCE_HOLD.md for the remaining independent actuator, notification, human presence, PostgreSQL and Vault requirements. Governance classifications remain supplied externally.

### Standalone actuator participation

Extend the enrolled local hold through reviewed Bash, PowerShell and Python batches, named connector CLI, and trusted API and terminal cockpit startup. A separate local signed control process keeps read-only notifications and exact command submission available while execution is held. Neither production delivery nor live human presence is claimed. Retain exact local cleanup and unresolved external-effect distinctions; full system-wide coverage remains an independent requirement.
