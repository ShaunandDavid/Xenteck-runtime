# XenTeck capability comparison

Evidence baseline: 2026-12-04 for the table below, with the open seat, its two rooms, the hold and the record summarized as of 2026-12-17 in the next section. Competitor columns describe documented capabilities, not our own tests, feature parity, or a claim that all surfaces have the same features. “Not established” means we did not establish the equivalent from the cited source. Our labels apply only to the named behavior, not the entire row's goal.

- **Missing:** the named behavior is not available.
- **Implemented:** working path exists; no matched test evidence linked here yet.
- **Fixture-tested:** automated tests drove a deterministic scenario, including the actual CLI or runtime when named.
- **Integration-tested:** automated tests exercised the real named system (such as Git, Chromium, Docker, or PostgreSQL), with disposable inputs and no production account.
- **Independently verified:** acceptance repeated by an independent verifier on the intended target. No rows claim this level yet. A byte-level oracle in our own tests is not independent release acceptance.

## The open seat, as of 2026-12-17

This section is XenTeck's own evidence only; it makes no comparison with the
competitor columns below.

- **The open seat** ([SEAT_BLUEPRINT.md](SEAT_BLUEPRINT.md)): one agent with
  the full seat toolset works a task through the real engine. Sixteen
  agent-facing capabilities are measured by the seat itself with a scripted
  model and the hold enrolled on every row: the [light room
  scoreboard](SEAT_SCOREBOARD.md) and the [solid room
  scoreboard](SEAT_SCOREBOARD_SOLID.md) are each 16 of 16 in hosted CI. They
  measure the harness, not any model. Real-model performance is not qualified;
  the real-model hold drill is in [SEAT_DRILL.md](SEAT_DRILL.md).
- **Two rooms** ([SOLID_ROOM.md](SOLID_ROOM.md)): the light room (a throwaway
  Docker container, no network) is Integration-tested with a real Docker
  daemon. The solid room (a separate machine over key-pinned SSH, network only
  through the bench's allow-list gateway) is Integration-tested on one machine
  (a second ordinary account behind a real sshd); two real machines and the
  host guide's firewall on a real machine are Unverified.
- **The hold** ([GOVERNANCE_HOLD.md](GOVERNANCE_HOLD.md)): stop, signed
  clearance, resume of the same task, signed review of a call cut off
  mid-run (one call or a named list), and startup recovery are
  Integration-tested with real processes, real Docker and real MCP peers as
  labelled there; the standalone operator commands do not check the hold (by
  decision).
- **The record** ([SECURITY.md](SECURITY.md#tamper-evident-record-2026-12-17)):
  linked ledger events, `xenteck evidence verify|export|check`:
  Fixture-tested on SQLite and Integration-tested on PostgreSQL. The link is
  not keyed; a signed export kept out of the store writer's reach is what
  shows a rebuilt chain.

Where a row below still lists as Missing something a scoreboard row now
passes (for example general Bash in an isolated workspace, or MCP tools for
the seat), the scoreboard row is the newer evidence; the row's text has not
been re-audited since its baseline date.

| Capability | Claude Code | Codex | OpenCode | XenTeck evidence and remaining gap |
| --- | --- | --- | --- | --- |
| Terminal, output, timeout, cancellation | Bash/PowerShell and background workflows in supported environments | Command execution with separate execution and event-processing surfaces | Shell, foreground/background process management | **Integration-tested:** fixed Python tests in a pinned local Docker image; bounded output, limits, cleanup. **Integration-tested:** live JSONL and Ctrl+C cleanup on the pinned Docker fixture. **Integration-tested:** private start/result receipts inspectable after exit. **Integration-tested:** bounded offline CLI inventory checked against real Docker receipts. **Fixture-tested:** opt-in read-only terminal cockpit receipt tab and offline before/after comparison of two named test receipts, including explicit keyboard comparison (47556952983) and read-only saved test recipe preview against local private fixtures. **Integration-tested:** optional, read-only lookup of an incomplete run’s exact container. **Integration-tested:** saved operator recipes retain exact snapshot review in Docker. **Integration-tested:** captured Python JSONL reconciles with completed pass/failure receipts; real CI refused stale approval and crossed streams (47429747738). **Integration-tested:** a later client requested exact fixture cancellation, replay was refused, and Docker removal was verified (47435581837). **Integration-tested:** same Bash state, EOF, invalid input, deadline and cleanup in four pinned Docker containers (47465647896). **Integration-tested:** explicit private Bash output verification in later CLI processes against real Docker completion (47779233806). **Integration-tested:** exact saved Bash transcript paging in Textual and separate real Docker capture verification (47783352244). **Integration-tested:** explicit PowerShell batch review, staging and execution in pinned Linux Docker; witnessed intentional failure, stale refusal, deadline and cleanup (47787983240). **Missing:** reconnectable operator PTY, live console/TUI command streaming, project-level approved dependency installation, native Windows executor, general Bash in isolated workspaces. [Tests](SANDBOX.md) |
| Search, symbols and dependencies | Text tools and language-server integration | Repository exploration and search; dedicated LSP not established here | Glob, grep, paging and LSP docs | **Fixture-tested:** bounded exact and ranked lexical search with suffix-based language filters, digest-pinned source line reads, Python class/function declaration lookup, lexical imports, unresolved Python call/read candidates with stale-checked line locations, and cursor-based UTF-8 paging. **Integration-tested:** top-level JS/TS declarations and static module specifiers on synthetic text in networkless Docker. **Fixture-tested:** exact local parser enrollment and metadata verification. **Integration-tested:** one-file operator JS/TS CLI and refusal controls. **Fixture-tested:** coherent Python/TS navigation and stale-source controls, with enrolled Docker continuation in CI. **Integration-tested:** compiler-resolved TypeScript alias and reference locations at an exact UTF-16 anchor across explicitly selected files in isolated Docker (47792006095). **Fixture-tested:** paged operator literal occurrences across multiple visible files with exact source site pins and drift refusal. **Missing:** agent/broker JS/TS navigation, complete language-server reference resolution, call graphs, semantic code search, binary and unbounded files. [Coding](CODING.md) |
| Edits and verification | File tools and test execution | Patch, diff and test workflows | File write/edit/patch; shell and formatters | **Integration-tested:** separate Git-backed candidate and two-file review; pinned Docker tests catch incomplete repairs. **Integration-tested:** exact move and reversal restored the original generated Git tree in CI (47438966352). **Integration-tested:** operator move preview and exact recheck without mutation or authority (47442090148). **Integration-tested:** private staging of reviewed destination bytes only (47443966489). **Fixture-tested:** separately reviewed no-overwrite move and reversal in a private prepared candidate, with real collision and post-rename sync-fault tests. **Integration-tested:** two exact review bundles compose explicitly selected positional replacements in the same file; independent Git agrees on the resulting bytes (49631682471, on the live head 2026-12-15, not the original draft). **Missing:** reviewed multi-file application to an existing checkout, real checkout move/delete, general lint/build/typecheck pipelines. [Coding](CODING.md) **Integration-tested (2026-12-11):** with `--checkpoint-dir`, every open-seat task saves a start checkpoint, the seat saves and restores whole-workspace checkpoints, and the operator rewinds a task with `xenteck rewind`; restores never follow links or touch hidden files (`seat_checkpoints.py`). |
| Git and GitHub | Worktrees; PR review and GitHub workflows | Worktrees and GitHub review workflows | Worktree/session tooling and GitHub workflow | **Integration-tested:** trusted local Git read/history/diff, operator-only conflict index inspection, and local branch tips with attached/detached HEAD (47548378835); exact two-pin symmetric commit counts and ancestry (47550561315), plus a two-pin changed-path preview with protected-name omissions (47552665081) and explicit terminal access against disposable Git (47554742336), immutable commit-bound copy, export and candidate reconstruction; reviewed worktree commit and clone/push/fetch/fast-forward pull against a generated bare remote, with divergent updates refused; generated worktree conflict inspection, abort, retry and exact resolution. **Fixture-tested:** offline GitHub REST-style PR and exact-head workflow review; simulated transport exercised over real loopback HTTP; exact local Git review heads correlated against synthetic checks. **Fixture-tested 2026-12-15:** an open seat makes its own isolated clone at `.worktrees/<name>` on branch `seat/<name>` (`git.worktree`), commits there (`git.commit`), and opens a pull request on the operator's local forge stand-in (`forge.pull_request`), with the operator's HEAD, branches, index and tracked files unchanged and a tampered clone refused (`seat_git.py`). **Missing:** a live GitHub adapter (needs a credential decision), merging seat branches back, managed worktrees for actual projects, live GitHub issues/PR/CI adapter, and conflict resolution in operator repositories. This build's use of GitHub is not a XenTeck runtime capability. [Repository](REPOSITORY.md) |
| Search, HTTP and browser | Web search/fetch and separate Chrome/browser surface | Web search and separate browser surface; availability varies | Search/fetch and attached browser controls | **Integration-tested:** explicit loopback search provider with citations, actual Chromium local-app read preview. **Integration-tested:** private bounded viewport PNGs captured real JavaScript rendering and refused redirects (47455802048). **Missing:** public provider adapters, general retrieval/downloads, durable browser sessions and general page interaction. **Integration-tested:** one explicit native button and a new exact cue with no interaction traffic to either fixture server; unsafe controls and browser activity denied (47464035106). [Search](SEARCH.md), [Preview](PREVIEW.md) |
| Tool contracts and MCP | MCP tools/resources/prompts, extension hooks | MCP configuration and client support | MCP discovery and integration, custom tool configuration | **Integration-tested:** curated loopback stdio/HTTP MCP, scoped contracts and named operator checks. **Integration-tested (2026-12-11):** with `--seat-mcp`, the seat calls operator-listed tools on real MCP stdio peers, each pinned to its reviewed input schema, shown to the model with operator text only, approved per call by default, and stopped (peer process ended) by a hold or cancel (`seat_mcp.py`). **Integration-tested:** one reviewed OpenAPI anonymous GET over real loopback, with typed query bounds (47453168137). **Integration-tested:** operator-only stdio tool schema preview and exact recheck across pages; real synthetic peer recorded no calls. **Integration-tested:** an independently pinned, already allowed read issues one request on the same session after complete discovery; unstable inputs issue none. **Missing:** general OpenAPI, negotiated dynamic tool execution, executable JS/Python plugins and credential adapters. [Connectors](CONNECTORS.md), [MCP](MCP.md) |
| Named services | GitHub and MCP extensions | GitHub and MCP ecosystem | GitHub and MCP ecosystem | **Integration-tested:** local PostgreSQL and Docker; localhost search and curated MCP. **Fixture-tested:** signed review contract. **Integration-tested:** tokenless one-use Telegram-style reminder against a synthetic loopback peer, including acknowledgement loss (47797153464). **Integration-tested:** selected synthetic shared-brain handoff resource over real MCP stdio, with scope drift and other URIs refused (47801346992). **Missing:** live GitHub, Railway, Vercel, Firebase, Telegram, SSH and shared brain adapters; nothing is provisioned. [Deployment](DEPLOYMENT.md), [Review](HUMAN_REVIEW.md) **Fixture-tested, real fetch verified locally (2026-12-11):** with `--web-fetch`, the seat fetches one public https page as text per operator approval, pinned to a checked public address, redirects not followed (`seat_web.py`). |
| Agent identity, subagents and scheduling | Configurable agents, subagents, workflows and session continuation | Model-driven agents, sessions and extension configuration | Configurable primary/subagents, sessions and automation tools | **Integration-tested:** durable predefined DAG, local worker, separate workspaces and PostgreSQL leases. **Integration-tested:** SQLite operator-ticked bounded recurrence with a fixed no-tool profile, separate worker, and duplicate suppression. **Integration-tested:** PostgreSQL recurrence migration and independent client/worker race (47449108503). **Fixture-tested:** a reviewed private identity revision reopens for a standalone tool-free simulated task, with a deterministic role response and redacted audit. **Fixture-tested (2026-12-10):** an open seat calls `agent.run` to start a child task on the same profile and workspace, gets its task id, state and final text back, and a governance hold or parent cancel stops the child. **Fixture-tested (2026-12-15):** `agent.start` runs up to four children in the background at the same time and `agent.wait` reads each back; working seats leave each other messages (`agent.message`, parent, child or sibling only) and read them once (`agent.inbox`); background children stop with the parent's run, hold or cancel (`seat_agents.py`, scoreboard row 13). **Fixture-tested (2026-12-10):** with the operator's `--seat-review`, an open seat's finished answer is not accepted until a fresh read-only reviewer on the same model passes it (`seat_review.py`); a rejection sends the findings back to the seat, a missing verdict line fails closed, and three rejections fail the task. **Missing:** a reviewer on a different model than the seat, a real local model as reviewer, scheduler service, general scheduled workflows, workflow agent identity assignment, model-selected teams, nested subagents, and messages between seats that are not one family. [Workflows](WORKFLOWS.md), [Queue](QUEUE.md) |
| Project instructions and memory | Project instructions, context compaction and memory | AGENTS.md, session resume and compaction | Instructions, compaction and session snapshots | **Integration-tested:** workspace/scope retrieval, provenance, synthetic pgvector and SQLite restore. **Integration-tested:** explicitly selected, reviewed and pinned AGENTS.md task context survives SQLite and PostgreSQL reopen. **Fixture-tested 2026-12-10:** open seats summarize their own older turns before they drop from view (`seat_summary.py`); the summary is stored as its own event and shown as model-authored data. **Fixture-tested 2026-12-15:** an open seat saves its own notes with `memory.save` and a later task in the same workspace finds them with `memory.search` (`seat_memory.py`); notes stay in their workspace, operator notes are never shown, at most 500 per workspace. **Missing:** dynamic directory scopes, generated embeddings, and a summary run by a real local model. [Memory](MEMORY.md) |
| Skills and plugin lifecycle | Skills, commands, hooks and plugin marketplace | Skills and plugins with MCP extensions | Skills, commands, hooks/plugins and extensions | **Fixture-tested:** declarative skills and catalog version binding; revision drift refused. **Fixture-tested:** project and private global Markdown discovery and exact read-only preview. **Fixture-tested:** one pinned Markdown snapshot reaches a reopened, scope-free simulated task as advisory data. **Fixture-tested:** local declarative install, compatibility and immutable version pinning across workflow restart. **Missing:** executable extension isolation/install and lifecycle API. [Workflows](WORKFLOWS.md) |
| Everyday interfaces | Terminal, desktop, IDE and phone/remote-control surfaces | Terminal, app, IDE and web surfaces | Terminal/desktop/API and session tooling | **Integration-tested:** Textual cockpit, responsive React, authenticated local API and exact review recovery in Chromium. **Integration-tested:** searchable workspace task/queue metadata with durable pagination in Chromium and PostgreSQL (47451033532). **Integration-tested:** keyboard-only slash navigation and view focus without task or approval writes (47541176806). **Integration-tested:** explicit terminal history with task ID, profile and state filters, keyset pages, and no task actions on SQLite and PostgreSQL (47544255884). **Integration-tested:** explicit keyboard focus jumps in the unlocked web console (47546244039). **Fixture-tested:** private ordered SQLite task handoff rechecks selected task and queue observations across CLI processes and withholds a stale report. **Missing:** physical cross-device acceptance, shell activity and full cross-session activity search. [Console](OPERATOR_CONSOLE.md) |
| Deployment and inspection | Local clients and managed/cloud workflows | Local CLI and managed/cloud tasks | Local server and client/API surfaces | **Integration-tested:** Compose boot/recreation, loopback preflight, backup and restart on a disposable Linux environment. **Fixture-tested:** base CLI from an unrelated directory with no optional dependencies; exact pending SQLite restore, two allowed edits, no denied edit, and scratch cleanup. **Missing:** dedicated Windows, SSH and cloud-provider acceptance; portable full-host restore and remote private transport. [Deployment](DEPLOYMENT.md) |
| Permissions and Vault | Permission modes and sandbox options | Approval policy and OS sandbox/execution profiles | Per-action permissions | **Fixture-tested:** exact local approvals, nonce/replay/expiry checks and synthetic signed proof. **Missing:** production identity, independent Vault, protected credential brokering, revocation and final independent assessment. [Security](SECURITY.md) |
| Model independence | Anthropic product and model workflows | OpenAI product and model workflows | Multiple configurable model providers | **Fixture-tested:** replaceable inference interface and deterministic tool loop with zero mandatory vendor runtime dependencies. Direct and simulated wire generations share the same SQLite approval/reopen path; malformed turns and ambiguous batches dispatch nothing. **Integration-tested:** the existing local HTTP adapter closes its connection on cancellation or deadline, rejects incomplete bodies and retains approvals over fixed and chunked fixture responses. Model selection, real inference and quality benchmarks stay deferred. [Contracts](CONTRACTS.md) |

## Patterns to carry forward

- Separate execution backend, lifecycle and output events from the UI. Codex's CLI separates human and JSONL event processors; its core treats the execution environment and platform restrictions as first-class rather than relying on a prompt.
- Let ordinary tools do the work. Claude Code distinguishes persistent instructions, skill content, hooks, external integrations and isolated subagents. Keep knowledge and reusable workflow material separate from actual permission.
- Prefer small operations with precise results. OpenCode documents distinct file/search/shell operations and states how permissions attach to tool calls. XenTeck's Python navigation starts with bounded, structured locations and leaves polyglot reference resolution to a later language-server integration.
- Next engineering targets for the same release: isolated execution session lifecycle with observable output and no host fallback; operator-managed project Git workflows building on the disposable remote rehearsal; and low-friction navigation, multi-file review and integration workflows. No automatic permissions outside a disposable workspace and no live privileged integrations until their authorization is ready.

### Primary references

- Codex: [repository and Apache-2.0 license](https://github.com/openai/codex), [core architecture notes](https://github.com/openai/codex/tree/main/codex-rs/core), [execution entry point](https://github.com/openai/codex/blob/main/codex-rs/exec/src/lib.rs), [CLI documentation](https://learn.chatgpt.com/docs/codex/cli), [worktrees](https://learn.chatgpt.com/docs/environments/git-worktrees).
- Claude Code: [extension architecture](https://code.claude.com/docs/en/features-overview), [core loop](https://code.claude.com/docs/en/how-claude-code-works), [tool reference](https://code.claude.com/docs/en/tools-reference), [session management](https://code.claude.com/docs/en/sessions).
- OpenCode: [repository and MIT license](https://github.com/anomalyco/opencode), [tools](https://opencode.ai/docs/tools/), [permissions](https://opencode.ai/docs/permissions/), [agents](https://opencode.ai/docs/agents/), [LSP](https://opencode.ai/docs/lsp/), [GitHub](https://opencode.ai/docs/github/).

Public docs and source inform these design choices. No competitor code was copied, linked into the runtime, or added as a dependency.

- **Integration-tested Node.js fixture:** real networkless Docker runs the committed `node:test` suite and distinguishes a passing baseline from one intentional failure. **Implemented operator preview:** re-check an exact project file selection without executing it. **Fixture-tested staging:** the same captured synthetic bytes are independently verified in a private archive. Fixed staged relative-import execution passed real pinned Docker CI. **Implemented operator handoff:** private archive staging and offline verification. **Implemented review request:** expiring, exact candidate and policy verification without authority or daemon access. **Fixed backend enrollment:** the dedicated synthetic worker can be qualified and rechecked by immutable image ID and local socket. Actual Docker enrollment passed CI; generated review/backend matching remains nonauthorizing. A fixture-only synthetic signature and durable receipt test exercises exact one-time acceptance without project execution. **Integration-tested signed staged execution:** the exact generated ESM image ran once after approval and worker reopen; daemon events showed no replay and TAP reported 3/3 tests (CI 47426394138). **Integration-tested operator project execution:** only reviewed files reached an immutable networkless Docker worker; real baseline, regression, child-process denial, stale refusal and removal passed (47739063609). General Node execution, package resolution and agent registration remain missing. [Sandbox](SANDBOX.md#qualify-fixed-javascript-tests)

- **Fixture-tested source vector ranking:** offline cosine ranking for explicitly bound local source sites and supplied synthetic vectors. It validates file snapshots, rejects stale or escaping inputs, and does not change lexical search. **Missing:** live embedding generation, semantic relevance acceptance, and repository-wide vector indexing. [Coding](CODING.md#rank-explicit-source-sites-with-synthetic-vectors)

- **Fixture-tested source-to-test trace:** the existing two-file coding rehearsal binds observed source sites to reviewed edits and exact test input. Drift and candidate tampering are denied before execution; Python use sites remain unresolved and no new tool authority is exposed. [Coding](CODING.md#inspect-the-source-to-test-rehearsal-evidence)

- **Fixture-tested PTY status observer:** a fresh operator process checks a fixed Bash fixture on the bound local Docker endpoint without attaching. It distinguishes observed states, an empty listing, and unknown. **Missing:** independently authorized reconnect, durable general terminal sessions, and native Windows acceptance.
- **Fixture-tested PTY continuation:** one later local client submits a one-use, deadline-bound request without Docker access. The original fixture owner retains the PTY and rechecks the exact running container before sending the second generated record. Real Docker witness pending. Not PTY reattachment, owner restart, or a general command channel.
- **Integration-tested PTY continuation:** exact sandbox CI 47840580383 passed all five cases in 1.171s, including the later client, same Bash process, and verified removal.
- **Fixture-tested two-wheel Python closure:** exact local lock and wheel checks, resolver dry-run, and isolated harness evidence reconciliation. Hosted real install and test witness pending. No public package resolver or project installer.

- **Fixture-tested private terminal lifecycle history:** offline reopen distinguishes incomplete observed steps from an owner-confirmed fixture result. No terminal output is retained and the record cannot reconnect or control processes.

- **Fixture-tested Python reverse import navigation:** operator lookup identifies exact absolute import spellings and marks ambiguous parent exports separately. Each result has a stale-checked source anchor. **Missing:** import resolution, graph construction, aliases in use, dynamic imports, and relative/transitive lookup.

- **Fixture-tested terminal import review:** the local cockpit shows bounded source candidates with ambiguity and stale-source checks. Explicit search and open are separate; task polling does not read source.

- **Fixture-tested reopened Git candidate check:** reconcile the original pinned review, selected baseline and existing private candidate using metadata-only results. No coverage of unselected worktree contents or mutation authority.

- **Fixture-tested Git-to-test preview:** the operator CLI binds explicitly selected Python files in a privately verified candidate to the existing isolated test snapshot. Review is separate from execution.

- **Fixture-tested Git-to-test handoff; isolated integration verification pending:** separate CLI processes, exact approved snapshot, and a stale-byte negative control are covered by an opt-in Docker witness. Count the container result only after the exact sandbox job reports it. This does not establish general project test compatibility.

- **Integration-tested exact Git-to-test handoff:** sandbox job 145558398039 ran one candidate test with the pinned image; stale approval was refused before backend access. This evidence is specific to the generated reviewed workload.
- **Fixture-tested operator connector inventory:** list locally enrolled names, types and profile validity with bounded private directory reads. This is not remote discovery, credential enrollment, or a health check.

- **Integration-tested curated reference paging:** an independent stdio process and authenticated in-process Streamable HTTP return enrolled reference names from later pages; bounded incomplete discovery fails closed. No general dynamic tool or live shared brain access is added.

- **Fixture-tested ranked source review in the terminal:** explicit lexical search across supported file types, optional filename-family filter and digest-checked line open. Does not imply semantic ranking or a persistent code index.

- **Integration-tested local OpenAPI response contracts:** one reviewed anonymous GET can optionally validate a pinned closed flat record or a bounded array of records. Verified with real loopback; no general JSON Schema or external service access.

- **Fixture-tested Compose state inspection:** an operator can inspect the two labeled services in an exact local disposable project without requesting secrets or changing containers. Real recreation witness runs separately in deployment CI; a running unprobed gateway is not a verified HTTP endpoint.

- **Integration-tested disposable Compose state witness:** deploy-fixture job 145591850821 observed exact absent and recreated container states and preserved the independent approval-resume check.
- **Fixture-tested offline workflow planning:** stable dependency layers, declared scope and artifact metadata without task creation, provider startup or workspace mutation.
- **Fixture-tested workflow progress:** the operator CLI explains recorded node state, prerequisites, due time, approval state and local capacity without ticking. SQLite evidence is local; PostgreSQL evidence is tracked separately.

- **Integration-tested saved workflow progress CLI:** three SQLite and two native local PostgreSQL cases passed in CI 47495627540. **Fixture-tested terminal workflow view:** deliberate opt-in read of that projection, with stale result suppression and no task or approval authority.

- **Fixture-tested offline dependency setup:** one deterministic pure-Python wheel, exact SHA pin and closed Docker policy. Real install and two refusal cases must pass the sandbox CI fixture. Not a general package installer; project dependencies and package indexes remain unavailable.

- **Integration-tested fixed wheel setup:** CI 47498731576 installed and imported the exact offline wheel in Docker, refused wrong hash and missing wheel, and verified cleanup. **Fixture-tested Python dependency inventory:** confined static declarations and exact-pin preview without executing or resolving. General lock resolution, project installs and external artifact access remain unavailable.

- **Fixture-tested local Python lock metadata comparison:** paired manifest/lock digests, literal exact-runtime-pin comparison, and declared wheel hash counts without examining artifact bytes. No resolution or compatibility guarantees.

- **Fixture-tested wheel byte verification:** exact reviewed metadata pair, explicit confined wheelhouse selection, streamed SHA-256 and optional size comparison, stale and link refusal. Still not an archive parser, installer or compatibility check.

- **Fixture-tested dependency-bound Python project test:** reviewed synthetic metadata and source, one dependency-required unit test, and named missing-import and implementation-regression controls. Native isolated execution evidence is tracked in draft CI; no project install capability is enabled.

**Captured CI failure review (X05/X11): fixture-tested.** The operator CLI
reports a supported offline CPython unittest footer and separately
observes a bounded GitHub Actions nonzero exit marker, with private line
anchors and no raw output. Native unittest controls passed locally; the
Actions framing is synthetic, not a live hosted log integration. General
CI log fetch, multi-step attribution, and automated diagnosis remain open.

**PowerShell execution (X01): fixture-tested locally, real backend
pending.** Fixed PowerShell Core pipeline and stopping-error programs are
enrolled for a single digest-pinned Microsoft Linux image and checked by
policy and output controls. Token-free retrieval of public image metadata
does not count as sandbox execution. Interactive PowerShell, arbitrary
operator scripts, and native Windows execution remain unverified.

**CI evidence update:** exact push 47507374152 passed all five jobs and
all six offline CI-log tests. The real dependency-bound Docker project
and standalone wheel proof passed again; neither enables general project
installation.

- **Integration-tested Linux PowerShell Core:** exact sandbox job
  145644738057 observed the pinned containerd manifest, structured
  pipeline result, stopping error, kernel nonroot/isolation state and
  cleanup. No native Windows or general script execution claim.
- **Fixture-tested Bash background jobs:** isolated opt-in terminal
  protocol with foreground work during a fixed child, normal owner
  completion, cooperative cancellation, and unsupported request refusal.
  Actual Docker execution awaits exact CI. Detached production jobs,
  general process management, and reconnect remain open.

- **Integration-tested Bash background PTY:** exact sandbox job
  145649026331 proved foreground response with a live child, normal wait,
  cooperative stop, unsupported request refusal and cleanup. The previous
  four real scenarios and independent lifecycle evidence also passed.
- **Fixture-tested review reminders:** explicit minimal pending notice
  to one of two enrolled in-process synthetic inboxes. SQLite controls
  verify revision/expiry, refusal, duplicate suppression and independent
  signed approval. Native PostgreSQL verification awaits the exact draft
  CI. No external Telegram/MCP delivery or live approval surface is added.

- **Integration-tested private review reminders:** exact push 47513609844
  passed all five jobs. Four fixture notices ran on each of SQLite and
  real PostgreSQL; the separately signed allow remained necessary.
- **Fixture-tested local pending approval lookup:** an explicit CLI sees
  one workspace and reports observed approval-row/worker state without
  opening any proposal or challenge. SQLite controls passed locally;
  native PostgreSQL awaits exact CI.

- **Integration-tested local pending review lookup:** exact CI 47515190598
  passed all five jobs. Six SQLite cases and four native PostgreSQL cases
  exercised workspace-scoped disclosure and a real waiting worker
  without approving it.
- **Fixture-tested terminal Pending review panel:** six local tests cover
  opt-in visibility, real private SQLite inspection, no implicit reads,
  redaction, changed selection, partial results and replaced/missing
  stores. It is nonauthorizing and does not add a PostgreSQL panel.

- **Integration-tested bounded local document retrieval:** an explicitly
  enrolled IPv4 loopback source, one anonymous GET, independent body
  hash, no-overwrite private capture and a separate offline recheck.
  A real bounded socket witness passed locally; exact draft CI is
  pending. No public URL fetch, browser download, or agent tool is added.

- **Integration-tested bounded local document capture:** exact push
  47520591869 passed all five jobs and verified the real anonymous
  socket command, refusal and offline byte custody.
- **Fixture-tested exact offline citation:** operator selects up to
  six complete local lines against independent snapshot and source
  digests. No public fetch, link resolution or agent tool; exact CI
  is pending.

- **Integration-tested bounded offline document citation:** exact push
  47522582688 passed all five jobs and the explicit guarded citation CLI,
  alongside the existing actual local capture witness.
- **Fixture-tested forward Python dependency navigation:** one source
  digest, an explicit import root, literal and relative import anchors,
  and exact local candidate hashes. Ambiguity, namespaces, missing files
  and direct dynamic spellings remain unresolved. Not a runtime or
  transitive graph; exact draft CI pending.

- **Integration-tested forward Python dependency navigation:** exact
  push 47524146090 passed all five jobs, including six targeted guarded
  navigation cases.
- **Fixture-tested bounded transitive Python view:** one pinned starting
  file, finite breadth-first layout candidates, observed cycle edges
  and honest expansion frontiers. Entire repository and runtime
  dependency resolution remain unverified. Exact draft CI pending.

- **Integration-tested bounded transitive Python view:** exact
  47526265719 passed all five jobs and the five guarded walk cases.
- **Fixture-tested combined evidence review:** three pinned existing
  reports, known fixture cases, recomputed summaries and host blockers.
  It is deliberately not run attestation or a release decision.

- **Integration-tested terminal recipe preview:** exact push 47559066325 passed all five jobs and five focused Textual cases. **Fixture-tested offline recipe-to-receipt comparison:** select a private receipt explicitly and compare current recipe inputs against its recorded snapshot, without launching tests or observing Docker.

- **Integration-tested offline recipe-to-receipt comparison:** exact push 47562938456 passed all five jobs and all five focused cases. **Integration-tested locally: pinned one-file Git preview** uses disposable real Git, checks committed content only, and keeps operator control separate from agent scope. Exact draft CI pending.

- **Integration-tested pinned file CLI:** exact 47569068657 passed all five jobs. **Terminal committed text:** separate opt-in and current changed-path selection verified with local Textual and disposable real Git; exact draft CI pending.

- **Integration-tested opt-in terminal committed text:** exact 47572552165 passed all five jobs and nine focused cases. **Fixture-tested offline recipe input review:** bounded static candidates may guide explicit Python recipe selection; no runtime coverage or completeness claim.

- **Integration-tested offline recipe input review:** all five jobs passed on exact push 47574883156 and the five focused cases ran. **Fixture-tested terminal Bash history:** explicit, redacted review of a pinned fixed-rehearsal directory in Textual. Partial and owner-finished evidence are distinct; this is not live status, a reconnectable terminal, or native Windows acceptance.

- **Integration-tested terminal Bash history:** exact CI 47577307519 passed all five jobs and four focused terminal cases. **Fixture-tested two-session Bash overlap:** separate terminal state, output and exit evidence with a real Docker qualification case; the opt-in case requires the pinned image in CI. General concurrent workspaces and user terminal control are not implied.

- **Integration-tested two-session Bash overlap:** exact CI 47579316272 passed all five jobs and the real Docker pair. **Integration-tested locally: CLI workspace routing.** Real independent SQLite invocations read distinct inputs, park, reject crossed approvals and resume only their own task. General workspace provisioning and OS-level tenant isolation remain outside this result.

- **Integration-tested workspace-bound CLI routing:** exact CI 47581920194 passed all five jobs and three SQLite routing cases. **Fixture-tested bounded conversation compaction and resume:** a model-independent projection keeps the original task and complete recent exchanges, labels omitted history and clipped output, and resumes exact approvals with unchanged audit in real SQLite. This is not semantic summarization or general long-session parity.

- **Integration-tested bounded context resume:** exact CI 47584406124 passed all five jobs and four focused cases. **Integration-tested locally: Python compile-only batch.** Actual CPython bytecode compilation distinguishes source accepted by AST parsing but rejected by the compiler, without executing it. Full lint, dependency-aware builds and type checking remain separate capabilities.

- **Integration-tested Python compile-only batch:** exact CI 47586142810 passed all five jobs and four compiler cases. **Integration-tested locally: structured trusted local preview extraction.** pinned Chromium renders and extracts one bounded JavaScript-populated table with document and row digests. Deliberate denial cases cover unexpected network, redirects and malformed structure. Not remote scraping, general JavaScript isolation, or physical Android acceptance.

- **Integration-tested locally: named CLI workspace profiles.** Separate CLI
  invocations reopen the exact task and pending review without retyping the
  working tree path or gaining authority. Crossed reviews, replacements and
  linked paths are refused. No global profile selection, environment
  provisioning, remote sessions or tenant isolation is claimed.

- **Integration-tested locally: contributor MCP connector example.** A
  dependency-free, separate stdio peer serves fixed synthetic records to the
  locked SDK. Deliberate review, schema drift refusal before dispatch, raw
  protocol rejection for unsupported calls, and empty child environment are
  tested. Not dynamic plugin installation, generalized execution or live
  connector certification.

- **Integration-tested locally: fixed Python zipapp build.** Actual CPython
  creates and smoke-runs a multi-module archive, reproduces its bytes and
  rejects missing entrypoint. Independent host validation checks member bytes
  and archive digest, with simulated backend refusal/cleanup locally. Exact
  Docker isolation still requires hosted CI proof. No generic project builds
  or dependency installation are granted.

- **Integration-tested locally: workflow handoff recovery and revalidation.**
  Independent CLI workers reuse an exact partially staged input without
  overwriting it, verify the direct predecessor set before resume, and refuse
  missing, changed, linked or unexpected handoff data before a pending write.
  Not a general agent mailbox, live authorization system or machine isolation.

- **Integration-tested locally: bounded recurrence poller.** Separate SQLite
  CLI processes recover a selected pending slot without replay or consuming
  jobs from other schedules. Stops at paused, cancelled, expired or exhausted
  schedule state or a bounded foreground window. PostgreSQL exact hosted
  evidence pending. Not a general or always-on scheduler.

- **Integration-tested locally: real SSH protocol against a disposable
  loopback peer.** OpenSSH accepts one key-pinned status request; mismatched
  host and client keys, unsupported actions, shell and forwarding are
  rejected. The listener and synthetic keys are removed on success or
  interruption. No remote server adapter, provisioning or live credentials.

### Portable recovery

| Capability | XenTeck status | Evidence / remaining boundary |
| --- | --- | --- |
| Portable recovery of an interrupted review | **Integration-tested (local fixture)** | Real SQLite transfer across independently created private directories and five actual loopback service processes. Refuses stale or damaged snapshots, cross-workspace review access and a byte-identical replacement at the original path. Not encrypted backup storage, a backup import interface or production disaster recovery. |

- **Integration-tested locally: resumable operator audit API.** Authenticated loopback clients reconnect by the last processed event ID and receive ordered committed events through approval pause and completion. No automatic console reconnect, remote access or durable delivery acknowledgement is claimed.

- **Integration-tested locally: explicit console audit continuation.** The operator can request newer events for the same task without replay or background traffic. A lock, changed selection or expired session discards the cursor and private rows. Hosted console evidence pending on the exact checkpoint.

- **Integration-tested locally: exact CLI audit continuation.** Independent SQLite readers resume ordered JSON lines from a delivered event, including approval pause and completion. A finite foreground follow distinguishes observed state from time/page exhaustion. Native PostgreSQL CLI qualification awaits the exact hosted run.

- **Fixture-tested locally: confined JS/TS import candidates.** One pinned source reports local candidate paths and digests, ambiguity, absence, blocked files and out-of-scope imports without loading project code. Full module resolution, type checking and a language server are not claimed; the exact enrolled Docker case awaits hosted verification.

- **Fixture-tested locally: JS/TS bounded dependency trail.** The operator can trace one digest-pinned file into a small confined graph, identify shared nodes and cycles, and see depth/file omissions. Source or parser changes refuse the trail. Native module resolution and language-server parity remain open.

- **Integration-tested JS/TS dependency trail:** exact run 47614662546 passed all
  five jobs and all 13 enrolled parser cases. Pinned unique relative candidates,
  limited breadth-first traversal, deduplication and cycles are observed without
  consulting a module resolver or evaluating source.
- **Integration-tested locally: exact static preview link review.** Pinned Chromium
  verifies one visible native link and renders two explicitly selected, SHA-pinned
  HTML snapshots; only two anonymous GETs reach the synthetic origin. Not link
  activation, remote browsing or client-side navigation. Hosted evidence pending.

- **Integration-tested static preview link:** exact run 47616592359 passed all
  five jobs and both new Chromium cases without skips, plus prior button,
  table, screenshot and recovery checks.
- **Fixture-tested local Compose gateway reachability:** fixed anonymous
  loopback request bracketed by matching service observations. Distinguishes
  healthy-but-unreachable and unexpected responses from the exact auth
  challenge without collecting response data or changing route authentication.
  Real Compose qualification awaits hosted CI. No remote deployment access.

- **Integration-tested disposable Compose gateway:** exact run 47618568895
  passed all five jobs, seven new cases and the actual Compose before/after
  recreation witness. Both absent-project and wrong-port controls refused.
- **Integration-tested locally: portable Git review bundle.** A separate
  Git consumer reopens exact selected before/after bytes in two disconnected
  commits, without original Git objects, refs, remotes or workspace mutation.
  Hosted evidence pending. Not branch promotion or multi-file source apply.

- **Integration-tested Git review export:** exact 47620721258 passed all five
  jobs and six real Git transfer cases. A separate Git consumer verified
  the two selected snapshots while source state stayed untouched.
- **Integration-tested locally: explicit web workflow progress.** The
  authenticated loopback operator sees a redacted, read-only explanation of
  prerequisites, eligibility and approval pauses. Real phone-width Chromium
  observes unchanged state and discards stale snapshots. Native PostgreSQL
  API evidence awaits hosted CI. No authority or physical-device claim.

- **Integration-tested web workflow progress:** exact 47622490606 passed
  all five checks after retrying only the installer-failed console.
  Both new real browser tests and native PostgreSQL passed.
- **Fixture-tested locally: opt-in brokered Python use candidates.** Scripted
  inference observes unresolved locations and source pins in an explicitly
  selected original directory; no additional source text or authority is granted
  by ordinary file reads. Hosted evidence pending. No alias resolution,
  language server or real-model capability is claimed.

- **Fixture-tested in CI: scoped Python use lookup.** Exact run 47629727341
  passed five jobs, six scoped coding cases and the scripted provider
  witness, plus real workflow progress and recovery.
- **Integration-tested locally: bounded foreground workflow batch.** Real
  SQLite and deterministic providers prove overlapping independent nodes,
  capacity, separate approvals and workspace outputs. It is deliberately
  finite and opt-in, not a scheduler or model-selected team. Native
  PostgreSQL evidence pending on the exact hosted run.

- **Fixture-tested durable synthetic review reminders (SQLite evidence):**
  stage and deliver one exact enrolled pending pin across independent
  processes. Verify idempotence, expiry/revision/ambiguity refusal,
  transactional retry, bounded capacity, fixed-text-only receipt and
  separate signed approval. No live transport, PostgreSQL durability,
  automatic notification, or production identity claim.

- **Fixture-tested tool lifecycle notices:** opt-in exact tool and phase
  in a pinned private catalog or declarative plugin, durable audit
  markers at dispatch and result, no argument or output payloads.
  Waiting, denial and unresolved recovery preserve the existing
  approval and no-replay boundaries. Executable hooks remain missing.

- **Fixture-tested exact CI job observation:** one private pinned job
  tied to the selected PR/head and run attempt; bounded failure-stage
  categories and distinct unknown/incomplete output. No raw logs,
  GitHub access, root-cause conclusion or retry authority.

- **Fixture-tested disjoint multi-file review composition:** verifies
  two private pinned reviews from one clean selected Git baseline
  against an existing pinned candidate and produces a separate bundle.
  Independent commands reopen and materialize all three selected edits;
  the source, index and existing candidate stay unchanged. Overlapping
  replacements and in-place batch application are not supported.

- **Fixture-tested composed-review verification:** two independent
  control candidates and one combined candidate preview have distinct
  pins; a control's approved snapshot cannot run the composition.
  Hosted Docker qualification is required for both control failures and
  the combined pass. No change to the runtime test authority.

- **Browser-tested locally: tool activity audit filter.** The authenticated
  task console filters already loaded audit rows to validated dispatch
  and result markers, without fetching again, showing raw details or
  inferring outcomes. Continued reads, selection and lock retain their
  existing boundaries. No new endpoint or replay capability.

### Search locally saved test outcomes

**Integration-tested:** exact draft push 47645047070 passed all five
jobs and 13 real Chromium tests, including the task audit activity
filter. **Fixture-tested:** offline receipt search selects one explicitly
chosen store, filters exact snapshot and recorded state, pages stable
summaries, and distinguishes incomplete and unknown records. It does not
search raw logs or unselected stores. [Receipt search](SANDBOX.md#search-saved-test-outcomes)

### Read-only Python lint

**Fixture-tested:** exact draft 47647063438 passed all five jobs and
the five CLI receipt search cases. **Implemented:** check one pinned
Python file with a fixed Ruff profile in isolated Docker. **Fixture-tested
locally:** real Ruff confirms projected unused-import and undefined-name
locations on generated input; stale or unavailable inputs fail closed.
Hosted Docker qualification is pending. Type checking, automatic
formatting and general build pipelines remain open.

**Hosted Ruff check refused before launch:** push 47648844543 passed
four jobs. The sandbox pulled the exact image but rejected the observed
metadata before lint ran. **Fixture-tested correction:** retain exact
layer and OCI manifest checks while supporting both Docker identity
representations. Actual container qualification is still required.

### Read-only Python formatting check

**Integration-tested:** corrected Ruff push 47651326318 passed all five
jobs. Real Docker matched the pinned manifest and successfully checked
lint baseline, findings, syntax rejection, and teardown. **Fixture-tested
locally:** the exact upstream OCI formatter distinguishes already
formatted, would change and invalid syntax. This check-only path returns
no replacement text and does not apply formatting. Real Docker formatting
qualification is pending. [Formatting](CODING.md#check-formatting-without-editing)

**Hosted format check pending correction:** exact push 47653560142
passed four jobs and the retained real Docker lint cases. The format
fixture refused a nonclean result. The pinned real binary reproduced
working-directory-dependent parser labels. The formatter now supplies a
fixed relative label and exact matching; real Docker verification pending.

### Multi-file Python preflight

**Integration-tested:** exact push 47655972079 passed all five jobs,
including actual isolated Ruff formatting and lint. **Fixture-tested:**
one exact, bounded file-set preview feeds compile, lint and format.
Distinguishes findings from unavailability and refuses cross-file drift.
The actual upstream Ruff binary checked generated cases locally. Real
Docker preflight remains pending; a clean report is not a test pass.

### Terminal saved-outcome search

**Integration-tested:** exact push 47658168020 passed all five jobs;
actual pinned Docker checked one three-file Python snapshot without
editing or running it. **Fixture-tested:** the terminal cockpit uses
the same offline receipt search as the CLI with exact snapshot/outcome
filters, explicit paging and invalidation when the saved history changes.
[Terminal guide](TERMINAL.md#find-saved-test-outcomes)

### Recipe-to-receipt handoff

**Integration-tested:** exact push 47660891493 passed all five jobs,
including all six Textual search cases. **Fixture-tested:** in the
cockpit, revalidate the recipe and move its exact snapshot into an
explicit saved-outcome lookup, rejecting changed inputs and delayed
navigation. [Recipe handoff](TERMINAL.md#look-up-results-from-a-recipe)

### Offline SQLite checkpoint verification and staging

**Integration-tested:** exact push 47663154781 passed all five jobs,
including the Textual recipe handoff. **Fixture-tested:** independently
inspect and stage an exact bounded private SQLite backup, with
original-workspace historical task/job counts and no worker activity.
This does not activate the copy or verify heterogeneous host recovery.
[Checkpoint guide](DEPLOYMENT.md#inspect-and-stage-a-private-sqlite-checkpoint)

### Exact local Git path history

**Integration-tested:** push 47665517235 passed all five jobs including
offline SQLite checkpoint inspection/staging and separate restart.
**Fixture-tested:** trace one literal path on a pinned local branch,
including merge introduction, deletion and bounded truncation, without
returning repository text. No rename following, blame, or remote lookup.
[History guide](REPOSITORY.md#trace-one-file-on-a-pinned-branch)

### Clean offline wheel acceptance

**Integration-tested:** exact push 47668304790 passed all five jobs,
including seven real Git path-history cases. **Fixture-tested locally:**
two byte-identical offline XenTeck wheels, independent RECORD and
inventory verification, wrong-digest refusal and real base-only CLI
from another directory. No distribution was published and cross-host
or physical-device acceptance remains open. [Wheel rehearsal](DEPLOYMENT.md#qualify-the-exact-offline-wheel)

**Integration-tested:** push 47671067285 passed all five jobs, including
five dedicated offline package cases. **Fixture-tested locally:** the
audited base install also reopens the exact review after backup through
separate, ordinary CLI invocations. It denies a second workspace and
writes exactly once after explicit approval and resume. No claim about
real recovery or a physical device.

### Terminal Python dependency tracing

**Fixture-tested:** a pinned Python search hit feeds a two-level
static dependency walk only after a separate operator action. The
terminal projects bounded file paths and edge locations, rejects stale
source and root selection, and discards a late result after navigation.
No language server, runtime import resolution or source execution.

### Terminal tool activity

**Fixture-tested:** opt-in Audit filter for ordinary broker request,
dispatch, result and denial records within the current 40-event
window. Validates shapes and shows no payloads or approval identifiers.
Verified with keyboard navigation and an actual fixture task. No
process polling, result inference, cross-session search or tool action.

### Per-profile message context ceilings

**Fixture-tested:** an SDK runner can tighten one provider profile's
serialized-message byte limit while others keep the default. Real
SQLite task reopen preserves exact approvals and compacts complete
recent exchanges for the tighter profile. An unfit prompt fails
before inference. This does not select a model, count tokens through
its tokenizer, or change scope.

### Bounded terminal audit refresh

**Fixture-tested on SQLite:** a single scoped read snapshot returns
the latest forty audit rows and selected task summary. A concurrent
approval becomes visible in the next snapshot, never halfway through
one. Existing raw audit and metadata filter remain. PostgreSQL uses
a read-only repeatable-read transaction; dedicated hosted acceptance
is separate from the local result.

### Concurrent SQLite recurrence startup

**Fixture-tested:** two independent recurrence clients can enqueue
only one due slot. The private-file guard rechecks an optional
SQLite sidecar if it is already unlinked at the moment its metadata
is sampled. An unsafe replacement or repeated instability still
refuses startup. No general scheduler or job execution scope was added.

### Read-only workflow handoff inspection

**Fixture-tested on SQLite:** the operator can compare one selected
node’s staged inputs against the exact saved direct predecessor
artifacts without starting a worker. Reports digests, sizes and
matched/absent observations; refuses inconsistent or replaced inputs
and emits no artifact text. No live integration or cross-host import.

Workflow input review in the Textual cockpit is fixture-tested locally
against an existing SQLite workflow using explicit keyboard checks before
and after staging. This covers the exact reviewed input handoff only, not
cross-device, independently verified or PostgreSQL input review.

PostgreSQL handoff inspection is implemented for the existing local
Unix-socket deployment. Local tests cover endpoint refusal and preserve the
SQLite path; native integration evidence is tracked in hosted CI. This
does not establish hosted database support or release acceptance.

Pinned staged/unstaged review is fixture-tested with real local Git for
one explicitly selected regular text path and an exact HEAD commit. The
preview is read-only, and it does not offer bulk staging, patch applying
or general support for linked and sparse checkouts.

Terminal worktree review is fixture-tested via real Textual keyboard
actions and real Git. The separate opt-in shows two text layers only for
one exact selected path. This is not a remote, bulk, apply or physical
Windows terminal capability.

Portable local connector setup is fixture-tested: an operator can export,
review and import one exact profile between private stores. No credential
transfer, automated peer enrollment or hosted connector is implied.

### Compare SQLite recovery points for one exact task

**Integration-tested locally.** The private operator CLI compares pinned
workspace-bound records from two SQLite backups across independent process
launches. It distinguishes an exact event prefix from divergent history
and shows separate task, approval and job equality. This is not production
disaster recovery, evidence of live state, or approval to resume.

### Check reverse Python dependency impact

**Integration-tested locally.** Independent guarded CLI invocations trace
direct and indirect local import candidates into one digest-pinned Python
file, show shortest distances and observed cycle sites, and refuse stale
rechecks. Only an explicitly selected conventional subtree is inspected.
Uncertain imported members are displayed separately, not followed.
No language-server, general package resolution or runtime import claims.

**Integration-tested locally: exact Python impact selection.** Up to
sixteen pinned files replace subtree enumeration for large flat packages.
An explicitly selected test outside the import root can join the local
impact trail through an absolute import. No inferred package context,
whole-project coverage or test execution. [Example](CODING.md#pin-a-few-files-in-a-large-package)

### Restore a disposable Compose project's control-state volume

**Implemented; hosted Docker qualification required.** The smoke drill
takes a real SQLite online backup at a pending review and uses a new
named state volume while retaining the workspace and workflows volumes.
The binary-transfer path is **integration-tested locally** against real
SQLite WAL, stale marker, corrupt copy, changed workspace and nonempty
destination controls. This does not implement host or volume migration.

### Speak one reviewed private file offline

**Integration-tested locally.** An operator can render a short ASCII
phrase file pinned by SHA-256 into a new private validated WAV, using
the actual installed FFmpeg/Flite. Local tests confirm change refusal,
no overwrite and real PCM output via the CLI. The hosted runner now
requires real synthesis instead of silently skipping unavailable Flite.
This does not add an audio model, voice download, playback or a broker tool.

### Pin exact Compose deployment base images

**Fixture-tested locally.** Node, Python and Nginx references use
immutable official indexes paired with reviewed amd64 and arm64 child
manifests, config and ordered layer digests. The real hosted smoke must
verify the selected daemon platform and identical service image IDs
through backup and recovery. No signature or target arm64 acceptance.

### Prepare a selected committed Git test baseline from a dirty checkout

**Integration-tested locally.** Independent Git CLI processes stage
pinned committed raw text into a new private workspace without copying
working edits, staged changes, Git metadata or executable modes. An
isolated Python test workflow is required in hosted CI with a separate
runner approval and stale-review refusal. No native linked worktree,
full-repository cloning or agent Git mutation.

### Review pending approvals in a PostgreSQL terminal session

**Implemented; native PostgreSQL qualification required.** The opt-in
Pending review tab accepts an existing local socket and projects only
workspace-bound waiting metadata after an explicit Inspect. SQLite
and PostgreSQL use the same narrow report; no proposal or action is
available. Timeout, query refusal and navigation discard the result.

### Durable synthetic review reminders on PostgreSQL

**Implemented; native database verification required.** Additive v8
schema enables the same workspace-bound synthetic receipt behavior on
PostgreSQL as SQLite. Separate local fixture processes retry against one
durable ledger. No actual Telegram or MCP delivery, polling, fan-out,
user-presence proof or production authority.

### Run exact unittest methods in the existing isolated runner

**Fixture-tested locally; real Docker step required.** The operator CLI
can bind specific methods, source bytes and unchanged isolation controls
to a fresh approval. Focused bootstrap loads exact selected modules and
never uses discovery as a fallback. Legacy discovery fingerprints stay
stable. Not a general command shell, arbitrary test framework or agent tool.

### Save exact focused unittest recipes

**Fixture-tested locally; real hosted qualification required.** Closed
version-two recipes save a canonical exact case list for a private
workspace and match direct runner previews. The terminal reads the same
case list and receipt comparison remains offline. Version-one discovery
recipes are unchanged. Starting a run still needs a separate fresh pin.

### Inspect one interrupted job without replay

**Integration-tested on local SQLite; native PostgreSQL CI required.**
The exact-job diagnostic reads queue and bounded tool lifecycle evidence
in one scoped statement. It distinguishes an expired recorded lease, an
unresolved tool start and an inconclusive or truncated history. It does
not infer real-world effects or grant retry authority.

- **Locally integration-tested: compare an exact declarative plugin upgrade.**
  Separate CLI processes install the baseline, compare the independently
  pinned candidate and resume the existing workflow under its original pin.
  Changed skill requirements and notice declarations are reported without
  private text. No auto-upgrade, rebinding or executable extension support.

- **Implemented with local contract tests: exact Node project test execution.**
  Explicit Node source and test files use a separately reviewed run digest
  with a fixed offline Docker policy and bounded output. Native Docker
  pass/failure, child-process denial, stale refusal and cleanup evidence
  are tracked separately. No package installation, general Node terminal
  or agent-executable tool is introduced.

- **Partial native Docker evidence:** the exact Node project baseline and
  child-process denial passed in sandbox job 146357466263. The stale run
  stopped before backend access but returned the wrong CLI exit code.
  Local subprocess coverage now enforces the same exit code under both
  entry points. Full native regression and cleanup witness still required.

- **Locally fixture-tested offline Node package inputs:** one exact script-free
  package archive can be reviewed alongside a Node test without npm, registry,
  package scripts or transitive resolution. Docker evidence must separately
  confirm missing-package, pinned pass, changed archive refusal, approved
  regression and cleanup.

- **Integration-tested exact offline JavaScript package input:** sandbox job
  146373903321 on 47741625453 ran all seven cases, resolved the one reviewed
  package without npm, and observed absence, stale refusal, the separately
  approved failing assertion and cleanup. No general npm dependency graph.
- **Implemented with local contract tests: reviewed Bash batch execution.**
  One pinned, operator-selected script and its explicit input set can run
  in the immutable networkless Linux amd64 backend, with private bounded
  scratch, optional streamed output and no host fallback. Native Docker
  evidence is tracked separately from the already verified fixed PTY.

### Disposable local Git work

- **Integration-tested locally:** reviewed committed file selection seeds an
  independent Git branch. A real follow-up commit leaves the original
  commit, index, worktree bytes and config unchanged. Ordinary text-only
  stage pins cannot cross into Git mode. Existing linked worktree/remote
  workflows are fixture-only; live GitHub writes and general worktree
  management remain open.
- **Integration-tested in GitHub Actions 47747702340:** all five jobs passed.
  The Bash witness observed the exact official Linux amd64 image's index
  ID and four pinned layers, actual streaming and scratch access, stale
  refusal, exit 7, a deadline and container cleanup. This is batch
  execution, not an interactive or model-dispatched terminal.

### Exact local artifacts

- **Integration-tested in GitHub Actions 47750670271:** standalone
  disposable Git workspace and real independent commit. Seven tests
  plus one Docker skip in the test job; all eight ran in the sandbox job,
  including the original Docker committed baseline and stale refusal.
  Hosted browser ran 13 tests; native Bash, Node, Compose and PostgreSQL
  were retained.
- **Integration-tested locally:** operator Chromium validates one pinned local download
  anchor; a separate bounded anonymous GET transfers the exact binary into
  private non-overwriting storage. Native local HTTP and filesystem
  controls cover deliberate failures. Broad browser downloads, arbitrary
  URI schemes, credentials and durable browser sessions remain outside
  this path.

### Closed offline Node package sets

- **Integration-tested in hosted run 47753216280:** all five jobs passed.
  Actual Chromium checked one exact download with only two anonymous
  GETs, and four artifact cases and all 13 console cases passed.
  Existing native Git, Bash, Node, Python, Compose and PostgreSQL
  witnesses remained green.
- **Fixture-tested:** two to four independently pinned Node packages
  form one exact closed dependency graph and feed the existing reviewed
  test runner without package-manager execution. Native inert Node
  exercised missing imports, a resolved package-to-package import and
  a regression. Native Docker admission and cleanup require hosted
  proof. General lockfiles, registries, hooks and per-package mediation
  remain outside the tested set.

### Reusable Bash jobs and completion receipts

- **Integration-tested in hosted run 47755808000:** all five jobs passed.
  Native Docker checked all six exact offline Node package-set cases,
  including cross-package imports, absence, stale refusal, regression
  and cleanup. Existing browser artifact, Bash, Python, Git, Compose
  and PostgreSQL witnesses remained green.
- **Fixture-tested:** a saved operator Bash selection previews current
  bytes, requires a distinct exact composite run pin, and can reopen
  a completed redacted receipt offline. Wrong workspace, changed
  descriptor, prior pin, deadline and competing receipt are distinct.
  Native Docker confirmation of the new recipe/receipt loop is pending.

### Simulated Vercel deployment inspection

- **Integration-tested in hosted run 47758312095:** all five jobs passed.
  Native Docker ran six saved Bash recipe tests with exact receipt
  reopen, separate nonzero completion, deadline without receipt and
  independent cleanup. The original direct Bash and Node closure,
  browser artifact, Python, Git, Compose and PostgreSQL remained green.
- **Integration-tested locally against synthetic services:** one named
  private Vercel fixture profile yields a redacted read-only deployment
  result over real loopback HTTP. The selected tenant/project/deployment
  triplet must match. No provider endpoint, account credentials, active
  health probe, logs or deployment operations are integrated.

### Reviewed fixture candidate intake

- **Integration-tested in hosted run 47761528583:** all five jobs passed.
  The Vercel simulation passed all five cases with real loopback, exact
  scopes and redaction. It did not contact an actual provider.
- **Integration-tested locally against simulated inference:** a neutral
  candidate document can be reviewed, explicitly admitted, then run in
  separate, finite dependency-ordered batches using SQLite. Subprocesses
  verified distinct task workspaces and fixed role responses with no tool
  event. Candidate text does not select providers or permissions. General
  model-driven delegation, live planning and automatic retries remain open.

### Disconnected private Git receipt

- **Integration-tested in hosted run 47764356609:** all five jobs passed.
  Real SQLite admitted one exact workflow candidate and reopened separate,
  scope-free dependency batches. No tool invocation or approval rows were
  generated. The prior native witnesses remained green.
- **Integration-tested locally with trusted generated Git input:** the
  receiver creates a new bare repository, verifies both synthetic commits
  and keeps the existing source offline and unchanged. Existing or crossed
  destinations are refused. General Git bundle ingestion, live GitHub
  mutation, merging and worktree management remain separate.

### Reviewed TypeScript checks

- **Integration-tested in hosted run 47768201120:** all five jobs passed.
  Real Git reopened the verified disconnected private transfer without its
  original checkout. All ten native export and receiver cases passed.
- **Integration-tested locally against pinned TypeScript:** exact selected
  sources are analyzed in a virtual project. Native checks confirmed
  clean, wrong type, omitted import and bounded diagnostics, without
  execution or printing source. Separate immutable Docker integration
  awaits hosted evidence. Full project type checking and external
  declaration resolution remain open.

### Scoped Railway GraphQL deployment simulation

- **Integration-tested in hosted run 47772028303:** all five jobs passed.
  Native Docker confirmed the pinned TypeScript check's clean, omitted
  import, wrong type, stale refusal, no execution and removal outcomes.
- **Integration-tested locally against synthetic services:** Railway
  observation sends one reviewed anonymous GraphQL query and checks the
  selected project, service, environment and deployment. Real loopback
  tests observed closed output, refused partial errors and redirects, and
  did not contact a hosted provider. Provider identity, live credentials,
  deployment actions and logs remain open.

### Offline Bash output review

- **Integration-tested in hosted run 47775254655:** all five jobs passed.
  Five real Railway loopback cases checked the exact GraphQL query and
  refused partial errors. No hosted Railway service was contacted.
- **Fixture-tested locally:** later clients verify a private captured Bash
  stream against its exact receipt and page escaped text without Docker.
  Metadata-only checks, stale/crossed inputs and incomplete streams do not
  disclose output. Hosted Docker witness is pending. Live detachable
  terminals and process replay are not enabled by this path.

- **Per-node simulated agent identities:** integration-tested with separate
  SQLite CLI processes; an exact reviewed candidate assigns revisions to
  named nodes. No live identity enrollment, provider assignment, or tools.

- **Integration-tested pinned static HTML fields:** real Chromium CLI
  returns only explicitly selected visible text from exact reviewed
  loopback HTML. One anonymous document GET, no network relay from
  Chromium, page scripts, dynamic field evaluation, or external browsing.

- **Integration-tested exact multi-file Git patch intake:** separate
  commands import, verify, and materialize a reviewed tracked-file diff.
  A real Git oracle matches the exact result; original HEAD, index,
  and source files remain unchanged. No live branch apply.

- **Integration-tested terminal review of a multi-file patch:** real
  Textual and local Git enumerate reviewed changed paths, then verify
  and page an explicitly selected escaped diff. No automatic reads,
  patch application, Git mutation, or task approval.

- **Integration-tested local startup doctor:** real CLI against new and
  existing private state paths. Checks workspace identity and optional
  distribution metadata without SQLite connection or service startup.
  No live database health, credential validation, or platform acceptance.

- **Integration-tested simulated Railway deployment logs:** exact
  cursor selection over real anonymous loopback, fixed code and level
  projection, no credentials or automatic paging. Not a live provider.

### Exact literal sites in the terminal Source tab

**Integration-tested locally:** real Textual operator navigation over the bounded exact local scan, with metadata-only pages, explicit digest-checked continuation and one independently pinned line open. Stale pages and lines are refused; partial bounds remain visible. No persistent semantic index, web/remote bridge, or expanded read authority.

### Exact saved Bash recipe in the terminal

**Integration-tested locally:** real Textual navigation previews only a selected private file pinned by its recipe digest. Reports confined file names and hashes, timeout and pinned image without a launcher, daemon or Git/GitHub access. Does not imply general interactive shell sessions.

### Actual offline npm package installation

**Fixture-tested:** pinned two-package synthetic v3 lock and local archives, including absent-transitive and wrong-integrity controls verified against real local npm on temporary generated inputs for development. **Hosted evidence pending:** actual three-scenario Docker execution, no lifecycle hooks, imports, and verified removal. No project installer, remote registry, npm resolver parity, or runtime tool registration.

### Offline npm lock operator review

**Integration-tested locally:** explicit CLI reads one minimal npm v3 flat local closure, then separate exact manifest/lock pins enable verification of private selected archive SHA-512 integrity and package metadata. Not a general resolver, installer or vulnerability scanner. Separate prior native Docker fixture passed all five jobs in 47873731106, including all three actual npm scenarios.

### Exact linked worktree in a disposable Git snapshot

**Integration-tested locally:** real Git creates a fixed candidate branch linked to the new snapshot only. It reopens after atomic publication, and committing in the candidate leaves the source and primary branch unchanged. Not a general Git worktree manager, live source mutation or push.

### Composed reminder and out-of-band fixture approval

**Integration-tested locally:** actual loopback Telegram-style delivery followed by a separate ephemeral signer and exact broker decision over reopened SQLite. Verified acknowledgement without authority, deny without effects, and unconfirmed lost acknowledgement with independently valid review. No live transport, real user-presence proof, or Vault acceptance.

### Agent-facing integrated acceptance

The fixed two-file broker coding path has real Git/worker/ledger/signature
evidence with a recording backend; native Docker witness is required in CI.
It makes local edits and tests through the model-facing broker rather than
an operator. It does not qualify arbitrary agent terminals, dependencies,
worktree management, browser/connector tools or external mutations.
Trusted profile limits are implemented; global Sanhedrin hold and real
human clearance, independent Vault acceptance and physical device acceptance
remain unverified/open. See [scope and evidence](AGENT_CODING_ACCEPTANCE.md).

### Sanhedrin hold

Enrolled single-host SQLite broker, worker, queue, local workflow and recurrence
admission: implemented and integration-tested with synthetic control keys.
See [hold coverage](GOVERNANCE_HOLD.md). Full actuator coverage, actual human
presence and notification, governed PostgreSQL and multi-host operation,
independent Vault acceptance: open. Operator-only external tooling is not
governed agent capability.

### Standalone hold coverage

Enrolled Bash and PowerShell batches, approved Python tests, named connector
CLI actions, API and Textual startup share the SQLite fencing policy. Local
signed control and notification inspection are separate from execution.
Native Bash qualification is separately required. Since 2026-12-12 the
interactive Bash PTY fixture, direct MCP peers (stdio and loopback HTTP), the
enrolled MCP servers and seat MCP inspection share the same fencing:
integration-tested with real peer and runner processes on Linux, and the
real attached-container case with native Docker in hosted CI (run
48979626813). Other standalone executors (listed in GOVERNANCE_HOLD.md), delivered
alerts, live human presence, multi-host governance and independent Vault
acceptance remain open.

**Seat image and allow-listed installs (2026-12-15).** `infra/seat/Dockerfile`
builds one shell image with Python 3.12, Node 24, Bash and PowerShell 7.6.10
from digest-pinned bases and Microsoft's published SHA-256; hosted CI builds it
and runs all four in the real networkless shell (Integration-tested, sandbox
job). `deps.install` installs a Python package named in the operator's
`allow.txt` from the wheels in `--seat-packages DIR`, with no index and no
network, into `.seat-packages/python`, which the shell puts on `PYTHONPATH`
(Fixture-tested with a stand-in Docker; Integration-tested in the real seat
image in hosted CI). Missing: Node and PowerShell package installs.

**OpenAI-compatible local servers (2026-12-15).** `--model-protocol openai`
talks to `/v1/chat/completions` (llama.cpp's server, vLLM, LM Studio) on
literal loopback with no API key, beside the Ollama adapter, using the same
one-address transport and framing checks (`openai_compat.py`). A seat task
completes through a synthetic peer (Fixture-tested over real loopback HTTP).
Missing: streaming replies on this protocol, and a run against a real server.

**Seat skills (2026-12-15).** `skill.list` and `skill.load` let an open seat
list and read Markdown skills from the project's `skills/` folder and from
the operator's private `--seat-skills DIR`, through `local_skills.py`'s
origin and byte rechecks (Fixture-tested). Skills are reference text: nothing
in them runs, installs or grants. Missing: skill-provided scripts or tools.

**Remote reach for the web API (2026-12-15).** `xenteck-api --host 0.0.0.0
--tls-cert C --tls-key K --server-name NAME` serves HTTPS beyond loopback; any
non-loopback address without TLS and a server name is refused at startup, the
key must be a private file, and every request still needs the operator token.
The scoreboard serves the real API on every interface and reaches it at the
host's own network address: 200 with the token, 401 without, nothing over
plain HTTP (Fixture-tested with a throwaway certificate). Missing: a test from
a second machine, certificate issuance, and client certificates.

**Seat web search and controlled browser (2026-12-15).** `--seat-search
ORIGIN` gives an open seat `web.search` through the operator's own SearXNG on
literal loopback, each query approved (Fixture-tested against a stand-in
service over real loopback HTTP). `--seat-browser PATH` gives it
`browser.open`: a real headless Chromium with no network of its own opens one
approved public https page; the runtime fetches only that origin's GET
requests from the checked public address, refuses the rest and lists every
request (Integration-tested with real Chromium against a stand-in origin:
the page's script ran; loopback, WebSocket, worker and popup traffic reached
nothing). Missing: clicking, typing and multi-page sessions; a run against
the public internet and a real SearXNG.

**The seat's own GitHub (2026-12-25).** `--seat-github FILE` gives an open seat
one separate GitHub account: clone, push its own branch, open a pull request,
read issues and GitHub Actions results; merge, make public and create always
ask (Integration-tested against a stand-in on loopback with a made-up token;
the real GitHub is Unverified). Missing: the solid room.
