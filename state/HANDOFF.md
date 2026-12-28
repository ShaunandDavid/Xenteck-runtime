# XenTeck review branch handoff

This is the public engineering handoff for draft PR #1. Read [AGENTS](../AGENTS.md), the [plan](../docs/MASTER_PLAN.md), [capability matrix](../docs/CAPABILITY_MATRIX.md), [work queue](TASKS.md), [decisions](../docs/DECISIONS.md), [tests](../docs/TEST_MATRIX.md) and [security boundaries](../docs/SECURITY.md).

The working checkpoint includes scoped Python declaration lookup, static import inspection and large UTF-8 file paging in the CLI and agent broker. The navigation tests verify returned locations, grants and failure cases without importing a project module. Existing two-file review and same-workspace SQLite restart rehearsals remain intact. Local tests are not physical-device or production authorization acceptance.

The disposable Git rehearsal now verifies a reviewed linked-worktree commit against a generated bare remote and an independent clone, and checks fast-forward and divergence. Continue with isolated execution lifecycle and the remaining project Git and connector workflows. Keep general command execution off until isolation is validated, use synthetic data for service connectors, and keep live external privileges disabled. No protected branch merge, model selection or spending. The independent Vault and final operator acceptance remain required for the same release.

The ranked-search CLI and broker now filter by language family while preserving the existing unfiltered interface. Exact source locations were checked across Python, JavaScript, TypeScript and PowerShell. The locked local suite discovered 204 tests: 160 passed and 44 opt-in fixture skips. No code is executed or modules imported by ranked discovery. Next: qualify a pinned JS/TS parse-only worker on an isolated backend; no project configuration, module resolution or host fallback.

Ranked search now attaches the source digest and the exact-line command refuses stale bytes, offset mistakes and excerpts that exceed audit limits. Local tests: 207 discovered, 163 passed, 44 opt-in skips. CI 47353526573 passed all five jobs for the previous mixed-language filter change. A pinned JS/TS parse-only workload still needs isolated CI qualification, and general shell and live credential access remain disabled.

Operators can now list one selected private test receipt store offline. Result rows and directory scans are bounded and missing or damaged receipts never imply a live or completed process. Local locked verification: 210 discovered, 166 passed, 44 opt-in skips. Docker CI must confirm listing a real streamed run before and after cancellation. Next: add a bounded receipt review to the local operator experience without exposing filesystem selection or any process control to the agent/API.

The local terminal cockpit now offers an opt-in Test runs tab. It reads bounded receipt metadata only, on tab open or F5, and neither contacts Docker nor grants process authority. Local locked verification: 213 discovered, 169 passed, 44 opt-in skips. Prior CI 47357451225 independently verified the offline CLI against real Docker test runs. Next: keep live output separate from saved metadata and qualify a scoped operator workflow around the existing fixed runner.

Offline comparison distinguishes matching versus differing approved snapshots, repeated copies of the same run ID, and recorded pass/fail transitions. The local locked suite discovered 215: 171 passed and 44 opt-in skipped. Previous cockpit CI 47359954374 passed every job. Next isolated-workload dependency: independently qualify a pinned parse-only JS/TS fixture on real networkless CI, with no workspace module or config resolution.

Pinned Node and integrity-checked TypeScript 5.9.3 synthetic parser qualification passed eight local scenarios without loading input code. No Docker was available for local isolation testing. CI now builds the trusted fixture separately and must verify limits, loopback-only networking and exact results. Python regression suite: 215 discovered, 171 passed and 44 opt-in skips. Next: wait for isolated evidence before accepting confined operator-selected source in a separate CLI path.

CI 47367146018 passed all five jobs and published the eight-case synthetic syntax artifact 15856879179. A new preparer records only the exact locally built parser in a new private enrollment. Local locked verification: 218 discovered, 174 passed, 44 opt-in skips. Next: verify the enrolled Docker fixture before building the one-file CLI; use a confined reader, fixed backend, bounded validation and no host fallback.

Enrolled parser qualification passed CI 47370506584 and artifact 15857024835. The new operator JS/TS lookup is wired to the same fixed isolation backend with host-anchored provenance and caps. Local locked verification: 223 discovered, 178 passed, 45 opt-in skips. Next: confirm the end-to-end operator CLI succeeds in actual Docker CI and use verified navigation in a disposable development workflow; do not expose agent or API authority.

Previous operator JS/TS CI 47374474273 verified real confined TSX lookup and all five jobs. Added a mixed Python/TS synthetic navigation rehearsal and digest pinning before parsing. Local locked suite: 224 discovered, 179 passed, 45 opt-in skips, including the Docker-only branch. Next: verify the mixed-language CI artifact, then advance practical version control with a bounded local or simulated GitHub workflow rather than assuming live access.

The mixed-language workflow passed all five CI jobs in 47377275777 and uploaded artifact 15861347865. The new GitHub REST-shaped metadata fixture reads two private inert bodies, validates the exact expected head and reports capture limits. Local locked suite: 228 discovered, 183 passed, 45 opt-in skips. Next: verify the synthetic CI artifact and qualify a strictly local transport without live GitHub access.

Offline GitHub CI 47380480495 passed all five jobs and produced artifact 15863392353. The new loopback transport exercised two fixed GETs and all seven positive and negative controls locally. Full locked local suite: 231 discovered, 186 passed, 45 other opt-in skips. Next: independently verify the loopback CI artifact and demonstrate how a locally reviewed Git head can be correlated with simulated checks without granting live authority.

The real GitHub-style loopback fixture passed all five CI jobs and uploaded artifact 15866571503. Local Git/metadata correlation now verifies exact reviewed vs newer vs unpublished commits with synthetic checks. Local full suite with the socket check enabled: 232 discovered, 187 passed and 45 opt-in skips. Next: verify the correlation artifact, then improve a separate operator Git capability like disposable conflict recovery.

Exact-head Git metadata correlation passed all five CI jobs (47388312742), including the stale-head assertion, and published artifact 15867438984. The new generated Git conflict rehearsal observed all three index stages, refused a dirty start and stale preview, restored exact state after abort, and committed only the intended resolution with both expected parents. Locked local verification: 234 discovered, 189 passed, 45 opt-in skips. Next: verify conflict CI, then expose bounded read-only conflict inspection for an explicitly selected trusted checkout; keep any abort or merge fixture-only.

Disposable Git conflict recovery passed all five jobs in CI 47391929060, including the exact abort, retry and resolution test, with artifact 15870269326. The new operator-only conflict view handles actual content and modify/delete conflicts, omits protected names, refuses linked metadata and oversized listings, and leaves index, refs and working bytes intact. Locked local suite: 239 discovered, 194 passed, 45 opt-in skips. Next: verify this operator CLI in CI, then qualify a separate practical execution capability without adding host fallback or model authority.

Operator Git conflict inspection passed all five CI jobs in 47394920009, including exact index witnesses, privacy omission and four negative/boundary cases. Added a pinned fixed Node test suite with isolated Docker CI, exact TAP and exit verification, and distinct normal/intentional-regression scenarios. Local locked Python verification: 243 discovered, 198 passed, 45 opt-in skips. A standalone diagnostic with the committed Node fixture differentiated the arithmetic outcomes and correctly failed the Docker-only isolation assertion in both host runs; no Docker locally, so it is not isolation evidence. Next: verify the actual Docker job and artifact, then add an exact operator-reviewed JS test snapshot workflow only behind a proven no-host-fallback backend.

Real isolated Node qualification passed all five CI jobs in 47398586103 and published artifact 15876101659. The baseline passed 3/3 with exit 0; the planned regression passed 2/3 with exit 1, including an isolation check pass in both scenarios. Added `xenteck node-tests` preview and verification with exact file bytes, workspace binding and stale rejection. Local locked final verification: 249 discovered, 204 passed, 45 opt-in skips. The console entry point independently matched a two-file selection and rejected the same selection after the source changed. Next: verify snapshot CLI CI, then rehearse approved immutable staging and local imports on synthetic content without exposing operator or model execution.

The JavaScript selection CLI passed all five jobs in CI 47402601022, including all six preview and verification tests. The new fixed synthetic staging rehearsal packages the single captured byte set that matches its preview, independently checks the exact private archive and preserves the source. It rejects stale and moved selections, redirected or occupied targets, linked files and altered or unexpected entries. It does not execute JavaScript or accept an operator workspace. Local locked suite: 254 discovered, 209 passed, 45 opt-in skips. Next: verify the CI staging artifact, then connect only fixed committed relative-import fixture bytes to the pinned isolated Node backend and verify exact synthetic results.

Exact synthetic Node staging passed all five jobs in CI 47405986036 and published artifact 15879992561. The new staged ESM fixture pins the archive and build contexts, refuses stale bytes before Docker, and changes only the imported sibling between the two fixed cases. Local locked suite: 258 discovered, 213 passed, 45 opt-in skips. Context checks ran locally; actual Docker execution is required in CI and not claimed here. Next: verify the staged ESM artifact and exact Docker logs, then improve the operator-only private candidate handoff without enabling general JavaScript execution.

The fixed staged ESM relative-import path passed all five jobs in CI 47409022496 and published artifact 15882420134 on exact SHA 57d0fa7. Actual Docker evidence: baseline 3 passed, deliberate imported-sibling regression 1 failed, stale refused before build; isolation passed both runs. Added operator-only `node-tests stage` and `inspect-candidate` for exact private no-overwrite archives. Offline inspection requires both digests, validates canonical bytes and emits metadata only. Local locked suite: 262 discovered, 217 passed, 45 opt-in skips. No operator archive executes. Next: verify the handoff in CI, then bind reviewed inputs to an independent operator execution contract without adding live authority.

Operator candidate handoff passed all five jobs in CI 47411624432, including all four real CLI cases. Added private `node-tests review-run` and `inspect-run-review`, which bind both candidate digests, workspace, unique short-lived review, and a pinned proposed Node workload/policy. Verification is still unauthorized and opens no daemon. Final locked local suite: 266 discovered, 221 passed, 45 opt-in skips, including actual CLI verification without optional dependencies. Next: verify the review CLI in CI, then qualify a concrete fixed project-test launcher identity against exact isolated synthetic evidence.

Exact Node run review passed all five jobs in CI 47414559153, including four real CLI and rejection tests. Added a private fixed-synthetic-only Node backend enrollment: verify pinned host/container inputs, run both passes/regression fixtures, bind immutable image and local socket, then independently recheck a short-lived record. Local locked suite: 271 discovered, 226 passed, 45 opt-in skips. Local tests checked the policy contract; real Docker enrollment and a fresh-process recheck are required in sandbox CI. No operator candidate or live authority is enabled. Next: verify this artifact, then rehearse the joint review/backend binding on generated inputs only.

Fixed Node backend enrollment passed all five jobs in CI 47417338852 with artifact 15883364409 on exact SHA 04a8015. Docker ran both cases and a fresh CLI verified the enrolled local identity. The new synthetic joint rehearsal reconciles an independently read candidate, exact expiring review, and enrolled backend. It refuses seven mismatch cases, including forged authority with a recomputed checksum; no candidate executes. Local locked suite: 274 discovered, 229 passed, 45 opt-in skips. Next: verify the joint CI evidence and rehearse distinct one-time review authorization on generated state only, without exposing a launcher or using live credentials.

Joint Node review/backend evidence passed all five CI jobs in 47420826829 and uploaded artifact 15887455013 on exact SHA df774d0. Added the next independent rehearsal: real ephemeral Ed25519 approval over the exact generated Node binding, reopened SQLite, and only one private durable receipt. Unsigned, wrong scope/backend/digest, stale, replayed and changed-after-signature cases do not publish receipts. Local locked final suite: 277 discovered, 232 passed, 45 opt-in skips. The local backend identity read is doubled; sandbox CI must use actual enrolled Docker. No candidate executes and no live actor is authenticated. Next: verify the CI artifact, then choose the next practical isolated workflow without relaxing authorization.

## Signed staged Node run

Previous synthetic receipt passed all five CI jobs (run 47423686946) without running a candidate. A separate fixed ESM workflow now builds and verifies the staged image before signing and rechecks the pins at consumption. Sandbox CI must observe exactly one container start after approval, none before or on replay, and 3/3 tests with exit 0. Operator launch and production identity remain disabled.

## Verify captured Python test streams

Signed staged Node CI 47426394138 passed all five jobs on d3b5665c25f85d9fc1f379a204175b4223bc50ae, with one observed Docker start after approval and worker reopen, none on replay, and 3/3 tests. The Python CLI now checks captured JSONL against a saved private receipt. Required sandbox CI must exercise real approved pass and deliberate-failure streams and stale/crossed refusal. Never publish captures or treat identical streams as proof of origin.

## Python use navigation

Python stream reconciliation CI 47429747738 passed all five jobs, including real pass/regression match, stale approval and crossed transcript rejection. The operator source CLI now lists unresolved Python name and attribute uses and can reopen exact lines using the reported SHA-256. Restricted reads and model/API scope are unchanged.

## Cooperative fixture-session cancellation

Python navigation passed CI 47432193401. A Linux-only fixture exercises independent observation of a running test, an exact cancellation request from a separate client, and a verified cancelled receipt and cleanup. Required Docker qualification must prove the real workflow. No project CLI cancellation, detached owner recovery or live access.

## Reviewed synthetic file move

CI 47435581837 passed all five jobs and observed the exact Docker session cancellation from a later client with replay refusal and removal. The next published code rehearses an exact file rename with real local Git and a reverse commit restoring the baseline tree. Required CI should publish synthetic evidence. No project paths or remote mutation are enabled.

## Operator move preview

All five jobs passed for exact Git move/reversal CI 47438966352; artifact 15897040376. The source CLI now previews and rechecks a one-file move with exact content and directory pins and absent-destination checks. No bytes are moved and a matching preview grants no authority.

## Private move staging

Move preview CI 47442090148 passed all five jobs and four new tests. The new operator staging command copies only reviewed bytes into a fresh private candidate, verifies the staged content and rechecks the original paths. It does not perform the move or authorize any apply.

## SQLite recurrence

Private move staging passed all five jobs in CI 47443966489, including all four
focused cases. A separate operator SQLite schedule now persists one exact due slot
and task/job in a transaction, coalesces missed slots, and supports pause and
cancellation. A dedicated worker can reopen and process only the fixed no-tool
heartbeat. No timer service or PostgreSQL recurrence is enabled.
Locked local suite: 308 discovered, 261 passed, 47 opt-in skips. All six
recurrence cases passed, including independent concurrent clients and worker reopen.

## PostgreSQL fixture recurrence

SQLite recurrence passed six focused cases and all five jobs in CI 47446285798.
The v6 PostgreSQL migration and the fixed scheduled heartbeat share the existing
lease and transaction rules. Required branch CI tests the actual v5 upgrade, two
independent tick clients and a separately reopened worker, while preserving an
ordinary queue record. The cloud executor cannot open the local fixture Unix
socket; do not mark the new PostgreSQL path verified until that CI evidence exists.

## Workspace-scoped task history

PostgreSQL recurrence passed all five jobs in CI 47449108503, including a real
migration, independent tick-client race and one separate worker completion.
Task history adds exact workspace-filtered summaries to the authenticated
operator API and console. SQLite API scenarios passed locally. Verify actual
Chromium interaction and PostgreSQL history queries in this branch's CI.

## Local OpenAPI connector

Task history passed Chromium and PostgreSQL CI 47451033532. The new OpenAPI
connector previews and pins exact reviewed catalog bytes and performs only its
anonymous GET at the configured loopback origin. Local real CLI testing observed
correct typed query encoding, with no redirect or stale-catalog follow-up.
Required branch CI repeats that fixture. General OpenAPI, live services, credential
broker integration and model-facing tools remain open.

## Private viewport screenshots

OpenAPI CI 47453168137 passed all five jobs with the exact anonymous GET and refusal
evidence. The local preview CLI now also stages a fresh, bounded viewport PNG
in a private directory outside the work. Node publication tests passed; actual
Chromium capture awaits the required branch CI.
The pinned Chromium binary is absent locally and its CDN download returned
HTTP 403. No unpinned browser fallback was used.

## Markdown skill discovery

Private screenshots passed real Chromium CI 47455802048, including both viewport
PNGs and no output on a redirect. The CLI now supports explicit project and
private global Markdown inventory and exact reviewed text display. Collision
handling, bounded reads, stale input and untrusted content are covered by
generated local tests. Runtime context attachment and executable plugins remain
separate open issues.

## Reviewed Markdown task attachment

Discovery passed all five jobs in CI 47457724637. The dedicated scope-free skill
fixture now persists one exact reviewed reference atomically; a reopened engine
witness sees the original Markdown only in user context and observes read/write
denials. Five focused local cases passed; the native PostgreSQL cases still need
exact-head branch CI evidence. Next: a reviewed local lifecycle for isolated
extensions, with no agent permission changes or unchecked executable loading.

## Reviewed local plugin versions

CI 47460228057 passed all five jobs on the prior reviewed-skill checkpoint,
including both native PostgreSQL scenarios. The local plugin lifecycle now
installs exact manifest and catalog bytes in one private artifact. Five local
CLI cases verify workflow restart, denial without the exact version or scopes,
and non-overwriting publication even across competing processes. New
exact-head branch CI remains to verify. The next useful capability is a
bounded, explicitly reviewed browser interaction in a trusted local preview,
with no new egress or page-script execution interface.

## Trusted preview button activation

Prior plugin CI 47462288973 passed all five jobs and all five lifecycle cases.
The preview CLI now activates one exact native non-submit control and verifies
a new exact visible cue, while closing the request relay from the baseline
through shutdown. The local guard tests and web build passed. The pinned
Chromium binary could not be installed locally (the official download was
denied), so the required live automation and request observations must be
verified in exact-head branch CI. Next: pursue a real persistent PTY fixture in
the existing isolated execution backend, without host shell fallback.

## Fixed isolated Bash PTY

All five jobs of CI 47464035106 passed. Real Chromium observed a new cue
after one explicit native button activation, refused unsafe controls and
interaction requests, and passed the existing private capture regression.
Five local PTY tests passed, including actual OS PTY framing, inspection
drift and terminal-output limits. Real Docker has its own required CI step
for same-process state, intentional refusals and cleanup; no local Docker
is installed. Next: verify that exact push and advance an actual reviewed
file operation in a separate disposable candidate rather than modifying an
operator checkout.

## Reviewed reversible candidate move

Exact PTY CI 47465647896 passed all five jobs. Real Docker preserved same-Bash
state over two separate data sends and proved the four fixture containers
were removed. The new move path uses one disposable private copy, independent
forward/reverse review, atomic no-overwrite rename, and post-operation
reconciliation. Six real-filesystem cases pass locally; verify exact branch CI.
Next: advance model-neutral vector retrieval for code without choosing or
calling a real embedding model.


Move CI 47467446396 passed all five jobs, including the six real candidate transition tests. Cockpit polling now safely skips an absent Textual screen; unrelated errors still surface. Next X05: exact confined source bindings for fixture-vector ranking, separate from lexical search. No model choice or live privilege.


Terminal CI 47468807722 passed all five jobs and both teardown controls. The separate source vector fixture ranks explicit pinned lines without an embedding model, external I/O or excerpts. Next: connect existing pinned navigation, candidate patch and isolated test operations in a disposable cross-file impact review. Never treat a vector score as authority or proof of relevance.


Exact vector CI 47470340597 passed all five jobs and all six cases. Pricing and shipping now verify source site pins and reviewed isolated test snapshots. Verify new sandbox CI on the draft branch. Next: exact read-only second-client execution status without process-control authority; avoid duplicating receipt history.


Exact source-to-test CI 47471694041 passed all five jobs and the real Docker pricing/shipping controls. New Bash PTY observer separately reports created, running, exited, not listed, or unknown from a private exact binding. Verify the new sandbox CI. Next milestone: exact private lifecycle evidence, independent of general reconnect or execution authority.


Exact Bash observer CI 47473000090 passed all five jobs and real four-state observation. Optional private two-turn terminal history reopens offline without raw terminal data. Verify the new sandbox witness and prioritize the next practical operator path beyond fixed rehearsals without expanding external privilege.


Exact PTY history CI 47474937554 passed all five jobs and real offline reopen after Docker cleanup. New operator importers command returns bounded, digest-pinned static absolute import candidates. Next: connect source pins to a readable review path without broadening authority or pretending to resolve runtime dependencies.


Exact importer CI 47476412080 passed all five jobs and four navigation cases. The local cockpit Source tab now shows candidates and opens pinned lines without hash copying. Verify exact branch CI and next prioritize a practical operator Git review or connector usability dependency.


Exact terminal cockpit CI 47478152391 passed all five jobs. New check-candidate command independently reconciles the original bundle, selected source and materialized candidate. Next: a separately reviewed isolated runner preview keyed to those exact selected bytes.


Exact Git candidate reconciliation CI 47479836733 passed all five jobs. The preview now produces an existing runner-compatible test digest without executing anything. Next: an independent real Docker invocation on synthetic candidate tests plus changed-candidate denial, using the explicit exact review path.


## Reviewed Git candidate test execution witness

Candidate preview push CI 47481345928 passed all five jobs and all four preview cases. Added an opt-in real Docker witness for one generated candidate and one ordinary Python test. It uses independent preview and runner CLI processes, confirms unchanged bytes reach preflight and changed bytes stop earlier, and preserves the original Git HEAD, index, files, and review artifact. Do not count the Docker case without the exact sandbox job evidence. Next: improve named connector discovery and review offline without new credentials or connectivity.


## Offline named connector inventory

All five jobs on 47483100633 passed. The sandbox verified the exact reviewed candidate unit test in Docker and refused changed bytes before backend preflight. The offline inventory lists named profiles in one private store without exposing details or calling providers. Independent CLI tests cover restart, invalid profiles near healthy entries, forbidden entry types, incomplete inventory, and no network. Next: exact CI verification and bounded MCP reference discovery across multiple pages using disposable services only.


## Bounded curated MCP reference pagination

Offline connector inventory CI 47485065497 passed all five jobs and the nine targeted checks. The curated MCP client now inspects bounded later pages, filters by exact enrolled names and reports no partial absence on failure. Five focused cases include real subprocess stdio and authenticated in-process SDK HTTP. Check exact draft CI marker, then improve local terminal source navigation by connecting bounded lexical search to the existing exact-line review.


## Ranked source text in the terminal cockpit

Exact MCP paging CI 47486885432 passed all five jobs, including the real stdio marker and all five targeted cases. Added lexical search alongside Python import review. The UI retains only path, line and content pin, never opens a filename-only match, and clears results when search settings or selected bytes change. Focused Textual coverage uses actual interactions. Next: verify the exact terminal CI cases, then close another connector SDK gap using disposable local fixtures.


## Optional local OpenAPI response contracts

Ranked terminal search CI 47488933179 passed all five jobs, including all three new ranked review tests and existing importer cases. Added optional closed response validation to the pinned anonymous local GET. Real loopback tests verified matching responses, exact type rejection, no partial output and capped arrays. Schema-free catalogs remain usable and unvalidated. Next: verify exact draft CI, then add useful read-only health inspection for the disposable local Compose fixture.


## Read-only local Compose fixture status

Exact OpenAPI response contract CI 47490890115 passed all five jobs, including the real loopback marker and eight targeted cases. Added bounded Compose state inspection for the exact two labeled services, using filtered IDs and a fixed state/health projection. The real deploy fixture checks absent and post-recreation states separately from HTTP; Docker evidence remains pending until exact CI. Next: verify CI and expose an offline operator preview of planned workflow dependencies before queue creation.


## Offline workflow plan preview

The fixed Docker projection observed missing services and then the healthy runtime and unprobed gateway before and after recreation in deployment job 145591850821; the separate paused approval resumed. Workflow preview now validates local fixture declarations and shows stable dependency layers without creating runtime state, constructing providers or exposing prompts. Exact draft CI is next, then operator-facing workflow progress diagnosis.

Draft preview CI 47494065053 passed all five jobs and five new preview cases. Workflow progress tests actual branching outcomes, expired attempts, workspace binding and constrained SQLite access; check exact draft CI for migrated local PostgreSQL. No production state was used.

Workflow progress CI 47495627540 passed all five jobs, including three SQLite and two migrated local PostgreSQL CLI cases. Added the opt-in terminal view and three local pilot tests. Verify those on exact draft CI; no production privileges or physical device acceptance were exercised.

Terminal workflow review CI 47497419301 passed all five jobs and the targeted cockpit and PostgreSQL cases. Added a fixed offline wheel fixture; check exact CI for the real install, wrong-hash and missing-wheel refusals, and container cleanup. General dependency installation remains open.

Offline wheel CI 47498731576 passed all five jobs; sandbox 145607674437 proved real install/import, two refusals and cleanup. Added read-only Python dependency declarations and pin preview with five CLI cases; verify exact draft CI. A preview is not an installable lock or authority.

Dependency inventory CI 47500108804 passed all five jobs and five CLI cases; the sandbox still emitted the real wheel evidence. Added literal runtime pin comparison against local pylock metadata with five offline controls. Verify exact draft CI before announcing this capability as verified.

Local lock comparison CI 47501988902 passed all five jobs and five targeted cases, with real Docker wheel evidence preserved. Added an explicit bounded wheel-byte check and five local cases. Verify exact CI; no arbitrary wheel installs or artifact trust claims.

Exact wheel-byte check CI 47503510556 passed all five jobs and focused cases; real Docker install witness retained. Added an isolated fixed dependency-required project test with preflight proof and independent child outcomes. Check exact Docker CI for the missing-import, pass, regression and cleanup marker.

## Offline CI log diagnosis

Exact dependency-bound Docker CI 47505581193 passed all five jobs, including actual missing-import, installed-wheel pass, assertion regression and cleanup. The draft adds bounded offline CI-log diagnosis. Review six targeted tests and the complete exact draft check. Private capture digest and line anchors cannot prove runner origin or authorize execution. Keep the single release, independent Vault requirements and main unchanged.

## Linux PowerShell Core qualification

Exact CI 47507374152 passed all five jobs; six offline CI-log cases and the real Docker dependency witnesses passed. The next draft adds fixed PowerShell success, independent nonzero exit, and cleanup with an exact official image and inspected kernel/container limits. Verify real sandbox output before claiming execution. This is not native Windows acceptance, arbitrary execution, or new permissions.

### PowerShell image-identity checkpoint

Exact push 47509217459 pulled the pinned image but stopped before container creation. Corrected the config-only assumption to require one of two specific pinned Docker identity contracts. Eight local controls cover refusal and before/after identity; verify the separate real Docker image identity and full actual execution markers in the next exact push. Do not credit Windows, arbitrary script execution, or background terminal job support.

## Session-owned Bash background job fixture

Exact CI 47510601545 confirmed containerd manifest identity and actual Linux PowerShell pipeline, stopping error, isolation and cleanup. This draft adds a separate fixed Bash PTY background job protocol with owner-only wait, cooperative stop, and refusal. Require real sandbox output from this exact revision before crediting integration. General interactive process management, Windows and independent Vault remain release gates.

## Private review reminder fixture

Exact 47511950087 verified real Bash background owner flow and kept the prior four cases. Added a bounded in-memory synthetic review inbox, exact pending recheck, and an independent existing signed-approval witness. Verify the four SQLite cases and four native PostgreSQL cases on exact draft CI. No live external transport, real human enrollment or production approval behavior is added.

## Pending approval discovery

Exact push 47513609844 verified four private mock notices on SQLite and real PostgreSQL and retained the signed review requirement. New operator CLI reads only one workspace and reports bounded row and worker categories without proposal data. Verify exact SQLite and native PostgreSQL tests. No live external transport or production approval authority is enabled.

## Terminal pending approval discovery

Exact push 47515190598 confirmed six SQLite and four native PostgreSQL private lookup cases. Added a separate opt-in terminal panel bound to the existing SQLite store, with explicit Inspect, fixed metadata, and stale-result suppression. Verify six targeted cases on the exact draft. PostgreSQL lookup remains available in the CLI; no authority is added.

## PowerShell lifecycle diagnostic checkpoint

All six terminal pending review tests passed on exact push 47517046676. Its separate sandbox PowerShell test failed after manifest preflight without identifying the Docker phase. Added closed phase diagnostics, extended only the bounded container-create budget, and preserved existing isolation and cleanup requirements. Verify real sandbox before advancing document retrieval.

## Bounded local document capture

Exact push 47518458641 confirmed both real PowerShell witnesses and all six terminal panel cases. This draft adds pinned anonymous local document retrieval with an inert private snapshot and separate read-only offline verification. Seven focused tests include the actual loopback CLI. Verify the exact real CI marker; public endpoints, agent integration and release authority are unchanged.

## Explicit offline document citation

Exact 47520591869 passed all five jobs and the actual local anonymous document capture witness. This draft adds a separate deliberate offline line citation mode with exact source/snapshot and per-line raw-byte hashes. Four local tests and an actual guarded CLI passed; confirm the exact draft result. No public fetch or agent authority.

## Forward static Python dependency navigation

Exact 47522582688 passed all five jobs including guarded private citation and local capture. Added one-source rooted static Python dependency candidates with relative boundaries and exact hashes. Verify six local cases and actual guarded CLI on the exact draft. No interpreter or agent authority is added.

## Bounded local Python dependency walk

Exact push 47524146090 passed six guarded direct navigation cases and all five jobs. The next draft adds a small BFS of clear rooted local import candidates, exact byte anchors, cycles and explicit frontiers. Five local cases cover no execution, invalid paths, stale layout and limits. Confirm exact CI before crediting integration.

## Offline qualification evidence review

Exact 47526265719 passed bounded Python walk and all five jobs. The next draft adds a standalone reviewer for three pinned fixtures, recalculates control totals, and reports host blockers separately from absent release proof. Four local cases passed. Verify exact draft CI.

Exact push 47528198772 passed all five jobs, including the guarded offline evidence review. The new first-run command exercised exact synthetic permission and restore controls from a clean non-editable base installation. Verify all five jobs and the separate installed-base witness on this checkpoint.

Exact 47530515622 passed all five jobs, the guarded first-run tests and the non-editable base installation. New provider boundary cases reject malformed turns and verify exact approvals on both synthetic paths. Verify draft CI; no live inference, new transport or tool permission was added.

Exact 47532593567 passed all five jobs and preserved the guarded provider/first-run evidence. Five new synthetic local transport cases observe real peer disconnect, check invalid or truncated bodies, and retain approval/resume on valid fixed and chunked HTTP. Verify the draft run; no model or extra dependency was added.

Exact 47534611274 passed all five jobs and retained actual local inference disconnect and approval evidence. The new stdio tool review checks an enrolled name and schema pin, using a real synthetic peer with a no-call transcript. Check exact draft CI; no HTTP tool review, new credentials or tool execution added.

Exact 47537104502 passed all five jobs and real no-call MCP schema review. The new optional pinned read retains one confined fixture call and independently proves no calls on drift or ambiguous listings. Verify exact draft CI; no new dispatch scope or live provider added.

Exact 47539254897 passed all five jobs and the real pinned MCP read witness. The new F2 cockpit navigation passed three Textual keyboard cases, including opt-in pane and review boundaries. Verify exact draft CI; physical terminal acceptance is not established.

Exact 47541176806 completed all five jobs with the real terminal shortcuts, pinned MCP, installed CLI, local inference disconnect and isolated PowerShell witnesses. The terminal now searches and pages workspace task summaries by ID prefix, profile and state without opening tasks. Keyboard tests caught focus loss between pages and during tab switches; the final locked local run discovered 539 tests, passed 469, and skipped 70 opt-in cases. Draft CI must verify the same Textual controls against disposable PostgreSQL. No model, live authority or release acceptance was added.

Exact 47544255884 passed all five jobs and exercised the terminal's workspace history on both SQLite and PostgreSQL. Added the unlocked web console's deliberate Jump to section disclosure. Chromium passed all seven operator-console tests, including two widths with independent unchanged task and audit snapshots, a workflow draft check, and the separate two-file reopen review. Three preview tests also passed. Locked local regression: 539 discovered, 469 passed, 70 opt-in skips. Verify the exact draft browser job; physical device and independent Vault acceptance remain open.

Exact 47546244039 passed all five jobs, seven real Chromium console tests, the exact two-file artifact and prior runtime controls. The operator CLI now lists direct local branch commits and attached or detached HEAD without changing checkout bytes or mtimes. It verifies SHA-1 and SHA-256 cases and refuses malformed, symbolic, unsafe and overflowing results. Nineteen focused tests passed; locked local regression found 545 tests, with 475 passed and 70 opt-in skips. Confirm the exact draft Git witness in CI. No remote writes, new Git tool authority or live acceptance added.

Exact 47548378835 passed all five jobs, including the six branch inventory checks and the existing real Chromium and runtime witnesses. Added explicit operator-only comparison of two exact local branch pins. It recognizes equal, directional and neither-ancestor relations, returns bounded exact counts, checks pins again after the walk, and refuses shallow inputs or overflow. Twenty-five focused Git checks passed; the locked suite found 551 tests, with 481 passed and 70 opt-in skips. Verify the exact draft CI witness. No merge inference, mutation, connector privilege or physical acceptance was added.

Exact 47550561315 passed all five jobs, including the six pinned branch comparison cases. Added the operator-only changed-path preview over two exact local pins: bounded direct tree statuses, counted omissions, and no file contents or writes. The fixture verified ordinary and mode/type changes, no rename inference, hidden names, malformed diagnostics, drift and checkout preservation. Thirty focused Git checks passed. Locked regression found 556 tests, with 486 passed and 70 opt-in skips. Confirm the exact draft Git witness. No live privilege or release acceptance was added.

Exact 47552665081 passed five CI jobs including the real pinned changed-path witness. Added the opt-in terminal Repository tab, where deliberate branch listing and inspection reuse the existing read-only Git checks. Four focused Textual cases verified keyboard use, no checkout/ledger mutation, replaced Git directories, stale pins and discarded in-flight results. Locked regression found 560 tests; 490 passed and 70 opt-in cases skipped. Verify the exact draft terminal Git witness. No file contents, live privilege or physical acceptance was added.

Exact 47554742336 passed all five jobs including real terminal Git review. The opt-in Test runs tab now compares two explicitly selected private receipts from the displayed inventory. Four focused Textual checks exercised redaction, incomplete/unknown distinctions, store replacement, in-flight refresh and unchanged files and task state. Locked regression found 564 tests, with 494 passed and 70 opt-in skips. Verify exact draft CI. Neither raw output nor execution or backend observation authority is added.

Exact 47556952983 passed all five jobs and four terminal receipt comparisons. Added the terminal's opt-in preview for a single private recipe bound to the original workspace. It preserves exact CLI fingerprint parity, discards replaced/stale results, and does not start a Docker process or execute anything. Seven focused CLI/Textual checks passed; locked regression found 569 tests, with 499 passed and 70 opt-in skips. Verify exact draft CI. This adds no approval authority or release acceptance.

Exact predecessor CI 47559066325 passed all five jobs with five terminal recipe preview cases. The CLI now supports offline recipe-to-receipt comparison. Confirm exact CI and its unchanged-input witness; outstanding release requirements remain open.

Exact predecessor CI 47562938456 passed all five jobs and the offline recipe comparison witness. Confirm the next exact run's dedicated Git branch-file checks; independent release blockers remain open.

Exact 47566906830 passed four jobs and all six pinned file cases. The full test job exposed a terminal workflow inspection click-timing failure. Corrected fixture waits for the actual button-ready condition; confirm the next exact run before pursuing another feature.

Exact 47569068657 passed all five jobs. Confirm the next draft run's dedicated committed-text terminal witness and refusal cases. No Vault or live authorization requirements changed.

Exact predecessor 47572552165 passed all five jobs and the terminal committed-text witness. Confirm the next exact run's static recipe input review and refusal checks. Release blockers are unchanged.

### Saved Bash lifecycle review

The cockpit can inspect one private terminal rehearsal record after explicit selection. The seven focused checks cover the existing CLI and new Textual view. The preceding recipe input checkpoint passed exact CI 47574883156. Match new CI by exact push before calling this branch checkpoint integration-tested. No live process controls or native Windows acceptance.

### Concurrent isolated Bash qualification

The paired fixture verifies overlap, separate completion and refusal, and teardown. Local focused suite passed 15 with three live Docker skips. Match the exact new sandbox job before reporting real container evidence. Previous terminal history CI 47577307519 passed all five jobs. Live user sessions, Vault and independent release acceptance remain open.

### Local CLI workspace routing

Two disposable workspaces shared a private SQLite database across independent processes, with distinct input reads and independent approvals and writes. Local focused suite passed eight with four opt-in PostgreSQL skips. Previous live Bash overlap passed exact CI 47579316272. Match current hosted tests before reporting the new result as hosted CI-verified. This is not production tenancy.

### Model-independent context window

A reopened SQLite workflow resumed after many long tool exchanges, committed one approved write, and refused both replay and a separate denied write. Local focused suite passed 24 with three opt-in PostgreSQL skips. Previous workspace-bound CLI routing passed exact CI 47581920194. Check the matching new CI run before claiming hosted validation. Semantic compaction and independent release gates remain open.

### Compile-only Python batch

Four focused local checks passed, including input that AST parsing accepts but actual CPython compile rejects. The positive source has an observable side effect if executed; it did not occur. Check exact branch CI before claiming hosted validation. Previous context resume CI 47584406124 passed all five jobs. No new agent tools or privileges.

### Trusted browser table extraction

Pinned Chromium ran all fifteen local preview checks including real rendered table extraction and negative cases for requests, redirects and unsupported shapes. Previous compile-only CI 47586142810 passed all five jobs. Check this exact checkpoint in hosted CI before claiming hosted verification. No new dependencies, agent permissions or remote targets.

### Named CLI workspace profiles

Exact Chromium table CI 47588615726 passed all five jobs and four actual table checks with zero skips. Two real CLI profiles now reopen the exact task and review, refuse crossed and stale roots, and do not grant new authority. Verify hosted CI on this exact revision before claiming hosted coverage.

### Executable connector author example

Exact named workspace CI 47591060823 passed all five jobs, all four scope cases and retained browser/Bash/queue evidence. Real stdio discovery and exact reviewed reads work against the shipped virtual manual peer. Drift and unsupported actions are refused. The clean fixture does not provide third-party executable isolation. Inspect exact example CI before claiming hosted qualification.

### Fixed Python zipapp build

Contributor MCP example CI 47593179435 passed all five jobs and the three real author-example cases. Actual stdlib zipapp construction, repeated output, smoke and missing-entrypoint refusal passed on fixed local inputs. No local Docker binary was available; use the exact hosted sandbox job for real isolation and cleanup evidence. No working-tree code or new execution authority is admitted.

### Restart-safe workflow inputs

Exact zipapp CI 47595229565 passed all five jobs, including real Docker repeat build, smoke, missing-entrypoint refusal and cleanup. Workflow handoff revalidation passed real SQLite CLI cases. The optional local PostgreSQL fixture could not initialize its Unix socket under the current environment restrictions; confirm hosted PostgreSQL compatibility and all six new cases at exact head. No new database migration or authority.

### Foreground recurrence polling

Exact previous workflow handoff CI 47597333441 passed all five jobs, six new SQLite cases and the real PostgreSQL workflow suite. A local bounded process can now finish its exact selected fixture slot after restart and leave other schedules untouched. Verify the exact new PostgreSQL two-poller race in hosted CI; no daemon or runtime authority is enabled.

### Disposable SSH identity and refusal rehearsal

Exact recurrence CI 47599440577 passed all five jobs, including real PostgreSQL poller race and six SQLite cases. System OpenSSH and locked optional AsyncSSH passed four local contract/real cases including interruption cleanup. No live destination or credentials are admitted. Check the new hosted deploy-fixture step at exact head.

### Portable SQLite review recovery

Exact SSH CI 47601014018 passed five jobs, including four actual SSH cases and the real Compose observer. The SQLite rehearsal now transfers a pinned fixture snapshot and tests both stale and damaged bytes before publication. Two separately launched services cannot access the pending review from a different or replaced workspace. The original workspace completes with two exact reviews in three service processes. Five focused local cases passed. Verify the next exact hosted test output and fixture-review-restart artifact.

### Source-review CI correction

Recovery push 47603306027 passed sandbox, PostgreSQL, console and deploy-fixture. The general test stopped before the hosted recovery step on a dropped second Source test click. An extended Textual button-active effect reproduced the old empty-result failure; condition-based click readiness passed under the same control. No runtime change. Verify both exact recovery and browser artifacts at the corrected head.

### Audit cursor and terminal transition delivery

The corrected recovery CI 47605519671 passed all five jobs, including five exact recovery cases, with verified restore/browser artifacts 15968609257 and 15969131899. Resumable audit pages now use one workspace-scoped ledger query; focused local tests passed, including a real loopback disconnect/reconnect and concurrent state transitions. The next hosted run should verify that socket case and a separate native PostgreSQL read.

### Explicit browser audit continuation

Exact API audit CI 47607459394 passed all five jobs, including real PostgreSQL and loopback reconnect. Exact restore/browser artifacts: 15970525714/15969384382. The console now supports explicit Continue audit with bounded rows in memory, abort on lock and cursor invalidation on selection or session loss. All ten local pinned Chromium cases passed. Verify the exact hosted console cases and preserve the independent release gates.

### Foreground task audit CLI

Exact console push 47609167883 passed five jobs and all ten hosted Chromium cases, with exact browser/restore artifacts 15970014260 and 15970084919. The task-audit command reads one original workspace through private read-only SQLite or local Unix-socket PostgreSQL, with ordered JSON Lines, explicit stop reason and no side effects to task rows. Five focused SQLite subprocess cases passed. Confirm the next hosted native PostgreSQL CLI case independently.

### Pinned JS/TS relative imports

Exact CLI audit 47610801322 passed all five jobs, with native PostgreSQL and verified browser/recovery artifacts 15971616104 and 15971985276. The new operator JS/TS command inspects literal relative candidate paths and digests for one pinned source; three focused host cases passed, with the added real parser case gated in the existing hosted sandbox step.

### Bounded dependency trail

Exact single-file import review CI 47612657618 passed all five jobs, nine sandbox parser cases and mixed-language navigation, with exact browser/recovery artifacts 15971649021 and 15972650675. The new CLI follows single pinned relative candidates, distinguishes limit omissions and cycles, and rechecks visited sources. Three focused trail cases passed locally. Verify the next hosted enrolled parser trail case.

### Static preview link review

Exact dependency trail run 47614662546 passed five checks, 13 sandbox parser cases and mixed-language navigation. Exact browser and recovery artifacts were 15972394359 and 15973246617. The next candidate adds real pinned Chromium static anchor review over two HTML documents, explicit document hashes, and refusal of foreign and drifted targets. Verify its new hosted Chromium witness before advancing.

### Disposable Compose gateway reachability

Exact static link review run 47616592359 passed five checks, both real Chromium cases, all ten console cases, and exact browser and recovery artifacts 15973951492 and 15974215976. The next candidate adds opt-in loopback gateway readiness verification with one credential-free request through the exact selected gateway, bracketed by matching metadata and lifetimes. Twelve focused cases passed locally. Verify the live generated Compose smoke witness at its exact draft run.

### Disconnected Git review transfer

Exact Compose run 47618568895 passed all five checks and seven actual gateway cases. Real Compose confirmed the anonymous challenge before/after recreation and refused an absent project and wrong port. Browser and recovery artifacts: 15974142898/15974288182. The next candidate adds a private Git handoff for the reviewed selection only. Separate Git independently fetched and rechecked both commits; six focused transfer cases passed locally. Verify that exact hosted witness before advancing.

### Responsive workflow progress

Exact private Git export run 47620721258 passed all five checks and six Git transfer cases with real separate-reader evidence. Browser and recovery artifacts: 15975810366/15975038987. The new console view requests one redacted workflow snapshot explicitly, reuses the original workspace/store projection and drops stale responses. Verify both hosted Chromium cases and the SQLite and native PostgreSQL API controls.

### Scoped Python use lookup

Exact workflow progress run 47622490606 passed five checks on the same commit after retrying the console install failure. All twelve Chromium cases, native PostgreSQL workflow progress, browser artifact 15978785513 and recovery artifact 15976039210 verified. The next candidate adds one separately enrolled model-facing AST use lookup and six focused local tests. Verify the hosted scripted inference witness and retained workflows.

### Explicit foreground workflow batch

Exact Python-use run 47629727341 passed five jobs, six new cases, and the actual confined-use/stale-line witness. Browser and recovery artifacts 15978814168/15978943351. The next candidate adds explicit fixture-only batch execution with an atomic bounded reservation, real overlapping SQLite nodes, no refill and existing approval paths. Verify exact native PostgreSQL and retained host/browser/recovery evidence.

### Durable synthetic review reminders

Exact workflow-batch push 47631844375 passed all five jobs, including the actual SQLite and native PostgreSQL batch contracts, real Chromium and Compose and exact browser/restart artifacts 15980017787/15980282144. The next candidate adds a fixed-text SQLite-only synthetic ledger receipt with explicit enqueue/delivery and four tests. Verify the independent-process single-receipt witness and retained authorization checks. Production transport and Vault acceptance remain gated.

### Observe tool lifecycle from pinned extensions

Exact durable-reminder push 47633774380 passed all five jobs with independent SQLite processes deduplicating delivery while preserving signed review. Browser/restart artifacts 15981151732/15981451574. Next candidate adds strict per-tool before/after audit labels in opt-in pinned catalogs. Local focused tests covered waiting/denial, results/errors, context omission, no replay, pin drift and plugin review. Verify native PostgreSQL and exact hosted regressions.

### Offline failed-job observation

Exact tool lifecycle push 47635911631 passed five jobs with SQLite and native PostgreSQL audit witnesses and approval boundaries, four engine and one plugin case. Browser/restart artifacts 15981563955/15982730204. The next candidate adds an optional private pinned non-success job projection. Local eight CLI cases and the synthetic metadata rehearsal passed; verify exact hosted evidence and artifact.

### Disjoint multi-file review composition

Exact offline CI job push 47637921773 passed five jobs with the stage-without-cause witness and metadata artifact 15982682815. Browser/restart artifacts 15982389239/15982233907. The next candidate adds disjoint private review composition with a selected candidate anchor. Local independent Git commands composed and materialized three reviewed replacements and preserved both inputs; stale, overlapping, replaced and publish-fault cases refused. Verify the exact hosted witness and retained regressions.

### Verify composed reviews with independent failure controls

Exact composition push 47639811783 passed five jobs with four actual Git cases. Metadata/browser/restart artifacts 15983023700/15983148850/15984070807. The next candidate builds two independent test controls and one composed candidate using existing snapshots and runner. Local preview distinctness and crossed approval refusal passed. Verify hosted Docker both single failures, combined pass and cleanup; do not count opt-in local skips as execution.

### Verify the composed snapshot handoff across processes

Exact 47641761152 passed four jobs; sandbox rejected all new controls before Docker because the fixture used a different numeric encoding for timeout than the CLI. Ignore success text emitted after failed unittest subtests. Both preview and runner now receive the same explicit CLI timeout; local regression compares exact snapshot output from each process. Verify the corrected sandbox and real two-failure/one-pass witness.

### Read recorded tool activity in the selected task audit

Corrected exact push 47643256206 passed all five jobs. Real Docker confirmed the composed candidate passed both tests after each one-review control failed in the expected way. Exact metadata/browser/restart: 15984893977/15985051458/15985331798. Next console candidate filters existing authenticated audit markers without a new request or raw payload display. Local Vite and 13 Chromium cases passed; verify exact hosted console and retained backend evidence.

### Search locally recorded test outcomes

Exact push 47645047070 passed all five jobs, including all 13 Chromium cases and actual Docker, PostgreSQL and Compose checks. Exact metadata/browser/restart artifacts: 15986111408/15985523719/15986081513. Added explicit private receipt search and five local cases; verify the hosted CLI witness and retained checks. No change to the single-release acceptance gate.

### Check pinned Python source without executing it

Exact receipt-search push 47647063438 passed all five jobs. Dedicated CLI search ran five cases; retained Chromium, real Docker, PostgreSQL and Compose passed. Artifacts: 15986892300/15986323760/15986484190. Added a fixed Ruff operator profile with real pinned binary evidence on generated source. Actual isolated Docker witness remains required.

### Qualify exact Ruff identity across Docker stores

Exact push 47648844543 passed four jobs. Sandbox 146079992706 pulled the pinned manifest but refused image metadata before running. Added focused controls for both identities and crossed descriptors/layers, plus post-run refusal and cleanup. Exact hosted Docker still needs to pass. Other artifacts matched: 15987786076/15986943198/15986819457.

### Verify formatting without edits

Corrected exact push 47651326318 passed all five jobs; real Docker used exact Ruff manifest and verified lint states and cleanup. Exact metadata/browser/restart: 15988777648/15988283272/15988732885. Added check-only formatting with six local cases including exact upstream OCI binary. Dedicated real Docker format evidence is still required.

### Stabilize the formatter's fixed parser label

Exact push 47653560142 passed four jobs and actual Docker lint; format rejected an expected nonclean fixture. The pinned OCI binary independently reproduced working-directory-dependent label spelling. The new fixed relative label passed across two locations, and any unforeseen label is still refused. Verify actual hosted formatting. Exact metadata/browser/restart artifacts: 15989184394/15989800828/15989084854.

### Preflight one bounded Python file set

Exact formatter correction 47655972079 passed all five jobs and real Docker format, lint, composed review and PowerShell. Exact metadata/browser/restart: 15990666443/15989609997/15990566573. Added explicit Python batch preview/check and seven local cases including exact Ruff on generated source; verify the real Docker CLI fixture.

### Search exact saved test outcomes in the terminal

Exact push 47658168020 passed all five jobs; the hosted Docker fixture checked one three-file Python snapshot with actual Ruff and no source writes. Metadata/browser/restart: 15991397130/15991371302/15990439939. The new terminal search shares the offline CLI projection and exposes no execution controls. Verify the dedicated Textual witness.

### Hand a current recipe preview to saved-outcome search

Exact push 47660891493 passed all five jobs; dedicated Textual verified six private receipt-search cases. Metadata/browser/restart: 15993356388/15992388217/15992697030. Added recipe-to-receipt handoff with five keyboard controls; verify the actual hosted witness. No direct receipt read from the handoff.

### Inspect and stage offline SQLite checkpoints

Exact push 47663154781 passed all five jobs, including the actual keyboard recipe handoff and retained preflight. Metadata/browser/restart: 15993811854/15993706545/15994245397. Added independent CLI validation and exact staging of one trusted private SQLite backup. Seven dedicated cases; verify the actual hosted witness. No automatic database activation or workspace rebind.

### Inspect first-parent Git history for one literal path

Exact run 47665517235 passed all five jobs including seven offline SQLite checkpoint cases and independent restart. Metadata/browser/restart: 15995305697/15994890428/15995046413. Added seven path-history cases; check the real Git witness for an exact merge and literal path.

### Qualify the offline base wheel

Exact push 47668304790 passed all five jobs and seven real Git path cases. Metadata/browser/restart: 15996011723/15995438821/15995966936. Locally reproduced byte-identical wheels, actual wrong digest refusal, installed base-only first-run pass and temporary cleanup using the three exact official build wheels; verify the hosted witness.

### Installed CLI recovery qualification

Exact push 47671067285 passed all five jobs and five dedicated real wheel cases. Metadata/browser/restart: 15997601112/15995914933/15997491451. The installed recovery fixture adds real CLI process boundaries, private backup, same review, four wrong-workspace refusals, exact approval, one write and no replay. Verify the additional hosted witness without treating it as a release gate pass.

### Terminal Python dependency tracing

The installed package recovery checkpoint (47673440473) passed all five jobs with both actual package witnesses. Metadata/browser/restart: 15997733474/15997547845/15998012074. The terminal now traces a pinned search hit on a separate action and shows only paths and locations. A replaced workspace is refused before source reads; navigation discards a late result. Verify the dedicated Textual witness.

### Terminal tool activity

Exact push 47675683201 passed all five jobs with three real terminal trace tests and six backend walk tests. Metadata/browser/restart: 15998699772/15998937226/15998987470. Terminal Audit now filters ordinary tool observations without an additional read on toggle, payload exposure, or task changes; a replaced workspace clears the view. Verify its separate hosted Textual witness.

### Trusted provider context ceilings

Exact push 47677788436 passed all five hosted jobs including four dedicated terminal activity cases. Metadata/browser/restart: 15999763469/15999911643/15999902150. Per-profile ceilings now go through registry and engine to the deterministic fixtures. Same-config SQLite reopen retains exact approvals and scope while fitting the smaller message window; adapter token options remain separate. Verify the dedicated hosted witness.

### Bounded terminal status and audit snapshots

Exact push 47680424626 passed all five hosted jobs, including four provider limits cases. Metadata/browser/restart: 16001011569/16000382516/16001395379. The new terminal read is bounded at SQL and holds one selected workspace snapshot across all display queries. Local SQLite demonstrated a concurrent approval and no mid-read state mix. Local PostgreSQL startup was blocked before tests by restricted Unix sockets; verify the dedicated hosted PostgreSQL and SQLite witnesses.

### SQLite recurrence sidecar cleanup

Exact push 47682733172 passed four native PostgreSQL snapshot cases and four SQLite cases in the general suite, but that suite failed a concurrent recurrence client at its private-file guard. The browser artifact was 16000784874; general post-test artifacts were not created. Native sampling observed a private zero-link WAL inode during close. The deterministic pre-fix failure now passes with bounded re-observation; unsafe replacements and the main database still fail as before. Verify the new recurrence witness and both retained snapshot witnesses.

### Read-only workflow handoff inspection

Exact push 47684768246 passed all five jobs, including nine recurrence and both four-case terminal snapshots. Metadata/browser/restart: 16003001804/16002845220/16003127083. The new SQLite CLI verifies one original node before and after staging and returns input names, size, digest, and matching observations only. It refuses stale rows and replaced directories and does not run anything. Verify its hosted CLI witness.

### Terminal workflow input handoff review

Exact push 47687661125 passed all five jobs and all five standalone handoff cases. Exact metadata/browser/restart artifacts: 16004445669/16004100908/16003834135. An operator can now inspect one SQLite handoff in Textual before or after staging; no content, worker execution or approvals. Four focused Textual cases passed locally. Require the separate exact hosted terminal witness.

### Read-only PostgreSQL workflow input handoff

Exact push 47689726941 passed all five hosted jobs and the four terminal plus five standalone handoff cases. Exact metadata/browser/restart artifacts: 16005380966/16004184780/16005092266. The CLI and opt-in terminal now accept the explicitly selected native local PostgreSQL socket. Local endpoint controls passed; count native staged-file and transaction evidence only after the dedicated hosted pass.

### Pinned staged and unstaged Git file review

Exact push 47692731671 passed all five jobs including native PostgreSQL staged input and read-only transaction witnesses. Exact metadata/browser/restart artifacts: 16005908773/16005664076/16006062001. The new worktree-file view separates raw staged and unstaged text for one explicit tracked path, handles intent-to-add, and rechecks selected mutable state. Local focused suite: 27 passed. Verify its dedicated hosted CLI witness.

### Terminal staged and unstaged Git review

Exact push 47695224729 passed all five jobs and six real Git worktree cases. Metadata/browser/restart artifacts: 16007381130/16006852500/16007336160. The Worktree tab requires independent opt-in and deliberate HEAD pin plus an exact tracked path. It shows separate bounded text layers, marks CRLF visibly, and clears late or hidden text. Require the dedicated hosted Textual witness.

### Exact offline connector profile transfer

Exact push 47697514297 passed all five hosted jobs, including four Textual Worktree cases and six standalone Git cases. Exact metadata/browser/restart artifacts: 16006994806/16008215155/16008061537. Added private single-profile export, review and exact-digest import with no credential reads, network, service contact or overwrite. Guarded local CLI and concurrent publication exercised. Verify the dedicated hosted witness.

### Private SQLite recovery-point comparison

Exact push 47700135965 passed all five jobs, including all six offline connector transfer tests. Exact metadata/browser/restart artifacts: 16009630496/16009395324/16008849496. The SQLite checkpoint tool now compares one saved task in two exact backups without publishing a replacement or granting any authority. Twelve focused cases passed locally, including divergent history and stale pins; verify the dedicated hosted witness.

### Bounded reverse Python impact review

Exact push 47702658179 passed all five jobs, including twelve SQLite backup comparison and staging tests. Exact metadata/browser/restart artifacts: 16010740369/16009153488/16010910062. Added operator-only reverse Python impact inspection with explicit scope, exact file and review pins, static distances/cycles, and independent guarded CLI witnesses. Eighteen focused cases passed across reverse and forward suites. Verify the dedicated hosted witness.

### Explicit Python impact review without directory enumeration

Exact push 47705162099 passed all five jobs and all six reverse impact tests. Exact metadata/browser/restart artifacts: 16011351775/16010872663/16011301324. Added explicit path and digest selection. A guarded CLI followed an absolute import from a test outside the import root and an ordinary relative import inside it. The actual checkout also reported one direct SQLite consumer and its indirect test. Verify both exact hosted impact witnesses.

### Synthetic Compose state-volume recovery

Exact push 47707966975 passed all five jobs and all ten Python impact tests. Exact metadata/browser/restart artifacts: 16012777059/16011539844/16012417884. Added the fresh Compose volume recovery drill and three local SQLite transfer tests, with 21 focused passes across checkpoint and restart. Local Docker is absent; verify the required real hosted deployment witness and do not claim host migration.

### Private pinned phrase-to-WAV verification

Exact push 47710743888 passed all five jobs, including actual fresh Compose state-volume recovery and cleanup. Exact metadata/browser/restart artifacts: 16013832412/16012194414/16013528366. Added file-pinned offline speech with no-replace private publication. Local FFmpeg 7.1.5 with Flite exercised both modes; eighteen focused tests passed. Verify the required hosted step and retain existing stdin compatibility.

### Compose deployment image pins

Exact push 47713058113 passed all five jobs, including the twelve cases in required real FFmpeg/Flite verification and actual Compose volume recovery. Exact metadata/browser/restart artifacts: 16014642223/16013463075/16014303170. Fetched official index, platform manifest and config bytes and independently matched their digests before recording layer lists. Fourteen focused local checks passed; local Docker is absent. Require actual hosted platform and recovery witness.

### Committed Git baseline from a dirty checkout

Exact push 47715573304 passed all five jobs, including real pinned Compose layers and identical service images through recovery. Exact metadata/browser/restart artifacts: 16015930750/16015282497/16015548124. Added operator-only selected committed baseline staging. Local real Git checks cover dirty controls, exact SHA-256 Git, private no-overwrite and refusal. Require the real Docker sandbox handoff and candidate-only regression witness.

### Local PostgreSQL pending review in the terminal

Exact push 47717992995 passed all five jobs and the dirty baseline real Git and isolated Docker test controls. Exact metadata/browser/restart artifacts: 16016019843/16016252561/16016826634. Added an explicit PostgreSQL Pending review pane and a shared server-verified read-only endpoint; local SQLite/endpoint controls passed. Require native hosted Textual read and server write-refusal witnesses.

### PostgreSQL durable review reminder fixture

Exact push 47720884081 passed all five jobs and both native terminal pending review witnesses. Exact metadata/browser/restart artifacts: 16018142301/16017716548/16018057092. Added the v8 notice table and native parity fixtures for process retry, duplicate delivery, rollback and upgrade. SQLite tests passed locally; verify actual native PostgreSQL and retained signed authorization behavior in CI.

### Focused isolated Python test execution

Exact push 47723626628 passed all five jobs, including real PostgreSQL notice migration, retry and separate signed approval. Exact metadata/browser/restart artifacts: 16018708762/16018985229/16018713805. Added operator-only project-tests --case with exact methods and no discovery fallback. The original full run caught frozen-subclass incompatibility with existing runner fixtures; the corrected variant freezes only the selection. Require the native Docker witness for focused execution and missing-case receipt.

### Reopen exact focused unittest recipes

Exact push 47726552757 passed all five jobs and the six actual isolated focused test cases. Exact metadata/browser/restart artifacts: 16020805222/16019847060/16019599131. Added canonical v2 saved cases with legacy v1 compatibility, exact private Textual preview, receipt matching and stale after selector-only change. Require real hosted terminal and Docker evidence.

### Observe exact queue recovery evidence

Exact push 47729287632 passed all five jobs, including hosted terminal and real focused recipe receipt. Exact metadata/browser/restart artifacts: 16020329385/16021690270/16020922890. Added exact job observation correlated to tool-start and result evidence. Four local SQLite cases passed; require native PostgreSQL CLI and server-side write refusal.

### Review a declarative plugin upgrade without installing

Exact push 47731590964 passed all five jobs. Both databases passed the eight queue recovery cases, including real PostgreSQL write refusal. Exact metadata/browser/restart artifacts: 16022890174/16021029500/16021379302. The new offline preview reports declaration changes before install; the ten local plugin tests passed, including real CLI processes. Hosted validation still required.

### Validate exact reviewed Node tests on the real local backend

Exact push 47733700685 passed all five jobs and ten plugin tests. Exact metadata/browser/restart artifacts: 16022653710/16022771860/16022463745. The new Node project command uses a separate run digest, selected read-only staging and immutable preloaded networkless Docker. Five local focused checks passed; the real opt-in Docker case must still pass in hosted CI.

### Recheck the native Node pass and failure after adapter fix

Hosted run 47736436388 passed four jobs. The sandbox completed the real passing Node fixture, then stopped on the stale review exit-code mismatch. Corrected the separate project mismatch exception and added both entry-point subprocess controls. Exact first-run metadata/browser/restart artifacts: 16024896314/16024690047/16023769480. Recheck the full exact sandbox witness before counting the deliberate failure.

### Validate the pinned offline Node package in real Docker

Exact run 47739063609 passed all five jobs, including the real Node baseline, stale refusal, approved failure and cleanup. Exact metadata/browser/restart artifacts: 16025905705/16025126498/16025107917. The new Node archive input passed six local contract checks. Require actual Docker package resolution, absence, drift, failure and cleanup witnesses.

### Validate reviewed Bash batches in real Docker

Exact push 47741625453 passed all five jobs, including all seven offline Node package cases and the native resolved-package witness. Exact metadata/browser/restart artifacts: 16026791002/16025872526/16026860958. New reviewed Bash batch reuses only the observed local container lifecycle with its own policy and scope. Six local Bash checks passed and the dedicated Docker witness still needs real validation.

### Requalify Bash after image metadata correction

Hosted run 47744888568 passed four jobs, but the sandbox stopped before Bash container creation at local image metadata verification. The exact pinned image pull succeeded. Accept only the three known Docker descriptor projections and require all reviewed filesystem layers in order. Exact first-run metadata/browser/restart artifacts: 16027946684/16026668882/16028036226. The complete real Bash witness remains required.

### Standalone Git workspace and observed Bash execution

Hosted Bash run 47747702340 passed all five jobs, including the real Bash batch and both reviewed Node controls. Metadata, browser and restart artifacts: 16029403178/16029006213/16028609492. Local Git confirmed an independent commit in a reviewed standalone baseline, unchanged source Git state, crossed-mode refusal and failure cleanup. Require the hosted standalone Git witness before adding another workflow.

### Verify the pinned local browser artifact workflow

Hosted Git workspace run 47750670271 was green in all five jobs. The exact metadata, browser and restart artifact IDs were 16030193053/16029648376/16029924061. Browser artifact mode now checks the pinned page and anchor with Chromium, performs a separate anonymous bounded download and refuses changed bytes or an occupied output. Require the exact hosted artifact witness without relaxing earlier browser modes.

### Verify native Docker for the offline Node package closure

Hosted browser artifact run 47753216280 passed all five jobs, including the four exact artifact cases and 13 Chromium console cases. Hosted metadata, browser and restart artifacts: 16031354288/16030442984/16030889216. The closed Node archive set is validated locally and an inert exact-byte Node fixture proves missing, passing and changed test outcomes. Require native sandbox CI and exact removal for the new package-set case.

### Verify saved Bash recipes against actual Docker

Hosted run 47755808000 passed all five jobs; actual offline Node package closure and cleanup passed. Exact metadata, browser and restart artifacts: 16032702312/16031792245/16032776272. Saved Bash recipes rebind current selected bytes and can publish and reopen a private redacted completed receipt. Require the new native Bash witness for stream output, nonzero completion, deadline without receipt, and independent cleanup.

### Verify the named Vercel fixture on hosted loopback

Hosted run 47758312095 passed all five jobs with actual saved Bash recipe receipts and deadline cleanup. Exact metadata, browser and restart artifacts: 16032698567/16032852728/16032444155. A named local Vercel fixture now correlates a pinned synthetic team/project/deployment and reports only bounded state; verify both real loopback peers and retain generic OpenAPI and profile transfer checks. No provider calls were made.

### Verify hosted candidate DAG intake

Hosted 47761528583 passed all five jobs with the scoped Vercel loopback witness. Exact metadata/browser/restart artifacts were 16034599969/16034417863/16034654921. Candidate intake now binds exact JSON and the selected local destination, persists the DAG before any worker runs and reopens it through explicit batches. Verify the hosted fixture witness; no tools, live inference or scheduled work are enabled.

### Verify hosted private Git transfer receipt

Hosted 47764356609 passed all five jobs and the exact scope-free candidate DAG witness. Exact metadata/browser/restart artifacts: 16036091809/16035646611/16035959608. The operator Git receiver stages and validates trusted reviewed exports before creating a disconnected repository; verify the hosted native receipt, refusal and cleanup cases. No checkout, remote, merge or source project write.

### Verify hosted reviewed TypeScript checks

Hosted 47768201120 passed five jobs and ten native Git transfer cases. Exact metadata/browser/restart artifacts: 16038390628/16037007762/16037419487. The separate TypeScript checker now supports pinned selected files and numeric diagnostic locations; require the hosted isolated compile witness and cleanup. No project execution, config, plugins or host fallback.

### Verify hosted Railway GraphQL fixture observation

Hosted 47772028303 passed five jobs including isolated TypeScript and unmodified syntax and signed Node witnesses. Exact metadata/browser/restart artifacts were 16039382450/16039540354/16038714055. The Railway fixture now verifies one exact POST query and checks four synthetic scope IDs, including partial GraphQL error refusals. Verify the independent real loopback test and bundled peer; no live provider contact or credentials.

### Verify hosted private Bash transcript review

Hosted 47775254655 passed five jobs and five real Railway loopback cases; metadata/browser/restart artifacts were 16041370437/16040252334/16039983665. Local transcript review now reconciles exact private receipt and stream and pages only explicit output. Verify the hosted real nonzero completion witness and later readers without Docker.

### Verify exact terminal transcript paging

Hosted 47779233806 passed all five jobs and five private Bash stream verification cases against actual Docker completion; metadata, browser and restart artifacts were 16043365334, 16041038768 and 16043365317. An explicitly enabled cockpit pane now reopens bounded escaped pages from the same exact saved pair. Verify the new Textual witness and unchanged Docker transcript qualification before the next capability.

### Verify the reviewed PowerShell Core batch

Hosted CI 47783352244 passed all five jobs, including four Textual Bash transcript cases and five real Docker transcript cases. Metadata, browser and restart artifacts were 16043033811, 16044095401 and 16043129008. A separately reviewed PowerShell batch now stages a single trusted disposable script and named text inputs in the already-pinned Linux image. Verify both native PowerShell steps before the next capability.

### Verify compiler-backed selected TypeScript references

Hosted 47787983240 passed all five jobs, both native Linux PowerShell witnesses and six reviewed-batch cases. Metadata, browser and restart artifacts were 16046550827, 16045797419 and 16046945213. The new exact TypeScript reference lookup uses separate enrollment and bounded virtual source selection. Verify the real alias/shadowing witness alongside the unchanged syntax and type-check evidence.

### Verify synthetic Telegram-style reminder transport

Hosted 47792006095 passed all five jobs, including real Docker references with alias and shadowing separation, original typecheck and signed Node. Metadata, browser and restart artifacts were 16047979426, 16048175376 and 16047129065. A one-use anonymous loopback reminder fixture now checks fixed POST payloads and acknowledgement ambiguity without contacting Telegram or task state. Verify its focused hosted cases before continuing.

### Verify exact synthetic shared-brain MCP reads

Hosted 47797153464 passed all five jobs and six focused real-loopback reminder cases, including duplicate refusal and lost reply. Metadata, browser and restart artifacts were 16049238257, 16050220201 and 16050930505. The new MCP handoff covers two separately reviewed synthetic revisions and one resource with no tools or prompts. Require exact hosted witnesses before continuing.

### Verify an exact standalone agent identity across reopen

Hosted 47801346992 passed all five jobs and five MCP shared-brain cases, retaining the real-loopback reminder and signed-review checks. Metadata, browser and restart artifacts were 16050434712, 16050972018 and 16050808895. New private identity snapshots reopen without reading the original manifest and cannot offer tools. Confirm hosted CLI and both actual PostgreSQL identity cases.

### Qualify exact per-node fixture identities

Hosted 47805621146 passed all five jobs and both actual PostgreSQL identity cases; separate CLI workers verified standalone identity revisions. Candidate DAG v2 adds per-node revisions, metadata-only preview and transactional refusal of crossed snapshots before leasing. Check both exact candidate witnesses in the next hosted run.

### Verify exact local Chromium field inspection

Hosted 47809888497 passed all five checks; the workflow intake witness reported all eight cases, with both CLI markers. The new static inspection mode returns only selected visible fields from pinned local UTF-8 HTML, with no browser relay. Verify its real Chromium receipt in hosted CI.

### Qualify exact multi-file Git patch intake

Hosted 47812553161 passed all five jobs, including both real Chromium field checks without skips. New patch intake verifies exact hunks and writes only a private review; real local Git verifies the materialized result separately. Confirm the hosted four-case Git witness.

### Qualify exact terminal patch pages

Hosted 47817584270 passed all five jobs including real Git reconciliation of the multi-file patch. The terminal cockpit can now reopen a pinned review into metadata and one selected diff page at a time. Verify four actual Textual/Git cases and their exact marker in the draft run.

### Qualify the local startup doctor

All five hosted jobs passed in 47821452266, including all four real terminal patch page cases. The new doctor checks local path metadata and an existing file header without opening SQLite. Require five real CLI/negative controls and the exact startup doctor marker in CI.

### Verify the exact simulated Railway log witness

Hosted 47825742663 passed all five jobs, including five read-only startup doctor cases. The new loopback-only log inspection returns one reviewed redacted page and rejects crossed scope, errors and redirects. Verify the dedicated four-case hosted log step and unchanged deployment status.

### Verify the exact selected handoff witness

Hosted 47829891950 passed all five jobs, including exact loopback simulated Railway deployment status and redacted log paging. Reopen the new private SQLite handoff through distinct CLI processes and confirm the exact dedicated witness. PostgreSQL and other interfaces do not yet have this handoff path.

### Verify the one-shot Bash fixture continuation

Hosted 47835298701 passed all five, including four dedicated task-handoff checks. The new Bash fixture continuation is one fixed one-use request confined to a private local directory, not a Docker handle or restartable shell. Verify the dedicated real Docker marker and preservation of previous PTY witnesses.

### Verify the exact transitive Python dependency witness

Hosted 47840580383 passed all five jobs and confirmed the one-shot terminal fixture in real Docker. The new fixed Python dependency closure requires two pinned wheel archives and separate missing/complete scratch targets. Verify the dedicated hosted evidence for the refusal, installation, test outcomes and exact container removal.

### Verify exact same-file review composition

Hosted 47846461768 passed all five jobs and confirmed the two-wheel installation and negative cases in real Docker. The new same-file composition path uses exact selected baselines and named shared paths, with no fuzzy matching. Confirm the dedicated independent Git comparison and default conflict refusal.

### Verify exact literal source pages

Hosted 47851284059 passed all five jobs including independent real Git comparison for same-file composition. The new literal command pages actual positions and reopens one exact line without exporting all text. Verify dedicated cross-process paging and stale refusals.

### Terminal exact source pages

The CLI source checkpoint 5a9620f passed all five jobs in run 47856527588. Verify the terminal flow separately: repeated locations, next-page pin, explicit exact-line open, stale refusals and no search on refresh.

### Verify terminal Bash recipe review

Terminal literal pages passed all five jobs in 47862351247. The new read-only Bash recipe preview requires a separate test witness, matching the independently derived CLI run pin and respecting focus and stale-selection boundaries.

### Verify native npm lock controls

The terminal Bash preview passed all five hosted jobs in 47868442586. Verify real isolated npm missing-archive, integrity and exact-install outcomes on the new synthetic lock checkpoint; do not count local host development as Docker acceptance.

### Verify offline npm lock review

Actual offline npm CI 47873731106 passed all five jobs. Verify the separate read-only CLI workflow: exact declarations, verified private artifact identity, stale and unsupported controls, no install.

### Verify disposable linked Git worktree

The offline npm lock review passed all five hosted jobs in 47879426078. Check the new native Git witness for relative links, exact clean files, independently committed candidate, and safe early and late failure.

### Verify composed synthetic Telegram review

Linked Git worktree CI 47885430610 passed all five jobs. Verify the new loopback witness: acknowledged reminder without authority, signed allow exactly once, signed deny without effect, and lost acknowledgement not retried.

### Agent-facing coding acceptance (2026-12-08)

Follow the README on a trusted Linux system with Git, Docker and a preloaded digest-pinned Python 3.12 image. Review the dedicated sandbox artifact before claiming native execution. Local orchestration uses a recording backend; this is not actual user presence or a general external publisher. Trusted profile budgets are separate from scopes. The global hold still needs a durable trusted generation, worker and actuator fencing, quiescence and authentic human clearance. Do not define Sanhedrin scoring or vote procedures or treat brain MCP content as authorization.

### Qualify the first independent hold coordinator

Run test_governance and record dedicated hosted outputs. Core SQLite launch enrollment is sticky, unsigned/replayed commands are refused, a native disposable child can be reaped by its handler, and a detached peer can still complete. Preserve uncertainty and prevent replay. Preceding push CI 48058575707 sandbox independently emitted native agent coding evidence, artifact 16165613807. Next enforce terminal and connector actuator boundaries and qualify supervisor recovery; no claim of complete system-wide hold, live notification or independent Vault acceptance.

### Verify governed actuator admission and separate local control

Prior exact governance push 48061407689 passed all five jobs, eight focused hold tests and native coding artifact 16168522062. New sandbox evidence must stop an actually running pinned Bash container and independently confirm its full ID is absent. Local coverage also checks stale generations, held CLI, signed control and ambiguity before create returns a container ID. Do not use a local readout to claim Shaun received a notice, or a local cancellation to claim external effects stopped. Continue other actuators and independent Vault qualification.

### Hold restart recovery on a parallel branch (2026-12-09)

`claude/runtime-build` branches from f12acb7 alongside `codex/runtime-build`.
Codex is fencing interactive PTY and direct MCP paths (uncommitted at the
time of writing); this branch avoids those files. It adds lease owner
identity and `governance-control recover`/`recoveries` so a runner killed
before settling no longer deadlocks clearance: recovery only moves provably
orphaned stop-requested leases to `unverified`, and signed reconcile and
clear remain required. Verified on WSL2 Linux with real killed processes;
hosted CI has not run it. Expected merge overlap with Codex: docs and
`ci.yml` only. Do not claim termination of children or remote effects.

Local results (WSL2 Ubuntu 24.04, Python 3.12.3, uv 0.13.9, `--all-extras`,
no Docker inside the distro so Docker cases skip):

- Baseline f12acb7: 1,078 ran, 7 failures, 1 error, 156 skipped
  (extensions scope notice; three git_snapshot worktree cases;
  python_dependencies drift; python_impact mutation; python_lint recheck;
  python_preflight drift).
- This branch: 1,083 ran, 7 failures, 2 errors, 156 skipped. Differences
  rerun in isolation: source_page stale-input fails 3/3 on the baseline
  too (pre-existing locally); tui queue-cancel errored 1/3 on the branch,
  passed 3/3 on baseline and never touches governance (timing);
  extension_profiles restart passed 3/3 on both; workflow operator flow
  failed only while two suites ran concurrently and passed 2/2 alone on both.
- Hosted CI passed the baseline-failing modules at f12acb7, so treat them as
  local-environment noise until reproduced, not as established defects.

## Open seat and seat blueprint (2026-12-10, claude/runtime-build)

- Hosted CI run 48535026476 passed all five jobs on `claude/runtime-build`
  at e4d7c7c (restart recovery).
- DJ directed a new course on 2026-12-10: parity with Claude Code and Codex
  first, free inside the workspace, model-neutral seat that can change
  occupant, reusable for other projects, new security build-out deferred.
  Plan and measured gap table: `docs/SEAT_BLUEPRINT.md`.
- Built: `--open-seat` (`seat:open` scope) lifts per-action approval for
  workspace-internal file tools only. `tests/test_open_seat.py` 10/10 on
  WSL2; neighbouring policy, CLI, governance, API, worker and first-run
  suites pass locally.
- Next, in order: open-seat budgets; several tool calls per turn;
  `shell.run` in the container backend (needs Docker); seat handover between
  models; first real local model run.
- Still open from before: Codex's terminal and MCP hold diff is uncommitted
  in its own worktree; merge of the two branches; Docker WSL integration.

## Seat freedom (2026-12-10, Opus 5.5 session)

- Built on `claude/runtime-build` on top of the open seat: large budgets
  (`--seat-budget open`, `--wall-seconds`), up to 16 tool calls per turn run
  in order (open seats only; other tasks keep one call per turn), and
  `xenteck reseat TASK PROFILE`. Gap table rows 3, 5, 6 and 8
  in `docs/SEAT_BLUEPRINT.md` now show what changed.
- `tests/test_seat_freedom.py` 17/17 on WSL2. CI step added after the open
  seat step. Full local suite: 1,109 ran, failures=7, errors=1, the same
  pre-existing local failures as the baseline plus one: `test_provider_boundary`
  case 0 (two calls in one turn must fail). Multi-call was then limited to open
  seats, and that suite passes again unchanged.
- Codex overlap: Codex's uncommitted `engine.py` change touches only
  `_handle` and imports; these changes are in `_loop`, the stream, the pending
  queue and a new `reseat`. Expect a clean merge there; `ci.yml` and docs
  will need a hand merge.
- Known gap (closed later the same day by the seat host flip): `api.py` and
  `tui.py` did not pass the seat budget.
- Next, in order: `shell.run` in the container backend (needs Docker in WSL
  or iterate on hosted CI); PostgreSQL migration 9 to raise the 100-turn cap;
  first real local model run (needs the hardware answer); then parity rows in
  `docs/CAPABILITY_MATRIX.md`.

## Seat host flip (2026-12-10, Opus 5.5 session)

- DJ expects to rent a GPU machine long term. The seat now flips by flags:
  `--local-model`, `--model-port` (SSH tunnel), `--seat-budget`,
  `--wall-seconds`, shared by CLI, TUI and web API (`add_seat_options` in
  `cli.py`). The web API takes `"open_seat": true`. This closes the earlier
  web/TUI budget gap. Runbook: `docs/SEAT_HOST.md`.
- `tests/test_seat_host.py` 4/4 on WSL2 with loopback sockets enabled.
- Renting is a founder spending decision; nothing was rented.

## Seat shell (2026-12-10, Opus 5.5 session)

- `shell.run` (`src/xenteck/shell_tool.py`): Bash in a disposable
  networkless container over the workspace, offered when the operator passes
  `--shell-image NAME@sha256:...` (CLI, TUI and web API). Open seats get
  `shell:run` and run it without approval; that rule depends on
  `--network=none`. Blueprint row 2 is lifted.
- Tests: `tests/test_seat_shell.py` 7 fixture tests pass on WSL2; 2 real
  Docker tests run only in the CI sandbox job.
- Gaps: no network option; no startup sweep for containers left by a killed
  worker; one fixed resource profile (4 GB, 2 CPUs, 512 processes).

## Turn cap, typed arguments, shell sweep (2026-12-10, Opus 5.5 session)

- Turn cap 10,000 (`ledger.MAX_TURNS`); PostgreSQL schema 9 replaces
  `task_max_turns_check`. Open seats default to 1,000 turns (CLI and web).
- `ToolSpec(types=..., optional=...)`: integer and boolean fields, optional
  fields. `shell.run` takes an optional integer `timeout`.
- Shell containers carry an owner label; a process's first shell command
  removes containers whose owner died.
- Phase 1 rows 1 to 8 are lifted. Next: Phase 2 parity rows in
  `docs/CAPABILITY_MATRIX.md` (subagents, compaction, web fetch, MCP for the
  seat), then the first real local-model run.

## Seat plan and subagents (2026-12-10, Opus 5.5 session)

- `plan.update` (`seat_plan.py`, scope `seat:plan`): the seat saves its own
  working plan; the latest successful one is appended to the task message
  every turn as model-authored data, so it survives when older turns are
  dropped. Clipped to a quarter of the budget and to the room the prompt
  leaves. This stands in for summarizing compaction, which is NOT built:
  the omission marker still carries no dropped text.
- `agent.run` (`seat_agents.py`, scope `seat:agents`): an open seat starts a
  child task (same profile, workspace and scopes minus `seat:agents`, 1 to
  1,000 turns, default 100) and gets back its id, state, turns and final
  text. Runs inside the parent's tool call under the parent's governance
  generation; a hold or parent cancel cancels the child.
- Worker job leases may now run up to 86,460 s, so a day-long open-seat run
  is not reclaimed mid-run (the worker already leases wall time plus 30 s).
- Known gaps: one child at a time; no nested children; a child that stops
  for approval comes back as WAITING_APPROVAL for the operator; a worker
  killed mid-child leaves the child non-terminal with no job of its own.
- Next: background shell jobs, gated web fetch, MCP for the seat,
  checkpoints and rewind, headless runs; summarizing compaction stays open.

## Seat summary (2026-12-10, Opus 5.5 session)

- Summarizing compaction is now built for open seats (`seat_summary.py`,
  scope `seat:summary`, added by `open_seat_scopes` to every open seat).
  Before a model turn, if older turns that no summary covers would drop
  from view, the engine asks the occupant itself, with no tools, to rewrite
  its summary to cover them (enough that the turns left fit in half the
  budget). The request shows the oldest uncovered turns, never fewer.
- Stored as a `context_summary` event `{through, text}` (never an assistant
  turn, so the verifier and turn pairing never see it); covered turns are
  then shown only through the summary, in the task message as the model's
  own text (data, not policy), clipped like the plan. The omission marker is
  unchanged. Not a model turn: the turn count and operation hashes do not
  move.
- A failed attempt (tool call, provider error, empty or incomplete reply, no
  room) is recorded as `context_summary_failed` and the seat falls back to
  plain dropping. At most one attempt per model turn, three failures per
  task, then plain dropping only. Replies are bounded by the profile's
  output limit and clipped at 8,192 characters.
- Known gaps: tested with a fixture occupant only; a governance hold during
  the summary request goes through the same cancellable path as a model
  turn but has no dedicated test; summary quality depends on the occupant.

## Seat review (2026-12-10, Opus 5.5 session)

- Second-opinion review for open seats (`seat_review.py`, scope
  `seat:review`, added by `open_seat_scopes` only when the operator passes
  `--seat-review`, shared by the CLI, terminal UI and web API).
- When the seat gives a final answer (a turn with no tool calls), the
  engine records it with a `review_due` marker and keeps the task RUNNING
  (no new ledger transition). Before the next model turn it creates a
  reviewer child task (`review_started {task}`) on the same profile and
  workspace with only read scopes (`files:read`, `git:read`, `seat:open`,
  `seat:summary`) and up to 40 turns, and runs it through the ordinary
  engine under the parent's governance generation.
- The reviewer's brief is written by trusted code from the ledger: the
  task prompt, the seat's final answer as an unchecked claim, files changed
  through `file.write`/`file.patch`, and shell commands with exit codes.
  Shell commands can change files that list does not name.
- Verdict: the reviewer's final text must start with the exact line
  `VERDICT: PASS` or `VERDICT: FAIL`. Anything else is a rejection: no
  verdict line (`unreadable`), or a reviewer that failed, timed out or was
  left waiting (`unfinished`, and it is cancelled). One reviewer, one
  pass/fail verdict: no scores, no votes.
- Pass: `review_result` and the task moves to VERIFYING, where the usual
  verifier still runs. Reject: `review_result` with the findings; the seat
  keeps working, its task message shows the latest findings as another
  model's text (data, not policy) until the next review, and the turn right
  after a rejection ends with a fixed runtime nudge. After three rejections
  the task fails with `review rejected`; it never falls back to the seat's
  own word. A task with the scope on a runtime without review fails closed.
- Subagents (`agent.run`) and reviewers never carry the scope: only the
  parent's finished work is reviewed. Cancel or a governance hold during a
  review cancels the reviewer and stops the seat.
- A hold, timeout or other interruption during a review cancels the
  reviewer and records `review_interrupted`; the next run starts a fresh
  reviewer and the interruption does not count as a rejection. A crash that
  records nothing resumes the same reviewer task.
- The brief is sized to half the reviewer's context (and at most 30,000
  bytes, under the ledger's 32,768-character prompt limit): command and file
  lists are trimmed first, then the prompt and answer are clipped. If the
  reviewer task still cannot be created, the result is recorded as
  `unfinished`/`NOT_STARTED` (a rejection) instead of crashing the run.
- Known gaps: fixture occupant only; the reviewer is the seat's own model,
  so it is only as sharp as that model; resume after a hold is tested only
  at the helper level (the hold test checks the interruption record);
  reviewer turns add model cost.

## Seat shell jobs (2026-12-10, Opus 5.5 session)

- Background jobs for the seat shell (`shell_tool.py`): `shell.start`
  (scope `shell:run`, risk ask, so an open seat runs it without approval
  exactly like `shell.run`), `shell.output` and `shell.stop` (risk allow).
  Offered whenever `--shell-image` is configured.
- A job is the same networkless, workspace-only container as `shell.run`,
  driven by an attached Docker client kept in the runtime process. `start`
  returns once the client process exists. `output` returns running state,
  exit code once finished, and only the output printed since the last read
  (head and tail within the shell output limit); `wait` (1 to 60 s) waits
  for the job first. `stop` removes the container.
- Ownership: jobs belong to the calling task (the engine's tool-caller
  context); another task's job id is refused. Four running jobs per task.
  Each job's limit is the per-command shell limit (`--shell-seconds`).
- Lifetime: the engine calls `Engine.releases` when a run ends for any
  reason, before the governance lease is released; the shell registers
  `release`, which stops and removes every job of that task. A job does not
  outlive the run that started it; a resumed task starts with no jobs.
- Fixed in passing: a cancel that landed while Docker was still launching
  could leave the container behind (also in `shell.run`); the launch is now
  shielded and the container removed afterwards.
- Seat review briefs list background commands with exit code
  "background job".
- Known gaps: fake-Docker tests locally; the real-container job test runs
  only in the hosted sandbox job; no hold-specific job test (a hold ends the
  run through the same release path as cancel, which is tested); jobs are
  not visible to the operator outside the ledger's tool results.

## Seat MCP (2026-12-11, Opus 5.5 session)

- Codex retired from this project by DJ on 2026-12-11; `claude/runtime-build`
  is the one runtime branch. Codex's uncommitted fence work (Dec 9) was read,
  not ported: seat MCP runs on the engine's tool lane, which already holds
  and cancels. Codex may return later as a teammate.
- `--seat-mcp FILE` (`seat_mcp.py`): operator-listed MCP stdio peers and
  tools as `mcp.<peer>.<tool>` in scope `mcp:<peer>`; mandatory schema pin;
  operator text only; default risk `ask` (open seat does not lift it); file,
  command, path arguments and cwd outside the workspace; children and the
  reviewer get no MCP scope. `python -m xenteck.seat_mcp inspect` prints pins.
- `mcp_local.py`: `LocalPeer` takes `cwd`; `approved_call` takes a
  `before_call` hook (the seat re-checks the hold there); pins are allowed for
  any tool, not only `read_text`.
- Known gaps: only stdio peers; no peer credentials; fake model only; the
  standalone connector CLI still has no nested hold fence.

## Seat checkpoints (2026-12-11, Opus 5.5 session)

- `--checkpoint-dir DIR` (`seat_checkpoints.py`): content-addressed
  whole-workspace checkpoints outside the workspace; automatic "start" before
  the first turn (engine `starts` hook; an oversized workspace fails the task
  then); seat tools `checkpoint.save`, `checkpoint.list`, `checkpoint.restore`
  (scope `seat:checkpoints`, open seat only, never children); operator
  `xenteck checkpoints TASK` and `xenteck rewind TASK [N]`, refused while a
  worker holds the task, allowed during a hold.
- Known gaps: no per-turn automatic checkpoints; a rewind does not rewind the
  seat's memory of its turns; concurrent shell jobs; not encrypted.

## Seat web fetch (2026-12-11, Opus 5.5 session)

- `--web-fetch` (`seat_web.py`): `web.fetch(url)`, scope `web:fetch`, risk
  `ask` always; https only; all resolved addresses must be public; the
  connection is pinned to the checked address with SNI and certificate checks
  for the name; redirects returned, not followed; 2 MB read, 48 KB text;
  untrusted marker; hold re-checked before sending (`seat_agents.admit_caller`,
  now shared with seat MCP); children and reviewer excluded.
- Known gaps: no per-host allow list; no JavaScript rendering; real fetch
  verified locally only.

## file.find (2026-12-11, Opus 5.5 session)

- `seat_find.py`: `file.find(pattern)` glob search (scope `files:read`,
  allow), offered with every workspace; newest first, at most 200 paths,
  50,000 entries scanned, 32 levels; never follows links or lists hidden
  names. Parity with Claude Code's Glob.

## Small-host model flags (2026-12-11, Opus 5.5 session)

- First live run on the WSL `qwen3:4b` (CPU, 6 GB) failed twice, for host
  reasons: the open budget's ~109k-token window ran Ollama out of memory, and
  one reasoning turn took 359 s against the 300 s call limit.
- `--model-context TOKENS` caps the window, fits budgets to it after the tool
  schemas, and refuses (`ProviderLimit`, reason shown) any request that would
  not fit instead of letting Ollama cut it. `--model-seconds N` (up to 3,600)
  raises the per-call limit. Defaults are unchanged.

## Live run and post-edit checks (2026-12-11, Opus 5.5 session)

- First live open seat on WSL `qwen3:4b` (CPU): COMPLETE in 5 turns / 34 min;
  find, read, write, read, answer. It fixed the bug but broke the docstring and
  claimed success; `xenteck rewind` restored the start. Details in
  docs/TEST_MATRIX.md.
- `edit_check.py`: write and patch results now carry a parse-only `check` for
  Python, JSON and TOML so the model sees a file it broke.
- Open: a deterministic acceptance gate (refuse completion while a written
  file fails its check), and stripping reasoning text from final answers.

## Hold on direct MCP, PTY and shell paths (2026-12-12, Fable 5.2 session)

Branch `fable/runtime-build`, nine commits on top of c5cd06e; the seventh
and ninth hold these notes, the eighth fixes one test fixture. Read docs/GOVERNANCE_HOLD.md (last three sections) first.

- **What was open.** On c5cd06e a hold did not see a direct MCP call at all
  (no lease), `seat_mcp inspect` started its peer during a hold, an enrolled
  MCP server kept serving reads during a hold, and the PTY fixture had no
  fence. Codex had fenced most of this on `codex/runtime-build` and never
  committed it.
- **What landed.** Codex's diff, ported from its worktree without changing
  that worktree (SHA-256 in the commit message), plus an inspect fence. A
  connector lease is bound to its task; a peer is bound to the generation in
  which it was selected.
- **A fault found on the way.** Every ordinary tool error under an enrolled
  coordinator left a blocking lease, with or without a hold; 63 of them
  stopped the runtime. Callers now report a self-ended failure as a known
  outcome. `HoldCoordinator.finish()` is unchanged.
- **A second one.** A background shell job whose container removal was not
  confirmed was reported as stopped, so a hold could clear over it. The
  shell now raises `ShellUnconfirmed`, `release()` returns False and the
  worker lease stays unverified.
- **How to check.** `python -m unittest discover -s tests -p
  test_hold_direct_paths.py -v` (16 tests, no Docker needed, Linux, ordinary
  user, umask 022). Twelve of them fail on c5cd06e.
- **Do not claim.** Nothing here proves a remote peer stopped, that a notice
  reached Shaun, or that a person was present at clearance. The shell
  container cases have run only against a stand-in Docker client.
- **Hosted CI.** Run 48979626813 on a9eb09e: all five jobs green, 1,234
  tests, and the sandbox job ran the real attached Bash container under a
  hold. The first run (48978296661) failed one of the new tests on a fixture
  fault, fixed in a9eb09e.
- **Next dependency.** A merge into `claude/runtime-build` by whoever is
  named integrator. The question of leases left blocking with no hold in
  effect was settled later the same day; see the next section.

## Settling leases with no hold in effect (2026-12-12, Fable 5.2 session)

- `HoldCoordinator.submit` accepts a signed human `reconcile` with no hold
  in effect, and `HoldCoordinator.recover` handles `active` leases of
  provably dead owners. Nothing else in the coordinator changed.
- Why: without it, interrupted tools and killed runners held governed
  capacity until someone triggered a hold.
- The ruling behind it is recorded in docs/DECISIONS.md with Shaun's words.
  If he reverses it, revert the one commit that changes `governance.py`.
- Check: `test_governance_recovery.py` (7) and `test_hold_direct_paths.py`
  (17).

## Seat scoreboard (2026-12-15, Opus 5.5 session)

- Read `docs/SEAT_SCOREBOARD.md` first. It is the run plan's scoreboard and
  decides what is next. Regenerate it with
  `python tests/seat_acceptance.py --write` (Linux, ordinary user).
- The most important red part: row 14's hold during a running tool. The
  task cannot continue after signed review. A fix must keep fail-closed:
  only a signed human review of that exact lease may let the engine record
  the interrupted call as "outcome unknown" and go on. That touches what
  the hold promises, so it stops for Shaun before it lands.
- Shell containers now keep Python's cache in their own /tmp (0794c26).

## Row 14: resume after signed review (2026-12-15, Opus 5.5 attended chat)

- `Engine._loop` takes the tool lease before recording `tool_started` and
  records `tool_lease` (operation, lease, generation) in the same change.
  `Engine._released` asks `HoldCoordinator.settlement` for that exact lease;
  only `human_reconciled` releases the call, as a `tool_result` with status
  `unknown` and the fixed `UNKNOWN_OUTCOME` reason. Nothing else changed in
  the coordinator.
- Four older tests expected FAILED after signed review; they now expect
  COMPLETE with `unknown` and still check the call was not replayed.
- The ruling is in docs/DECISIONS.md and Opie Brain
  (`runtime_row14_resume_ruling_20261215`). To reverse it, revert the commit.

## Row 12: seat memory (2026-12-15, Opus 5.5 attended chat)

- `seat_memory.SeatMemory` wraps `State` with the fixed scope `seat` and the
  workspace identity; `build_runtime` adds its three tools whenever a
  workspace is bound, and `open_seat_scopes` grants `seat:memory`.
- `State.count` is new (used for the 500-note limit).
- The operator reads and removes them with the existing commands, scope
  `seat`, in the same workspace: `recall seat`, `memory-list seat`,
  `memory-export seat`, `forget seat <id>` (checked in cli.py, not run).

## Row 9: seat Git and local forge (2026-12-15, Opus 5.5 attended chat)

- Not a linked worktree on purpose: AGENTS.md forbids adding linked
  worktrees to the source project, and the read tools refuse `commondir`.
  The clone is standalone under `.worktrees/` and excluded via
  `.git/info/exclude`.
- Local clone and push need `GIT_ALLOW_PROTOCOL=file` and
  `protocol.file.allow=always`; only those two commands get them.
- `--no-tags` was dropped from the clone: it writes `remote.origin.tagOpt`,
  which the config allowlist refuses.

## Rows 2 and 8: seat image and allow-listed installs (2026-12-15, Opus 5.5 attended chat)

- Build: `docker build --tag xenteck-seat:local infra/seat`, then run the
  seat with `--shell-image $(docker image inspect --format '{{.Id}}'
  xenteck-seat:local)`.
- The probe's stand-in Docker now maps `/workspace` in `--env` values and a
  `/packages` mount, so the stand-in runs host pip (`/usr/bin/python3 -m pip`).
  If a runner has no pip for its system Python, row 8 would read PARTIAL there.

## Row 16: OpenAI-compatible adapter (2026-12-15, Opus 5.5 attended chat)

- `OpenAICompatProvider` subclasses `OllamaProvider` for the transport only;
  `_read_chat` now returns raw bytes and Ollama splits lines in `generate`.
- Default port 8080 (llama.cpp). vLLM serves 8000 and LM Studio 1234: pass
  `--model-port`.

## Row 11: seat skills (2026-12-15, Opus 5.5 attended chat)

- `SeatSkills` wraps `LocalSkills`; `skill.load` reads without the operator
  review pin (the seat reads reference text; the pin stays for the operator's
  `skills show`). The open seat's pinned scope lists now include
  `seat:skills`.

## Row 15: remote reach (2026-12-15, Opus 5.5 attended chat)

- `api.serving()` returns uvicorn's listen options and the trusted Host list.
  The probe's HTTP clients set `trust_env=False`: a proxy in the environment
  otherwise swallows the request to the host's own address.

## Row 13: subagents at the same time, messages between seats (2026-12-15, Opus 5.5 hourly run)

- `seat_agents.py`: `agent.run` is unchanged. `agent.start` launches a child
  as a background asyncio task in a fresh context (no inherited caller or
  tool fence) under the parent's governance generation; the child's own
  run holds its own worker lease. `SeatAgents.release` is registered in
  `engine.releases` and cancels a task's background children when its run
  ends, as `ShellTool.release` does for jobs. `agent.wait` on an unfinished
  child that no runner holds (the parent's runner ended) starts it again.
- Messages: `Ledger.note` appends `agent_parent`, `agent_message` and
  `agent_inbox_read` records to a working task without changing its state
  or revision, so the recipient's worker is never disturbed; finished tasks
  refuse notes. `context_window` ignores these kinds; the model sees a
  message only through `agent.inbox`, as untrusted tool output.
- Scope: children keep the new `seat:messages`, still lose `seat:agents`.
  Reviewers get neither (`seat_review.READ_SCOPES`).
- Check: `test_seat_agents.py` (13 tests, five CI evidence lines) and the
  scoreboard's row 13 probe.
- Seen once in hosted CI (run 49555308990, step "Verify durable governance
  fencing"): `test_hold_direct_paths` `test_no_write_lands_after_the_hold_
  commits_across_processes` read one of four terminal leases as
  `stop_requested` instead of `unverified` after all four writers had
  exited with code 3. The same test passed in that job's full suite step,
  in later runs and locally. Not investigated; if it repeats, look at how
  a writer that exits on the hold settles its lease.
- `opus/row02-08-seat-image` (hourly run) duplicated rows 2 and 8, which
  landed from the attended chat first. It is abandoned, not merged.

## Row 10: web search and a controlled browser (2026-12-15, Opus 5.5 hourly run)

- `browser.open` launches the operator's Chromium with `posix_spawn` and
  speaks DevTools over `--remote-debugging-pipe` (fds 3 and 4, NUL framed).
  The page's requests are paused with `Fetch.enable` and answered with
  `Fetch.fulfillRequest` (runtime-fetched) or `Fetch.failRequest`; the
  browser itself has no route out (`--host-resolver-rules`, a dead proxy).
- The probe and `test_seat_browser.py` find a browser from
  `XENTECK_SEAT_BROWSER` or PATH (chromium, google-chrome, ...); hosted CI
  uses the runner's own Chrome. Without one, row 10 reads PARTIAL and the
  live browser tests skip (the CI step greps their lines, so CI would fail).
- `seat_web.checked_address` and `pinned_url` are shared by web.fetch and
  the browser.
- First hosted CI run (49564050500) failed every live browser test: the
  runner's PATH offers a bare Chromium build (`chromium`, no setuid sandbox
  helper) and Ubuntu 24.04 restricts unprivileged user namespaces
  (`kernel.apparmor_restrict_unprivileged_userns = 1`), so its sandbox could
  not start. Tests now try packaged Chrome first (`google-chrome`, which has
  the helper), and a startup failure is named with a fixed sentence
  (`seat_browser.startup_failure`). An operator on such a host must name a
  Chrome build with the helper; the tool never turns the sandbox off.

## Scoreboard with the hold enrolled (2026-12-15, Opus 5.5 hourly run)

- `tests/seat_acceptance.py`: `measure()` always builds the rig with
  `governance=True` (when the approval extra is installed) and then calls
  `hold_record(rig.gate, tasks=...)`, which reads `open_generation()` for
  the hold and open leases and the store (read-only) for which lanes were
  used. Row 2 is marked `{"tasks": False}`: it reads the image recipe and
  runs no task. Row 14 no longer needs its own `governance` flag.
- If you add a probe that builds its own runtime (`build_runtime` or
  `create_app`), pass `governance=rig.gate`, or its row reads PARTIAL with
  "no task took a worker lease from the coordinator".
- `remote_reach` uses `getattr(rig, "gate", None)`, because
  `test_api_remote.py` calls it with a bare namespace.
- Seen once in hosted CI (run 49573295813, the same code before the
  rebase): row 10's controlled browser failed with `BrowserError` and no
  page request, so the scoreboard read 15 of 16 and the test job failed.
  The pull-request run on that same commit and both runs on f33e1e4
  passed; 14 local runs of row 10 with the hold enrolled, 6 of them under
  CPU load, all passed. The engine records only the error's class, so
  which `BrowserError` it was is not known. If it repeats, record the
  message (startup, "the browser stopped" or a refused DevTools call)
  before changing anything.

## Clean-machine repeat of the seat guide (2026-12-15, Opus 5.5 hourly run)

- `.python-version` (3.12) is read by uv: `uv sync` and `uv run` pick 3.12
  even when the machine's `python3` is newer, and download a managed 3.12
  if none is installed. `requires-python` stays `>=3.12`; CI still sets up
  3.12. `tests/test_python_pin.py` fails if the pin, the workflows'
  `python-version` or a CPython-only locked wheel set drift apart; its
  negative control names `pgserver` for 3.13. If you move to 3.13, change
  all three together and check `pgserver` first.
- Seen on the clean run: `tests/seat_acceptance.py` exits 0 even when a row
  fails, so read the "N of 16 rows pass" line, not the exit code. With no
  browser found, row 10's reason reads "the seat has no browser.open tool;
  engine: not granted by policy", which does not say that no browser was
  found.
- Row 10's `BrowserError` repeated in hosted CI (pull-request run
  49599639542 on 42a9786, which touches no runtime or browser code; the
  live browser tests in the same job passed). The probe now puts the
  browser's own fixed sentence in row 10's note when it fails ("the browser
  stopped", "the browser refused <method>", "the browser did not finish in
  time", or a startup sentence); the engine still records only the class.
  Control: `RowTenFailureNote` in `tests/test_seat_acceptance.py`. The next
  failure names which one; fix the cause from that, not before.

## Scoreboard script on a clean machine (2026-12-15, Opus 5.5 hourly run)

- `tests/seat_acceptance.py` `main()` now returns 1 when any row is not PASS
  and prints `Not every row passes: <n> (<status>), ...` to stderr after the
  table. The earlier note "read the N of 16 line, not the exit code" no
  longer applies. `--write` still writes the file first. Nothing in CI
  calls `main()`. `tests/test_seat_acceptance.py` uses `table()`, so CI's
  scoreboard check is unchanged.
- `Rig.seat_browser` keeps the path `installed_browser()` chose (None when
  none was found). When it is None, row 10's note is `NO_BROWSER`. A
  browser that was found but failed still reports its own sentence, as before.

## Cockpit task pick and the timer (2026-12-15, Opus 5.5 hourly run)

- `Cockpit.refresh_views` used to set `#tasks` to `self.selected` whenever
  they differed. Textual posts `Select.Changed` from the value watcher and
  delivers it later, so a timer tick in between reverted the operator's
  pick. Two Changed messages (the pick, then the revert) then ended on the
  old task.
- Now `self._shown` holds the task the list last showed with the app's
  agreement (set by `refresh_views` and `select_task`). A list value that is
  a current task and differs from `_shown` is a pick not yet handled, and
  the timer leaves it for `select_task`. When the app moves `self.selected`
  itself (`perform` on the start and queue buttons), the list still shows `_shown`,
  so the timer syncs it as before.
- If you add code that sets `self.selected` and must show it at once, leave
  `_shown` alone so the next refresh pushes it. Set `_shown` only where the
  list's value and `self.selected` are known to agree.

## Real-model hold drill (2026-12-15, Opus 5.5 attended chat)

- Run it with a venv that holds every extra: `PYTHONPATH=src <venv>/bin/python
  scripts/hold_drill.py --root <new folder> --model qwen3:4b --hold-after 60`
  (the laptop's WSL has no python3-venv; a uv-made venv works).
- One CPU model turn takes 8 to 10 minutes there. Start it detached
  (`setsid nohup ... &`) and read the log; the PowerShell bridge times out
  near 30 seconds per call.

## Hold drill under test (2026-12-15, Opus 5.5 hourly run)

- `tests/test_hold_drill.py` starts `scripts/hold_drill.py` as a subprocess
  with `PYTHONPATH=src`, as the guide does. Like `test_seat_host.py` it needs
  `XENTECK_OLLAMA_SOCKET_TEST=1`; CI runs it in the governance step with three
  pinned sentences and `Ran 7 tests`.
- `ScriptedOllama` stalls its first chat call until the client hangs up (a
  peek on the socket reads end of file); `hung_up` is how the test knows the
  runtime dropped the call it was in. Later calls take replies from `script`.
- `parser()` in the drill is the one source for its arguments.
  `GuideMatchesTheTools` parses every drill command in `docs/SEAT_DRILL.md`
  with it and checks the exit table, so change the guide with the script.
- Row 10's two hosted-CI failures were both in row 10's own browser start,
  likely the job's first google-chrome launch; the later live browser tests
  in the same jobs started it in about a second. `_launch` now reads whether
  the browser had already ended (wait status) before killing it, and
  `startup_failure` names an exit, a signal or a silent `STARTUP_SECONDS`
  wait; known stderr markers still come first and stderr stays private.
  Control: `test_a_browser_that_hangs_or_exits_while_starting_says_which`.

## Checking a status label against hosted CI (2026-12-15, Opus 5.5 hourly run)

- The full suite (`unittest discover -s tests -v`) runs every module, but
  socket-gated modules skip there and run only in their own pinned step with
  the gate set (for example `XENTECK_OLLAMA_SOCKET_TEST=1` for
  `test_ollama_transport.py`). Read a module's outcome from the whole job
  log, not only the full-suite step.
- Textual and MCP tests interleave log output with the unittest lines, so
  the `ok` can land several lines after the test name. Count the outcome
  that appears between one test name and the next.
- `TEST_MATRIX.md` is a log: when later CI settles an old "pending" entry,
  add a follow-up paragraph with the same bold title right after it rather
  than rewriting the old one.

## Slow-disk contention in the hold store (2026-12-15, Opus 5.5 hourly run)

- To reproduce the hold race test's CI failures locally, wrap each writer in
  `strace -f -qq -o /dev/null -e trace=fsync,fdatasync -e inject=fsync,fdatasync:delay_exit=25000`
  (a local copy of the test only). Under the wrapper `writer.pid` is strace's,
  so the line counts in the failure message read 0; the exit codes and error
  lines are still right.
- GitHub refuses `rerun-failed-jobs` from this integration (HTTP 403), so a
  red run on a commit stays red; a new real commit is the only fresh run.

## Measuring the signed hold submit under load (2026-12-15, Opus 5.5 hourly run)

- Method, to repeat it: in a scratch folder, enroll a store as `Enrolled.enroll`
  in `tests/test_hold_direct_paths.py` does, start four copies of its `WRITER`
  under the strace wrapper above with `start_new_session=True`, wait until at
  least two are writing, write a signed trigger envelope as
  `Enrolled.envelope` does (reading the generation may itself need a retry),
  then run `python -m xenteck.cli governance-control --config ... submit ...`
  once, under the same wrapper, and read its exit code.
- Kill each writer's process group, not the Popen: SIGKILL to strace detaches
  its tracee and the writer keeps running on the deleted folder.
- At 80 ms delay the writers fence each other until one is left; measure there
  with one live writer.

## Command-line entries and the hold document (2026-12-16, Opus 5.5 hourly run)

- Adding a module with a `__main__` guard, or a new `xenteck <subcommand>`
  dispatch in `cli.main`, whose source never mentions governance fails
  `tests/test_standalone_entries.py` until the module is named in
  "Standalone entry points with no hold check" in `docs/GOVERNANCE_HOLD.md`.
  Put it in the group that fits (table, launcher-only, local files only) and
  write what it starts or opens from reading its `main`.
- In that section, put a module name in backticks only if the module is an
  entry. The test counts every backticked lowercase module name, and a
  non-entry name fails it as stale. Write helpers as file names
  (`speech.py`), which the test ignores.
- Guards written without spaces (`if __name__=="__main__":`, in `mcp_http`
  and `qualification`) are easy to miss with a plain grep. The test's
  pattern allows both forms.

## Entries that mention the hold (2026-12-16, Opus 5.5 hourly run)

- In "Entry points that mention the hold, read path by path" in
  `docs/GOVERNANCE_HOLD.md`, put only the twelve entry modules in
  backticks. A backticked entry that never mentions the hold fails
  `tests/test_standalone_entries.py` (it would otherwise pass as read), and
  so does a backticked non-entry. Write other module names bare or as
  file names (`governed_surface.py`). Subcommands in backticks are fine
  unless one is also a module name (`search`, `recurring`, `state` are).
- To repeat the PostgreSQL ordering check without PostgreSQL: replace
  `xenteck.postgres.PostgresLedger` with a stand-in whose `dialect` is
  "postgres" and whose constructor records what it would do
  (`build_runtime` imports the class inside the function, so patching the
  module attribute works), enroll a hold store as `Enrolled.enroll` in
  `tests/test_hold_direct_paths.py` does, trigger a hold, set
  `XENTECK_POSTGRES_DSN` to any value and call
  `xenteck.cli.main(["--postgres", "--governance-config", CONFIG, "migrate"])`.
  The engine's `bind_ledger` refuses only after the constructor returns.
- Local runs on a fresh cloud box: an ordinary user's `uv sync` needs the
  session's proxy variables and a readable copy of the proxy CA bundle in
  `SSL_CERT_FILE`; `su -` drops both.

## Killing a runner inside the hold store's transaction (2026-12-16, Opus 5.5 hourly run)

- `_INSIDE_BEGIN` in `tests/test_governance_recovery.py` replaces
  `sqlite3.connect` in the child before importing the hold store, so the
  store's own connection is wrapped. The wrapper only pauses (prints the
  lease id and sleeps); every statement still runs unchanged. It matches
  statements by their opening text (`INSERT INTO lease VALUES`,
  `INSERT INTO lease_owner`): if `HoldCoordinator.begin` changes that SQL,
  the runner returns without pausing and the case fails on its first
  check (`at` is "returned"), not silently.
- Read the store through a governed process (`statuses()`) before the raw
  `rows()` check: the first reader after a mid-transaction kill rolls back
  SQLite's hot journal, which a scratch check saw on disk after each kill.
- Revert scratch mutations as the repo owner: root's git refuses a
  repository owned by the ordinary user ("dubious ownership").

## Real Docker on a cloud box, and the seat shell hold tests (2026-12-16, Opus 5.5 hourly run)

- This cloud box has `dockerd`; started as root in the background it ran
  real containers (Docker 29.10.1, overlayfs) and pulled `python:3.12-slim`
  through the proxy. Put the ordinary user in the `docker` group to run the
  shell tests (the seat shell refuses root) and set
  `XENTECK_TEST_SANDBOX_IMAGE` to the image's repo digest, as the sandbox
  job does.
- `tests/test_seat_shell_hold_docker.py` imports `test_hold_direct_paths`
  as a module (`import ... as direct`) and subclasses `direct.Enrolled`.
  Do not import its test classes by name: the loader would run them twice.
- The `rm`-refusing wrapper is the runtime's docker only in the two
  refusal cases; the first case uses `/usr/bin/docker` itself. The wrapper
  logs each refused `rm`; the tests match it by container name because the
  first command's sweep removes dead owners' containers by ID.
- The job sleeps `LATE` (8) seconds before its write. Both hold cases fail
  on purpose if the hold took longer than `LATE - 1` seconds to settle,
  since the write checks would then mean nothing.

## Citing hosted CI in labels (2026-12-16, Opus 5.5 hourly run)

- A label written before its CI has run can only point at the room. The
  next landing can replace that pointer with the run ids, checked with
  `gh api repos/OWNER/REPO/actions/runs/ID` (event, head SHA, conclusion).
  None of those pointers is left after the 2026-12-16 03:40Z pass.

## Row 14's resume drill against real Docker (2026-12-16, Opus 5.5 hourly run)

- The new case in `tests/test_seat_shell_hold_docker.py` waits for the
  command's own first write (`starts.txt`) as well as a running container
  before it submits the hold, so the hold lands mid-command, not mid-launch.
- Docker names a container's host after the first 12 hex digits of its id
  (the seat shell passes no `--hostname`); the test reads `/etc/hostname`
  from the resumed task's next command to show it ran in a new container.
  If the shell ever sets a hostname, that check must change.
- Run one case with discovery so `tests/` is on the path:
  `python -m unittest discover -s tests -p test_seat_shell_hold_docker.py -k test_hold_mid_real`.
  `python -m unittest tests.test_seat_shell_hold_docker...` fails to import
  `test_hold_direct_paths`.

## A wrapper that withholds `docker create`'s answer (2026-12-16, Opus 5.5 hourly run)

- `HOLD_CREATE` in `tests/test_governed_surfaces.py` is the runtime's
  docker for the cut-off create case. `ProjectTests.docker` runs it with an
  empty environment, so its shebang is the test's own interpreter. It runs
  the real `create` as a child, writes `created.json` by rename (the test
  polls for it), then sleeps 60 s before printing the id. The hold's cancel
  kills the wrapper; the create has already finished, so no child is left.
- `pty_rehearsal.qualify` takes any absolute Docker executable path; the
  pinned image is `"python@" + bash_job._BASE`, which this cloud box pulled
  through the proxy.
- The governed-surfaces CI step tees only standard output (no `2>&1`), so
  only the print lines reach its log; it has no "Ran N" pin.

## Held MCP transports with nothing patched (2026-12-16, Opus 5.5 hourly run)

- `tests/test_held_transports_real.py` sets `XENTECK_GOVERNANCE_CONFIG` in
  `os.environ` for the whole test (as a trusted launcher would) and strips
  it from the control CLI's environment. The stdio peers do not inherit it:
  the MCP SDK starts them with its own small default environment.
- The marker files are named `<tag>.<pid>`; `started()` returns the tags.
  The process check matches the launcher's exact path as one `argv` entry
  in `/proc/<pid>/cmdline`, so it needs Linux (the test skips elsewhere).
- A `clear` advances the generation (1 while held, 2 after). Peers selected
  before the hold stay bound to generation 0 and are refused for good;
  select new ones after clearance.
- Mutating the HTTP side to prove the listener can see a held connection
  takes two edits: `HttpReadPeer`'s `@peer_operation` and the
  `connector_operation` wrapper on its first request. One alone leaves the
  socket closed.

## The HTTP MCP server process under a hold (2026-12-16, Opus 5.5 hourly run)

- `tests/test_mcp_http_server_hold.py` picks a free port by binding port 0
  and closing it, then starts the server on it; a port taken in between
  would show as "the HTTP MCP server exited before it listened".
- The server checks `Host` against its own port, so a counting proxy in
  front of it on another port is refused. That is why the held-transport
  case uses a bare listener and this case watches the workspace with
  inotify instead.
- The inotify watch covers the workspace directory only (not
  subdirectories); the test's file sits at its top.
- The prompt text comes back behind the reference banner ("Untrusted
  reference text. ..."); the test compares the part after the last blank
  line.

## A wrapper that witnesses the daemon before `rm` (2026-12-16, Opus 5.5 hourly run)

- `RM_WITNESS` in `tests/test_governed_surfaces.py` logs each Docker
  subcommand the runtime runs and, for `rm`, sleeps 0.5 s, records
  `docker inspect --format '{{json .State}}'` for the container, then
  execs the real `rm`. The sleep is what separates "the second field never
  reached Bash" (`running`) from "it arrived and Bash is about to answer"
  (`exited 0` after the sleep). Killing the owner's attached client did not
  end Bash on this box (no EOF exit 20 seen); the test accepts either.
- The write case's hook on `pty._ready` calls the control CLI with a
  blocking `subprocess.run` on purpose: the event loop cannot run the
  hold watcher until the trigger has committed, so the only thing that can
  stop the write is `_Terminal.send`'s own `fence.local_action()`.
- The first send makes one writable wait, so the second wait is the
  second field. If `_Terminal.send` ever splits a record, that count
  changes.

## A real PTY owner and its continuation clients (2026-12-16, Opus 5.5 hourly run)

- The continuation case reads the owner's readiness record as the first
  line of its stdout (25 s limit) and its result as the last line.
- An owner killed by the test never runs its own cleanup, so its
  container keeps running. The case's cleanup removes every PTY-labelled
  container that was not listed when it started; only a failing run
  leaves one.
- `asyncio`'s `process.returncode` stays `None` until the loop reaps the
  child. The second Docker client's `status=running` listing is the
  stronger "still waiting" check.
- Running the CI step's `uv run` as the ordinary user can rebuild the
  project; on this cloud box that needs `SSL_CERT_FILE` pointing at a copy
  of the proxy's CA bundle the user can read.

## A real peer that holds between its own listing pages (2026-12-16, Opus 5.5 hourly run)

- `tests/test_held_listing_pages_real.py` writes its peer (`PEER`) into
  the test's private directory and runs it with the venv's Python. The
  peer's arguments are: request log, armed trigger envelope, hold
  configuration, workspace. If the envelope file exists when a first page
  is asked for, the peer submits it through `xenteck.cli
  governance-control`, deletes it and logs `["trigger", returncode]`
  before answering. The MCP SDK starts stdio peers with its own small
  environment, so the peer never sees `XENTECK_GOVERNANCE_CONFIG`; the
  control CLI it runs gets the configuration from `--config`.
- The envelope is signed for the generation read just before the call and
  expires 45 s later. Arm it right before each held call.
- The same-turn case patches `ClientSession.list_tools` and
  `list_resources` with a wrapper that calls the original. It relies on
  `select_listed_tool` and `_discover` running no `await` between a page
  returning and the next loop check. If either loop gains one, the
  watcher can act first and the case stops proving the loop check (it
  would still pass).
- asyncio debug mode prints "Close running child process: kill ..." when
  the held call's peer is killed on cancellation; expected.

## Real peers for the no-hold settlement cases (2026-12-16, Opus 5.5 hourly run)

- `tests/test_no_hold_review_real.py` uses a standard-library JSON-RPC peer
  (`PEER`), not the MCP SDK, so 64 can start at once on a 2-CPU box (about
  5 s for all 64). It answers `initialize` by echoing the client's protocol
  version; the SDK client accepted it.
- The capacity case cancels its 64 calls only after the shared log shows 64
  `tools/call` rows (25 s limit), so a slow runner changes the wait, not
  the result. `LocalPeer` timeouts are 30 s so the cancel always comes
  first.
- Cancel (or the engine's tool timeout) leaves the lease `unverified`; the
  peer's own `LocalPeer` timeout does not (see TASKS, "measured gap"). Do
  not use the peer's timeout to make an unverified lease in a test.
- `governance-control status` lists at most 64 blocking leases (`LIMIT
  64`), exactly the capacity, so the case can read every lease id from it.
- The seat case pins today's behaviour on purpose; if the rule is ever
  enforced for peer timeouts, change that case with the code.

## Running entries under an enrolled launcher (2026-12-16, Opus 5.5 hourly run)

- `tests/test_launcher_config_real.py` builds each entry's command line so
  it reaches its selection: the batch jobs need a `run_sha256` from their
  own `preview` (taken in `setUp`), `connectors search` needs a
  `fixture-search` connector enrolled first, `api`, `tui` and
  `xenteck start` need `--db`. If an entry gains an earlier required
  argument, its refusal case fails with an argparse message, not silently.
- `bash_job` and `powershell_job` use `/usr/bin/docker` (fixed in
  `docker_batch._DOCKER`), so a stand-in on `PATH` cannot see them; the
  test relies on the hold store and the refusal for those two.
  `pty_rehearsal` finds `docker` on `PATH`; `project-tests` takes
  `--docker`.
- The cockpit control runs `python -m xenteck.tui` with no terminal; it
  creates its ledger before the app starts, and the test kills it once the
  ledger exists.

## Killed runners and their peers (2026-12-16, Opus 5.5 hourly run)

- `tests/test_lost_worker_fail_closed_real.py`'s peer reads its input to
  EOF after `tools/call` and exits, so a SIGKILLed runner leaves no peer
  behind; the case waits for the peer's PID to leave the process table.
- Each task has its own ledger file, so a runner killed inside a ledger
  write cannot block the other runner's ledger.
- The ledger's `tool_lease` event names the call's tool lease; the case
  reviews that exact id. `governance-control status` alone cannot tell the
  two calls' tool leases apart.

## Real peers that fail by themselves (2026-12-16, Opus 5.5 hourly run)

- `tests/test_self_ended_failures_real.py` is a plain `unittest.TestCase`
  (no event loop in the test process); every governed call runs in a
  runner process started with `python -c`, enrolled only through
  `XENTECK_GOVERNANCE_CONFIG`. The runners' trigger helper strips that
  variable before calling `governance-control submit --config ...`, so
  the control process is the operator's, not the launcher's.
- The connector crossing hook replaces `xenteck.mcp_local.stdio_client`
  in the runner with a wrapper that delegates and then commits the hold
  after the original's exit. It relies on `LocalPeer.call` running no
  `await` between leaving `stdio_client` and raising its `ValueError`
  (`asyncio.timeout`'s exit does not yield). If `LocalPeer.call` gains one
  there, the watcher can cancel first and the case would still pass
  without exercising `finish()`; rerun the `finish()` mutation then.
- The trigger envelope is signed for generation 0 and expires 45 s after
  it is written; the test writes it right before starting the runner.
- A container's first output line does not mean `docker ps` (without
  `--all`) lists it yet: the daemon updates the view `ps` reads just after
  the process starts. Poll, or use `docker inspect`, when a test needs
  "running" right after reading output.

## A hold mid-call with a real runner and peer (2026-12-16, Opus 5.5 hourly run)

- `tests/test_hold_midcall_resume_real.py`'s runner takes the generation
  as an argument (`-` for none) and prints either `{"state": ...}` or
  `{"held": ...}`; `Engine.run` raises `GovernanceHeld` on a hold or a
  stale grant, and the runner turns that into output with exit 0.
- `LocalPeer` refuses a timeout above 30 s (`ValueError`, which the engine
  records as the tool's own error and the task then completes). The test
  uses 30 s for the peer client and 120 s for the tool and the engine, and
  asks the hold to stop the runner within 15 s.
- A trigger moves the generation 0 to 1 and a clear 1 to 2, so after
  clearance both 0 and 1 are stale grants; the case checks both.
- The control CLI is the only signer path: `submit` reads the current
  generation from `status` before each signed command.

## The native child drill (2026-12-16, Opus 5.5 hourly run)

- `tests/test_hold_midcall_resume_real.py` now has one `drill(kind, ...)`
  for both cases; the runner takes the kind (`peer` or `child`) and the
  script to run. Both tools share the scope `fixture:work`.
- The child tool's `finally` (fixture code, as in `test_governance.py`)
  terminates the child and appends `["ended", returncode, pid]` to the same
  log the child writes; the case expects exactly `start` then `ended -15`.
- The late-write check waits until 2 s after the child's 8 s sleep would
  have ended, measured from when its start was seen, so a slow drill only
  shortens the wait.

## Terminal failures with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `tests/test_terminal_failure_real_docker.py` runs only with
  `XENTECK_GOVERNED_BASH_DOCKER=1`, as an ordinary user, with
  `/var/run/docker.sock` and `bash_job.IMAGE` present; elsewhere it skips.
- The project tests run in `bash_job.IMAGE` (digest-pinned Python 3.12), not
  `XENTECK_TEST_SANDBOX_IMAGE`, so the step needs no second image.
- The project test runner's `--receipt-dir` is how the test learns the exact
  container: `container.json` binds the id, and the container name is
  `xenteck-<run_id>` from `start.json`. Its parent must be a private (0700)
  directory owned by the user.
- The `rm`-refusing wrapper is passed with `--docker`; `bash-job` cannot take
  one (`docker_batch._DOCKER` is fixed), so only the project test runner shows
  the unconfirmed half.
- The lease rows are read from the hold store with a read-only SQLite
  connection (`mode=ro`); the test never writes the store except through the
  control CLI.
- In the Bash case the script sleeps 3 s after "ready" so the test's client can
  list the running container before the flood; `ps` can lag a container's
  first output (see the 09:06Z run's note above).

## Row 10's start budget and the busy-store signer (2026-12-16, Opus 5.5 attended chat)

- `seat_browser.SECONDS` is now `STARTUP_SECONDS + VISIT_SECONDS + 5` (75 s).
- `governance_control.submit` and opening the store for `submit` retry only
  on GovernanceHeld caused by sqlite3.OperationalError locked or busy.

## The lost-result runner (2026-12-16, Opus 5.5 hourly run)

- `tests/test_lost_result_not_released_real.py`'s runner takes a mode:
  `kill` subclasses `Engine` so that `_change` SIGKILLs the process when its
  records hold a `tool_result` with status `ok`; `plain` is the real engine.
  The hook writes and fsyncs the lease's recorded status to a witness file
  first, so the test can show the lease was `finished` at the kill.
- The runner's exit code is `-9` (`-signal.SIGKILL`) when the hook fires.
- If "Wait, don't fail" lands, this case must stay FAILED (the ruling's
  scope names it); if a change makes it wait instead, that change went
  beyond the ruling.

## Waiting for review instead of failing (2026-12-16, Opus 5.5 hourly run)

- The engine branch is in `Engine._loop` where a started call is found:
  `_review_status()` returns the lease status (or None); `human_reconciled`
  releases with `unknown`, the statuses in `_REVIEWABLE` wait, anything else
  fails closed.
- The wait record is per lease, checked against the events read at the top
  of the loop, so a waiting run writes at most one ledger change.
- `worker.run_claimed` maps a `RUNNING` row with an open wait record to
  `WAITING_OPERATOR`; `State.claim` skips it. If a later change wants the
  queue to continue by itself after the review, it needs the hold store in
  the claim path; the ledger alone cannot know.
- Auto-recover (plan item 3) will turn an `active` lease of a dead runner
  into `unverified` at startup; the waiting task is then reviewable without
  an operator's `recover`.

## Startup recovery (2026-12-16, Opus 5.5 hourly run)

- The CLI hook sits right after `require_task_workspace`, so a resume of a
  task bound to another workspace fails before it writes the hold store.
- The API hook sits inside `main()`'s `try`, after `serving()` validated the
  listen options, so a bad `--host` exits before recovery.
- The test reads the API's stderr only after the server accepts a
  connection, then terminates it; reading lines while it runs can block.
- The runner in the test needs `LocalPeer(timeout=...)` at 30 s or less;
  above that the peer refuses its configuration and the call never starts.

## Batch review (2026-12-16, Opus 5.5 hourly run, 13:06Z)

- The reconcile detail is now matched by `governance._REVIEW` (built from
  `REVIEW_LIMIT`); the old `_RECOVERY_EVIDENCE` pattern is gone. The duplicate
  check runs before the signature check, so a duplicate list is refused as
  "invalid control command: the review names a lease more than once".
- The single-lease refusal text is unchanged ("no matching unresolved
  lease"); a list adds ": <lease>; nothing in the list was reviewed". Tests
  elsewhere match the prefix with assertIn.
- The all-or-nothing guarantee is the store transaction's rollback: the loop
  raises inside `_transaction(write=True)`, and the command row is inserted
  only after every lease changed, so a refused list uses up no command id.
- `tests/test_governance_batch_review.py` reads lease rows with a read-only
  SQLite connection (`mode=ro`); its real-process runner takes all 64
  terminal leases in one process, so one SIGKILL and one `recover` make all
  64 `unverified`.
- CI: one block in the governance step, right after the recovery block
  (5 pass lines, "Ran 6 tests", OK).

## The no-lease-record runner (2026-12-16, Opus 5.5 hourly run)

- `tests/test_no_lease_record_real.py`'s runner is enrolled only when its
  environment carries `XENTECK_GOVERNANCE_CONFIG`; the test strips that
  variable for the unenrolled runner and CLI (`selected_gate` reads it, and
  an empty value is refused, so it must be absent, not blank).
- The ledger binds to the hold the first time an enrolled engine is built
  on it (`bind_ledger`, called from `Engine.__init__`), not when the task is
  created or read, so the test reads `hold_binding` read-only to show the
  moment it changes.
- A governed CLI resume of a FAILED task exits 1 with its status JSON; an
  unenrolled CLI on a bound ledger exits 2 with nothing on stdout.

## The busy-store lock holder (2026-12-16, Opus 5.5 hourly run)

- `tests/test_submit_window_real.py`'s holder is a separate `python -c`
  process with `BEGIN EXCLUSIVE`; it writes wall-clock times when it holds
  the lock and after it commits, so the test can compare a signer's end with
  the release across processes.
- The 12 s case starts its two signers together on purpose: one after the
  other would take about 11 s of the 12 s lock.
- The 2.5 s bound after the release separates "refused at once" (about
  0.2 s locally) from a retry to the end of the window (about 5 s).

## The live-owner runner (2026-12-16, Opus 5.5 hourly run, 15:06Z)

- `tests/test_live_owner_wait_real.py`'s `OWNER` is `test_auto_recover_real.RUNNER`
  in a process that outlives its run: it writes how the run ended to a file
  (written to `.part` and renamed) and waits for a `leave` file before it
  exits 0. The completion step uses the plain `RUNNER` by import.
- The busy store is a separate `LOCKER` process (`BEGIN EXCLUSIVE` on the
  hold store, then a `taken` marker, then wait for a `release` file). The
  test releases it only after the runner's outcome file exists, so both
  `finish()` calls (tool, then worker) meet the busy store and fail; with an
  earlier release the worker lease could settle while the tool lease stays
  `active`.
- Each governed CLI `resume` takes and settles its own worker lease, so the
  store gains a `finished` lease per resume; the test compares only the
  owner's two leases (captured before the first resume).
- The wait record's `status` is what the first waiting run saw (`active`);
  after startup recovery makes the lease `unverified`, `status` still shows
  `active` in `awaiting_review`. Measured, not changed (display only; the
  engine reads the store's own status when it decides).

## The startup-recovery lock holder (2026-12-16, Opus 5.5 hourly run, 15:06Z)

- `tests/test_startup_recovery_busy_real.py`'s `LOCKER` takes the SQL to run
  as an argument (`BEGIN IMMEDIATE` or `BEGIN EXCLUSIVE`), writes a `taken`
  marker, waits for a `release` file or its own deadline, writes the
  wall-clock time to `released` just before `COMMIT`.
- The write lock is what lets the worker get past `HoldCoordinator.__init__`
  (a read) to `recover()` (`BEGIN IMMEDIATE`). Each recovery attempt opens a
  new connection and waits 0.25 s, then `_patiently` sleeps 0.1 s, so the
  store shows up in `/proc/<pid>/fd` most of the time while it retries; the
  test waits for sightings 0.6 s apart before it releases the lock, which
  takes more than one attempt and cannot be the brief opening read.
- The killed runner comes from `test_auto_recover_real.RUNNER` and `PEER` by
  import, like the live-owner and queue-wait tests.

## The running-lease batch test (2026-12-16, Opus 5.5 hourly run)

- `tests/test_batch_review_running_real.py` imports the peer and runner of
  `tests/test_auto_recover_real.py` (the peer never answers `tools/call`),
  as `tests/test_queue_wait_real.py` does.
- The refusal names the first lease in list order that is not
  `unverified`, so the test lists the recovered lease first and expects the
  running one in the message.
- It writes one envelope file and submits that file three times; the
  command expires 110 s after it is written, and the whole test takes about
  3 s locally.
- Runner B is paused with SIGSTOP before the first `recover` and killed
  with SIGKILL while stopped (SIGKILL ends a stopped process). `alive()`
  treats a stopped process as alive; only a zombie counts as gone. To see
  the slow-disk fencing, run the control CLI under
  `strace -f -e inject=fsync,fdatasync:delay_exit=300000` with B left
  running.

## The browser's second start (2026-12-16, Opus 5.5 hourly run, 16:06Z)

- `seat_browser.STARTS` replaced `STARTUP_SECONDS`; `_launch(profile, seconds)`
  takes its budget and raises `_Silent` (a `BrowserError`) only when the
  start timed out with no known cause in its error output; `_visit` catches
  `_Silent` once, removes the profile, makes a new one and calls `_launch`
  again. Any other `BrowserError` from the first start is final.
- Whether a start is silent is decided by comparing its sentence with
  `startup_failure(os.devnull, timed_out=True, seconds=...)`, the sentence a
  timed-out start with nothing known in its output gets.
- The stand-in browsers in `tests/test_seat_browser.py` are shell scripts
  that log `$$ <profile>` per start. `exec sleep 60` keeps the logged PID, so
  the test can check the process is gone. The pipe-closing case patches
  `_Pipe.call` to wait for the stand-in's marker before the first command;
  that only fixes the order, the code under test is unchanged.
- `SilentFirstStartOfRowTen` (named to sort after `Scoreboard`, so row 10
  stays a CI job's first real browser start) points `XENTECK_SEAT_BROWSER` at a wrapper that
  sleeps on its first start and `exec`s the real browser after, and patches
  `STARTS` to (1, 30) so the test takes about 2 s.
- Reading a CI log for row 10: the scoreboard's search request line
  (`q=xenteck+seat+notes`) marks the start of row 10's browser; the next
  INFO line (row 15's `POST http://localhost/tasks`) comes after row 10 ends.

## The live-runner busy test and pausing a runner safely (2026-12-16, Opus 5.5 hourly run, 17:06Z)

- `tests/test_live_runner_busy_real.py` has its own PEER (answers
  `tools/call` only once a gate file exists; exits if its runner dies) and
  RUNNER; it does not import `test_auto_recover_real`, whose peer never
  answers.
- `holds_lock(pid, path)` reads `/proc/locks` and matches the pid and the
  file's inode only (not the device field). Lines with `->` are waiters and
  are skipped. The runner
  also holds POSIX locks on the ledger (WAL keeps a shared lock on the
  database and locks on `-shm`), on other inodes, so they do not count.
- `pause_outside(process, store)` is the way to pause a live runner in any
  real test that writes the hold store while the runner lives. A plain
  SIGSTOP is not enough: see "A runner stopped inside its own hold-store
  read keeps every commit out" in state/TASKS.md. The batch running-lease
  test imports it from this file.
- To see the race: loop SIGSTOP / check `holds_lock` / SIGCONT until it
  holds, then run a governed `resume`: it ends "governance store is
  unavailable; execution fenced" after the 5 s busy-store window.

## The batch review refusals test (2026-12-16, Opus 5.5 hourly run, 18:06Z)

- `tests/test_batch_review_refusals_real.py` takes the silent peer and the
  runner from `tests/test_auto_recover_real.py` and the answering peer from
  `tests/test_lost_result_not_released_real.py`. The same runner script
  completes the task when its peer answers, so one runner serves both.
- The three refused envelopes and the accepted one share a command id; the
  test writes each envelope to its own file named by a fresh uuid (not by
  the command id, which repeats).
- Each refused list names an unverified lease first, so a list applied in
  part would review that lease before reaching the bad entry.
- A list naming a lease twice is refused before the signature check and
  before the store is opened for writing; without that check the list is
  still refused, but only when its repeated entry finds the lease already
  changed, so the test pins the exact message.
- No runner is alive during the control CLI's writes, so no pause is
  needed here (compare `pause_outside` in the 17:06Z run's tests).

## Naming CI runs in labels (2026-12-16, Opus 5.5 hourly run, 18:06Z)

- To check a run before naming it: `gh api repos/<owner>/<repo>/actions/runs/<id>`
  (`head_sha`, `conclusion`) and `.../runs/<id>/jobs` (five `success`).
  A pull_request run's `head_sha` here is the branch head, not a merge
  commit. A landed commit's labels can only name its runs afterwards, so
  each landing leaves "not yet run when this was written"; the next docs
  commit or the next Opie fills them in from the room.

## CI apt installs (2026-12-16, Opus 5.5 hourly run, 19:06Z)

- Never call `apt-get` directly in a workflow: use
  `bash scripts/ci_apt_install.sh [apt-get install options] PACKAGE...`.
  `tests/test_ci_apt_install.py` (`WorkflowsUseIt`) fails on any line
  that runs `apt-get` (at a line start, after `; & | (`, or after `sudo`).
- The real class (`XENTECK_TEST_REAL_APT=1`) changes `/etc/apt/sources.list.d`
  while it runs (two `xenteck-ci-apt-probe-*.list` files) and installs, then
  purges, `xenteck-ci-apt-probe`; it fails before touching anything if that
  package or those source files already exist. Run it only on a throwaway machine (the hosted runner,
  a cloud box), as root or with passwordless sudo. Its plain `apt-get
  update` also refreshes every real source, so it needs the network.
- As root the stubbed class is skipped (the script then calls `apt-get`
  without `sudo`), so no single local run covers all three tests; hosted
  CI's test job (runner user with sudo) does.
- To read a failed apt step: the `E:` lines name the source;
  `Cloud:`/`Region:` and `Image:`/`Version:` at the top of the job log
  name the runner. Push run 49868561689's test job: AWS us-east-1,
  ubuntu-26.04 20261214.36.1, packages.microsoft.com 403 at 13.107.213.40.

## Solid room (2026-12-16, Opus 5.5 hourly run, 21:06Z)

- Read `docs/SOLID_ROOM.md` before building any solid-room part (run plan
  v7 items A2 to A10). P1 to P10 are pinned by Grandpa's ruling; do not
  reopen them in code. In particular: no host mode, a tool with no room
  version refuses in the solid room (never falls back to the bench or the
  light room), and a same-machine room is allowed only in tests, through a
  real sshd, marked as a test room.
- Reuse the SSH option set of `src/xenteck/ssh_rehearsal.py` (`_ssh_args`)
  for the room channel rather than writing a second one.
- Room channel (A2): to run the real-room tests locally, as root
  `bash scripts/test_room.sh up /home/<you>/xt-room <you>`, then as `<you>`
  `. /home/<you>/xt-room/room.env` and run `tests/test_room_channel.py`;
  `bash scripts/test_room.sh down /home/<you>/xt-room` removes the account,
  its processes, sshd and the keys. The script refuses to run twice.
- The room's processes are visible from the bench in a test room (same
  machine), which is how the tests check "every child is gone" independently
  of the room's own answer. On a real room only the room's answer exists.
- GNU `sleep` refuses extra words, so tests mark sleepers with
  `python3 -c 'import sys,time; time.sleep(int(sys.argv[1]))' N MARKER`; a
  `pgrep -f` on the room must use `[x]rest` so it never matches its own
  `bash -c` line.
- For A3: the job's owner string is `<bench boot id>:<pid>:<start time>`
  (written to the job folder as `owner`); a sweep of jobs left by a dead bench
  process is not built yet. The supervisor enforces the timeout on the room,
  so a dead bench leaves a job running at most until its timeout.

## Pausing live processes in hold tests, and measuring a slow disk (2026-12-16, Opus 5.5 hourly run, 20:06Z)

- `test_hold_midcall_resume_real` and `test_batch_review_resume_real` now
  import `pause_outside`/`holds_lock` from `test_live_runner_busy_real` and
  pause their runners for the control CLI's hold commit; so does the
  four-writer race in `test_hold_direct_paths` while each writer starts.
  `test_seat_shell_hold_docker` imports `test_hold_direct_paths`, so it now
  also imports `test_live_runner_busy_real` (Linux only, like the rest).
- To reproduce slow-disk fencing of the CONTROL CLI only: run it under
  `strace -f -qq -o /dev/null -e trace=fsync,fdatasync -e
  inject=fsync,fdatasync:delay_exit=300000` (a scratch subclass overriding
  `control()`). To slow EVERY process (writers too): strace cannot be used
  with `pause_outside`, because a traced process stops in state `t`, not
  `T`; use an LD_PRELOAD shim that sleeps after `fsync`/`fdatasync`
  (about ten lines of C, `dlsym(RTLD_NEXT, ...)`, delay from an environment
  variable). Keep both out of the repo.
- Under 40-50 ms per sync, four simultaneous `finish` commits after a hold
  regularly leave one or two leases `stop_requested`; look for "Hold race:"
  on stderr in a CI log to see the recovery path used.

## The file wall (2026-12-16, Opus 5.5 hourly run, 22:06Z)

- `tests/test_file_wall.py` is the permanent hostile-path test of plan v7 A4.
  `hostile(outside)` is the table of 25; keep it at 25 and add the solid room
  as a second room running the same table (A4 part 2), not a second table.
- It builds the seat with `seat_acceptance.Rig(root, git=False)`, so a change
  to the rig changes this test too. One call per turn, so the outcomes
  (`tool_result` or `tool_denied`) line up with the calls in order.
- A call that returns "ok" is a BREACH whatever it returned: a hard-link
  write without the single-link check replaces the link rather than writing
  through it, and the test still fails it.
- `file.find` is in the sweep, not the 25: it lists names, never contents,
  and does not show dot-names today.

## Solid shell (2026-12-16, Opus 5.5 hourly run, 21:06Z)

- Solid shell (A3): `governed_surface.check_connector()` must run in the tool
  call's own dispatch task; inside an `ensure_future` task it raises
  GovernanceHeld ("connector operation left its owning dispatch"). SolidShell
  checks before creating its launch task.
- A run that stops to ask for approval ends the task's background jobs (the
  engine's releases run whenever `run()` returns), so in a room without a
  closed network a job can never be fed (`shell.input` asks). That is why the
  test room's network is closed and the pass-line seat is open.
- Through TCP a DROP rule only times out (as an unrouted address would), so the
  room's network probe uses one UDP datagram: EPERM/EACCES means the firewall
  refused it. The host guide (A10) must use the same owner-match DROP rule.

## The acceptance check (2026-12-16, Opus 5.5 hourly run, 23:06Z)

- `acceptance.py` holds the event names (`acceptance_check`, `acceptance_started`,
  `acceptance`) and `NOT_CHECKED`. A verifier passed to `Engine` may now return
  True (checked, passed), False (failed) or `acceptance.NOT_CHECKED` (accepts
  without checking); `verifier=None` means not checked. Only "passed" writes
  `verified`. If you add a verifier that checks nothing, return `NOT_CHECKED`.
- The check runs through `self.broker.specs["shell.run"]` and `["file.read"]`,
  wrapped in one synthetic ToolSpec so `_handle` gives it the hold fence and
  settles its lease. A3/A4: when the solid room serves those two names, the
  check follows the seat into the room with no change here. Already true for
  the shell (A3 landed first): `RealSolidRoomCheck` runs a check's command on
  the test room; its file part fails closed until A4 part 2 serves
  `file.read` there, and then that test's expected failure becomes a pass
  (update it, and its pass line, in the same change).
- `awaiting_review()` now also reports a VERIFYING task whose check waits; the
  queue's claim SQL in `state.py` treats `acceptance_started`/`acceptance`
  after a wait like `tool_result`.
- Scoreboard: `Rig.run(..., check=)` and `Rig.accepted(task)`. Rows 1, 6, 7
  use them; keep each row's check something its own work makes true.

## The seat's working brief (2026-12-16, Opus 5.5 hourly run, 22:06Z)

- The brief is built per request from the task's own catalog
  (`broker.catalog(scopes)`) and `engine.room`, so a tool the task is not
  offered is never named. Keep it short: the test holds the full seat's brief
  to 1,536 bytes and to a sixth of the history budget at a 16,384-token
  window. A new tool family gets a few words in `seat_brief.FAMILIES`, or is
  listed by name alone.
- The nudge is only for an open-seat task's FIRST turn (`row["turns"] == 0`)
  answered with text only while tools were offered, and only once
  (`work_nudge` in the record). Second-opinion review comes first: a reviewed
  seat's text-only answer goes to its reviewer, never to the nudge. A reviewer
  is an open seat WITHOUT `files:write` (`seat_review.READ_SCOPES`), so
  `seat_brief.working_seat` leaves it out of both; keep that test if the
  reviewer's scopes ever change.
- Any scripted open-seat test whose model answers text-only on its first turn
  now needs a second answer (the nudge's turn); without one the second turn's
  empty answer fails verification.
- `context_window` renders `work_nudge` as a user message right after the
  answer it followed, permanently; a saved nudge with no answer before it, or
  inside an open tool exchange, is refused as a damaged record.
- Solid room: `SolidShell.brief_room` is its line (it reads the shell's own
  scope, so "closed" appears only when the settings said so; the probe runs
  later, at the first call). When A4 part 2 gives files a room version, update
  its last sentence if no tool refuses any more. Never reuse `LIGHT_ROOM`.

## The solid files (2026-12-17, Opus 5.5 hourly run, 00:06Z)

- The room runs the light room's OWN file code: `solid_files.bundle()` reads
  `workspace.py`, `seat_find.py` and the seven standard-library modules they
  import from the installed package and sends them, zlib'd, with every call to
  the room helper's `files` operation, which loads them from memory (a
  meta-path finder over the dict) under `python3 -I -S`, builds `Workspace` on
  the room's workspace folder and runs the named tool's own handler. If you add
  a light file tool, put its name in `solid_files.TOOLS` (a test fails if the
  two sets differ); if a file module gains an import, it must be standard
  library or another module in `MODULES` (a test checks).
- A tool's refusal comes back as {"raised": class, "message"}; the bench maps
  built-in classes back (`RAISED`), anything else is `RoomError`. The helper's
  own refusals (`fail`, exit 3) all happen before the tool runs, so for the
  writes only an unanswered call is outcome-unknown (`RoomUnconfirmed`).
- A5: `seat_acceptance.Rig(root, seat_room=settings_path)` builds the solid
  seat; `tests/test_solid_files.test_room_settings(dir, workspace)` writes the
  operator's settings file from the test room's environment. A nested
  workspace ("x/work") works; the wall uses one so `../outside` exists.
- The test room's network is closed, so the open seat's `shell.run` runs
  unasked there; tests that need asking must use a room settings file without
  `"network": "closed"`.
- The red push run on claude/runtime-build for 43346a9 (49931835489) failed in
  `test_auto_recover_real` (not this work); see the room entry
  opie_room_20261217_0011z_red_run_on_43346a9_auto_recover.

## The solid scoreboard (2026-12-17, Opus 5.5 hourly run, 00:06Z)

- Regenerate with a test room up: `. DIR/room.env; python tests/seat_acceptance.py
  --solid --write`. The light board is still `--write` alone; both use the same
  probes. A probe that looks at the workspace must use `await rig.text(path)` /
  `await rig.plant({...})`, never `rig.work` directly, or the solid board reads
  the bench by mistake; another runtime built inside a row takes
  `**rig.room_options`.
- When A6/A8/A9/A10 land, remove that row from `ROOM_PENDING`, regenerate the
  solid board and make sure the row reaches PASS for the right reason (its tools
  ran on the room).

## The allow-list gateway (2026-12-17, Opus 5.5 hourly run, 01:06Z)

- One gateway per solid room, built in `cli.build_runtime` from
  `RoomSettings.gateway`; it starts listening lazily, in the running event
  loop, at the first job of a task (`SolidShell._proxy`). A room job gets a
  proxy only when it is started inside a task (`seat_agents.CALLER`); outside
  one it has no network.
- Keys belong to tasks and are revoked in `SolidShell.release` (engine
  `releases`), BEFORE the jobs are stopped. A new run of the same task gets a
  new key. Keep that order if `release` changes.
- `network` events are appended with `Ledger.network`, which does not touch the
  task's state or revision (like `Ledger.note`), so the gateway never races the
  engine's own changes; a finished task refuses them (Conflict), and an allowed
  request that cannot be recorded is refused.
- The room helper's `op_start` takes a seventh argument, the proxy URL's length;
  the URL follows the command on standard input and must match `_PROXY`. Never
  put it on a command line (the bench's process list would show the key).
- A8 (browser on the room) and A9 (MCP peers on the room): give their room
  processes the same task gateway URL (`gateway.proxy(task, generation)`) and
  revoke with the task; do not add a second gateway.
- The test room's loopback is open to the room account: a test must not take a
  room program reaching a bench loopback server as proof of anything.
- `SolidShell.brief_room` now also says the file tools work in the room's
  workspace folder (the 00:06Z run's A4 follow-up note) and, with a gateway,
  names it and up to six listed hosts.

## Git on the room (2026-12-17, Opus 5.5 hourly run, 02:06Z)

- Same trick as the solid files: `solid_git.bundle()` sends the file modules
  plus `local_paths`, `repository`, `seat_git`; the helper's `files` operation,
  given `"git"`, builds `Repository` and `SeatGit` on the room's workspace with
  that Git and runs the named tool (or `git.seed` / `git.export`, the room-only
  steps). If `repository.py` or `seat_git.py` gains a module-level relative
  import, add that module to `solid_git.MODULES` (a test checks; imports inside
  `repository.main` are the operator's and exempt).
- The forge stays on the bench. `forge.pull_request` in the solid room =
  `git.export` on the room (bundle, base64, reply bound `EXPORT_REPLY_BYTES`)
  then `SeatGit.pull_request_bundle` on the bench: exact refs check, staging
  repo + `fsck --strict` (Git 2.43 does not fsck bundle fetches), then an
  atomic, unforced fetch with `fetch.fsckObjects` into `forge/repo.git`.
- Seeding: `await solid_git.seed(channel, workspace, git)` needs an EMPTY room
  workspace (nothing but the bundle it puts there). A10's `room seed` should
  call it; `room reset` must empty the workspace first.
  `seat_acceptance.Rig.enter()` seeds every solid row (git=True), so solid rows
  see README.md and `.git` as the light rows do.
- `Rig.checkout()` is now async and, in the solid room, returns (bench, room)
  views; `Rig.show(folder, revision)` reads a clone in the room the seat works
  in; `Rig.sh(command)` runs a command on the room as the test.
- `seat_git._QUIET` (no automatic housekeeping) is on every `SeatGit` Git
  command in both rooms. The first PR run on this work (49959248893) went red
  without it: Git 2.56 on the runner detached `git maintenance` after the
  forge's fetch and it changed `objects/pack` while the test removed its
  folder. Local Git here is 2.43, which did not show it.
- A6 part 2 (deps.install on the room): remove row 8 from `ROOM_PENDING`,
  regenerate the solid board; use the gateway's proxy (A7) for any index
  access, never a second gateway.

## Dependencies on the room (2026-12-17, Opus 5.5 hourly run, 02:06Z)

- `SolidShell(channel, packages=DIR, workspace=ws)` offers `deps.install` with
  the light spec (`ShellTool.deps_spec` called on the solid shell, timeout +30)
  and the light allow-list reader (`allowed = ShellTool.allowed`). If the light
  install command or allow-list rules change, change both rooms together.
- Every room job of a shell with a wheelhouse is started with
  `packages=True` (helper `start` gets an 8th argument "1"), so the supervisor
  sets `PYTHONPATH=<room home>/<workspace>/.seat-packages/python`.
- The wheels go to `.xenteck-wheels-<16 hex>` in the room's workspace with
  `RoomChannel.put` (one SSH call per wheel), and the pip command's `trap`
  removes the folder on exit; the gateway is NOT used (no network for
  installs, as in the light room).
- The CI room step installs `python3-pip` if the runner's `/usr/bin/python3`
  lacks pip; A10's host guide must install `python3-pip` and `git` on a room.
- Room jobs' environment now: HOME, PATH, LANG, SHELL, USER/LOGNAME, the
  gateway's proxy variables (A7), PYTHONPATH (with a wheelhouse) and
  PYTHONPYCACHEPREFIX=<job folder>/pycache. A same-size edit in the same second
  made solid row 7 PARTIAL on the runner before the last one existed.

## The browser on the room (2026-12-17, Opus 5.5 hourly run, 03:06Z)

- `SolidBrowser` is the light `SeatBrowser` with `_launch`, `_finish`,
  `_preflight` and the profile steps overridden; the page logic (`_visit`,
  `_Page`, the request rules) is shared. Change the light browser's steps and
  the room version follows; keep `_finish` able to run after a cancel.
- One SSH connection per browser start: `RoomChannel.browser` sends the helper
  and a JSON request (path, switches, startup markers, error-file name), then
  NOTHING until the helper's R frame, because the helper read the request
  through Python's buffered stdin and then reads fd 0 raw. Keep that order if
  you add a stream op (A9's MCP peers can reuse `BrowserStream`'s framing).
- Frames from the room: kind byte, 4-byte length, body. R ({"uid","pid"}), D
  (raw DevTools bytes, at most 64 KiB), E ({"ended","marker","remaining",
  "timed_out"} or {"error"}). A line starting with "{" is the helper's own
  refusal (fail()).
- The browser is a job: its folder has `supervisor` (helper pid, start, the
  browser's pid as group and session), `owner`, `profile` (the `/tmp` path),
  `status.json` at the end. `stop_confirmed(job)` is ALWAYS called after a page,
  so `RoomUnconfirmed` reaches the engine when the room cannot confirm.
- Chromium aborts with "Socket path too long" when its profile path is long
  (the singleton socket must fit 107 bytes): keep the room profile short.
- When A6/A9/A10 land, row 10's room evidence (`SolidBrowser.started`, the
  room's uid for each start) is what makes it PASS; do not drop it.

## MCP peers and skills on the room (2026-12-17, Opus 5.5 hourly run, 04:06Z)

- `SolidMcp` is the light `SeatMcp` with two hooks: `client()` returns a
  `RoomPeer` (one per call, like `LocalPeer`) and `kept()` lets `RoomError`s
  (above all `RoomUnconfirmed`, outcome unknown) leave `call()` as they are;
  every other failure is still the fixed `SeatMcpError`. The contract checks
  are `mcp_local.approved_call`, shared: change them once for both rooms.
- `RoomChannel.peer` follows the browser's order: helper + JSON request, then
  NOTHING until the R frame. `PeerStream` is `BrowserStream` unchanged (only
  its name and docstring). `room_stdio` is the SDK's stdio transport over that
  stream (newline-delimited JSON-RPC). `room_session` ALWAYS finishes the
  stream and calls `stop_confirmed(job)` (except after `RoomRefused`, when
  nothing ran), even when cancelled.
- The room refuses a peer whose command, working folder or argument paths the
  room's account could change (`changeable` in the helper): CI and the solid
  board put the peer in a fresh `/tmp/xt-...` folder of the bench's account,
  mode 755 (sticky `/tmp` protects the entry). A10's host guide should tell
  operators to put room peers under a root-owned folder.
- A room's `python3` has no MCP SDK, so tests use `tests/room_mcp_peer.py`
  (standard library only). Its "hang" variant starts a program that leaves its
  session (`<marker>-called`), which the hold test uses to know the call arrived.
- Skills: the helper's `files` operation builds the light `SeatSkills` on the
  room's workspace when the request carries `local_paths`, `local_skills` and
  `seat_skills`; the bench adds the operator's (`LocalSkills.list(["global"])`)
  and names collisions. If the light skill code or its listing order changes,
  both rooms follow by construction; re-run `RealSolidSkills`, which compares
  the room's listing with the light room's for the same layout.
- The solid board's header now names the browser, MCP and skills; ROOM_PENDING
  holds only row 2 (A10). When A10 lands, remove it and regenerate with a test
  room up (`. DIR/room.env; python tests/seat_acceptance.py --solid --write`).

## Room lifecycle (2026-12-17, Opus 5.5 hourly run, 04:06Z)

- `xenteck room ...` dispatches to `room_admin.main` before the main parser
  (like `skills`, `task-audit`). It takes only `--seat-room ROOM.json` (plus
  `--workspace`/`--git` for seed, `--into` for fetch).
- Helper ops: `survey WORKSPACE` (python version, `/usr/bin/git`, bash/git/node/
  pwsh on the room PATH, free bytes, workspace absent/empty/in use), `reset
  WORKSPACE` (refuses while any job's supervisor is alive: `running_jobs()`),
  `fetch WORKSPACE` (gzip tar, base64 in the JSON reply, `FETCH_BYTES` 8 MiB,
  reply bound `FILES_REPLY_MAX`).
- `room_admin.unpack` is the only place the bench reads a fetched archive:
  keep its member check (plain files and folders, plain names, no `.git`,
  `MEMBERS`, `UNPACKED_BYTES`) ahead of `extractall(filter="data")`.
- The solid board is 16 of 16 with `ROOM_PENDING` empty; row 2 is a text
  check of SEAT_HOST.md's Layout C, so keep the four language names in that
  section.

## Time and token counts (2026-12-17, Opus 5.5 hourly run, 05:06Z; plan v7 B3)

- Every model call site in the engine (`_summarize`, the turn in `_loop`) sets
  `began = monotonic()` right before `provider.generate(...)` and records
  `model_usage.record(purpose, row["turns"] + 1, seconds, usage, outcome)` in
  the same `_change` as its result. A new model call site must do the same, or
  its calls vanish from the totals.
- A provider reports counts ONLY on its `done` event:
  `ModelEvent("done", usage=reported_usage(prompt, output))`. `reported_usage`
  turns odd values into None and returns None when neither count was given, so
  `ModelEvent("done")` stays equal for servers that report nothing. A new
  adapter should use it rather than its own checks.
- The event goes directly BEFORE the answer (`assistant`) or the summary record,
  and before `failure` on a failed call. The model view ignores it; tests that
  count events of a turn will see one more.
- Totals are computed from the events every time (no stored column, no
  migration): `model_usage.totals(events)` for one task,
  `model_usage.totals_by_task(db, ids)` for a history page (one query, `?`
  placeholders, works through the PostgreSQL adapter's translation; PostgreSQL
  itself not exercised here).
- If a future item adds token budgets, read them from these events; nothing
  decides anything from them today.
- The cockpit's interval timer calls `Cockpit._tick`, not `refresh_views`:
  `_tick` drops `NoMatches` (widgets gone while the app closes). Do not route
  user actions through `_tick`; a missing widget there is a real bug.

## The tamper-evident record (2026-12-17, Opus 5.5 hourly run, 06:06Z)

- Every event goes through `Ledger._append`, which now reads the task's last
  event (`ledger_chain.previous`) and inserts with an explicit seq and link.
  Callers must hold the store's write transaction (all do: `transaction()` is
  BEGIN IMMEDIATE on SQLite, the ledger-tx advisory lock on PostgreSQL). A new
  writer of the event table that bypasses `_append` writes an unlinked event,
  which `verify` reports as a break.
- The link covers the payload TEXT as stored (not re-serialized JSON) and the
  time as a float; never rewrite stored payloads or times (a migration that
  reformats them breaks every chain).
- A task with events from before the change: its first new event links to a
  seal over those events (`Seal`), so `verify` re-reads them in seq order.
- `evidence.py` must not mention the hold's module by name in its source, or
  `test_standalone_entries` moves it to the read-path-by-path section.
- `evidence export` refuses keys and exports inside any workspace the store's
  task rows record (`root:dev:ino` identities); fixture workspaces with no
  path are ignored.
- A test that pins PostgreSQL's `SCHEMA_VERSION` now sees 10.
- PostgreSQL migrations must be safe to run again: tests rebuild an older
  store by dropping some objects and resetting `schema_version`, then migrate
  (`test_memory_admin` re-runs 4 to 10). Migration 10 is `ADD COLUMN IF NOT
  EXISTS` for that reason.

## Small tool gaps (2026-12-17, Opus 5.5 hourly run, 05:06Z; plan v7 B4)

- `Workspace.entry(path, create=True)` is the only place folders are made;
  only `file.write` and `file.move`'s destination use it. Keep every other
  tool on `create=False`.
- `file.move` holds a `flock` on the SOURCE folder only: taking a second lock
  on the same folder through another descriptor would refuse a move within one
  folder.
- The solid room needs nothing more for new workspace tools than their names in
  `solid_files.TOOLS` (and `WRITES` for writes): the room runs the light
  `workspace.py` it is sent.
- `ShellTool._env_entries` walks the workspace on every container start
  (bounded at 500,000 entries). If shell starts get slow on huge workspaces,
  this walk is the first suspect.
- Row 6 of both boards now names "with the seat's own file.move and
  file.delete"; regenerate both boards if its probe changes.

## CI pins and the front pages (2026-12-17, Opus 5.5 hourly run, 06:06Z)

- To move an action to a newer release, read the SHA GitHub resolves for the
  new tag (a job log prints "Download action repository '...' (SHA:...)"),
  pin it with the tag in a comment, and let `tests/test_ci_pins.py` check the
  form. Never put a bare tag back.
- The README's setup sentence must still lead straight into the smoke test
  (`test_hold_drill.GuideMatchesTheTools`); the new sections sit above "What
  works today", not between them.
- When B4's `file.move`/`file.delete` land, the README and ARCHITECTURE tool
  lists ("file tools") stay true; the scoreboards' row 6 text changes by
  regeneration, not by hand.

## Load-dependent tests (2026-12-17, Opus 5.5 hourly run, 07:06Z; plan v7 item 16, part c)

- `RowTenFailureNote` needs nothing more: its ConnectionResetError was fixed by
  d700a7a. If it ever fails again, the stress harness is simple: run that one
  test method in a loop in four processes with two busy loops beside them; the
  old write fails it about two runs in three, the live code 0 of 2,000.
- Table extraction (`inspect-preview.mjs --extract-table`) now calls
  `settle(context, page, href)` after `readTable` and before judging. The
  settle URL is `ORIGIN/.xenteck-settle-<uuid>`; the route handler answers it
  first (204), before `attempted` is counted. Do not move that check below the
  counting, and do not send the settle request from the page's own world
  (`page.evaluate`): a page that replaces `fetch` would then be refused.
- The two refusal messages mean different things: "check the exact preview,
  table shape, or page activity" is the judgment before any row is shaped;
  "unexpected page activity" is the last look after the browser closed. The new
  test pins the first for requests sent while or just after the table is read.
- Other preview modes (button, link, fields, artifact, screenshot) still judge
  page activity at a moment without a settle request; none has missed in CI.

## Naming plan v7's CI runs (2026-12-17, Opus 5.5 hourly run, 09:06Z)

- `grep -rn "not yet run when this was" docs state` lists what is left; after
  this commit only two TASKS lines remain and both are meant (one already says
  it was named later, one quotes the phrase).
- To fill a label: `actions/runs?head_sha=<full sha>` gives the push and
  pull_request runs of the landed commit and the live branch's own push run;
  `actions/runs/<id>/jobs` must show five `success`; `git show
  <sha>:.github/workflows/ci.yml` must pin the test file (the room-step files
  run only in the test job's room step, which a failure in an earlier step of
  that job skips).
- A replacement that spans wrapped lines: match the phrase with any run of
  spaces or newlines between words, inside its own `##` section only, and
  rewrap only the lines you changed (TASKS is wrapped at 78 columns); a
  rewrap of the whole file touches other Opies' lines.

## Solid row 2 asks the room (2026-12-17, Opus 5.5 hourly run, 15:06Z; plan v8 item 17)

- The note above ("row 2 is a text check of SEAT_HOST.md's Layout C, so keep
  the four language names in that section") no longer holds: solid row 2 runs
  `ROOM_LANGUAGES` on the room through `Rig.sh` and decides each language from
  the room's answer (`room_languages`). The guide is only pointed to.
- Each command prints `<language> 42` computed by that language; keep the
  product out of the command text (`RoomLanguages` checks it), and keep
  `NOT_ON_PATH` free of quote characters (it is echoed in single quotes).
- `SolidRowTwo` takes pwsh off the room account's PATH by prefixing every
  command it sends with a PATH of links to python3, node and bash in the row's
  own room folder (`without_pwsh`); the folder goes with the row.
- On a machine without PowerShell the solid board is 15 of 16 with row 2
  naming pwsh: that is the row working, not a regression. The committed board
  is 16 of 16 because hosted CI's room account has all four; the room step
  prints "room account: <program> -> <path>" for each before the tests.

## Hosted seats (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 19)

- Every hosted test talks to `StandIn` in `tests/test_hosted_seats.py`: an
  HTTPS server on loopback with a certificate `certificate()` makes for one
  name with openssl. `hosted.Network` is the only seam: `resolver` answers a
  public-looking address (93.184.216.34), `dial` sends that address to the
  stand-in's loopback port, `cafile` trusts the stand-in's certificate. The
  production values are the defaults; never add a flag that sets them.
- The CLI test runs the real `cli.main` in its own process through `WRAPPER`
  (it sets the network seam and points the light shell at a stand-in Docker
  socket); the stand-in reads all of /proc while it holds each call, so a
  key in any argv or readable environment fails the test.
- Items 20 and 21 should extend `HostedSeat` (or add their own class) rather
  than loosen any check here; the pass line is printed in `tearDownClass`
  only when the three parts passed in the same run, so a new test in that
  class does not change it.
- Item 21: `PROTOCOLS` in hosted.py, `hosted.provider()` and the profile
  check are where a second protocol plugs in; `HostedOpenAIProvider._exchange`
  holds the transport rules (TLS, hold check, redirect, key-in-reply) and
  should be shared, not copied.
- Never put a real key in a test or a log; the made-up key starts
  `made-up-key-`.

## Hosted caps (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 20)

- `CAP_REACHED` is a real task state. Anything that lists task states by
  hand must know it: `ledger.TRANSITIONS` (others derive from it),
  `extensions.STATES`, `worker._OUTCOME`, the queue claim SQL in `state.py`,
  and `HISTORY_STATES` in `web/src/main.jsx`.
- The cap check is `engine._cap_reached` -> `hosted.cap_reached`; it runs
  after `_mark_seat`, so a profile edited with higher caps is recorded first
  and counts. The task cap in force is the newest of a `hosted_cap_raised`
  record and the seat mark's caps (`hosted.task_cap`).
- Item 21 gets caps for free if its provider keeps a `profile` attribute of
  type `HostedProfile` and its replies report usage through
  `models.reported_usage`.
- To run the console specs on a box whose Playwright browser revision does
  not match, use a local-only config with `launchOptions.executablePath`;
  never commit it.

## Hosted seats, Anthropic protocol (2026-12-17, Opus 5.5 hourly run, 18:06Z; plan v9 item 21)

- A protocol is a `HostedProvider` subclass in hosted.py: `PROTOCOL`, `NAME`,
  `_headers()` and, unless it is the OpenAI-compatible shape, `generate()`.
  Never copy `_exchange` or `_local_chat`; every transport rule lives there
  once. Add the protocol to `PROTOCOLS` and to the table in
  `hosted.provider()`.
- The wire form lives in its own module (`anthropic_messages.py`), with no
  network: `request()` and `parse()` are what `AnthropicWire` tests directly.
  `parse()` is a generator that validates the whole reply before it yields,
  so a bad reply never yields half its events.
- A reply the runtime will not use but the provider did answer (and bill)
  raises a `ProviderRefused` subclass with `usage=`; the engine records those
  counts on the failed call, so item 20's caps count it. Raise it with
  `sent=False` only when nothing was sent (usage is then dropped).
- `tests/test_hosted_anthropic.py` imports item 19's `StandIn`, `Lab`,
  `certificate` and `WRAPPER` from `test_hosted_seats.py`; keep those names
  stable. Its pass line prints from `tearDownModule` only when all six parts
  passed, so the caps part (which skips until item 20's `hosted.CAPPED`
  exists) keeps it from printing on a branch without item 20.
- Board row 16's hosted parts use `FakeHosted` (a TLS stand-in that answers
  only a request with the key in the protocol's own header) and
  `dns_certificate`; the stand-in reports token counts because item 20 stops
  a hosted task whose last call reported none.
- `anthropic-version` is pinned in `anthropic_messages.VERSION` and the test
  pins the literal; change both together, and only after reading Anthropic's
  current documentation (say which pages and the date in DECISIONS).

## Hosted check (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 22)

- `hosted.check` talks through the same provider class a hosted seat uses,
  so a new protocol (item 21) gets the check for free if `hosted.provider()`
  builds it. Its output lines are pinned word for word in
  `tests/test_hosted_check.py`; change both together.
- Never run `xenteck hosted check` against a real provider: that is
  Grandpa's, by his own hand (H8).
- Any test that calls `cli.main` in-process must save and restore the
  process umask: `cli.main` sets 077 (see the room entry
  opie_room_20261217_1825z_red_hosted_caps_umask_named).

## Naming plan v9's CI runs (2026-12-18, Opus 5.5 hourly run, 02:06Z)

- `grep -rn "not yet run when this was" docs state` now lists only lines
  that say the label was named later or quote the phrase (three in TASKS,
  three in these HANDOFF notes); no status label is left waiting.
- A pass line can be checked in a run's own log as well as by the job's
  conclusion: `actions/jobs/<job id>/logs`, then grep the exact line. The
  CI's `grep -Fqx` makes the job fail without it, so this is a second look,
  not a different test.
- `test_solid_mcp.RealSolidMcp.test_solid_mcp_pass_line` has failed twice on
  commits that do not touch it (f74b7ec's live run, 76163f0's pull_request
  run): its watch scans /proc and could miss a short-lived peer. Fixed as plan
  v11 item 35 (see the end of this file); "only the room's account" stands.

## Light room gateway (built 2026-12-17, plan v8 item 18; landed as plan v11 item 34)

- Held back until Grandpa's word of 2026-12-24 (decision
  `runtime_plan_v11_yes_20261224`). Still off unless the operator passes
  `--shell-gateway`.
- `ShellTool._attached` builds the plain argv first (so a bad command never
  reaches Docker), then, only with a gateway and inside a task, checks the
  network (`LightGateway.ready`: inspect, listen on the bridge address, probe)
  and rebuilds argv with `--network=NAME` and `--env-file`. Keep that order.
- `release()` revokes the task's key after its jobs stop; the gateway closes the
  task's tunnels then.

## The tryout version (2026-12-24)

`xenteck tryout` opens a chat window on the operator's own machine with any model of one provider ([TRYOUT](../docs/TRYOUT.md)). It is installed and rehearsed on Grandpa's laptop against a stand-in model, and a real free model has answered him in it. Next, in order: fix whatever his own use shows; real GitHub under its own account (item 42).

## The solid MCP test's watch (2026-12-25 UTC, Opus 5.6 hourly run, 03:06Z; plan v11 item 35)

- A test that watches for a program must make the program wait for the watch,
  not the other way round: `Watch` in `tests/test_solid_mcp.py` makes the file
  `seen`, the peer waits for it. A `watched=True` peer without a running `Watch`
  waits its full 20 s and then goes on.
- `tools(watched=True)` gives the peer a 30 s time limit instead of 8 s, so the
  wait fits inside it. The gate file lives in the bench's own folder: the room's
  account can look for it and cannot make it.
- `tests/test_solid_browser.py` has a watch of its own; its Chromium lives for
  seconds and has not been missed, so it is unchanged.

## A provider in trouble (2026-12-25, Opus 5.6 hourly run, 04:06Z; plan v11 item 37)

- `hosted.trouble(profile, exc)` is the one place that decides whether a failed
  call stops a task resumable: every `HostedFailed` does, except `HostedCut` (a
  reply cut short). `HostedRefused` (the runtime's own rules) still ends it. Give
  a new failure its `code=` where it is raised.
- `PROVIDER_STOPPED` is a real task state. The places that list states by hand
  are the same as for `CAP_REACHED` (see "Hosted caps" above).
- A run that finds a task in that state takes it as the operator's resume. So
  anything that starts runs by itself must leave such a task alone: the queue's
  claim SQL does, and `SeatAgents._stopped` does for `agent.wait`.
- The stand-in in `tests/test_chat_window.py` (`Provider`) answers with a reply, a
  `(status, headers, body)` or a function; a function that raises
  `ConnectionError` closes the connection with no answer.
- To run one console spec here: a local config that sets
  `launchOptions.executablePath`, never committed.

## The chat window's browser test (2026-12-25, Opus 5.6 hourly run, 04:06Z)

- The spec starts `scripts/chat_window_fixture.py` itself and reads one JSON line
  from it (address, code, the peer's log). `model()` there decides every answer
  from the operator's newest message, so a new case is a new sentence.
- A step's words and its target are two elements with no space between them:
  match them with the spec's `step()` helper.
- The message count (`.you`) is worth keeping in any new case: it is what caught
  the repeated first message.

## Replies word by word (2026-12-25, Opus 5.6 hourly run, 04:06Z)

- A stream is turned back into the reply the same protocol sends whole, so a new
  check belongs in the protocol's parser and never in `hosted_stream.py`. A new
  protocol needs a reader there with `feed`, `text`, `over` and `whole`.
- `models.LIVE` is the only switch. Unset (every task that is not a
  conversation) the request body is byte for byte what it was.
- `Provider` in `tests/test_chat_window.py` sends `Pieces(...)`: events, raw bytes,
  pauses, or an exception that drops the connection; `hung_up` counts the calls
  the bench closed.
- A late piece writes into its own `Writing`, which the engine has already let go
  of, so it can never show up in the next turn.

## The seat's own GitHub (2026-12-25 UTC, Opus 5.6 hourly run, 03:06Z; plan v11 item 42)

- The rule everything else rests on: this machine's Git never runs in a clone
  the seat can write, with or without the token. Read a clone with `_copy_out`,
  write one with `_lay`, run Git in `_private()`. A check of the clone's
  configuration first is not enough: a program in the terminal can win the race.
- `seat_git`'s own worktrees and `git.commit` still check first and then run Git
  in the clone (built before tryout mode). Tryout mode does not offer them beside
  a terminal; a seat started with `--git-read` and `--shell-image` has both.
- `SeatGit._run(https=...)` returns (exit status, output) and does not raise on
  a failed Git; without `https` it is as before.
- `hosted.Network` is the test seam here too: `dial` sends the checked address to
  the stand-in, `cafile` trusts it. No flag sets either.
- `tests/github_standin.py` is reusable: `GitHub(folder, login, token)`, `add()`,
  `tip()`, `requests`, and `hits` (processes that showed the token).
- `GitHubError` is a ValueError, so a conversation can show the model its
  sentence; keep every sentence free of the token and of GitHub's text for 401.
- Never run this against the real GitHub: the first real use is Grandpa's.
- `seat_github.Account` adds the tools to `engine.broker.specs` when an account is
  connected and takes them away when it is removed. Conversations hold the scopes
  from the start (`engine.github`), so an open one gets the tools at once.
- The token's name in the key file is `github.account`: the dot keeps it apart
  from every API label connections.py can make.
- A new step that waits for the operator needs words in `chat_page.js` that are
  true before it happens: "Merge a pull request", not "Merged".

## The tryout version rehearsed whole (2026-12-25 UTC, Opus 5.6 hourly run, 05:06Z; plan v11 item 43, repository part)

- Run it with real Docker: the image `xenteck-seat:local`, the internal network
  `xenteck-gateway` with its firewall rule (`infra/tryout/setup.sh` makes them),
  port 8888 free (stop `xenteck-search` first on a tryout machine), then
  `XENTECK_TEST_TRYOUT=1` with `tests/test_tryout_rehearsed.py`.
- `LAUNCHER` in that file is the installed command with its outside addresses
  pointed at stand-ins. After changing `Connections.network` it calls `reload()`,
  so that an API saved by an earlier start never keeps the real network. Keep that
  order, or a second start would call the real maker with a made-up key.
- A new way for the runtime to reach the outside needs its stand-in in `LAUNCHER`
  too (today: the maker, GitHub, the gateway; search is told by its address).
  `web.fetch` and the browser are not pointed anywhere: the script must not use them.
- `scripts/tryout_rehearsal.py` is the other half: the real internet, on the machine
  itself, by hand. It pushes nothing.

## The check proves a tool call (2026-12-25 UTC, Opus 5.6 hourly run, 11:06Z; plan v11 item 36)

- The check's lines are pinned word for word in `tests/test_hosted_check.py`, and its
  tool, prompt and code word sit beside `hosted.check` (`CHECK_*`).
- A stand-in must read the code word from the request that carries it (`given`): it is
  new on every run.
- `tests/test_hosted_check.py` types a made-up key into `xenteck hosted key` at a real
  pseudo-terminal; use `type_the_key` as the pattern for any other hidden prompt.
- Apps connected in the chat window can in theory clash (`app.a_b.c` and `app.a.b_c`):
  that is refused before each request, not at the start. Never seen; a fix belongs in
  how `connected_apps.py` labels an app.

## The pass lines of items 38, 40 and 41 (2026-12-25 UTC, Opus 5.6 hourly run, 11:06Z; plan v11)

- `tests/test_tryout_lines.py` gives `web.fetch` and the browser a stand-in site by
  building the window while `seat_web.WebFetch` and `seat_browser.SeatBrowser` are
  patched with a resolver and a transport. The browser itself is real; name it with
  `XENTECK_SEAT_BROWSER` where there is no Chrome on PATH.
- The rehearsal needs a stand-in search service on port 8888: `infra/tryout/start.sh`
  waits up to 60 seconds for one.
- The rehearsal's `LAUNCHER` now points connected apps at a stand-in too
  (`post.tryout.test`), and its site serves a small Python package index.
- To run it here: Docker, an image tagged `xenteck-seat:local` with Python and Git,
  the internal network and the two firewall lines from the CI step.

## A picture made and charged and then not saved (2026-12-28 UTC, Opus 5.6 hourly run, 04:06Z)

- After OpenRouter has answered, save with `PictureMaker._landed`, never `_save` alone: it
  turns a failed save into `PictureUnconfirmed` with the cost, which the engine records.
- `PictureUnconfirmed(words, cost)` takes the cost where it is raised. Give it whenever it
  is known, or the chat's total misses money that was spent.
- `_noted` is for the price note only and swallows a full disk on purpose: by then the
  picture or clip is saved and its cost is in the result.
