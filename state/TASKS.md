# Single-release work queue

| ID | Current evidence and open gate |
| -- | -- |
| X01 | Canonical plan, package lock, CI workflow, threat model and reproducible local tests. Baseline GitHub CI passed; founder review remains. |
| X02 | Named fixture and operator-local profiles with a repeatable comparison command. Live model choice/download and end-to-end model gate deferred. |
| X03 | SQLite persisted lifecycle, audit, turn budget and restart through approval tested. Real PostgreSQL fixture passed migration, locking, approval recovery and leased claims. Full production retry reconciliation remains. |
| X04 | Scoped broker, single-use approval, path guards and audit tested. Operator-only container syntax fixture passed non-root, no-network, read-only checks. Arbitrary execution, secret broker and security review still open. |
| X05 | Bounded file listing, cross-file literal search, diff preview, approved stale-safe patch and reverse patch work locally; Operator-only Python test snapshots verified with live Docker CI. Operator Git views and separate CLI task read scope verified locally; Commit-bound task copies, stale-safe proposals and operator-only single-file apply verified locally; portable multi-file review and candidate reconstruction verified on a separate clean checkout, no multi-file apply to source; native Git worktrees/mutation and general shell open. |
| X06 | Read-only MCP stdio and authenticated loopback Streamable HTTP handshake/list/call/reconnect verified. Curated resources, prompt templates and scoped local registry implemented. External OAuth and broader tool-schema/credential handling remain open. |
| X07 | Draft review branch receives tested code via the build connector. Operator cited search supports offline fixtures and an explicitly configured loopback provider. Operator headless inspection handles trusted local previews. Named operator profiles enroll and check local search and MCP references. Runtime GitHub and autonomous browser connectors remain open; main untouched. |
| X08 | Lexical source-linked scoped reference memory, expiration, delete, and bounded context. Optional synthetic vector lookup verified against live pgvector in CI. Explicit single-scope CLI context, provenance and bounded compaction verified locally. Workspace-and-scope-bound operator inventory, export and deletion implemented. Embedding generation, ANN indexing and browser memory UI remain open. |
| X09 | Durable operator DAG, child workspace isolation/artifacts, leases and cancellation implemented; verified with live PostgreSQL CI and across separate CLI processes. Local queued worker with exact approval resume verified locally; model child-spawn roles, Git worktrees/merge and live inbox open. |
| X10 | Declarative skills, scope checking and typed transactional audit notices verified locally. Operator catalog profiles pin revision and fingerprint at workflow creation and reject drift at claim. Executable and remote plugin lifecycle remain outside this verified data-only catalogue. |
| X11 | CLI, operator REST/SSE and responsive React console built; see browser CI evidence. Local Textual cockpit verified with headless keyboard and mouse tests. Two-file browser reopen rehearsal has a passing API witness; Chromium in CI confirms exact re-open and two approved file effects. Physical Android-to-Windows recovery remains open; see TEST_MATRIX. |
| X12 | Opt-in HMAC webhook receipts, time window and replay protection implemented. Fixture-backed shared human review proof built; live Telegram/MCP brain ingress, trusted human enrollment remain open. Operator PNG and PCM WAV intake plus model-neutral fixture adapter work locally. Actual offline text-to-WAV via optional installed Flite validated locally; recognition, vision and device acceptance remain open. |
| X13 | Twenty bundled coding maintenance cases score exact file and tool outcomes with positive and negative fixture controls and timing. Operator coding rehearsal adds two cross-file scenarios and an independently detected incomplete control. Separate 20-case tool and 10-case SQLite memory/recovery matrices verify independent outcomes; all 30 wrong controls rejected. Separate 20-case defensive permission and approval matrix passes against SQLite, with 20 counterfactuals rejected. Live inference, telemetry and approval-bound improvement work remain open. |
| X14 | SQLite backup/restore drill tested. PostgreSQL state integration and local Compose boot/recreation passed CI. Native PostgreSQL backup/restore verified against a separate local database in CI. Operator preflight passed clean Chromium CI. A three-process local SQLite restore and restart rehearsal preserves both exact reviews and verifies one completion. Digest pinning, TLS/private remote access and complete host recovery remain open. |
| X15 | Not releasable; remaining verification and founder approval required. |

## Capability expansion

The [capability matrix](../docs/CAPABILITY_MATRIX.md) maps the expanded directive to evidence and missing workflows under the same X01–X15 release. X05 now includes tested Python declaration and static import navigation in both the operator CLI and read-scoped broker. Next high-value gaps are isolated execution session lifecycle, a disposable local Git remote workflow, and larger-file navigation. External privilege and final Vault acceptance remain release dependencies.

X05/X07: The operator Git rehearsal now uses a real generated bare remote, linked worktree, review commit, pushes, peer fetch, fast-forward pull and divergence refusal. Operator-managed worktrees for actual projects, live GitHub issue/PR/CI methods and a privileged connector are still open.

X05/X11: Approved test snapshots now support live bounded JSONL output from the operator CLI, with cancellation and unchanged networkless execution. The next terminal work is a reusable isolated execution-session contract, not a host shell or a live credential grant.

X05/X11: Added private start/result metadata for optional approved test receipts, inspectable across CLI invocations without retaining raw output. Next terminal prerequisite: reconcile incomplete runs with the exact execution backend and container identity before offering reattach, remote cancellation, or automatic retries. Do not add an implicit host fallback.

X05/X11: A private receipt can now look up the exact bound container read-only. Unbound, missing, or changed backends do not prove completion. The next dependency is an operator-owned execution review surface for terminal/unknown states with no implicit retry or cancellation.

X05/X11: Private saved test recipes now replay input selection, not authority. Create/preview offline, then run using the exact current snapshot approval. Next useful developer-experience step: avoid retyping test configuration during code review by linking safe preview/status flows, without broadening isolated execution permissions.

X05/X08: CLI coding tasks can now opt into reviewed bounded `AGENTS.md` context with provenance and an immutable task snapshot. Next: improve task-scoped source retrieval or operator review without auto-loading unreviewed project material. API/TUI guidance selection and dynamic directory rules are not implied.

X05/X08: Ranked lexical source discovery now handles multi-term identifier and path queries with citations under the existing read scope. Next source-work dependency: use the result inside a real multi-language coding workflow or add separately configured language-aware analysis; do not label lexical matches as semantic retrieval.

X05: Suffix-filtered ranked source discovery now works through CLI and the read-only broker, with mixed-language path/line evidence. Dependency: validate a separately pinned JS/TS parse-only worker inside real isolation before offering declarations or import analysis.

X05: Ranked citations carry a content digest and the CLI/read-only broker can read a complete pinned source line. JS/TS syntax and imports still need an isolated, pinned parser fixture; Docker is available on CI but no validated parser image is enrolled.

X05/X11: Operators can now list a private approved-test receipt store offline. Next execution dependency: connect reviewed receipt summaries to the local operator workflow without treating a receipt as live process state, authority to retry, or a general terminal session.

X05/X11: The local terminal cockpit can review a private receipt store through an explicit startup option. Next adjacent work is a tested operator coding workflow that surfaces live isolated test output separately from receipt history; an independent execution-session contract and no-host-fallback requirement still apply.

X05/X11: Operators can compare two recorded runs offline, keeping snapshot identity separate from observed outcomes. Pin and validate a new isolated workload before expanding beyond fixed Python tests. Snapshot manifests, live output and the independent Vault remain distinct release dependencies.

X05: Trusted pinned JS/TS syntax fixture now returns structured declaration and import results on synthetic source. Await real isolation CI evidence, then integrate an explicitly opted-in operator read surface using confined workspace bytes without configuration resolution. No model-facing syntax authority yet.

X05: Parser qualification succeeded in real networkless Docker; local preparation now enrolls the exact build and Docker endpoint. Next, verify actual enrolled CI and add a one-file operator-only CLI that sends confined bytes only after trusted enrollment verification. No unresolved project modules or model authority.

X05: Operator-only one-file JS/TS syntax command implemented using the verified local enrollment and shared isolated parser. Verify exact CI and preserve operator-only access; cross-file reference resolution, semantic navigation and wider language support remain independent gaps.

X05: Added a disposable mixed-language navigation rehearsal and optional digest guard for exact JS/TS source lookup. Next: verify the CI artifact, then progress a separate practical capability such as read-only GitHub fixture operations or integrated developer workflows instead of claiming project-wide syntax coverage.

X07: Offline GitHub REST-shaped PR and workflow results are projected and checked against exact repository, ref and commit. Next prerequisite for a connector is a deliberately scoped disposable loopback fixture with no public routing/credentials, then independently authorized production transport. Do not call offline fixtures live access.

X07: Synthetic GitHub PR/runs transport now tested over an ephemeral loopback server. Next prerequisite for an operator replay using hosted CI is an exact reviewed request/transport contract and private capability policy; live accounts, mutation, and shared brain authority remain disabled.

X07: Integrated real disposable local Git review evidence with exact-head synthetic GitHub workflow summaries. Next: expand local Git operator controls or continue hosted adapter groundwork only within reviewed fixture scope. Signed external authority and branch policy remain independent.

X07: Generated linked-worktree conflict recovery now verifies indexed stage bytes, exact abort and retry, and a digest-bound two-parent resolution. Operator project Git remains open; a useful next dependency is an explicit read-only conflict inspection surface for a trusted checkout.

X07: Operator-only conflict inspection now reports exact unmerged stages and omissions for trusted ordinary checkouts. Manage actual worktrees and any operator conflict recovery separately. Next capability work can proceed on a practical isolated execution workflow; no raw host shell or implicit access.

X05: Pinned fixed Node `node:test` qualification now exercises designed pass and failure cases in CI. Verify the actual Docker job and artifact before building a reviewed source-snapshot contract for an operator JavaScript suite. No npm install, user project execution or host fallback.

X05: Confirmed real Docker Node fixture passes its baseline and catches the intentional regression. Operators can now preview and verify exact project CJS/ESM inputs without a backend. Next: validate fixed immutable staging on approved synthetic snapshots before any operator project execution path.

X05: Generated Node test staging packages exact captured bytes and independently checks a private ZIP, rejecting stale or moved scope and redirected/altered candidates. Next: qualify a separately fixed, hash-bound synthetic relative-import execution from an independently verified candidate in Docker; no operator project execution yet.

X05: Connected a fixed reviewed ESM relative-import candidate to the pinned isolation worker. CI must confirm only the baseline/staged sibling regression difference and successful isolation in both. Operator execution, immutable run authorization and launcher contracts remain open.

X05: Staged synthetic ESM passed real isolated Docker. Operators can stage an exact private Node candidate and independently inspect it with both digests and no workspace or executor. Next dependency: bind any future operator test run to a separately reviewed execution contract and a verified isolated backend.

X05: Added an expiring exact operator Node run review that independently binds candidate and proposed isolation without granting authority. Next: qualify a concrete pinned project-test launcher identity on fixed synthetic inputs, separately from review checks and any eventual authenticated approval.

X05: Added purpose-specific qualification and independent verification for the immutable fixed Node backend. Verify actual Docker enrollment CI before binding a generated review to concrete backend evidence. Operator archive execution and live approval remain off.

X05: Required Docker CI independently verified fixed Node enrollment. Implemented a generated joint candidate/review/backend binding with negative controls and no authority. Next: verify exact joint CI, then qualify a distinct authorization or execution handoff only with generated test state.

X05/X10: Real Docker joint binding passed CI. A separate synthetic signature and reopened SQLite worker now gate a fixed receipt; wrong, stale or replayed evidence does not produce one. Next: verify signed receipt CI, then select the next practical isolated execution or operator workflow. No live authority or operator Node execution is exposed.

X05/X10: Verified one synthetic receipt in Docker CI (run 47423686946), without candidate execution. Added a separate signed staged ESM execution rehearsal with exact staged image binding, reopened SQLite, and Docker event correlation. Require real CI evidence before calling this path integration-tested. No operator launcher, live authorization, or Vault acceptance.

X05/X10: Required CI run 47426394138 verified the exact signed staged Node fixture (3/3, one observed start after approval, none on replay). Added offline comparison of captured Python JSONL with a private receipt, plus a required real pass/regression rehearsal. Verify the Python CI outcome before promoting it to integration-tested.

X05: CI 47429747738 passed the real matched Python pass/failure streams and stale/crossed refusal. Added a bounded unresolved Python use query with per-match source pins, as an operator-only code navigation step. Follow with precise import-aware navigation or another coding/day-to-day operator gap, without weakening workspace controls.

X05/X10: CI 47432193401 passed the new Python use query. Added a same-user, fixture-only cooperative cancellation mailbox and a required real later-client workflow. Verify Docker lifecycle evidence before promoting it to integration-tested; general cross-process cancellation and persistent execution remain open.

X05/X10: CI 47435581837 verified later-client cancellation on a live isolated fixture, denied replay, and proved removal. Added an exact reviewed move and reversal in a generated Git worktree; local real Git observed both renames and exact tree restoration. Operator moves and broader multi-file editing remain open.

X05: Exact Git move/reversal passed all five jobs (CI 47438966352). The operator can now preview or recheck one confined move without modifying files or acquiring move permission. An isolated candidate with a separately reviewed mutation and rollback contract remains the next file lifecycle dependency.

X05: Move preview CI 47442090148 passed all five jobs. Private staging now saves only the exact reviewed destination bytes, without changing the source workspace; local tests cover stale/linked/occupied inputs and no overwrite. Real application still requires a separately authorized mutation and rollback contract.

X09: Move candidate CI 47443966489 passed all five jobs, including four focused staging cases. Added finite, operator-ticked SQLite recurrence for a scope-free worker heartbeat. Verify exact branch CI; remaining scheduling gates include PostgreSQL parity, a separately authorized runner lifecycle, missed-run observability, and general workflows without ambient authority.

X09: SQLite recurrence CI 47446285798 passed all five jobs and six focused cases; four live PostgreSQL ordinary queue checks still passed. Implemented additive v6 parity for the same fixture, with a required live v5 migration, two-client tick race, and independent worker check in branch CI. Still open: timer service lifecycle, general authorized scheduled workflows, and off-host acceptance.

X11: Verified PostgreSQL recurrence CI 47449108503, including v5 migration, one exact slot across two clients, separate worker completion and four existing PostgreSQL queue cases. Added authenticated workspace-scoped task/queue history filters, stable paging, and a phone-width console path. Verify live PostgreSQL and Chromium CI before calling those paths tested. Full activity search, physical device acceptance and API exposure beyond loopback remain open.

X06/X07: CI 47451033532 passed all five jobs, including mobile-width Chromium history and both live PostgreSQL history cases. Implemented a named, reviewed, anonymous OpenAPI 3.1 GET for a trusted local endpoint. The real loopback CLI test passed locally; verify required branch CI. Remote/authenticated APIs, arbitrary schema support and model tool permission remain open.

X07: OpenAPI CI 47453168137 passed all five jobs and all five focused live-step checks; named browser reporting also confirmed task-history paging. Added private bounded screenshots to the trusted local preview CLI. Publication controls pass locally; verify the required real Chromium capture in branch CI. Broader browser sessions, approved interaction and remote access remain open.

X10: Real Chromium capture CI 47455802048 passed all five jobs and the two-image, redirect and publication controls. Added project/private-global Markdown skill inventory and pinned read-only preview. Reviewed Markdown task attachment now works in a scope-free simulated task, with content observed after reopening. General executable extension isolation, install/version lifecycle and compatibility checks remain open.

X10: Exact CI 47460228057 verified all five jobs, including both native PostgreSQL skill-context scenarios. Added local operator-only review, install, list and pin for versioned declarative plugin bundles. Exact pinned work resumed after source removal without registering new authority. Executable extension isolation/install, lifecycle API and general extension dependencies remain open.

X07: Plugin CI 47462288973 passed all five jobs and all five lifecycle cases. The trusted local Chromium preview now accepts one explicit native button and new visible cue, with all new I/O denied from baseline through shutdown. Local guards and web build passed; verify the three actual Chromium cases in exact-head branch CI. General interaction, separate browser isolation, public retrieval and durable browser sessions remain open.

X05: All five CI jobs on 47464035106 passed, including the three real Chromium button cases and private screenshot regression. Implemented a fixed two-turn Bash PTY rehearsal with verified configuration, bounded data records and cleanup, plus EOF, invalid input and timeout cases. Verify real Docker CI; reconnectable operator sessions, general isolated Bash and native Windows are not implemented by this rehearsal.

X05: PTY CI 47465647896 passed all jobs and the real Docker state/cleanup witness. A private prepared candidate now supports an explicit separately pinned forward or reverse rename, with real file checks, no overwrite, and post-fault reopening. This is not an original-checkout change or arbitrary agent file move. Verify exact-head CI; reviewed multi-file checkout application and general shell/session access remain open.

X05/X11: Move CI 47467446396 passed all five jobs and all six candidate-transition cases. Fixed the cockpit refresh race with no permission or state change. Next: operator-only private vector ranking over explicitly chosen confined, fingerprinted source sites and deterministic caller-supplied vectors; keep lexical ranking unchanged. General semantic relevance, model selection and independent Vault acceptance remain open.

X05: Terminal refresh CI 47468807722 passed all five jobs, including both empty-stack controls. Added bounded operator-only ranking over explicitly bound local source lines and synthetic caller vectors. Keep lexical search and fixture rank separate. Next: qualify reproducible cross-file impact review on a disposable project, from pinned source navigation to reviewed candidate patch and isolated tests. Real embedding quality and full release gates remain open.

X05: Vector fixture CI 47470340597 passed all five jobs and six CLI cases. Pricing and shipping now connect exact observed source sites to patch pins and bind materialized candidate bytes to real runner snapshots. Verify the real pinned Docker outcomes and synthetic drift controls on branch CI. Next execution dependency: use exact session backend identity to verify status from a second operator invocation, without introducing reconnect or signal authority; terminal ownership and production acceptance remain open.

X05: Source-to-test CI 47471694041 passed all five jobs. The PTY fixture now has a read-only second-process observer for the exact standard Docker binding. Verify actual four-state Docker evidence; do not infer completion from a missing listing. Next: private terminal execution session identity and lifecycle contract without broadening fixture authority.

X05: Separate-terminal-status CI 47473000090 passed all five jobs and real four-state observation. Added optional private PTY lifecycle history with offline separate-process reopen and no raw terminal data. Verify the real Docker + offline-reopen witness in branch CI. Next: inventory practical release gaps and tackle the most useful unfinished operator path beyond fixed rehearsals while keeping external permissions off.

X05: PTY lifecycle CI 47474937554 passed all five jobs and verified offline reopen after real Docker cleanup. The operator CLI now finds bounded reverse Python import candidates with exact digest anchors. Next: connect direct navigation results to a practical review surface, preserving meaning and stale-source checks. Native Windows, general execution sessions, real models and independent Vault release acceptance remain open.

X05/X11: Importer CI 47476412080 passed all five jobs and all four navigation cases. Added local cockpit Source tab with explicit query, ambiguity and incomplete-search labels, digest-checked line open, and stale selection invalidation. Verify cockpit interactions in CI. Next: identify the quickest validated operator path from review to Git candidate and tests, or a clear connector usability gap, without changing release scope or external permissions.

X05/X11: Cockpit Source tab CI 47478152391 passed all five jobs. Added local metadata-only materialized candidate reconciliation across the exact review, selected baseline and private bytes. Next: connect a successful read-only check to an exact separately reviewed isolated runner preview for selected Python files, without launching from the check itself. General worktrees, hosted privilege and release acceptance are still open.

X05: Candidate check CI 47479836733 passed all five jobs and all ten review tests. Added metadata-only candidate-to-test snapshot handoff; no Docker contact or execution. Next: prove the pin survives independent reviewed runner invocation in real pinned Docker with a changed-candidate refusal, or move to the next high-value connector usability gap once that witness passes. Maintain one release gate.

X05: Candidate preview CI 47481345928 passed all five jobs and all four preview cases. Added a separate real Docker witness for the exact reviewed Python test handoff. The expected outcomes are one passing test after explicit operator CLI invocation and a pre-backend refusal after drift; await the exact sandbox marker before claiming integration. Next, improve ordinary connector setup and review without widening live permissions.

X05/X06: Exact candidate-test handoff CI 47483100633 passed all five jobs, including the real Docker run and stale preflight refusal. Added bounded offline operator connector inventory with no configuration details or network calls. Next: independently verify inventory on draft CI, then improve repeatable MCP access review using disposable local services, without giving agents or plugins new authority.

X06: Offline inventory push 47485065497 passed all five jobs and nine targeted connector tests. Added bounded curated reference pagination across stdio and authenticated loopback HTTP; errors fail without partial missing claims. Verify exact branch CI and preserve read/prompt authority.

X05/X06/X11: MCP paging push 47486885432 passed all five jobs, including five targeted cases and actual stdio evidence. Added ranked lexical search to the cockpit Source tab without changing importer behavior or source/approval authority. Verify exact UI cases in draft CI next.

X05/X06/X07/X11: Exact ranked terminal source review CI 47488933179 passed all five jobs and retained importer coverage. Added optional closed response-shape checks to the reviewed local OpenAPI GET connector. Verify the new real socket case and mismatch refusal on exact draft CI.

X07/X14: Exact local OpenAPI response contract CI 47490890115 passed all five jobs, including the real socket marker and eight targeted cases. Added read-only Compose status for labeled local fixtures; verify actual absent, healthy and recreated container observations in exact deploy-fixture CI. Hosted deploy APIs, remote access and Vault release acceptance remain open.

X08/X14: Fixed Docker's omitted-health-field handling and verified actual Compose state before and after recreation in job 145591850821. Added offline workflow preview with stable dependency layers and fixture validation; it initializes no runtime state. Verify exact preview CI and keep queue creation separate.

X08: Workflow preview CI 47494065053 passed all five jobs and five specific CLI cases; Compose recreation still passed. Added read-only progress for one exact saved workflow, including observed pause, dependency, due and capacity reasons. Verify exact draft CI and the two migrated local PostgreSQL cases. Keep execution and release gates separate.

X08/X11: Exact workflow progress CI 47495627540 passed all five jobs and native SQLite/PostgreSQL observation cases. Added the opt-in terminal Workflows tab with deliberate exact-ID inspection and stale-result suppression. Verify the three Textual pilot tests in exact draft CI. Physical devices and final independent Vault acceptance remain open.

X01/X11: Exact terminal Workflows CI 47497419301 passed all five jobs and three UI cases. Added a fixed offline Python wheel qualification with no host or project install path. Verify sandbox CI's real install, two refusals and cleanup before marking it integrated.

X01/X05: Real offline wheel CI 47498731576 passed all five jobs and recorded actual install/import, both refusal modes and cleanup. Added a confined Python dependency declaration inventory and non-installable exact-pin preview. Verify exact draft CI; generalized project lock and isolated install are still open.

X01/X05: Exact dependency inventory CI 47500108804 passed all five jobs and five CLI cases; real wheel evidence retained. Added paired local Python lock metadata comparison. Verify draft CI. General lock resolution, arbitrary artifact verification, and actual project dependency install remain separate.

X01/X05: Exact local lock review CI 47501988902 passed all five jobs and five CLI cases; real Docker wheel witness retained. Added separate offline wheel-byte verification bound to the reviewed lock pair. Verify exact draft CI; no new package installation authority.

X01/X05: Exact wheel-byte check CI 47503510556 passed all five jobs and five cases; real install witness retained. Added fixed dependency-bound unit test with actual missing-import, passing install and assertion-regression scenarios. Verify the real sandbox CI marker before crediting integration.

X01/X05/X11: Dependency project CI 47505581193 passed all five jobs and confirmed the actual Docker test, both negative controls, cleanup and the standalone wheel witness. Added one-file offline CI-log diagnosis with native unittest controls and separate synthetic Actions exit markers. Verify exact draft CI, retaining the distinction between locally observed text and live job attribution.

X01/X05/X11: Exact CI 47507374152 passed all five jobs, six CI-log cases, and retained both real Docker dependency witnesses. Added a fixed Linux PowerShell Core qualification using the exact Microsoft amd64 manifest and config ID. Verify real sandbox CI before crediting execution. No caller scripts, arbitrary projects, interactive sessions or native Windows claim.

X01: Exact push 47509217459 pulled the immutable Microsoft image but its config-ID-only preflight refused before start. Admit only the pinned legacy config model or exact manifest descriptor model, with the platform/repository and before/after container identity rechecked. No PowerShell execution credited yet; require exact sandbox preflight model and execution/cleanup markers before background PTY work.

X01: Exact push 47510601545 passed all five jobs, resolved the Docker image model as containerd manifest identity, and confirmed both actual isolated Linux PowerShell cases with kernel checks and cleanup. Added the opt-in Bash background job family: normal wait, cooperative cancellation, and refusal with exact reaping. Verify the real sandbox marker while preserving all previous PTY controls. No host PIDs/signals or general runtime authority.

X01/operator review: Exact 47511950087 passed all five jobs and the actual Bash background cases with four retained scenarios and private lifecycle reopen. Added closed in-process review reminders with pending-only recheck, redaction and local-only deduplication. Verify exact draft SQLite and PostgreSQL cases and the independent signed proof gate. No live client or agent authority was added.

Operator review: exact push 47513609844 passed all five jobs, four notices on each backend, the independent proof gate and retained Bash background witness. Added the read-only pending-review CLI with workspace confinement, capped metadata, honest ambiguity/expiry/worker status, and no proposal reads or authority. Verify exact SQLite/PostgreSQL and retained gates.

Operator review: exact push 47515190598 passed all five jobs including both lookup backends and both reminder/proof backends. Added opt-in terminal Pending review for an existing private SQLite workspace. Explicit Inspect only, late results suppressed, no approval or resume action. Verify six tests on exact CI. Earlier intermittent existing Source-tab test passed on the locked rerun and is not declared fixed.

Exact push 47517046676: all six terminal panel tests passed; separate PowerShell Docker witness failed after manifest preflight, so overall CI was not green. Added closed phase diagnostics and a bounded cold-container create budget with no changed execution limits, retries or permissions. Recheck real sandbox behavior before proceeding to document capture.

X07: Exact push 47518458641 passed all five jobs and confirmed actual Linux PowerShell again; no root phase inferred for the prior intermittent failure. Added an explicit operator-only private pinned text capture and separate offline verification. Seven focused local cases passed, including actual localhost GET and no followed redirect. Verify exact draft CI; public document retrieval remains open.

X07: Exact 47520591869 passed all five jobs; actual local document capture and offline custody verified. Added an explicit bounded offline quote mode over the same exact verifier with per-line raw-byte hashes. Capture and verify remain metadata-only. Verify the exact guarded CLI marker; no network, agent routing or public fetch added.

X07/X05: Exact 47522582688 passed all five jobs including guarded private citation and actual local capture. Added an operator-only forward Python import candidate view for one pinned source and visible import root, with static relative handling and exact module/package anchors. Six focused local cases passed; verify the exact draft guard marker. No runtime import or general graph resolution is claimed.

X05: Exact push 47524146090 verified all five jobs and guarded direct navigation. Added the bounded transitive Python dependency walk over one pinned source and shared confined layout. Five local controls passed; verify exact CI. No runtime graph, interpreter, or tool scope added.

Exact 47526265719 passed all five jobs and the bounded Python walk. Added deliberate read-only reconciliation of the native runtime, policy and host reports, independent digest pins and honest unknown run provenance. Four local cases passed. Recheck exact CI; no independent Vault, Windows/device or release acceptance is credited.

Exact 47528198772 passed five jobs, guarded release-evidence review and retained native witnesses. Added a dependency-light first-run CLI with synthetic allow/deny and SQLite restore controls. Check exact CI; this is not cross-process, model or release acceptance.

Exact 47530515622 passed five jobs, including the non-editable first-run CLI and guarded controls. Added the shared provider input boundary and strict parsing for the existing local adapter. Four synthetic SQLite cases passed; verify draft CI. No new connector, model or provider authority.

Exact 47532593567 passed five jobs, including normalized provider tests. Demonstrated the prior transport retained its connection after cancel and accepted a complete-looking JSON frame in a truncated fixed-length body. Added owned shutdown, a total deadline and HTTP completeness checks. Verify five real local transport cases on exact CI; remote-server generation cancellation remains unverified.

Exact 47534611274 passed five jobs and witnessed local inference disconnects and approval preservation. Added private operator-only stdio tool preview and schema-pin verification with an independent no-call transcript. Verify exact CI; general tool dispatch, HTTP review and live connector acceptance are not claimed.

Exact 47537104502 passed five jobs and the real MCP no-call tool review. Added optional schema pinning only to existing operator-side read_text, bounded same-session selection and actual read/refusal tests. Verify exact CI. No agent dispatch or live connector was added.

Exact 47539254897 passed five jobs and confirmed pinned MCP reads. Added F2 slash navigation in the local Textual cockpit. Three local keyboard cases passed, including no task actions, proposal opening or approval from a shortcut. Verify exact draft CI; no physical terminal acceptance yet.

Exact 47541176806 passed all five jobs, including the real Textual shortcut checks. Added read-only terminal history filtering and keyset paging. Verify the real Textual controls over both SQLite and PostgreSQL on exact draft CI; physical device and independent Vault gates remain open.

Exact 47544255884 passed five jobs and exercised terminal history on SQLite and PostgreSQL. Added deliberate web focus navigation. Verify Playwright's separate desktop and phone-width keyboard cases and preserve the two-file review witness; viewport emulation is not physical device acceptance.

Exact 47546244039 passed five jobs and all seven Chromium console tests, including both widths, workflow draft preservation, and two-file reopening. Added local branch inventory only to the explicit Git CLI. Verify the real Git branch witness in exact draft CI; no live Git writes or new agent tools were enabled.

Exact 47548378835 passed the branch inventory tests and all five jobs. Added operator-only comparison of two exact local branch tips; the walk returns only exact bounded commit counts and ancestry. Verify exact draft CI; this does not authorize a merge or other mutation.

Exact 47550561315 passed five jobs and all six pinned branch comparison tests. Added the operator-only changed-path metadata preview with pin checks and protected-name omissions. Confirm its real Git witness in exact draft CI; no file contents, broker tool, or write authority was added.

Exact 47552665081 passed every job and the real pinned changed-path witness. Added the explicit opt-in terminal Repository view over the same bounded reader. Verify real keyboard review and no checkout or ledger changes on exact draft CI.

Exact 47554742336 passed five jobs and the real terminal Repository witness. Added explicit offline comparison of two displayed test receipts in the existing opt-in tab. Confirm exact draft CI; no execution, logs or live backend observation was added.

Exact 47556952983 passed all five jobs including the four offline receipt comparison cases. Added a deliberate terminal preview for one private recipe, with existing snapshot parity and no execution. Verify the exact draft CI witness; independent Vault and physical device gates remain open.

Exact 47559066325 passed five jobs and confirmed the terminal preview witness. Added the explicit CLI recipe-to-receipt comparison for comparing current recipe inputs to a previous run without revealing private metadata or contacting a backend. Verify its dedicated exact draft CI witness.

Exact 47562938456 passed all five jobs and the offline recipe-to-receipt witness. Added an operator-only branch-file preview over exact local pinned commits; verify the real Git case and unchanged-checkout witness on exact CI.

Keep the saved Git preview. Exact 47566906830 verified all six GitBranchFile cases but exposed a timing-dependent workflow inspection test. Stabilize the test using Textual button readiness and verify the exact draft CI before adding terminal file preview.

Exact 47569068657 passed all five jobs and the stabilized workflow fixture and committed-file checks. Added the independently enabled terminal committed-text preview; verify exact real Git/Textual keyboard evidence before considering this complete.

Exact 47572552165 passed five jobs and the terminal committed-text witness. Added offline static input hints for a private saved Python test recipe. Verify its exact focused CI witness; it does not mutate or run the test selection.

- X05/X11: expose saved fixed Bash lifecycle evidence in the terminal behind
  `--pty-history`. Done locally with explicit inspection and refusal tests.
  Live isolated multi-session process control and independent acceptance remain open.

- X05: paired fixed Bash fixture implements overlapping disposable terminal
  sessions, contrasting outcomes and independent cleanup. Local orchestration
  tests passed; exact hosted Docker acceptance is tracked separately.

- X05/X08/X11: local CLI commands now preserve original workspace boundaries on
  a shared task database. Two disposable SQLite lanes verify distinct source
  reads and separate decisions/writes. Production tenancy remains open.

- X08: bounded history now keeps complete recent call/result pairs and shows
  omissions; a reopened SQLite task retains exact independent review decisions
  under pressure. Semantic summarization and production acceptance remain open.

- X05: compile-only Python batch performs real bounded CPython compilation with
  actionable locations and no code execution or disk bytecode. Build systems,
  type checking and generalized lint remain separate.

- X07/X11: read one bounded visible table from a trusted local Chromium preview
  even when JavaScript generates the rows. Reject ambiguous shape and unexpected
  requests. Remote browsing and physical-device acceptance remain separate.

- X05/X11: named private workspace files now select existing CLI tasks. Focused
  local checks passed for scoped approval and resume, stale root refusal, and
  inability to smuggle authority into a profile. Hosted exact-head proof
  pending; no model, remote workspace or Vault dependency was added.

- X06/X10: verified named workspace profile CI 47591060823 (all five jobs).
  Added a runnable connector-author example with real protocol negotiation,
  pinned dispatch and a deliberately incompatible contract. No generic
  executable registration or live auth yet. Verify exact example CI.

- X05: added a fixed offline zipapp build and smoke fixture under the existing
  inspected Python container policy. Real CPython build and side-by-side
  negative control passed locally; verify the dedicated hosted Docker witness
  before claiming isolation. Contributor MCP example CI 47593179435 passed
  all five jobs. Arbitrary project build input is still not enabled.

- X09: existing DAG handoffs now recheck exact files before node resume and
  reconstruct only missing members of a verified initial partial stage.
  Local multi-process positive and intentional refusal cases passed. Hosted
  exact-head verification pending. Real offline zipapp CI 47595229565 passed
  all five jobs and observed reproducible build, smoke, rejection and cleanup.

- X09: the foreground CLI can drive one already approved fixed recurrence
  without manual ticks. Local SQLite process proof passed and a hosted
  PostgreSQL race test is added. No arbitrary scheduled agents or daemon
  registration. Exact prior handoff CI 47597333441 passed all five jobs
  including six SQLite handoff and six PostgreSQL workflow cases.

- X07/X12: real disposable loopback SSH rehearsal passed local matching and
  negative identity checks, denied other actions and forwarding, and removed
  its listener and test keys. Verify exact deployment CI; real cloud/SSH
  admission, identity and Vault remain open. Recurrence CI 47599440577 passed
  all five jobs, including the exact PostgreSQL two-poller result.

### X14 portable SQLite recovery qualification

Exact SSH run 47601014018 passed all five jobs, including real OpenSSH and local
Compose. Extended the SQLite restart fixture with a real portable snapshot,
pre-publication stale/damage rejection and refusal of pending-review actions
from two different workspace identities across independent processes. Five
focused local cases passed. Hosted review artifact verification, independent
disaster recovery acceptance and production backup custody remain open.

Exact recovery push 47603306027 passed four jobs. Its general test job
stopped at the terminal source-review interaction before hosted recovery
qualification. Corrected test synchronization and reproduced the old
failure under a prolonged button-active control. Verify the new hosted
test job and both browser and recovery artifacts before moving on.

### Authenticated task audit reconnect

Recovery checkpoint 47605519671 passed all five jobs with five hosted
recovery cases and exact recovery/browser artifacts 15968609257 and
15969131899. The operator audit stream now observes state and events in one
workspace-scoped snapshot; synthetic clients resumed across a real socket,
saw both pause and completion, and did not repeat seen events. Verify the
new exact hosted loopback and PostgreSQL witnesses.

### Operator console audit continuation

Exact audit API push 47607459394 passed all five jobs, including native
PostgreSQL, real loopback reconnect and exact browser/restore artifacts
15969384382 and 15970525714. Added the explicit Continue audit action to
the private console. Verify pinned Chromium, lock and selection lifecycle,
no duplicate events and no background reads on the exact hosted run.

### Foreground CLI task audit

Exact console run 47609167883 passed all five jobs and ten Chromium cases,
with the browser artifact 15970014260 and recovery artifact 15970084919.
The new read-only CLI resumes one task from its last visible sequence or
follows for an explicit bounded time. Focused real SQLite process tests
passed. Verify all new exact hosted cases, including native PostgreSQL.

### JS/TS static relative import candidates

Exact foreground audit run 47610801322 passed all five jobs, including five
SQLite subprocess cases, native PostgreSQL CLI read-only access, and exact
browser/recovery artifacts 15971616104 and 15971985276. Added the pinned
JS/TS import candidate review; local focused cases passed. Verify the
actual enrolled parser case at the next hosted sandbox checkpoint.

### Bounded JS/TS dependency trail

Exact 47612657618 passed five jobs and nine sandbox parser cases with no
skips; retained fixtures include mixed-language navigation and exact browser
and recovery artifacts 15971649021 and 15972650675. The new trail follows
only unambiguous pinned relative files. Three focused host cases passed;
verify the additional enrolled-Docker trail case on the exact next run.

### Static local preview link

Exact JS/TS trail run 47614662546 passed all five jobs, including all 13
parser cases and mixed-language navigation. Exact browser and recovery
artifact IDs: 15972394359 and 15973246617.

An explicit link review checks both page pins in real Chromium and makes
only the selected anonymous local document requests. Two focused Node cases
pass locally; verify the console capability and refusal witness on the next
exact hosted run. Arbitrary browsing and client-side navigation remain out
of this capability.

### Compose gateway reachability

Exact static preview run 47616592359 passed all five jobs, both actual link
cases and ten console tests. Browser and recovery artifacts: 15973951492 and
15974215976.

Optional `compose-status --probe-port` now checks the selected disposable
gateway binding and lifetimes around one anonymous request; the authenticated
API is unchanged. Twelve focused Compose observer tests passed locally. Verify
the real gateway and both refusal controls in the exact hosted Compose smoke.

### Private Git review transfer

Exact Compose checkpoint 47618568895 passed all five jobs, real anonymous
gateway checks before/after recreation, and absent/wrong-port controls.
Exact browser and recovery artifacts: 15974142898 and 15974288182.

The operator can export an exact selected review as a standalone two-commit
Git bundle. A separate Git consumer reopens both trees without the original
history. Six focused cases cover successful transfer and deliberate refusal;
verify them on the exact hosted checkpoint. Branch promotion and application
to an existing checkout remain separate unsatisfied capabilities.

### Responsive workflow progress

Exact Git review bundle run 47620721258 passed all five jobs, six real transfer
cases and retained Compose gateway evidence. Browser and recovery artifacts:
15975810366 and 15975038987.

The console now explains one selected workflow's progress without running it,
using the same redacted snapshot as the CLI. Confirm both actual Chromium
cases, SQLite and native PostgreSQL API checks and existing recovery on the
exact hosted checkpoint.

### Explicit Python use lookup for CLI tasks

Exact workflow progress run 47622490606 passed all five checks after a
failed-console-only retry on the unchanged commit. Browser artifact
15978785513 and recovery artifact 15976039210; native PostgreSQL API passed.

A CLI task and its worker can now opt into an exact original directory for
Python use metadata. Six focused cases passed locally, including simulated
model tool calls, directory identity refusal and stale source checks.
Verify the hosted fixture witness before extending the catalog.

### Explicit foreground workflow batch

Exact Python-use run 47629727341 passed all five jobs and six real scoped
coding cases. Exact browser and recovery artifacts: 15978814168 and
15978943351; native PostgreSQL and Compose witnesses retained.

The CLI can reserve and run one bounded set of independent fixture nodes
without refilling the batch. Local SQLite proves overlap and exact approval
and output isolation. Verify all native PostgreSQL batch controls and exact
retained recovery evidence on the next hosted run.

### Durable synthetic review reminder

Exact batch run 47631844375 passed all five jobs, including actual
SQLite/native PostgreSQL overlap and the explicit CLI case. Retained
Chromium, Compose and browser/restart artifact evidence.

Added an explicit SQLite fixture outbox/receipt for a single pending
operation. Four durable cases qualify restart, concurrent duplicates,
rejection and transactional retry. The visible receipt is fixed text;
signed review is still required. Await exact hosted verification.
No live Telegram/MCP route, privileges or production acceptance.

### Declarative tool lifecycle notices

Exact durable reminder run 47633774380 passed all five jobs with four
new SQLite cases and the independent-process signed-review witness.
Browser/restart artifacts 15981151732/15981451574 and retained native
PostgreSQL and Compose evidence verified.

Added exact before/after audit notices under an existing workflow
catalog or plugin pin. Local focused engine, pinned CLI and plugin
cases passed. Confirm native PostgreSQL and hosted regression checks.
No callbacks, new grants, payload logging, or synthesized completion.

### Offline exact CI job observation

Exact tool lifecycle push 47635911631 passed all five checks with
actual SQLite/native PostgreSQL pinned audit, engine and plugin cases.
Retained browser/restart artifacts 15981563955/15982730204 verified.

Added opt-in exact failed-job inspection in the private metadata CLI.
Eight offline cases and the synthetic metadata rehearsal passed locally.
Verify hosted test and metadata artifact without treating a stage
observation as root cause or live GitHub state.

### Disjoint multi-file review composition

Offline CI job run 47637921773 passed all five jobs with exact stage
observation and metadata artifact. Retained exact browser, restart,
native PostgreSQL and Compose witnesses.

Added private composition of two disjoint pinned review sets with an
original materialized candidate anchor. Four focused Git cases passed,
including independently reopening and materializing three reviewed
replacements. Await exact hosted evidence; no in-place batch apply.

### Qualify composed reviews with independent test controls

Exact composition push 47639811783 passed five jobs, with independent
three-file verification and exact metadata/browser/restart artifacts.

Added the subtotal/tax composition fixture. Local test previews proved
three exact snapshot selections and refused both crossed approvals
before touching a backend. Confirm both one-review failures and the
combined two-test pass with the actual hosted pinned Docker job.

### Correct the composed-review test handoff

Run 47641761152: four jobs green; sandbox rejected the three new
requests before Docker due to mismatched harness timeout encoding.
The older exact-candidate Docker case still passed. Both new CLI
paths now receive the same explicit flag and local tests compare all
three independently computed pins. Remove the misleading witness
after recorded subtest failures. Approval, snapshot format, and
runtime authority remain unchanged. Verify the corrected hosted run.

### Read tool activity in the task console

Corrected composed-review run 47643256206 passed all five jobs and
actual real-Docker controls and combined pass. Retained evidence
includes native PostgreSQL, Chromium, Compose and exact artifacts.

Added **Tool activity only** under the existing selected task audit.
The filter makes no request, uses only validated loaded markers, and
shows no raw payload or inferred completion. Confirm exact hosted
Chromium alongside existing audit, review and recovery checks.

### Search saved test outcomes without replaying execution

Exact tool activity push 47645047070 passed all five jobs and 13
real Chromium cases, plus retained Docker, Compose and PostgreSQL.

Add a dedicated CLI search for a private test receipt store with
exact snapshot/state filters and stale-safe page cursors. Keep unknown
records unattributed and exclude logs, live process state and
authority. Five focused cases passed locally. Verify the dedicated
hosted CLI witness and retained integration checks.

### Qualify operator-only Python lint

Offline receipt-search push 47647063438 passed all five jobs including
five dedicated CLI cases and retained native backend checks.

Add fixed-profile Ruff with exact source and image pins. Applicable
diagnostics are F401/F821 and syntax errors. Refuse stale source or an
absent backend; no project execution, fixes, configuration, or mounted
workspace. Local generated-source and failure controls passed. Verify
the actual Docker CLI test and clean resource teardown before promotion.

### Correct Ruff identity checks across Docker stores

Exact push 47648844543: four jobs passed; the pinned Ruff image pulled,
but sandbox rejected image metadata before lint. Reuse the established
Docker-store identity distinction from the PowerShell fixture. Pin the
ordered layers and OCI descriptor, and verify the same identity before
and after the exact container. Three new focused cases passed. Wait for
the corrected Docker witness before extending this feature.

### Check Python formatting without applying it

Corrected push 47651326318 passed all five jobs and real Ruff lint on
the pinned manifest. Add a separately fixed check-only formatter,
reusing the same container and source identities. Return only a state
and optional syntax coordinates, never formatter source or fixes. Six
local cases passed; verify actual hosted format and retained lint.

### Stabilize the hosted formatter's syntax label

Push 47653560142 passed four jobs and actual Ruff lint but refused a
nonclean formatting fixture. Reproduced the pinned formatter's working
directory label change. Use a fixed relative alias and strict matching,
with the same isolation and no raw diagnostics. Verify exact hosted
format and lint before proceeding to additional capabilities.

### Check one pinned Python file set

Corrected formatter push 47655972079 passed all five jobs. Add a
read-only preflight over an explicit bounded file set: compile before
Ruff, verify exact source and socket across the batch, distinguish
unavailable versus findings, and refuse drift. Seven local cases passed.
Verify the hosted real Docker CLI round trip and retained lint/format.

### Find saved outcomes in the terminal

Exact push 47658168020 passed all five jobs and actual pinned Docker
multi-file preflight. Close the gap between the CLI receipt search and
the terminal cockpit: explicit snapshot/outcome filtering and private
pagination, with no replay or backend contact. Verify the real keyboard
fixture in hosted CI; this does not close the independent release gate.

### Open saved outcomes from a reviewed recipe

Exact push 47660891493 passed all five hosted jobs and six actual
terminal search cases. Bridge the recipe preview and receipt filter
without asking the operator to retype a digest. Recheck the exact
snapshot, reject stale input, and require a separate Search action.
Verify the hosted keyboard witness.

### Verify one exact private SQLite checkpoint

Exact push 47663154781 passed all five hosted jobs, including actual
Textual recipe and receipt flows. Add a read-only first recovery check
against the original workspace, then exact byte staging only at a new
private target. Test corruption, wrong fingerprints, copied scope,
private path controls, and ordinary CLI success. No runtime activation.

### Inspect first-parent history for one committed path

Exact push 47665517235 passed all five hosted jobs including seven
SQLite checkpoint cases. Add exact read-only history of a literal
path on one local branch. Verify merge/deletion behavior and no
partial result on shallow history or branch drift. Require the real
Git witness in hosted CI.

### Qualify the package from an empty offline environment

Exact push 47668304790 passed all five hosted jobs, including all seven
Git path-history cases. Add a same-host wheel reproducibility check,
independent content inventory, wrong-hash refusal and actual pinned
base-only install in a fresh environment. Verify the hosted witness.
Do not publish or tag a release.

### Qualify ordinary CLI recovery from the offline install

Exact push 47671067285 passed all five hosted jobs with five actual
offline wheel cases. Exercise normal CLI commands from the same exact
base install using separate processes and two disposable workspaces.
Require actual approval/resume, private backup, isolation and no replay.
Verify the separate installed recovery witness in hosted CI.

### Trace a selected Python search hit in the terminal

Exact push 47673440473 passed all five hosted jobs, including both
offline install and CLI recovery witnesses. Let an operator trace an
existing pinned source hit with a separate action and an explicit
import root. Confirm stale source, replacement workspace, and late
results are refused or discarded. Keep the trace read-only.

### Filter terminal tool activity without opening payloads

Exact push 47675683201 passed all five hosted jobs with three actual
terminal dependency-trace and six backend cases. Add a local Audit
filter for the selected task's currently loaded broker observations.
Verify no extra query on filter toggle, payload omission, scope
replacement refusal, and no task or file mutations.

### Configure trusted per-profile context ceilings

Exact push 47677788436 passed all five hosted jobs with four dedicated
terminal tool activity cases. Add SDK ceilings that can tighten one
profile's serialized message view without increasing authority.
Exercise two profiles, real reopen, unfit prompt refusal and the
separate wire token options using only synthetic providers.

### Bound routine terminal status and audit reads

Exact push 47680424626 passed all five hosted jobs and four
provider-ceiling cases. Replace repeated full audit reads with one
selected workspace snapshot. Verify bounded rows, skill redaction,
concurrent approvals and unchanged explicit review behavior. Require
both SQLite and native hosted PostgreSQL witnesses.

### Keep recurrence startup valid during ordinary sidecar cleanup

Exact push 47682733172 passed SQLite/PostgreSQL snapshot cases but
the hosted general suite failed a recurrence client at its private
file guard. Native sampling observed a disappearing private WAL;
deterministically exercise the zero-link observation and keep every
unsafe replacement refused. Verify the original real two-client race
and both retained database snapshot witnesses in hosted CI.

### Inspect one saved workflow handoff without running it

Exact push 47684768246 passed all hosted jobs with the recurrence
repair and both terminal snapshot witnesses. Add a standalone,
read-only CLI for one private SQLite node handoff. Compare exact
direct predecessor bytes, report bounded metadata, refuse drift,
and exercise the real inspection before and after staging.

### Inspect exact saved workflow inputs in the terminal

Exact push 47687661125 passed all five hosted jobs and all five
standalone handoff cases. Add an optional terminal view for the exact
workflow and node, including the difference between expected and staged
bytes. Keep startup pinned to the original private SQLite state and hide
stale results. Verify the dedicated Textual witness.

### Inspect saved input handoffs in an existing PostgreSQL workflow

Exact push 47689726941 passed all five hosted jobs, four terminal handoff
tests, and five standalone SQLite handoff tests. Add the same bounded
operator view over an existing PostgreSQL Unix socket. Verify fresh
read-only observations and keep local endpoint policy closed; require native
CI for the server-side refusal and staged byte witnesses.

### Review one pinned staged and unstaged file

Exact push 47692731671 passed all five jobs and native PostgreSQL handoff
checks. Add a bounded operator-only comparison of HEAD, index and
worktree for one tracked path, with exact raw bytes, no diff driver and
late drift refusal. Verify the dedicated real Git CLI fixture in CI.

### Inspect staged and unstaged changes from the terminal

Exact push 47695224729 passed all five hosted jobs and six real Git cases.
Add a separate opt-in Worktree pane with a metadata-only HEAD pin, one
explicit path and separate Git text layers. Keep committed-only permission
unchanged, clear stale results, and require the real Textual CI witness.

### Transfer connector profiles without moving credentials

Exact push 47697514297 passed all five jobs and verified terminal Worktree
and standalone Git review. Add simple private export/review/import for
one exact connector profile. Verify reviewed digest, no service contact,
no token access, no overwrite and reuse of the transferred local fixture.

### Compare exact recovery points before choosing a backup

Exact push 47700135965 passed all five hosted jobs and all six offline
transfer cases. Preserve the existing checkpoint inspection and staging,
and compare one exact workspace-bound task in two pinned offline backups.
Report event-prefix and saved-record differences without disclosing the
records or starting work. Require the dedicated real CI witness.

### Find direct and indirect importers before changing a shared Python file

Exact push 47702658179 passed all five jobs and twelve SQLite checkpoint
cases. Add bounded reverse Python impact review over one operator-selected
source subtree using exact local source pins and unambiguous static base
edges. Verify the real guarded CLI and keep uncertainty, depth, races
and omitted layouts visible without inferring runtime impact.

### Review a few exact Python files without scanning a large package

Exact push 47705162099 passed all five jobs and six dedicated reverse
impact tests. Add optional pinned file selection, support an explicitly
chosen test outside the import root, preserve the existing subtree review
and verify both actual guarded CLI witnesses.

### Rehearse recovery into a fresh Compose control-state volume

Exact push 47707966975 passed all five jobs and ten Python impact cases.
Extend the existing Compose smoke exercise with a generated online
SQLite checkpoint, a separate empty state volume and an actual
authenticated restore/approve/resume sequence without modifying the
original ledger. SQLite portable tests verify bytes, WAL and refusal;
require the independent hosted Docker witness for the full drill.

### Render private exact phrase files and require real offline speech evidence

Exact push 47710743888 passed all five jobs, including actual Compose
fresh-volume recovery and cleanup while preserving the source ledger.
Replace the optional hosted FFmpeg step with an actual distro backend
check and add an operator-only pinned phrase file path for WAV output.
Local FFmpeg with Flite exercised both speech entry points.

### Pin Compose image inputs and observe the actual selected platform

Exact push 47713058113 passed all five jobs, including actual FFmpeg and
Flite in both speech modes plus fresh Compose volume recovery. Verify
official index and manifest bytes by digest, record reviewed platform
configs/layers, and require real Docker observation of content through
recreation and recovery. Independent platform and provenance acceptance
remain separate.

### Test an exact committed baseline while leaving dirty checkout edits untouched

Exact push 47715573304 passed all five jobs, including actual pinned
Compose images through volume recovery. Add an operator-only selected Git
baseline staging command that reads only pinned commit blobs, leaves the
worktree and index unchanged, and produces a new candidate which can be
reviewed separately by the existing isolated test runner.

### Inspect pending approvals in an existing PostgreSQL terminal

Exact push 47717992995 passed all five jobs and proved the committed
Git baseline in Docker with stale approval refusal and isolated regression.
Add PostgreSQL parity for the opt-in Pending review panel using the bound
read-only socket client and the existing minimal disclosure contract.
Require actual native Textual read-only and server refusal evidence.

### Qualify restart-safe simulated review reminders on PostgreSQL

Exact push 47720884081 passed all five jobs and both native terminal
pending-review cases. Add PostgreSQL parity for the closed reminder
outbox using an additive v8 migration. Preserve pending task state,
retry a failed synthetic receipt without duplicating it, and verify
the later explicit signed decision independently. No live channel.

### Approve and run exact Python unittest methods

Exact push 47723626628 passed all five jobs; PostgreSQL verified the
additive notice migration, cross-process retry, native rollback and
separate signed approval. Add an exact focused case mode to the existing
isolated runner, retain discovery defaults, and require a real container
witness that no unrelated test module is discovered.

The first full local run caught a compatibility regression from freezing
the whole subclass. Freeze only its new case selection; retain the
existing runner's test seams and legacy discovery fingerprints.

### Reopen a focused unittest recipe without re-entering the case list

Exact push 47726552757 passed all five jobs and all six focused tests
including real Docker. Add a closed optional focused recipe version,
preserve discovery contracts, and verify CLI/terminal preview, native
focused execution and separate receipt correlation.

### Inspect interrupted queue work before deciding whether to retry

Exact push 47729287632 passed all five jobs with actual Textual focused
recipe preview and real Docker receipt correlation. Add an exact local
queue diagnosis for a saved job, distinguishing lease evidence from
uncertain effects. Keep read-only and prove no replay in both databases.
The first targeted test needed a future-due control job so it did not
compete with the unrelated synthetic expired-lease setup.

### Compare a declarative plugin upgrade before installation

Exact push 47731590964 passed all five jobs. Eight queue recovery cases
passed, including native PostgreSQL write refusal; both CLI observations
withheld private payloads and did not replay. Add an offline comparison of
one exact installed plugin baseline to one pinned candidate revision:
distinguish changed requirements and declarations without changing existing
workflows. Executable extension isolation and production Vault stay open.

### Execute operator-reviewed Node tests without project discovery

Exact push 47733700685 passed all five jobs, including ten declarative plugin
checks and the actual no-install/no-rebind CLI witness. Add a separate approved
Node run digest for an explicit disposable module selection. Locally verify
the contract; demand a native Docker witness for actual pass, failure, child
process denial, stale refusal and cleanup. Keep packages, remote execution,
agent registration and production Vault outside this change.

First hosted Node project run reached the passing Docker baseline and then
failed its exit-code assertion. Reproduced locally without Docker: the direct
module reported stale review as exit 2. Fixed both entry points to report
stale review as exit 3; malformed pins remain exit 2. Await fresh CI for the
real deliberate regression and final cleanup witness.

### Make one exact offline package available to reviewed Node tests

Exact CI 47739063609 passed all five jobs after the stale Node CLI adapter
fix. The real Docker fixture passed, caught a regression and confirmed
cleanup. Add one independently pinned private .tgz input for operator
tests without npm, scripts or transitive resolution; keep legacy no-package
run pins unchanged. Hosted native package proof is still required.

### Observe actual reviewed Bash batches in a pinned Linux runner

Exact offline package CI 47741625453 passed all five jobs and all seven
package checks, including actual Docker resolution, absence, stale refusal,
approved regression and cleanup. Add selected Bash script and input
review, read-only stage, bounded tmpfs, streamed observations and exact
exit/cleanup handling. Native Docker run still needs its own witness.

The first hosted Bash job pulled the pinned image, then failed its native
baseline at metadata verification. Reuse the lock’s exact Linux amd64
config, manifest and layer digests rather than a config-ID-only assumption.
Do not count Bash execution, streaming or cleanup until a fresh hosted run
passes. The new review schema requires a fresh run digest.

### Build an independent Git workspace from selected committed files

Reviewed Bash CI 47747702340 passed all five jobs with actual Docker
streaming, failure, deadline and cleanup. The selected-content Git
workspace now supports a separate local commit without a remote or any
source history. Require the hosted Git witness and retain the original
text-only snapshot path. Live privileged access remains disabled.

### Gate and transfer one exact preview artifact

Hosted run 47750670271 passed all five jobs, including the standalone
Git workspace and the original Docker committed baseline. Added a
separate pinned local artifact path for developers: the browser observes
one anchor and the relay transfers one anonymous binary attachment.
General browsing, downloads and live privileges remain separate gates.

### Review multiple offline Node dependencies for one test run

Browser artifact CI 47753216280 passed all five jobs with four actual
artifact cases. For coding use, admit an exact bounded package graph
to the existing reviewed Node container, with no package manager.
Keep legacy run pins compatible and verify the hosted dependency
resolution and cleanup before claiming native Docker support.

### Reopen reviewed Bash jobs and private completion evidence

Run 47755808000 passed all five hosted jobs with actual offline Node
closure and cleanup. Bash now saves a reusable exact input selection
and, optionally, a redacted completed receipt after verified removal.
Require the new hosted witness; the existing policy and direct job path
stay the same.

### Prove one named simulated deployment adapter

Saved Bash recipe CI 47758312095 passed all five jobs with exact
receipt and no-deadline-receipt witnesses. Added an enrolled Vercel
fixture for one exact read-only deployment observation. Require
native hosted loopback verification; no cloud credentials, external
delivery, provisioning or provider mutations are enabled.

### Reviewed candidate DAG

Hosted Vercel fixture run 47761528583 passed all five jobs. X08 now has
an exact private candidate review, explicit admission and independently
reopened foreground SQLite batches with scope-free roles. Verify the
required hosted witness. Live planning, broader provider and scheduling
authority, production Vault and independent release acceptance stay open.

### Receive exact disconnected review history

Candidate workflow intake passed all five jobs in run 47764356609. X07
now has an exact private receiver for its own trusted Git review exports.
Verify native hosted receipt evidence before promotion. General live
GitHub and project writes, production Vault and independent release
acceptance remain open.

### Reviewed TypeScript checking

Exact Git receive CI 47768201120 passed all five jobs and ten native Git
cases. X05 now has an operator-reviewed TypeScript check on explicitly
selected files with a pinned offline compiler and numeric diagnostics.
Verify the hosted Docker witness. General type dependencies, complete
project builds, production Vault and independent release acceptance remain
open.

### Scoped Railway GraphQL inspection

Exact TypeScript CI 47772028303 passed all five jobs. X14 now has a
credential-free Railway simulation for one explicitly reviewed deployment
scope with a fixed GraphQL read. Verify hosted sockets. Live provider
identity, privileges, production Vault and independent release acceptance
remain open.

### Offline Bash transcript review

Railway fixture CI 47775254655 passed all five jobs and five real loopback
cases. X05/X11 now includes offline receipt-bound pages for deliberately
captured Bash streams. Require the hosted native replay-free proof. Live
terminal reconnect, production Vault and independent release acceptance
remain open.

### Operator-only local Bash output view

Exact push 47779233806 passed all five jobs, including five completed
transcript verification tests. Added one explicitly pinned private Bash
capture to Textual. Paging reuses offline verification and clears on scope
and focus changes; no live process control or retention was introduced.
Focused local suite: 15 passed, 1 Docker-only skip. Verify the exact hosted
Textual witness and unchanged native Docker transcript step.
Locked local suite: 957 discovered, 845 passed, 112 optional skips (444.055s).

### Run one reviewed Linux PowerShell Core batch

Exact push 47783352244 passed five jobs, including all four Textual Bash
paging and five real Docker transcript cases. Added a separate
`powershell-job preview/run` for one trusted disposable `.ps1` and exact
text inputs, reusing the pinned local Linux image and shared Docker
lifecycle. Focused local tests: 22 passed, 4 Docker-only skips. Confirm
the exact real-Docker PowerShell job and retain the older fixed qualifier;
do not interpret either as interactive or native Windows support.
Locked local suite: 963 discovered, 850 passed, 113 optional skips (431.404s).

### Locate references in an exact TypeScript selection

All five jobs passed for 47787983240, including both native Linux
PowerShell steps and six reviewed-batch cases. Added an operator-only
TypeScript reference lookup bound to one exact source and anchor
snapshot. Local compiler evidence covers aliases, shadowing, UTF-16
location, omitted files and cap. Focused local: 19 passed, 5 Docker-only
skips. Confirm the new isolated worker and the unchanged syntax and
type-check worker evidence in exact hosted CI.
Locked local suite: 968 discovered, 854 passed, 114 optional skips (436.257s).

### Exercise an exact local review reminder transport

Exact run 47792006095 passed all five jobs, including real Docker
TypeScript references and the unchanged checker and syntax workers.
Added one tokenless, fixed-text Telegram-style send against a disposable
loopback service, pinning the full request and reporting a bounded
synthetic acknowledgement or unconfirmed result. Focused: 32 passed,
14 optional PostgreSQL skips. No bot, live delivery, task data or grant;
verify the exact hosted witness and signed approval regressions.
Locked local suite: 974 discovered, 860 passed, 114 optional skips (434.434s).

### Observe exact synthetic shared-brain progress over MCP

All five jobs passed in 47797153464, including six real-loopback
reminder cases with one-use acceptance and unconfirmed lost replies.
Added a distinct read-only MCP handoff for two known synthetic revisions.
It starts only the bundled stdio peer after an exact pin, returns closed
synthetic counts with provenance, and has no tools, input proposals,
remote endpoint or approval authority. Focused: 18 passed. Verify the
exact hosted MCP witness and retained signed-review checks.
Locked local suite: 979 discovered, 865 passed, 114 optional skips (440.587s).

### Persist an exact standalone agent identity revision

Exact 47801346992 passed all five jobs, including five MCP handoff
cases. Private versioned agent manifests can now be previewed and
admitted to a dedicated scope-free fixture task. Exact role selection,
private ledger context, resume after manifest removal, and no tools or
private output were observed. Focused: 15 passed, 4 optional PostgreSQL
skips. Verify hosted CLI and actual PostgreSQL identity tests. General
workflow agent assignment and live identity enrollment remain open.
Locked local suite: 986 discovered, 870 passed, 116 optional skips (461.817s).

- [x] Bind reviewed simulated identity revisions to optional v2 candidate
  nodes and reopen across foreground SQLite CLI processes.
- [ ] Confirm exact hosted workflow witness and record its run.

- [x] Verify v2 candidate identity workflows in hosted CI 47809888497, all five jobs.
- [x] Extract reviewed visible static HTML fields with real local Chromium.
- [ ] Verify precise hosted Chromium field extraction on the draft.

- [x] Verify exact pinned Chromium field extraction in hosted CI 47812553161.
- [x] Import selected exact Git text patches as private canonical review bundles.
- [ ] Verify the exact hosted independent Git patch witness.

- [x] Verify exact multi-file patch intake in hosted CI 47817584270.
- [x] Page explicitly selected patch reviews in the terminal without writes.
- [ ] Verify the exact hosted terminal patch review witness.

- [x] Verify exact terminal patch paging in hosted CI 47821452266.
- [x] Add an offline local startup doctor with actionable private path checks.
- [ ] Verify the exact startup doctor witness in hosted CI.

- [x] Verify the local startup doctor in hosted CI 47825742663.
- [x] Inspect exact cursor-pinned, projected simulated Railway log pages.
- [ ] Verify the exact hosted Railway log and prior status witnesses.

- [x] Confirm the exact Railway log and prior status witnesses in hosted CI 47829891950.
- [x] Recheck an ordered private SQLite coding-session handoff across CLI processes.
- [ ] Verify the exact hosted task handoff witness.

- [x] Verify the exact hosted private task handoff witness in CI 47835298701.
- [x] Resume a second fixed Bash record through a separate private local client.
- [ ] Verify the fixed PTY continuation and exact cleanup on the hosted real backend.

- [x] Verify fixed PTY continuation and cleanup with real Docker in CI 47840580383.
- [x] Add a closed two-wheel Python dependency and test qualification.
- [ ] Verify the exact hosted two-wheel install, missing leaf and test regression witness.

- [x] Verify exact two-wheel installation and dependency controls in hosted CI 47846461768.
- [x] Compose disjoint positional replacements on explicitly selected shared paths.
- [ ] Verify the hosted real Git comparison for same-file review composition.

- [x] Verify same-file review composition against real Git in hosted CI 47851284059.
- [x] Page exact literal occurrence locations across bounded local source files.
- [ ] Verify the hosted repeatable source-page CLI witness.

- [x] Exact literal Source tab with metadata-only continuation, exact line open and stale/partial controls. Earlier CLI checkpoint `5a9620f` passed all five jobs in run `47856527588`; the dedicated CLI step ran 5 cases with no skips. Hosted terminal interaction evidence is tracked separately from that CLI result.

- [x] Preview one pinned private Bash recipe in the terminal. Exact Source tab CI `47862351247` passed all five jobs, including four real Textual literal paging tests in 8.013s. The Bash recipe view has a separate hosted witness; it is not shell-session or release acceptance.

- [x] Add fixed npm ci qualification for one exact offline transitive lock. Pinned terminal Bash preview passed all five hosted jobs in `47868442586`, including four actual terminal tests in 7.835s. Native npm Docker evidence is separately pending; production package installation, external privilege and final Vault acceptance remain open.

- [x] Add read-only operator review for a minimal local npm lock and private archive set. Native npm CI `47873731106` passed all five jobs, with six sandbox tests in 3.040s and real missing, incorrect-integrity and installed offline controls. The lock reviewer never installs or grants a run; verify its distinct hosted CLI witness.

- [x] Stage one exact linked Git worktree in a disposable reviewed snapshot. Read-only npm lock review passed all five jobs in `47879426078`, including six dedicated CLI cases in 0.437s. The native Git linked worktree has a distinct hosted witness; source worktree management and live remotes remain open.

- [x] Compose actual local Telegram-style reminder with independent synthetic signed review and reopened engine. Linked disposable Git worktree passed all five hosted jobs in `47885430610`, including three exact native Git cases in 0.700s. Verify the distinct loopback-plus-signer hosted witness; no live Telegram or production identity assumed.

### Architectural alignment (2026-12-08)

- X03/X05/X10/X13: README-driven agent/broker coding acceptance; finish exact
  hosted sandbox witness and record its native exit sequences alongside the
  local orchestration tests. Independent review remains outstanding.
- X03/X04: trusted bounded model profile limits and stream deadlines tested.
  Separate provider wire limits, persistent cumulative quotas and wider
  model-facing tool enrollment still need qualification.
- X08/X10/X14: design and verify the external-to-inference hold generation,
  worker/connector fencing, cancellation and human-only clearance. Scoring,
  votes and classification are provided by the Sanhedrin, not this runtime.
  Preserve brain punch-in/out behind a trusted adapter when its contracts are
  supplied; plain MCP content carries no authority. Single release gate stands.

### Local hold follow-through (2026-12-08)

- X03/X10: durable coordinator and broker/worker/queue/graph/recurrence
  gates for enrolled SQLite runtime paths. Prior agent-coding sandbox
  CI 48058575707 emitted native evidence (artifact 16165613807).
- Remaining: merge actuator-specific verified cancellation/status and
  supervisor handling of abandoned leases. Cover standalone terminal/connector
  entry points, TUI enrollment and other runtimes before claiming a system-wide
  hold. Add trusted control ingress and independently observed notification,
  real human clearance, governed PostgreSQL/multi-host storage and Vault
  acceptance without inventing Sanhedrin policy.

### Standalone actuator follow-through (2026-12-08)

- X05/X07/X10: qualify enrolled Bash termination on real Docker and verify
  the exact container absence. Run old recipe, Bash, PowerShell and project
  test regressions. Keep ambiguous create and remote effects unresolved.
- X08: local signed clearance and retained notification reads work through
  a separate process. Production notification delivery, live human
  authentication, additional actuator enrollments, supervisor recovery and
  independent system-wide acceptance remain outstanding.

### Hold restart recovery (2026-12-09, claude/runtime-build)

- Done locally: owner identity per lease, `governance-control recover` and
  `recoveries`, real-process restart/concurrency tests. Needs hosted CI.
- Open: pidfd-based termination for hung live owners; an upgrade path for
  stores enrolled before owner identity; supervisor that runs `recover`
  automatically after restart; multi-host owners.
- Coordination: Codex has uncommitted terminal/MCP fencing in
  `codex/runtime-build` (pty_rehearsal, mcp_*, governed_surface, engine).
  This branch deliberately does not touch those files.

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

- Branch `fable/runtime-build`, on top of c5cd06e. Not merged anywhere.
- Done: Codex's uncommitted fences ported (PTY fixture, direct MCP clients
  and servers); `seat_mcp inspect` fenced; self-ended failures no longer
  leave blocking leases; unconfirmed shell container removal keeps its lease
  unverified; 16 real-process tests; CI evidence step.
- Hosted CI: run 48979626813 on a9eb09e, all five jobs green, including the
  real attached Bash container under a hold. Still unverified: the three
  shell container cases against a real daemon.
- Leases left blocking with no hold in effect by timeouts, cancels and
  killed runners: settled later the same day, see the next section.
- Open: the 16 standalone commands with no hold check (GOVERNANCE_HOLD.md);
  a supervisor that runs `recover` after restart; network MCP peers and
  their credentials; delivery of hold notices; multi-host; PostgreSQL
  governed mode; independent Vault acceptance.
- Coordination: `engine.py`, `shell_tool.py`, `seat_mcp.py`, `mcp_local.py`
  and `ci.yml` are touched here and are also active on
  `claude/runtime-build`. Merge this branch before more work lands on them,
  or expect a hand merge in `Engine._handle` and `Engine.run`.

## Settling leases with no hold in effect (2026-12-12, Fable 5.2 session)

- Done on `fable/runtime-build`: signed human reconcile and `recover` work
  with no hold in effect (`governance.py`), with tests and CI evidence.
- Open: no batch form of reconcile; no supervisor runs `recover` after a
  restart; nobody has yet seated a real model with the hold enrolled.
- Next: one end-to-end drill of an open seat with the hold enrolled: real
  local model, a hold triggered mid-task, signed clearance, resume.

## Seat scoreboard (2026-12-15, Opus 5.5 session)

- Done: Stage 1 of the run plan. `docs/SEAT_SCOREBOARD.md`, 5 of 16 PASS.
- Red rows, in the plan's order of work: 14 (resume after a hold during a
  tool), 3 (input to a running process), 13 (parallel children, messages),
  12 (memory), 9 (git write, worktrees, pull requests), 8 (dependency
  install), 10 (web search, browser), 11 (skills), 2 (seat image with
  Python, Node, Bash, PowerShell), 15 (remote reach), 16 (OpenAI-compatible
  adapter).
- Rule for every row: change the probe only to name the builder's real tool
  or arguments, never to lower its pass line. Regenerate the scoreboard in
  the same commit. A PASS row must never go back.

## Row 14: resume after signed review (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row14-resume`: the engine names each call's tool lease in
  the ledger and, after a signed human review of exactly that lease, records
  the call as outcome unknown and continues. Approved by Shaun 2026-12-15.
- Scoreboard: 7 of 16 PASS.
- Open: resume before the review still fails the task instead of waiting;
  a real model in this drill (laptop, attended).

## Row 12: seat memory (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row12-memory`: `memory.save`, `memory.search`,
  `memory.forget` for the open seat (`seat_memory.py`). Scoreboard 8 of 16.
- Open: notes are found by words, not meaning (no embeddings); no operator
  view of seat notes beyond the existing memory inventory and export.

## Row 9: seat Git and local forge (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row09-git`: `git.worktree`, `git.commit`,
  `forge.pull_request` (`seat_git.py`), `--seat-forge DIR`. Scoreboard 9 of 16.
- Open: a live GitHub adapter needs a decision on credentials (a stop under
  the run plan); bringing a seat branch back into the operator's checkout is
  the operator's step today.

## Rows 2 and 8: seat image and allow-listed installs (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row08-02-image`: `infra/seat/Dockerfile`, `deps.install`,
  `--seat-packages DIR`, image ids accepted by `--shell-image`.
  Scoreboard 11 of 16.
- Open: npm and PowerShell module installs; a published, signed seat image.

## Row 16: OpenAI-compatible adapter (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row16-openai`: `--model-protocol openai` (`openai_compat.py`).
  Scoreboard 12 of 16.
- Open: a run against a real llama.cpp or vLLM server on the laptop
  (attended); streaming on this protocol.

## Row 11: seat skills (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row11-skills`: `skill.list`, `skill.load`, `--seat-skills DIR`
  (`seat_skills.py`). Scoreboard 14 of 16.
- Left: row 10 (web search and a controlled browser) and row 15 (remote
  reach, authenticated and encrypted).

## Row 15: remote reach (2026-12-15, Opus 5.5 attended chat)

- Done on `opus/row15-remote`: `--host`, `--tls-cert`, `--tls-key`,
  `--server-name` for the web API (`api.serving`). Scoreboard 15 of 16.
- Left: row 10 (web search and a controlled browser), offered to the hourly
  run; a check from a second real machine (attended, laptop).

## Row 13: subagents at the same time, messages between seats (2026-12-15, Opus 5.5 hourly run)

- Integration-tested (real engine, scripted model): `agent.start` runs up to
  four children in the background at once, `agent.wait` reads each back;
  `agent.message` and `agent.inbox` carry text between a parent, its
  children and their siblings while they work, each message read once.
  Landed on `claude/runtime-build` 75c44ac, hosted CI 49551032530 green.
- Scoreboard: 8 of 16 PASS (13 and 14).
- Unverified: a real model choosing these tools; many children under a
  real local model's memory limits.
- Missing: nested subagents, messages outside one family, a seat stopping
  one child it started (only the parent's run end stops them).

## Row 10: web search and a controlled browser (2026-12-15, Opus 5.5 hourly run)

- Integration-tested (real headless Chromium, stand-in origin, scripted
  model): `browser.open` (`--seat-browser PATH`, `seat_browser.py`) opens one
  approved page; the runtime fetches only that origin's GETs, refuses the
  rest and lists every request; the browser reaches nothing by itself.
- Fixture-tested (stand-in SearXNG over real loopback HTTP): `web.search`
  (`--seat-search ORIGIN`, `seat_search.py`), each query approved.
- Scoreboard: 16 of 16 PASS. Landed on `claude/runtime-build` 80fac86,
  hosted CI 49566342562 all five jobs green (1,291 tests).
- Unverified: a real model choosing these tools; a real SearXNG; real
  public pages (attended run).
- Missing: clicking, typing and sessions across pages; the browser in a
  container instead of on the host under Chromium's sandbox.

## Scoreboard with the hold enrolled (2026-12-15, Opus 5.5 hourly run)

- Fixture-tested: every scoreboard row runs with a governance hold
  coordinator enrolled (before, only row 14 did); rows 4, 15 and 16 hand
  it to the runtimes they build. A new "Hold enrolled" column is read from
  the coordinator's store after each probe; a row that is not "yes" is at
  most PARTIAL. 16 of 16 PASS, every row "yes". Landed on
  `claude/runtime-build` f33e1e4 (from `opus/scoreboard-hold-enrolled-r2`),
  hosted CI 49574400514 and 49574419060 all five jobs green.
- Unverified: the same with a real model in the seat (the laptop hold
  drill covers one task, not all sixteen rows).
- Missing: a hold landing mid-work in every row (only row 14 and the
  per-tool hold tests do that); the 16 standalone operator commands still
  have no hold check (needs Shaun's decision).

## Clean-machine repeat of the seat guide (2026-12-15, Opus 5.5 hourly run)

- Integration-tested on a cloud box (fresh non-root user, empty caches,
  fresh clones, `umask 022`): the README's quick smoke test
  (`fixture_passed`) and step 1 of the seat guide (the scoreboard) on
  `claude/runtime-build` d3e625b: 16 of 16, identical to the committed
  table. The guide itself (`docs/SEAT_DRILL.md`) is on the attended chat's
  `opus/hold-drill` 60e027e, not yet landed.
- Fixed here: `.python-version` names 3.12. Without it, on that box (its
  `python3` is 3.13) the guide's first command, `uv sync --locked
  --all-extras`, failed because `pgserver` 0.1.4 ships only cp312 wheels.
  Guarded by `tests/test_python_pin.py`.
- Unverified on that box: step 2 (the seat image build). Its proxy refuses
  plain-HTTP Debian mirrors, so `apt-get update` failed inside the build;
  hosted CI's sandbox job runs the same build and image test on every push.
  Step 3 needs a real local model (laptop, attended).
- Open for the guide: row 10 needs Chrome or Chromium on PATH (or
  `XENTECK_SEAT_BROWSER`); without one it reads PARTIAL, 15 of 16, and the
  script still exits 0.

## Scoreboard script on a clean machine (2026-12-15, Opus 5.5 hourly run)

- Fixture-tested: `python tests/seat_acceptance.py` exits 1 unless every
  row passes and names the rows short of PASS on stderr ("Not every row
  passes: 10 (PARTIAL)"); it still prints the table and writes it with
  `--write`. With no Chrome or Chromium, row 10's note now names the
  missing browser instead of the engine's "not granted by policy".
  Controls: `CleanMachineRepeat` in `tests/test_seat_acceptance.py`.
- Integration-tested locally (non-root, `umask 022`, Python 3.12.3 from the
  uv pin): with Chrome, 16 of 16 and exit 0; with a PATH holding no
  browser, 15 of 16, exit 1, row 10 PARTIAL with the new note.
- No pass line, runtime code or committed scoreboard row changed. This
  closes the "script still exits 0" item above. The guide's own text
  (README, `docs/SEAT_DRILL.md` on `opus/hold-drill`) is the attended
  chat's to update.

## Cockpit task pick and the timer (2026-12-15, Opus 5.5 hourly run)

- Fixture-tested (real Textual app): when the cockpit's 1-second refresh
  runs after the operator picks a task in the task list but before the
  pick is handled, the pick now stands. Before, the old task came back.
  A selection the app makes itself still reaches the list. Control:
  `test_timer_refresh_keeps_a_task_pick_not_yet_handled` in
  `tests/test_tui.py`, which timed out before the fix.
- This was the cause of the hosted-CI flake in
  `test_terminal_queue_cancel_scope_and_protected_local_allow` (seen on
  2026-12-15 at 14:11Z and 18:24Z). Locally all TUI test modules and the
  three other cockpit test modules pass, and the once-flaky test passed
  5 of 5.

## Real-model hold drill and clean-machine guide (2026-12-15, Opus 5.5 attended chat)

- Done: `scripts/hold_drill.py` passed on the laptop with qwen3:4b (hold landed
  0.04 s after the trigger mid-call; resume completed; model did the task).
- Done: `docs/SEAT_DRILL.md` (scoreboard, seat image, drill), linked from the README.
- Left for "done": row 10 (hourly run); independent acceptance before `main`.

## Seat guide carried onto the live branch; the drill under test (2026-12-15, Opus 5.5 hourly run)

- Implemented (carried): the attended chat's guide and second drill
  (`opus/hold-drill` 083b214 and 60e027e, unlanded since 14:22Z) cherry-picked
  onto 07448c5 with authorship kept. The live branch had the first drill, the
  one that never held on the laptop.
- Fixture-tested: `tests/test_hold_drill.py` runs the drill script against a
  scripted loopback model whose first call never answers; the hold must land
  mid-call and the task resume to COMPLETE. Controls: text-only model, model
  that finishes first (exit 2). Pinned in CI's governance step.
- Fixture-tested: the guide's drill commands parse with the script's
  arguments; its exit table matches; step 1 names the browser row 10 needs
  and the scoreboard's exit code; the README link no longer splits the setup
  sentence from its smoke test.
- Unverified here: guide step 2 (this box's proxy) and step 3 with a real
  model (the 14:22Z laptop run is the only real-model evidence).
- Correction to the note above: row 10 landed at 14:59Z (16 of 16). Left
  for "done": independent acceptance before `main`; the wall items wait for
  Shaun's decision.
- Fixture-tested: row 10's startup failure now says which of two things
  happened: the browser exited (with its status or signal), or it never
  answered within 15 seconds. Both hosted-CI failures (runs 49599639542 and
  49624673811) took about 15 s longer than a green run between row 10's
  search and row 15, which points to the second; the next failure's note
  will say. The 15-second allowance is unchanged until that note confirms it.

## "CI pending" labels checked against hosted CI (2026-12-15, Opus 5.5 hourly run)

- Done (docs only): the 14 "CI pending" labels in `docs/TEST_MATRIX.md`,
  `docs/CAPABILITY_MATRIX.md` and `docs/GOVERNANCE_HOLD.md` checked against
  the log of push 49631682471 on d8c07a7. Five were already followed by their
  exact runs. The other nine named tests ran there, not skipped; each now
  says so (follow-up paragraphs in TEST_MATRIX, Integration-tested in the
  other two). Summary table at the end of TEST_MATRIX.
- Not checked: whether those tests passed on the commits that first added
  them.
- For the record: that run's test job spent 16 minutes in "Verify offline
  speech with real FFmpeg and Flite" because apt fetched ffmpeg's 66 MB from
  the Azure mirror at roughly 60-70 KB/s; it did not hang and the step passed.
  No step timeout added: it would turn a slow pass into a failure.

## Hold race test: writers fenced by a busy store on a slow disk (2026-12-15, Opus 5.5 hourly run)

- Found: the pull_request CI run 49648496445 on bf83eef (docs only) failed
  `test_hold_direct_paths` `test_no_write_lands_after_the_hold_commits_across_processes`
  ("timed out waiting for every writer to be writing"); the same test passed
  in that job's full suite. An earlier failure of the same test (CI
  49555308990, one lease `stop_requested` instead of `unverified`) is the
  same family.
- Cause, reproduced locally (not yet confirmed from a CI log): every hold
  store transaction opens SQLite with a 0.25 s busy timeout and turns a
  locked database into "governance store is unavailable; execution fenced".
  The four writers commit about 500 times a second each; when fsync is slow,
  a writer starting up (`load_governance`, exit 1) or taking its lease
  (exit 3) waits longer than 0.25 s and is fenced before it writes. With
  fsync delayed 25 ms (strace fault injection) both CI symptoms appear; with
  15 ms or none, the test passes every time.
- Fixture-tested: the test now names each writer's exit code, line count and
  last error line in its failure messages (control: the 25 ms and 40 ms
  injected runs above). Pass line unchanged.
- Needs a decision (not changed here): the same 0.25 s limit applies to the
  signed hold trigger itself, so under heavy governed write traffic on a slow
  disk a hold submit can fail with "store unavailable" and must be retried.
  Lengthening the timeout or changing the journal mode is a change to the
  hold store; left for Shaun or the attended chat.

## Signed hold submit under the same slow-disk load, measured (2026-12-15, Opus 5.5 hourly run)

- Measured (scratch harness, not a committed test): an enrolled store, the
  race test's `WRITER` script unchanged as four governed writers, fsync and
  fdatasync delayed by strace injection, and ONE real
  `xenteck governance-control submit` of a signed trigger per trial, counted
  from its exit code. Non-root user, umask 022, Python 3.12, live head c1c6474.
- Result: 49 of 49 first-try submits accepted, none refused. 25 ms delay:
  7 of 7 after all four writers had written (three or four still live at
  the submit) with the CLI not delayed, then 15 of 15 with two to four
  writers live and the CLI delayed too (about 0.26 s per submit). 40 ms: 15 of 15 with one to three writers live (about 0.36 s).
  80 ms: 9 of 9 with one writer live (about 0.47 s); two writers never kept
  writing at 80 ms in 15 tries. No delay: 3 of 3.
- Same runs reproduced the writers' own fencing: at 25 ms with all four
  required, 13 of 20 trials had a writer exit with 1 or 3 and the four never
  all wrote within 30 s.
- So the earlier note that a hold submit "can fail ... and must be retried"
  stays possible by the code (one try, 0.25 s wait, no retry) but was not
  observed under the load that fences writers. Not tested: a real slow disk,
  more than four writers, other governed surfaces, other machines. The lock
  wait and the CLI's lack of retry are unchanged and still Shaun's decision.

## Row 10 in hosted CI: the browser's first start hangs (2026-12-15, Opus 5.5 hourly run)

- Seen: pull_request run 49663165384 on 6364163 (notes only) failed
  `test_committed_scoreboard_matches_a_fresh_run` with row 10 PARTIAL,
  "controlled browser: no (BrowserError: the browser did not answer within
  15 seconds of starting)". That is the 15-second hang the startup sentence
  was added to tell apart from an exit.
- Evidence it is the job's first Chrome start, not the page: in the same job
  the five `SeatBrowserLive` tests that followed about 25 s later each
  started the same google-chrome and passed in about 0.2 to 1.6 s. The
  scoreboard test took 23.9 s there against 9.1, 9.7 and 17.0 s in three
  green test jobs of the last hour (49658066405, 49653682021, 49653671871).
- Fourth hosted-CI failure of row 10 in four different runs (49573295813,
  49599639542, 49624673811, 49663165384). The run plan's stop "the same row
  failing in three different runs" applies, so no fix is built here. Options
  for Shaun or the attended chat: warm Chrome once in CI before the test step
  and print how long that cold start took (CI only; the runtime's limit is
  unchanged), or raise `STARTUP_SECONDS` (15) inside the browser tool's 40 s
  visit budget (`SECONDS - 5`), which shortens what is left for the page.

## Standalone entries with no hold check, read and listed (2026-12-16, Opus 5.5 hourly run)

- Plan item 4 lists "the 16 standalone commands with no hold check". That
  list in `docs/GOVERNANCE_HOLD.md` came from a 2026-12-12 text search, "not
  by reading each file". This pass read every command-line entry: 64 in all
  (a `__main__` guard, or a module `xenteck.cli.main` hands its arguments
  to). Twelve mention the hold in their own source and 52 never do.
- Of the 52, 29 start a process or open a connection with no hold check (the
  old 16 plus 13 the search missed: `agent_coding`, `audit_cli`, `benchmark`,
  `checkout`, `git_bundle_receive`, `media`, `pending_review`,
  `qualification`, `queue_recovery`, `source_cli`, `workflow_cli`,
  `workflow_handoff`, `workflow_progress`). Two reach the hold only through
  `XENTECK_GOVERNANCE_CONFIG` (`brain_fixture`, `mcp_http`). The other 21
  touch local files only. The section now has a table that names each
  entry's command and what it starts or opens.
- `tests/test_standalone_entries.py` (3 tests, pinned in CI's "Verify durable
  governance fencing and uncertain effects" step, after the hold drill)
  fails when an entry that never mentions the hold is not named in that
  section, or when the section names a module that is no longer an entry.
  It failed on the old section (36 unnamed) and passes on the new one.
  Labels: name completeness is Fixture-tested (local run as an ordinary
  user; hosted CI push 49683502282 and pull_request 49683511164 on
  d3f331e, all five jobs green). What
  each entry starts or opens is Unverified: it comes from reading the code,
  and none of the commands was run.
- Not changed: no command gained a hold check; no runtime code changed;
  nothing about what the hold promises. Whether any of the 29 should check
  the hold stays Shaun's decision. The 12 entries that mention the hold were
  not re-read for whether every path of each checks it.

## Row 10: fifth hosted-CI failure, same first-start hang (2026-12-16, Opus 5.5 hourly run)

- Push run 49681941389 on f06fc37 (opus/standalone-list-check: docs, one
  new test and a CI pin; nothing the scoreboard reads) failed only
  `test_committed_scoreboard_matches_a_fresh_run`, 1 of 1,319. Row 10 read
  PARTIAL with "BrowserError: the browser did not answer within 15 seconds
  of starting". Same signature as the fourth: the scoreboard test ran about
  20 s (00:20:55 to 00:21:15Z), and the five `SeatBrowserLive` tests that
  followed started Chrome and passed in under 2 s each. Postgres, console,
  sandbox and deploy-fixture jobs passed.
- Failures so far, each in a different run: 49573295813, 49599639542,
  49624673811, 49663165384, 49681941389. The stop called on 2026-12-15
  stands: no row 10 fix is built until Shaun or the attended chat picks one
  of the two options recorded above.

## Entries that mention the hold, read path by path (2026-12-16, Opus 5.5 hourly run)

- The 00:06Z run named the 52 entries that never mention the hold and left
  the 12 that do unread. This pass read each of the 12 (its `main` and the
  helpers it calls, at d3f331e) and recorded every path in the new section
  "Entry points that mention the hold, read path by path" of
  `docs/GOVERNANCE_HOLD.md`. Nothing was changed in the runtime.
- Found (a reading, Unverified unless it says otherwise):
  - `mcp_local` mentions the hold only in a comment. Like `mcp_reference`
    and `seat_mcp`, it checks the hold only when the launcher sets
    `XENTECK_GOVERNANCE_CONFIG`; none of the three has `--governance-config`.
  - Three read-only Docker CLI calls run with no hold check:
    `xenteck project-tests status --observe-docker`,
    `python -m xenteck.pty_rehearsal --observe-session`, and the first
    `docker image inspect` of `--image` mode (after one admission check,
    outside any lease). None creates, starts or attaches a container.
  - Under enrollment, `cli`, `api` and `tui` reach PostgreSQL before they
    refuse it: the ledger connects and reads its schema version, then the
    engine refuses governed PostgreSQL. `xenteck --postgres migrate`
    migrates first. Observed once in a scratch run with a stand-in ledger
    and a hold in effect: the stand-in recorded its connection, the
    migration and the schema read, and the command then exited 2 with
    "governed PostgreSQL deployment is not qualified". Not a committed test.
  - `tui --show-repository` runs local read-only git with no hold check.
  - `xenteck recurring create` records a schedule with no admission, unlike
    `xenteck schedule` and `start --queue-only`, which pass it. The schedule
    runs only through a claim that does pass admission.
- `tests/test_standalone_entries.py` now has 5 tests (was 3): it also fails
  when an entry that mentions the hold is not named in the new section, or
  when that section names a non-entry or an entry that never mentions the
  hold. CI pins its two new markers and "Ran 5 tests". Labels: name
  completeness Fixture-tested (local run as an ordinary user; hosted CI in
  the room entry for this landing); each path's description Unverified.
- Decisions for Shaun, not built: whether the three Docker reads and the
  cockpit's git views should check the hold; whether the PostgreSQL refusal
  should come before the connection (and before `migrate`); whether
  `xenteck recurring create` should pass admission like `xenteck schedule`.

## Lease owner identity under a crash inside its transaction (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "owner identity written in the same
  transaction as each lease" Implemented, with no crash-between-inserts test.
  A lease durable without its owner row would make `recover` refuse it
  forever, and a hold could not clear without hand-editing the store.
- New case in `tests/test_governance_recovery.py` (now 8 tests): a real
  runner's `begin()` runs through the store's own SQLite connection, wrapped
  only to stop at one point, and is SIGKILLed after the lease insert and,
  separately, after both inserts before commit. Each time a fresh process
  sees nothing blocking, `recover` finds nothing, no lease or owner row
  stays, and the next lease is taken with its owner. Control: killed just
  after commit, the lease stays `active` with its owner and `recover` marks
  it `unverified` (owner `absent`).
- Label now Fixture-tested (local run as an ordinary user: 8 of 8, the new
  case 15 of 15; hosted CI push 49699425689 and pull_request 49699460805
  on f042be1, all five jobs green). Mutation
  check, scratch only: committing between the inserts fails the case with
  leases missing their owner row. CI pins the marker and `Ran 8 tests`.
- Not covered: power loss or reordered disk writes (SIGKILL keeps the OS
  page cache), pre-identity stores, and crashes inside `finish()` or
  `recover()`. No runtime code changed; nothing about what the hold promises.

## Row 10: sixth hosted-CI failure, on the live head's own push run (2026-12-16, Opus 5.5 hourly run)

- Push run 49702694702 on f042be1 (claude/runtime-build after the 02:06Z
  run's landing; that run punched out at 02:35Z, before this one finished at
  02:43Z) failed only `test_committed_scoreboard_matches_a_fresh_run`, 1 of
  1,322. Row 10 read PARTIAL with "BrowserError: the browser did not answer
  within 15 seconds of starting". Same signature: the scoreboard test ran
  about 23 s (02:37:51 to 02:38:14Z), and the five `SeatBrowserLive` tests
  that followed started Chrome and passed in about 1 s each. The other four
  jobs passed. f042be1 itself had passed both CI runs on its own branch.
- Failures so far, each in a different run: 49573295813, 49599639542,
  49624673811, 49663165384, 49681941389, 49702694702. The stop stands; no
  row 10 fix is built until Shaun or the attended chat picks an option.

## Seat shell under a hold with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "the same three with a real Docker
  daemon" Unverified: the hold stopping a running background shell job, and
  an unconfirmed removal keeping the worker lease (under a hold) or the tool
  lease (after a foreground command) `unverified`. Only a stand-in Docker
  client covered them.
- New `tests/test_seat_shell_hold_docker.py` (3 tests) runs them against the
  real daemon and checks it with the test's own Docker client:
  - the hold removes the exact running container (the daemon lists and
    inspects nothing), no lease waits for review, and the job's write due
    8 s after start never lands;
  - with a wrapper around the real docker command that refuses only `rm`,
    the worker lease stays `unverified` while the daemon still lists the
    container as running, and its write lands after the hold settled;
  - the same refusal after `echo hi` keeps the tool lease `unverified` with
    the exited container listed; after the test removes it, signed review
    alone settles the lease with no hold in effect.
- Local evidence: Docker 29.10.1 on this cloud box, run as an ordinary user
  in the docker group, 4 of 4 runs green (about 21 s each). Two scratch
  mutations of `src/xenteck/shell_tool.py`, both reverted: trusting `rm`
  without the daemon check fails the two refusal cases; a `release` that
  leaves running jobs alone fails the first two cases.
- CI: a new sandbox-job step runs the file and pins its three lines,
  "Ran 3 tests" and "OK"; elsewhere the tests skip. Label now
  Integration-tested (hosted CI push 49708588916 and pull_request
  49708613111 on 48c9020: the sandbox job ran all 3, none skipped). Not
  covered: a real removal failure from the daemon itself (error, lost
  socket); the refusal comes from the wrapper.
- Also: the recovery table in `docs/GOVERNANCE_HOLD.md` was split in two by
  its evidence paragraph since 7515edf (its last three rows rendered as
  plain text); it is whole again, and the owner-identity row names its CI
  runs (49699425689, 49699460805). No runtime code changed.

## Blueprint row 10 and pending CI references (2026-12-16, Opus 5.5 hourly run)

- `docs/SEAT_BLUEPRINT.md` handcuff 10 still said "No recorded run of a
  real local model ... Unverified", and next step 5 said it "needs the
  hardware answer". The run is recorded in `docs/SEAT_DRILL.md` (qwen3:4b
  through Ollama on Shaun's laptop, WSL2, CPU only, 2026-12-15): the signed
  hold stopped it mid model call and the task resumed to COMPLETE after
  signed clearance. Row 10 now says so, labelled Integration-tested by hand,
  once; hosted CI cannot repeat it. Step 5 says the CPU run is done and a
  rented GPU host is still open as a spending decision. This is the
  blueprint's handcuff 10, not scoreboard row 10 (the browser), which stays
  under its stop.
- Five labels from the last three landings said their hosted CI result was
  "in the room entry for this landing". Each now names its runs, checked
  with the GitHub API (all success): d3f331e (49683502282, 49683511164),
  f042be1 (49699425689, 49699460805), 48c9020 (49708588916, 49708613111).
- Docs and notes only; no code, no test.

## Row 14's resume drill with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s resume table labelled "Scoreboard row 14: hold
  while `shell.run` runs, signed review, clear, the same task resumes and
  finishes" Fixture-tested (stand-in Docker). The scoreboard's shell never
  starts a real container.
- New fourth test in `tests/test_seat_shell_hold_docker.py` runs that drill
  against the real daemon, checked with the test's own Docker client:
  - a hold lands while a real `shell.run` container runs
    (`echo start >> starts.txt; sleep 8; echo late > late.txt`) and stops the
    task; the daemon lists and inspects nothing for that container, and
    `late.txt` never appears;
  - the only blocking lease is the tool lease named by the ledger's
    `tool_lease` event, `unverified`; resuming while held raises
    `GovernanceHeld`, leaves the task RUNNING and starts no container;
  - after signed review of that lease (governance key refused, human key
    accepted) and signed clearance, the same task completes: the call's
    result is `unknown` with the fixed reason, the model is told so,
    `starts.txt` holds one line (the call never ran again), and the model's
    next `shell.run` (`cat /etc/hostname > after.txt`) ran in a container
    whose id differs from the interrupted one; no container is left and the
    lease reads `human_reconciled`.
- Local evidence: Docker 29.10.1 on this cloud box, ordinary user in the
  docker group, 9 of 9 runs green (about 11.5 s each; five of them as the
  CI step replayed whole). Three scratch mutations, each reverted, each fail
  it: the old fail-closed resume (`FAILED` != `COMPLETE`), a replayed call
  (results `ok, ok`), and a cancelled command's container left running
  (the daemon still has it).
- CI: the sandbox-job step now pins four pass lines and "Ran 4 tests".
  Hosted CI push 49716793713 and pull_request 49716822204 on 70e0d36: all
  five jobs green; each sandbox job ran the 4 cases, none skipped. Landed
  on `claude/runtime-build` by fast-forward from 114482b.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## PTY create cut off by a hold, with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "PTY write refused after the hold;
  stale generation refused; ambiguous create stays blocking" Fixture-tested
  (patched Docker, Codex). In the fixture the daemon never makes anything,
  so "unverified" there stands for a container that might exist.
- New case in `tests/test_governed_surfaces.py` (runs in the sandbox job
  under `XENTECK_GOVERNED_BASH_DOCKER=1`, skipped elsewhere): the runtime's
  docker is a wrapper that runs the real `create`, records the container
  the daemon made, and withholds its id. A signed hold lands through the
  control CLI. Then:
  - `pty_rehearsal.qualify` raises `GovernanceHeld`; the runtime's only
    Docker calls were `image`, `create`, `ps`: it looked for its container
    by name and removed nothing whose id it had not verified;
  - the test's own Docker client inspects that container: `created`, never
    started, under the runtime's name;
  - the one blocking lease is the `terminal` lease, `unverified`; signed
    clearance is refused until the operator removes the container and the
    human key signs the review (the governance key's review is refused).
- Local evidence: Docker 29.10.1 on this cloud box, ordinary user, 5 of 5
  runs green (three of the whole file, two of the CI step replayed whole).
  Two scratch mutations of `src/xenteck/pty_rehearsal.py`, both reverted:
  removing by name a container whose id was never seen (calls become
  `image, create, rm, ps`) and settling the lease without an id while the
  daemon still lists the container (no blocking lease) each fail it; the
  second also fails the patched-Docker fixture.
- CI: the sandbox job's governed-surfaces step pins the new pass line.
  Not covered: a create that hangs inside the daemon itself; the other two
  PTY claims in that row (a write after the hold, a stale generation) stay
  fixture-tested.

## Held MCP transports with nothing patched (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "Held transports never start for
  `LocalPeer`, `HttpReadPeer`, `LocalReferences`" Fixture-tested: the
  existing case patches `stdio_client` and `streamable_http_client` and
  asserts they were not called, so it never shows that no real process or
  connection happened.
- New `tests/test_held_transports_real.py` (1 test) patches nothing:
  - each stdio peer runs a launcher (written into the test's private
    directory) that writes a marker file the moment its process starts and
    then serves exactly as `python -m xenteck.mcp_local`;
  - the HTTP peer points at a real loopback listener that records the
    first line of every request it accepts and answers 401;
  - the hold is triggered (governance key) and cleared (human key) through
    the separate `xenteck governance-control submit` process.
  While held: all five calls raise `GovernanceHeld`, a new peer cannot be
  selected, and after a 1 s wait there is no marker, no accepted
  connection, no launcher process in `/proc`, and no blocking lease. After
  clearance the peer selected before the hold is still refused (stdio and
  HTTP) and still starts nothing. Control: fresh peers start (markers
  `local-after`, `references-after`), read `synthetic read` from the real
  file, and the HTTP peer's request reaches the listener (`POST /mcp
  HTTP/1.1`, then fails on the 401 with an ordinary error); no process is
  left and no lease blocks (generation 2 after the clear).
- Local evidence: Python 3.12.3, ordinary user, umask 022, 13 of 13 runs
  green after one fix to the test's own expectation (it first expected
  generation 1 after the clear; the store advances to 2). Three scratch
  mutations of the runtime, each reverted, each fail it: the peers' hold
  check removed (`peer_operation` calls straight through: three peer
  processes started under the hold), the HTTP peer's own check removed
  (wrong error under the hold; the old peer reached the listener after
  clearance), and both HTTP checks removed (two `POST /mcp` reached the
  listener under the hold).
- Measured, not a change: with only `HttpReadPeer`'s own check removed,
  the hold still kept its socket closed, because the streamable HTTP
  client connects only when it sends its first request and that request
  (`approved_call`, `reference_request`) checks the hold first.
- CI: the governance step in the test job pins the pass line, "Ran 1 test"
  and OK. Hosted CI push 49726247250 and pull_request 49726263175 on
  d0e7027: all five jobs green; the case ran in the full suite (1,328
  tests) and its pinned step. Landed on `claude/runtime-build` by
  fast-forward from 978dbbd (rebased once onto the PTY create landing;
  the first push run, 49724839133 on 527589b, failed only because that
  runner's `apt-get update` got 403 from packages.microsoft.com in the
  speech step; its pull_request run 49724864705 passed all five).
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## Enrolled HTTP MCP server process under a hold (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "Enrolled HTTP MCP app refuses tool,
  resource and prompt requests during a hold" Fixture-tested: the app runs
  in the test's own process through an ASGI transport and `Workspace.read`
  is patched. The stdio server's equivalent was already Integration-tested;
  the HTTP server's was not.
- New `tests/test_mcp_http_server_hold.py` (1 test):
  - the real `python -m xenteck.mcp_http` server on a free loopback port,
    enrolled only through `XENTECK_GOVERNANCE_CONFIG` in its environment;
  - the client is an `HttpReadPeer` built with no enrollment (the test
    checks the variable is absent), over a real socket, so every refusal is
    the server's own;
  - Linux inotify (`IN_OPEN`) on the workspace records each file the server
    process opens;
  - hold (governance key) and clear (human key) through the control CLI.
  Before the hold the server answers a tool read, a resource read and a
  prompt (`synthetic page`; the prompt behind its fixed untrusted-reference
  banner) and opens `note.txt`. Held: all three are refused with an
  ordinary error that does not carry the file's text, inotify records no
  open, the server is still running, no lease blocks. After signed
  clearance the same server process answers all three and opens the file
  again; generation 2, nothing blocking.
- Local evidence: Python 3.12.3, ordinary user, umask 022, 11 of 11 runs of
  the final version green (one of them the CI step replayed whole). Two
  scratch mutations of `governed_surface.connector_handler`, each reverted,
  each fail it: ignoring the server's enrollment (all three served under
  the hold) and running the handler before the hold check (refused, but
  inotify saw `note.txt` opened three times).
- CI: pinned in the test job's governance step after the held-transport
  case (pass line, "Ran 1 test", OK). Hosted CI on 5db9218: push
  49729593356 and pull_request 49729598502, all five jobs green in each
  (named by the 06:06Z run, checked with the GitHub API).
- Also named the hosted CI runs that two labels still called "not yet
  run": d0e7027 (push 49726247250, pull_request 49726263175) and the
  04:06Z run's 978dbbd (push 49722535700, pull_request 49722556806; its
  sandbox jobs printed the PTY create pass line), each checked with the
  GitHub API and the job logs.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## PTY write after a hold and stale generation, with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "PTY write refused after the hold;
  stale generation refused; ambiguous create stays blocking" Fixture-tested
  (patched Docker; the write case used an `os.pipe`, not a PTY or a
  container). The ambiguous create got a real-Docker case on 978dbbd; this
  adds the other two, in the sandbox job (`XENTECK_GOVERNED_BASH_DOCKER=1`):
  - Write after the hold. A real attached two-turn Bash PTY container
    acknowledges its first field (`FIRST`). The test's hook on the PTY's
    writable notification, for the second field, runs the control CLI's
    trigger and returns only after it committed, so nothing else runs
    before the write's own hold check. `qualify` raises `GovernanceHeld`;
    there was no second writable wait; the runtime's Docker calls were
    `image, create, inspect, start, rm, ps, ps`. The runtime's docker is a
    wrapper (`RM_WITNESS`) that reads the daemon's state of the container
    0.5 s before passing `rm` on: `running`, so Bash never got its second
    field (it prints DONE and exits 0 at once when it does). A second
    Docker client then finds the container gone; no lease blocks; the
    governance key cannot clear, the human key can. Control after
    clearance, same wrapper: the two-turn session gets both fields and the
    daemon records `exited 0`.
  - Stale generation. After a hold and clearance through the control CLI
    (generation 2), `qualify` with generation 0, 1, `None` or `True` is
    refused and the wrapper logs no Docker call at all; the set of
    containers with the PTY label is unchanged; nothing blocks. Control:
    generation 2 runs all four fixture cases through the same wrapper (4
    creates, 4 witnessed removals) and leaves nothing behind.
- Local evidence: Docker 29.10.1 on this cloud box, ordinary user, umask
  022; the CI step replayed whole 4 of 4 (14 tests, 5 Docker cases); the
  write case alone 3 more times (witness `running 0` each time). Two
  scratch mutations of `src/xenteck/pty_rehearsal.py`, both reverted, each
  fail one case: the write's hold check replaced with `nullcontext()` (the
  daemon showed `exited 0`: Bash got the field after the hold) and
  `qualify`'s up-front generation check removed (four `image inspect`
  calls reached the daemon under stale or missing generations).
- Measured, not a change: with `qualify`'s up-front check removed, the
  lease check in `governed_surface.run` still stopped each stale call
  before `create`; the up-front check is what keeps a stale generation
  from reaching Docker at all.
- CI: the sandbox job's governed-surfaces step pins both pass lines.
  Hosted CI on e0b0913: push 49733058425 and pull_request 49733088874,
  all five jobs green in each; each sandbox job ran 14 tests in that step
  and printed both pass lines. Landed on `claude/runtime-build` by
  fast-forward from 5db9218.
- Also named the hosted CI runs that the 05:06Z run's labels for
  `tests/test_mcp_http_server_hold.py` still called "not yet run": push
  49729593356 and pull_request 49729598502 on 5db9218, all five jobs green
  in each, checked with the GitHub API.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed. PTY continuation under its reviewed
  generation stays fixture-tested (patched mailbox).

## PTY continuation with a real owner and real clients (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "PTY continuation admitted only under
  its reviewed generation" Fixture-tested: the case in
  `tests/test_hold_direct_paths.py` mocks `submit`, so no owner waits, no
  container runs and no mailbox is written.
- New case in `tests/test_governed_surfaces.py` (sandbox job,
  `XENTECK_GOVERNED_BASH_DOCKER=1`): an enrolled owner process
  (`python -m xenteck.pty_rehearsal --image ... --handoff-directory DIR
  --governance-config ... --governance-generation G`) pauses a real
  two-turn Bash PTY container at its running barrier and prints its
  readiness record; separate `--continue-turn` processes answer it. The
  processes are enrolled only through `--governance-config`.
  - Owner at generation 0: a continuation with no generation, with
    generation 1, or with generation 0 but no enrollment exits 2; no
    `continue.json` appears; the owner is still waiting and a second
    Docker client lists its container `running`. Generation 0 is taken;
    the owner exits 0 with `state_preserved` (the same Bash answered both
    fields), its container gone, no lease.
  - Second owner at generation 0, hold triggered through the control CLI:
    the owner exits 2 ("held"), its container is gone; continuations for
    generation 0 and 1 exit 2 and write nothing; no lease blocks; the human
    key clears (generation 2).
  - Third owner at generation 2: generation 0 is refused while its
    container keeps running; generation 2 is taken and the owner finishes.
- Local evidence: Docker 29.10.1 on this cloud box, ordinary user, umask
  022; the governed-surfaces CI step replayed whole 3 of 3 (15 tests; an
  earlier draft of the case, without its cleanup and last running check,
  passed 3 more runs alone). Two scratch mutations of
  `src/xenteck/pty_rehearsal.py`'s `main`, both reverted, each fail it: the
  admission around `submit` replaced with `nullcontext()` (a generation-1
  continuation was taken) and the check that an enrolled client names a
  generation removed (a continuation naming none was taken).
- Measured, not a change: a client with no enrollment and no generation is
  admitted by the current code (the fixture pins it as allowed). The case
  does not send one, since it would end the session. Whether an
  unenrolled client should be able to continue an enrolled owner is not
  decided here.
- CI: the sandbox job's governed-surfaces step pins the pass line. Hosted
  CI on ca86f22: push 49738662565 and pull_request 49738685710, all five
  jobs green in each; each sandbox job ran 15 tests in that step and
  printed the pass line. Landed on `claude/runtime-build` by fast-forward
  from 3f3fabc.

## A hold between two listing pages of a real peer process (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "Hold between two listing pages
  refuses the next request" Fixture-tested (mock session, Codex: the mock's
  first `list_tools` page sets the hold). `tests/test_held_listing_pages_real.py`
  adds a real-process version. The peer is a real stdio MCP server whose
  tool listing and resource listing each come in two pages, with the item
  the caller needs only on the second; it logs every request the moment it
  arrives. Hold store and control CLI are real. Two cases, each run for
  `LocalPeer.call` (tool listing) and `LocalReferences` discovery
  (resource listing):
  - Nothing patched: while serving the first page the peer itself submits
    a signed trigger through the control CLI and answers only after it
    committed. Either the caller's check before its next request or the
    background hold watcher in `governed_surface.run` may stop the call
    first; the case checks the end result.
  - Same turn: the test's own hook on `ClientSession.list_tools` and
    `list_resources` lets the real first page through, then commits the
    hold through the control CLI with a blocking call before returning.
    The event loop gets no turn between that commit and the caller's next
    line, so only the caller's own `check_connector()` before its next
    request can stop it (as in the fixture).
  - In every run: `GovernanceHeld`; the peer's log shows the first page
    (and, in the first case, the trigger's exit code 0) and nothing after
    it: no second page request, no tool call, no read; the peer process is
    gone from the process table; one `connector` lease is `unverified`;
    `clear` is refused until a signed human reconcile of that lease (the
    governance key's reconcile is refused). After clearance (generation 2,
    then 4) fresh peers fetch both pages and finish the call and the
    discovery.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  10 of 10 runs of the file (2 tests each). Two scratch mutations, both
  reverted: removing the check in `select_listed_tool`'s page loop
  (`src/xenteck/mcp_tool_review.py`) let a second `tools/list` reach the
  peer in the same-turn case 6 of 6 runs; removing the check in
  `_discover`'s page loop (`src/xenteck/mcp_reference.py`) let a second
  `resources/list` reach it 6 of 6. The nothing-patched case caught the
  same mutations only 5 of 14 and 4 of 6 runs: with the loop check gone,
  the watcher often cancels the call before the second request is sent.
  That is why the same-turn case exists.
- CI: the governance step runs the file after the held-transports test
  and pins both pass lines and "Ran 2 tests". Hosted CI on a501bfc: push
  49744811092 and pull_request 49744827031, all five jobs green in each;
  in each test job both pass lines printed twice (the full suite of 1,334
  tests and the pinned step), never skipped. Landed on
  `claude/runtime-build` by fast-forward from 2ebe2c1. Before that, the
  same two commits on ca86f22 (48d265e, `-r2`) were green too (push
  49742432637, pull_request 49742467971) but could not land after 2ebe2c1.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## Settling interrupted work with no hold, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "Interrupted tool with no hold settled
  by signed reconcile; governance key and unknown lease refused" and "64
  unverified leases exhaust capacity; signed reconciles restore it; `clear`
  refused with no hold" Fixture-tested: an in-process handler that never
  returns, and 64 leases opened and finished by calling the coordinator
  directly. `tests/test_no_hold_review_real.py` adds real-process versions.
  No hold is ever in effect; every review goes through the separate control
  CLI; the peers are a few lines of standard-library JSON-RPC so 64 can run
  at once on a small runner, each logging every message with its PID.
  - Engine timeout: a separate runner process runs the real engine,
    enrolled only through `XENTECK_GOVERNANCE_CONFIG`; its one tool asks a
    real peer that receives `tools/call` and never answers; the engine's
    1.5 s tool timeout interrupts it. The peer process is gone; one `tool`
    lease is `unverified`. The governance key's reconcile, a reconcile of an
    unknown lease and a `clear` are refused; the human key's reconcile is
    accepted at generation 0; nothing blocks; no notification; the peer saw
    no new process or call.
  - Capacity: one runner process starts 64 governed `LocalPeer` calls to 64
    real peers, waits until all 64 have logged `tools/call`, and cancels
    them. 64 `connector` leases `unverified`, every peer process gone. A
    fresh runner is refused with "governed work capacity exhausted" before
    its peer starts. The same three refusals. One human reconcile frees one
    place; the next runner's call starts, a reconcile of its running lease
    is refused, and it finishes with the peer's answer. 63 more human
    reconciles leave nothing blocking, generation 0, no notification.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  7 of 7 runs of the file (about 27 s each); the two CI blocks I changed
  replayed as written. Four scratch mutations, all reverted, each fail the
  case they target: a cancelled connector call settled as known
  (`governed_surface.run`), the engine's own tool timeout treated as the
  handler's failure (`engine._handle`), the 64-lease limit lifted, and
  reconcile accepted for a running lease (`governance.submit`).
- MEASURED GAP, NOT CHANGED (decision for Grandpa): a peer call that reached
  the peer and outlived the peer's OWN timeout is not treated as
  interrupted. `LocalPeer.call`'s `asyncio.timeout` raises inside the
  governed operation, so `governed_surface.run` counts it as raised by
  itself; a direct call settles its `connector` lease as finished (scratch
  run). In the seat, `seat_mcp` turns that `TimeoutError` into
  `SeatMcpError` (the tool timeout is the peer's plus a 5 s margin, so the
  peer's always fires first) and the engine settles the tool lease as the
  handler's own failure: the task completes and nothing waits for review.
  `docs/GOVERNANCE_HOLD.md` says a timeout is unknown and stays
  `unverified`. A new case in `tests/test_seat_mcp.py` pins today's
  behaviour with a real peer process so the gap stays visible; it must
  change with the code if the rule is enforced. Enforcing it would add one
  signature per peer timeout and touch what the hold promises, so I did not.
- CI: the governance step runs the new file after the recovery file and
  pins both pass lines, "Ran 2 tests" and OK; the seat-mcp block pins the
  measured line and "Ran 12 tests". Hosted CI on 3ba5842 (rebased onto
  4dcc1ba; the first push f7b232b is superseded): push 49751933349 and
  pull_request 49753510494, all five jobs green in each; in the push run's test
  job the new file ran 2 tests in its pinned step (29 s), the seat file 12,
  and the full suite 1,337. Landed on `claude/runtime-build` by
  fast-forward from 4dcc1ba.
- Tests, CI pins, labels and notes only. No runtime code; nothing about
  what the hold promises changed.

## Launcher configuration cannot be replaced, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md` labelled "Peer selection cannot cross
  enrollment; launcher configuration cannot be replaced" Fixture-tested
  (selection checked in process; one real command, `connectors`, checked
  for the refusal). `tests/test_launcher_config_real.py` runs each entry
  that takes `--governance-config` and reaches its selection as its own
  process under an enrolled launcher (`XENTECK_GOVERNANCE_CONFIG` names
  system A): `bash-job run`, `powershell-job run`, `connectors search`,
  `project-tests`, `pty_rehearsal --image`, `api`, `tui` and
  `xenteck start`.
  - Another enrolled system's configuration (B) given with
    `--governance-config`, and an empty inherited value with no option:
    every one exits 2 with "cannot replace or drop the launcher's hold
    configuration" and nothing on stdout. Nothing started: no lease row in
    either store, no ledger database, no call to the Docker stand-ins (one
    first on `PATH`, one passed with `--docker`), the workspace and the
    connector store byte-for-byte unchanged.
  - Control: with A held and the option naming A itself, each gets past
    the selection and reaches A: six print "execution is held or its grant
    predates a governance decision", the API server stops at its missing
    operator token (after its selection), and the cockpit creates its
    ledger and runs until the test stops it.
- Not covered: `pty_rehearsal --continue-turn` (a refused selection and a
  missing mailbox print the same generic message, so a process cannot
  tell them apart; the 06:06Z run's real-owner case covers its
  generation rules, not this) and `project-tests recipe run` (it hands its flags to
  `project-tests` in the same process). Peer selection across enrollment
  is about peer objects inside one process; it stays fixture-tested.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  6 of 6 runs. Two scratch mutations, both reverted: removing the replace
  check in `governed_surface.selected_gate` let all eight go on under A
  (four took leases in A; batch jobs, `project-tests` and the PTY
  rehearsal reached their backends; `connectors search` and
  `xenteck start` exited 0; the API server reached its token check; the
  cockpit ran), while an empty inherited value was still refused by the
  loader ("governance configuration must be absolute and canonical");
  and `xenteck start` selecting with `None` instead of its option queued
  a task with exit 0.
- CI: the governance step runs the file after the listing-pages test and
  pins its pass line and "Ran 1 test". Hosted CI on fdcf863: push
  49756796719 and pull_request 49756819400, all five jobs green in each
  (named by the 10:06Z run, checked with the API).
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## Row 10: seventh hosted-CI failure, same first-start hang (2026-12-16, Opus 5.5 hourly run)

- Push run 49753270603 on eab0538 (`opus/launcher-config-real`) failed
  only `test_committed_scoreboard_matches_a_fresh_run`, 1 of 1,335. Row 10
  read PARTIAL with "BrowserError: the browser did not answer within 15
  seconds of starting". Same signature as before: the scoreboard test ran
  about 25 s (08:30:19 to 08:30:44Z), and the five `SeatBrowserLive` tests
  that followed started Chrome and passed in about 1 s each. The other
  four jobs passed, and the new `tests/test_launcher_config_real.py`
  passed in the full suite and in its pinned step.
- Failures so far, each in a different run: 49573295813, 49599639542,
  49624673811, 49663165384, 49681941389, 49702694702, 49753270603. The
  stop stands; no row 10 fix is built until Shaun or the attended chat
  picks an option.

## Row 10: eighth hosted-CI failure, same first-start hang (2026-12-16, Opus 5.5 hourly run)

- Push run 49756818694 on 86e0c7b (`opus/no-hold-review-real-ci`, a
  docs-only commit) failed only `test_committed_scoreboard_matches_a_fresh_run`,
  1 of 1,337. Row 10 read PARTIAL with "BrowserError: the browser did not
  answer within 15 seconds of starting". Same signature: the scoreboard
  test ran about 22 s (08:51:35 to 08:51:57Z), and the five
  `SeatBrowserLive` tests that followed started Chrome and passed in about
  1 s each. The other four jobs passed. 86e0c7b was not landed; this
  commit is the same change rebased onto fdcf863.
- Failures so far, each in a different run: 49573295813, 49599639542,
  49624673811, 49663165384, 49681941389, 49702694702, 49753270603,
  49756818694. The stop stands; no row 10 fix is built until Shaun or the
  attended chat picks an option.

## A killed runner's unreviewed call fails closed, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s resume table labelled "Lost worker mid-call
  with no hold: unreviewed lease fails closed; a review of another call's
  lease releases only that call" Fixture-tested (two in-process tasks
  cancelled mid-call). `tests/test_lost_worker_fail_closed_real.py` adds a
  real-process version. No hold is ever in effect.
  - Two runner processes, each the real engine enrolled only through
    `XENTECK_GOVERNANCE_CONFIG`, each with its own ledger and one tool that
    asks a real standard-library peer, are SIGKILLed once their peer has
    logged `tools/call`. Each peer exits when its input closes.
  - The control CLI shows two `worker` and two `tool` leases `active`;
    `recover` marks all four `unverified`. The governance key's review of
    the second call's lease is refused; the human key's is accepted.
  - A fresh runner resuming the first task: FAILED with "unresolved tool
    operation; manual reconciliation required", no `tool_result`, and its
    lease still `unverified`. A fresh runner resuming the second: COMPLETE,
    `tool_result` `unknown` with the standard reason, the model told
    `unknown`. Each peer log shows one start and one call. Generation 0.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  7 of 7 runs (about 3.5 s each; the last one the CI block replayed as
  written). Two scratch mutations of
  `Engine._released`, both reverted, each fail it (the first task
  completed): an `unverified` lease treated as reviewed, and any lease
  record treated as reviewed.
- Left as it is: the two dead runners' `worker` leases and the first
  call's `tool` lease stay `unverified` at the end; nothing requires
  reviewing a worker lease to resume a task when no hold is in effect.
- CI: the governance step runs the file after the no-hold file and pins
  its pass line, "Ran 1 test" and OK. Hosted CI on 0e9eaf4: push
  49764676123 and pull_request 49764706771, all five jobs green in each
  (named by the 10:06Z run, checked with the API).

## Failures that end by themselves, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`, "Failures that end by themselves", labelled
  "70 ordinary tool failures leave no blocking lease" and "A tool or
  connector failure that crosses a hold stays `unverified`" Fixture-tested:
  in-process handlers that raise and a hold committed by the test's own
  coordinator. `tests/test_self_ended_failures_real.py` (4 tests) adds
  real-process versions. Separate runner processes, enrolled only through
  `XENTECK_GOVERNANCE_CONFIG`, ask real stdio peer processes (a few lines
  of standard-library JSON-RPC) that answer `tools/call` with `isError`;
  every hold and review goes through the separate control CLI.
  - 70 engine tool calls, one task each, each to a fresh peer process: all
    70 tasks complete with an error tool result, then a 71st call is
    answered. Nothing blocks, generation 0, no notification; 71 peer
    processes, each received its call, all gone.
  - 70 direct `LocalPeer` calls in one runner: each raises "MCP tool
    reported an error"; a 71st (fresh runner) is answered; same checks.
  - Connector crossing: the runner wraps the `stdio_client` that
    `xenteck.mcp_local` uses so that, after the real peer's error came
    back and its session and process closed, a signed trigger is
    submitted through the control CLI with a blocking call, before
    `LocalPeer.call` returns. The call ends by itself (its `ValueError`),
    the caller gets `GovernanceHeld`, and the `connector` lease is
    `unverified` at generation 1. `clear` and the governance key's
    reconcile are refused; the human key's reconcile and `clear` settle
    it (generation 2); review started nothing; a fresh call is answered.
  - Engine crossing: the tool handler commits the hold the same way right
    after `LocalPeer.call` raised, then raises. The engine raises
    `GovernanceHeld`; the task has `tool_started` and no `tool_result`;
    the `tool` lease is `unverified`; the same review and clearance
    checks; a fresh task completes.
- Why the same turn: the 08:06Z run's draft had the peer commit the hold
  while answering. The hold watcher then always cancels the call during
  the peer's shutdown, so the lease is `unverified` because the call was
  interrupted, and a scratch mutation of `finish()`'s hold-crossing check
  went undetected. Committing the hold after the session closed, with no
  `await` until the call returns, leaves `finish()` as the only check on
  the connector path.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  `PYTHONUNBUFFERED` unset: 7 of 7 runs of the file (about 13 s each);
  the CI block replayed as written; `tests/test_hold_direct_paths.py`
  still 17 of 17. Scratch mutations, each reverted:
  `HoldCoordinator.finish()` ignoring the generation change fails the
  connector crossing case only; the engine's `_handle` treating handler
  failures as unknown fails the 70 engine calls (capacity exhausted);
  `governed_surface.run` treating connector failures as unknown fails the
  70 direct calls. The engine crossing case has two checks: with the
  engine's `_cancellable` returning the handler's result before its hold
  check it still passes (then `finish()` makes the lease `unverified` and
  the engine raises "tool crossed the hold boundary"); with that and the
  `finish()` mutation together it fails.
- Not covered: the second row's terminal half ("terminal failure still
  does") stays fixture-tested; it needs a real terminal-lane failure with
  Docker. The connector half of that row was already Integration-tested
  with three real peer errors.
- CI: the governance step runs the file after the no-hold settlement file
  and pins its four pass lines, "Ran 4 tests" and OK. Hosted CI: on
  6cd1e90 the push run 49762184103 was all five green and the
  pull_request run 49762224836 failed only its sandbox job (the
  `docker ps` race below, not this file); on 6d89bcf (with that fix) push
  49763688881 and pull_request 49763701763 were all five green, the file's
  4 tests passing in the full suite (1,342 tests) and in the pinned step.
  Rebased onto e6c0085 (`opus/self-ended-failures-real-r2`, b79bb9d: push
  49768382264 all five green) and then onto 0e9eaf4
  (`opus/self-ended-failures-real-r3`) before landing; the test file and
  its CI pass lines are unchanged by the rebases (the CI block now follows
  the lost-worker block).
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## Sandbox Bash hold test: waiting for `docker ps` to list a started container (2026-12-16, Opus 5.5 hourly run)

- Seen: pull_request run 49762224836 on 6cd1e90 (`opus/self-ended-failures-real`;
  the diff touches no sandbox-job file) failed the sandbox job in
  `test_real_bash_stops_and_exact_container_is_absent_under_hold`
  (`tests/test_governed_surfaces.py`): after the job's first output line,
  `docker ps --filter label=org.xenteck.bash-job=v1` listed no running
  container (`0 != 1`). The push run's sandbox job on the same commit
  passed.
- Cause, measured: the daemon records a container's start in the view that
  `docker ps` reads only after the container's process has begun, so its
  first output can arrive before `ps` lists it running. On this cloud box
  (Docker 29.10.1), 1 of 150 reads taken right after a container's first
  output line listed nothing while `docker inspect` right after showed it
  `running`. The other `ps` checks in the tests use `--all`, which lists a
  created container too.
- Fix (test only): the case now polls `ps` for up to 5 s until the
  container is listed, then asserts exactly one, as before. No runtime
  code; the pass line and every later assertion are unchanged. Local, as
  an ordinary user in the docker group with the pinned image: 25 of 25
  runs of the case.
- The PTY continuation case filters `status=running` after the owner's
  readiness record; it has not failed, and is left as it is.

## A hold mid-call, then signed review and resume, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s resume table labelled "Hold mid-call; resume
  refused while held; signed review of that lease; clear; task completes
  with `unknown` and the call ran once" Fixture-tested (in-process).
  `tests/test_hold_midcall_resume_real.py` adds a real-process version;
  nothing is patched.
  - A runner process (the real engine, enrolled only through
    `XENTECK_GOVERNANCE_CONFIG`, one tool that asks a real standard-library
    stdio peer which logs `tools/call` and never answers) is mid-call when
    the separate control CLI commits the hold (governance key, generation
    0 to 1). The runner prints the hold's refusal and exits well inside
    15 s; the tool's and engine's limits are 120 s and the peer client's
    own timeout is 30 s, so only the hold can stop it that soon. The peer
    process leaves the process table.
  - The ledger's `tool_lease` event names the call's lease; it is the only
    blocking lease, `unverified`. The worker lease settled by itself. The
    task stays RUNNING with one `tool_started`, no result, no failure.
  - Fresh runners resuming while held, before and after the review, are
    refused ("execution is held or its grant predates a governance
    decision") and the peer log does not change. Clearance is refused
    while the lease is unreviewed; the governance key's review and a
    review of a lease the store never issued are refused; the human key's
    review is accepted; the governance key's clearance is refused, the
    human key's accepted (generation 2).
  - After clearance, runners carrying generation 0 or 1 are refused and
    start nothing. A runner carrying generation 2 completes the task: one
    `tool_result`, `unknown` with the standard reason, the model told
    exactly that; the peer log still shows one start, one `tools/call` and
    no later message. The lease reads `human_reconciled`.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask
  022, 11 of 11 runs (about 4.5 s each; the last one the CI block
  replayed as written), and once in the full suite of 1,340 tests, whose
  only failures were the three local-only `test_git_snapshot` cases
  recorded in docs/TEST_MATRIX.md on 2026-12-12. Four scratch mutations,
  all reverted, each fail it: the engine's in-call hold check removed from
  `Engine._cancellable` (the runner went on 29.7 s, until the peer's own
  timeout); resume no longer recording a reviewed started call as
  `unknown` (no `tool_result`); the worker lease taken under any
  generation (a generation-0 runner completed the task after clearance);
  `finish()` ignoring a hold that committed during the lease (no lease
  left to review).
- Not covered here: a real model in the seat (the laptop drill is the only
  real-model run); the hold landing before the tool lease is taken.
- CI: the governance step runs the file after the lost-worker file and
  pins its pass line, "Ran 1 test" and OK. Hosted CI on ac6da33 (rebased
  onto de3b2bf; ebe7473 is superseded, its push 49774810825 and
  pull_request 49774843845 were also all five green): push 49777147839
  and pull_request 49777170333, all five jobs green in each; in each test
  job the case ran ok in the full suite of 1,344 and in its pinned step.
  Landed on `claude/runtime-build` by fast-forward from de3b2bf.
- Also named in this commit, both checked with the API: fdcf863's runs for
  the launcher-configuration labels and 0e9eaf4's runs for the lost-worker
  labels, so no "not yet run" pointer is left for either.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## A native child under a hold mid-call, then signed review and resume, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s resume table labelled "Real native child and
  direct MCP peer cases now complete with `unknown` after signed review"
  Fixture-tested (in-process hold, a real child process). The section
  above gave the direct-peer half a real-process version; this adds the
  native child to the same file, `tests/test_hold_midcall_resume_real.py`,
  which now runs one drill for each tool.
  - The runner's one tool starts a real child process that logs its start
    with its PID, sleeps 8 s and would then log a late write. Like the
    in-process fixture's tool, it ends its child when it is cancelled and
    logs how the child ended. The runtime's part is cancelling the tool.
  - The control CLI commits the hold while the child sleeps. The runner
    prints the hold's refusal within 15 s; the child ended by SIGTERM
    (exit status -15), its PID left the process table, and its late write
    never landed (checked 2 s after it would have).
  - The rest is the direct-peer drill: only the tool lease the ledger
    names blocks, `unverified`; resumes while held, before and after the
    review, and after clearance under generations 0 and 1 are refused and
    start no child; clearance, the governance key's review and a review of
    an unknown lease are refused; a runner under generation 2 completes
    the task with one `tool_result`, `unknown`, the model told exactly
    that; the log never shows a second start.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  14 of 14 runs of the two-case file (about 16 s each; the last one the CI
  block replayed as written). The same four scratch mutations each fail
  both cases. With the engine's in-call hold check removed, the child ran
  its full 8 s and wrote its late line, and the runner reported "tool
  crossed the hold boundary" (from `finish()`) instead of being stopped.
- CI: the governance step's block for the file now pins both pass lines
  and "Ran 2 tests". Hosted CI: not yet run when this was written. Named
  later (11:06Z run, checked with the API): push 49781349590 and
  pull_request 49781382412 on d5a3356, both all five jobs green.
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## Terminal failures that end by themselves, with a real Docker daemon (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s "Connector failure after contact leaves no
  blocking lease; terminal failure still does" kept its terminal half
  fixture-tested (an in-process coroutine that raises).
  `tests/test_terminal_failure_real_docker.py` (3 tests) adds a real version
  with no hold. Each terminal action is the real operator command in its own
  process, enrolled only through `XENTECK_GOVERNANCE_CONFIG`; each failure is
  the container's own; the test's own Docker client checks the daemon.
  - `python -m xenteck.project_tests --stream --receipt-dir ...` runs a project
    test that ends its interpreter with status 3. The runner refuses the
    status ("container did not return an expected test exit status"), removes
    the container its receipt names and confirms it gone at the same endpoint;
    the terminal lease settles `finished`; nothing blocks, generation 0, no
    notification. Control first: a passing test exits 0 the same way.
  - `bash-job run --stream` runs a script that prints past its 32,768-byte
    output limit and then sleeps 50 s. The run fails within seconds; the
    container the test's client saw running is gone; the lease settles
    `finished`.
  - The project test failure again, with the runtime's docker a wrapper that
    refuses only `rm`: "could not verify container removal: <name>", the
    exited container (status 3) stays listed, the terminal lease is
    `unverified` and blocking with no hold. The operator removes the container
    (settles nothing by itself); `clear`, the governance key's review and an
    unknown lease's review are refused; the human key's review of that lease
    settles it (`human_reconciled`); the next run settles by itself.
- Correction to the 09:06Z run's scoping note in the room: a Bash script's own
  exit status is never a failure. `bash-job` passes `allowed_exits=range(256)`;
  every exit code is a known outcome. The output limit is the Bash failure used
  here.
- Local evidence: this cloud box, Docker 29.10.1, Python 3.12.3, ordinary user
  in the docker group, umask 022, `PYTHONUNBUFFERED` unset: 10 of 10 runs (about
  12 s each; the last one the CI step replayed as written). Without
  `XENTECK_GOVERNED_BASH_DOCKER=1` all 3 skip, so the test job's full suite
  only counts them as skipped. Scratch mutations, each reverted:
  `governed_surface.run` counting a self-ended terminal failure as known
  (unconfirmed case fails: lease `finished`), `project_tests` never calling
  `local_cleanup_confirmed` (project test case fails: `unverified`),
  `docker_batch` never calling it (Bash case fails: `unverified`), and
  `ProjectTests.cleanup` skipping its readback (unconfirmed case fails). Removing
  only `docker_batch`'s by-name readback changes nothing: its by-id readback
  still runs, and the real removal succeeds anyway.
- Not covered: the Bash batch path's unconfirmed half (its docker is fixed at
  `/usr/bin/docker`); a real removal failure (daemon error, lost socket), since
  the refusal comes from the wrapper.
- CI: a new sandbox-job step right after the seat shell hold step runs the file
  with `XENTECK_GOVERNED_BASH_DOCKER=1` and pins its three pass lines, "Ran 3
  tests" and OK. The project tests use the pinned Bash image
  (`bash_job.IMAGE`), which the sandbox job already pulls. Hosted CI: push
  49786440693 and pull_request 49786449566 on 5bc815a, both all five jobs
  green, each sandbox job printing the three pass lines; before the rebase
  onto d5a3356, push 49784047972 and pull_request 49784085249 on 838fc15,
  both all five jobs green (PR #43 closed as superseded).
- Test, CI pin, labels and notes only. No runtime code; nothing about what the
  hold promises changed.

## Row 10's start budget and the busy-store signer (2026-12-16, Opus 5.5 attended chat)

- Row 10's stop lifted by the attended chat: the first Chrome start in hosted
  CI sometimes passed 15 s and ate the page's time. The start now has its own
  30 s budget (`seat_browser.STARTUP_SECONDS`), the page keeps 40 s
  (`VISIT_SECONDS`). Watch several CI runs before calling row 10 reliable.
- `governance-control submit` retries a busy store for up to 5 s.
- Approved 2026-12-16 and queued for the hourly runs: wait-don't-fail,
  auto-recover, batch review (decision runtime_hold_changes_ruling_20261216).
- Queued after those: gVisor (`runsc`) as an optional shell runtime.

## gVisor seat runtime (2026-12-16, Opus 5.5 attended chat)

- Built on `opus/gvisor-runtime`: `--shell-runtime runsc`; hosted sandbox job
  installs gVisor and runs `tests/test_seat_gvisor.py`. Laptop check pending.

## A settled call whose result was lost, with real processes (2026-12-16, Opus 5.5 hourly run)

- `docs/GOVERNANCE_HOLD.md`'s resume table labelled "Call settled with a
  known outcome but its result lost: not released" Fixture-tested (an
  in-process engine whose ledger write of the result raises).
  `tests/test_lost_result_not_released_real.py` adds a real-process version.
  - A runner process (the real engine, enrolled only through
    `XENTECK_GOVERNANCE_CONFIG`, one tool backed by a real standard-library
    stdio peer that answers) is killed with SIGKILL by its own hook on
    `Engine._change` at the moment the engine goes to record the call's `ok`
    result. Just before the kill the hook reads the call's lease from the hold
    store: `finished`. No hold is ever in effect.
  - The peer answered one call and is gone. The task is RUNNING with one
    `tool_started` and no result or failure. Only the killed runner's worker
    lease blocks (`active`); the call's lease does not.
  - The human key's review of the call's lease is refused ("no matching
    unresolved lease"); the lease stays `finished`.
  - A fresh runner with no hook fails the task with "unresolved tool
    operation; manual reconciliation required", records no result, and the
    peer log does not change.
  - `recover` marks the worker lease `unverified`; the governance key's
    review is refused, the human key's accepted; nothing blocks, generation
    0, no notification.
  - Control first: the same runner without the hook completes a task with
    the peer's answer and leaves nothing blocking.
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  `PYTHONUNBUFFERED` unset: 11 of 11 runs (about 4 s each; the last one the
  CI block replayed as written). Three scratch
  mutations, each reverted, fail it: `Engine._released` treating `finished`
  as released, treating any lease record as released (both: the task
  completed), and `reconcile` accepting a `finished` lease (the review was
  accepted).
- Not covered: a crash that lands at that point by itself; the kill comes
  from the runner's own hook.
- Plan v6 item 2 ("Wait, don't fail") keeps this case FAILED by its own
  words; this test is a guard for that.
- CI: the governance step runs the file after the hold mid-call file and pins
  its pass line, "Ran 1 test" and OK. Hosted CI: push 49791329536 on 3acce8b,
  all five jobs green (named by the 12:06Z run, which folded these two
  commits unchanged into its wait-for-review branch).
- Test, CI pin, labels and notes only. No runtime code; nothing about what
  the hold promises changed.

## A resume before the review waits instead of failing (2026-12-16, Opus 5.5 hourly run)

- Ruling: decision `runtime_hold_changes_ruling_20261216`, "Wait, don't fail"
  ("A task resumed before you sign waits for your review instead of failing
  for good."). Plan v6 item 2. Closes the open item in "Row 14: resume after
  signed review" above (resume before the review failed the task).
- Implemented (`src/xenteck/engine.py`): on resume, a started call with no
  result whose own tool lease the hold store records as `active`,
  `stop_requested` or `unverified` leaves the task in its state with turns
  unchanged and returns; neither the model nor the tool runs. The first such
  run records `tool_awaiting_review` (name, operation, lease, generation, the
  status it saw); later runs for the same lease record nothing.
  `awaiting_review(row, events)` reads the open record; `status` (CLI and
  API) shows it as `awaiting_review`. After the signed human review the next
  resume continues with `unknown`, as before.
- Still FAILED, as before: no lease record, no coordinator, a lease the
  store never issued, a lease settled with a known outcome whose result was
  lost.
- Queue (`worker.py`, `state.py`): such a job is settled `WAITING_OPERATOR`
  instead of crashing the worker with "unexpected task state after queue
  execution"; the claim skips a `RUNNING` task whose wait record has no
  `tool_result` after it, because the queue cannot see the review. The
  operator resumes after signing; the queue then settles the job.
- Fixture-tested (`tests/test_governance.py`, 16 tests): the unverified
  wait, an `active` lease with a live owner, no lease record (FAILED),
  known outcome with lost result (FAILED, no wait record), and the queue.
- Integration-tested locally (`tests/test_lost_worker_fail_closed_real.py`,
  rewritten): real runner processes SIGKILLed mid-call to real stdio peers,
  no hold; a resume before recovery waits (`active`) and starts no peer;
  after `recover` and the second call's review the first still waits while
  the second completes; after its own review the first completes; each peer
  saw one call. File name kept so earlier CI runs and notes still point at
  it.
- Scratch mutations, each reverted, each failing at least one case: the old
  fail-closed resume; recording the wait on every run; a known-outcome lease
  treated as waitable; an `unverified` lease released without review; the
  worker's mapping removed (worker raises); the claim's exclusion removed
  (job claimed again).
- The 11:06Z run's prepared real-process guard for the known-outcome case
  (`tests/test_lost_result_not_released_real.py`, its two commits from
  `opus/lost-result-real` 3acce8b) is folded into this branch unchanged and
  passes against this change; letting a `finished` lease wait fails it.
  `Engine._released` is now `Engine._review_status`; notes above that name
  `_released` mean the check before this change.
- Docs: GOVERNANCE_HOLD.md (new section and table), SECURITY.md, DECISIONS.md
  (with the ruling's words), TEST_MATRIX.md, QUEUE.md. CI: the governance
  step pins the new pass lines. Hosted CI: push 49800732878 and pull_request 49800750949 on 72b43ec, all five jobs green in each (landed 2026-12-16
  13:13Z); before the rebase onto 8161cd7, push 49796218947 and pull_request
  49796659872 on 08ec443 were also all five green.

## Startup recovery in governed processes (2026-12-16, Opus 5.5 hourly run)

- Ruling: decision `runtime_hold_changes_ruling_20261216`, "Auto-recover"
  ("On startup with the hold on, the runtime marks crashed runners' work for
  your review by itself. It releases nothing; you still sign."). Plan v6
  item 3.
- Implemented: `governance_control.recover_at_start()` (runs `recover()`;
  a store that predates owner identity returns `{"recovery":
  "unavailable", ...}`; a busy store is waited out with the same
  `_patiently` the signed submit uses, 5 s) and `governed_surface.recover_on_start()`
  (one stderr line `{"governance_recovery": ...}` when a lease was still
  recorded as running, else quiet). Called once, before work, by governed
  `xenteck resume`, `worker-once`, `worker-run`, `start` (not
  `--queue-only`) and the API server's `main()` before it listens.
  `HoldCoordinator.owner_identity` exposes whether the store records owners.
- Not covered on purpose: the cockpit (TUI), `governance-control`, and the
  16 standalone operator commands (hold changes to those were not approved).
- Integration-tested locally (`tests/test_auto_recover_real.py`, 5 tests,
  real runner, peer, CLI and API server processes, ordinary user, umask
  022): CLI resume after a SIGKILLed runner (dead leases `unverified`, a live
  runner's untouched, nothing released, generation 0, then the item 2 wait
  with status `unverified`); worker-once and the API server; during a hold
  (marked, then refused; hold and generation kept; `clear` refused); a store
  that predates owner identity (reported, not fatal); a busy store waited out
  in-process (an exclusive SQLite lock held 1.5 s).
- Scratch mutations, each reverted, each failing a case: the CLI hook
  removed; the API hook removed; a legacy store made fatal; owner absence
  claimed for a live owner.
- Docs: GOVERNANCE_HOLD.md (new section and table), DECISIONS.md and
  SECURITY.md with the ruling's words, TEST_MATRIX.md. CI: the governance
  step runs the file and pins its five pass lines, "Ran 5 tests" and OK.
  Hosted CI: push 49805263702 and pull_request 49805308012 on d71db9a, all five jobs green in each (landed 2026-12-16 13:40Z).

## The queue's wait for review, with real processes (2026-12-16, Opus 5.5 hourly run)

- GOVERNANCE_HOLD.md's queue row under "A resume before the review waits"
  was Fixture-tested (in-process `worker.once`). `tests/test_queue_wait_real.py`
  adds a real version: the runner that started the call is its own process,
  SIGKILLed while a real stdio peer holds the call, and every queue step is
  a separate governed `xenteck worker-once` process, so it also shows the
  startup recovery (item 3) and the wait (item 2) working together.
  - First worker: recovers the dead runner's worker and tool leases
    (`unverified`), claims the job, leaves the task `RUNNING` with one wait
    record and the job `WAITING_OPERATOR`.
  - Next workers, before and after the human review: `{"job": null}`, no
    recovery line, no second wait record.
  - A fresh runner (the operator's resume) completes the task with
    `unknown`; the next worker settles the job `DONE`. The peer saw one
    process and one call; generation 0.
- Local: Linux, ordinary user, umask 022, `PYTHONUNBUFFERED` unset. Two
  scratch mutations each fail it: the claim's exclusion removed, the
  worker's mapping removed.
- Imports the peer and runner scripts from `tests/test_auto_recover_real.py`.
- CI: the governance step runs it after the auto-recover block and pins its
  pass line, "Ran 1 test" and OK. Hosted CI: push 49810378306 and pull_request
  49810421251 on 3f23866, both all five jobs green.
- Test, CI pin, labels and notes only; no runtime code.

## Batch review: one signature for a named list of leases (2026-12-16, Opus 5.5 hourly run, 13:06Z)

- Plan v6 item 4, approved in decision runtime_hold_changes_ruling_20261216
  ("Batch review": "One signature reviews a named list of stuck calls at once,
  instead of one signature per call").
- Implemented: `HoldCoordinator.submit` accepts a `reconcile` whose detail is
  up to `REVIEW_LIMIT` (64) `lease_id:evidence_sha256` entries joined by
  commas; a lease named twice is refused; every named lease must be
  `unverified` or the transaction rolls back and nothing is reviewed. Human
  key, 120 s expiry and one-use id unchanged; a single review is a list of
  one. `governance-control submit` reads envelopes up to 8,192 bytes (was
  2,048).
- Fixture-tested: all or nothing (governance key, running, settled, unknown,
  already reviewed and duplicate leases each change nothing and use up no
  command id); 64 accepted, 65 and malformed lists refused; under a hold the
  review keeps the generation and `clear` follows; two tasks stopped mid-call
  by a hold released by one review, each completing with `unknown`.
- Integration-tested (real runner and control CLI processes): a runner
  holding 64 leases killed with SIGKILL, `recover`, refusals through
  `governance-control submit` that change nothing, then one human envelope
  (over 2,048 bytes) naming all 64 accepted at generation 0; the same under a
  hold with clearance after. Hosted CI: push 49805693365 and pull_request
  49805729343 on c4e3633 (before the rebase onto d71db9a), both all five jobs
  green; the real two-task test's push 49806343722 on 1df67dd, all five green.
  Both files again in push 49811172024 and pull_request 49811185152 on faf2bfc
  (rebased onto d71db9a), all five green; d71db9a's and then 3f23866's
  landings each forced a rebase (-r3, -r4).
- Local evidence: this cloud box, Python 3.12.3, ordinary user, umask 022,
  `PYTHONUNBUFFERED` unset: the file 8 of 8 runs plus the CI block replayed as
  written; test_governance, test_governance_recovery,
  test_governance_submit_retry, test_no_hold_review_real,
  test_hold_direct_paths, test_lost_worker_fail_closed_real,
  test_hold_midcall_resume_real and test_self_ended_failures_real all OK.
  Scratch mutations, each reverted, fail the file: skipping a non-matching
  lease instead of refusing the list, reviewing only the first lease of the
  list, the envelope limit back at 2,048, the list bound raised past 64.
- Docs: GOVERNANCE_HOLD.md (control protocol bullet, recovery paragraph, new
  section with table), SECURITY.md, DECISIONS.md (ruling words), TEST_MATRIX.md.
- Items 2 (wait, don't fail; 72b43ec) and 3 (auto-recover; d71db9a) landed
  while this was built; this branch was rebased onto each in turn. No signer tool exists in the repo: an
  independent signer builds the envelope, as before.
- Added after the first push: `tests/test_batch_review_resume_real.py`
  (1 test) gives the two-task case real processes: two runner processes
  stopped mid-call to real peers by a hold through the control CLI, refused
  lists change nothing, one human envelope reviews both leases, and after
  clearance fresh runners complete both tasks with `unknown`; each peer saw
  one call. Local 8 of 8 as an ordinary user; reviewing only the first lease
  of a list, and applying part of a list, each fail it. It reuses the peer
  and runner of `tests/test_hold_midcall_resume_real.py` by import. CI block
  right after the batch review block.

## A started call with no lease record, with real processes (2026-12-16, Opus 5.5 hourly run)

- Plan v6 items 1, 2, 3 and 5 were done, item 4 (batch review) was the
  13:06Z run's claim and item 6 waits on Grandpa, so under the run's
  fallback this turns a fixture-tested hold row into a real-process test.
  Test, CI pin and notes only: no runtime code, nothing about what the hold
  promises.
- Integration-tested locally (`tests/test_no_lease_record_real.py`, 1 test,
  Linux, ordinary user, umask 022, 7 of 7 runs, the last the CI block
  replayed as written): a runner process with no hold enrolled is SIGKILLed
  mid-call to a real stdio peer (`tool_started`, no `tool_lease`, nothing in
  the hold store, ledger unbound). After enrollment a governed CLI `resume`
  binds the ledger, prints no recovery line, fails the task with
  "unresolved tool operation; manual reconciliation required", records no
  wait, starts no peer and leaves nothing blocking at generation 0. An
  unenrolled `resume` exits 2 ("runtime must supply its enrolled hold
  coordinator") with the task unchanged, and an unenrolled runner of a new
  task is refused before its peer starts. Control in the same ledger: an
  enrolled runner killed the same way leaves its task waiting for review of
  its own lease (marked `unverified` by the resume's startup recovery).
- Scratch mutations, each reverted, each failing it: a missing lease record
  released with `unknown`; the ledger's enrollment not enforced on an
  unenrolled runtime; the start not naming its tool lease.
- Docs: one row each in GOVERNANCE_HOLD.md and TEST_MATRIX.md under the
  no-lease-record fixture rows; a bullet under the "Wait, don't fail" entry
  in DECISIONS.md. CI: the governance step runs the file right after the
  lost-result block and pins its pass line, "Ran 1 test" and OK.
- Hosted CI on c1813b0 (the same files before the rebase onto 1abf164):
  push 49817084112 all five jobs green, the test ok in the full suite and
  the pinned step; pull_request 49817134358 failed only in
  `test_hold_direct_paths` `test_no_write_lands_after_the_hold_commits_across_processes`
  (writer 3 fenced while taking its lease: exit 3, "governance store is
  unavailable; execution fenced"; the slow-disk cause recorded 2026-12-15
  under "Hold race test"), with this test ok in that full suite.
  rerun-failed-jobs is refused from here (403), so that commit did not land.
  Local: 10 of 10 runs as an ordinary user (three on the trees rebased
  onto 3f23866 and 1abf164, two of them the CI block replayed as written).
- Local note: a copy made with `git archive | tar -x` gets mode 0664 files
  (git's default tar.umask), and `test_extensions` then refuses its
  group-writable manifest; use `git -c tar.umask=0022 archive`. The local
  full suite (1,363 tests, on such a copy) had the 3 known
  `test_git_snapshot` local failures and that `test_extensions` error;
  `test_extensions` alone passed after `chmod -R g-w`.

## The signed submit's busy-store window, with real processes (2026-12-16, Opus 5.5 hourly run)

- Fallback item (plan v6 items 1-5 done, item 6 waits on Grandpa): GOVERNANCE_HOLD.md's
  "Only a busy store is retried, and only for its window" was Fixture-tested
  (stand-in gate, fake clock). Test, CI pin and notes only; no runtime code.
- Integration-tested locally (`tests/test_submit_window_real.py`, 2 tests,
  Linux, ordinary user, umask 022, 5 of 5 runs of this version, the last
  the CI block replayed as written): a separate Python process holds an
  exclusive SQLite lock on the real store, and the real control CLI sends
  real signed envelopes. Held 12 s: a signed trigger and a trigger signed
  with the human key, sent together, are each refused "governance store is
  unavailable; execution fenced" (exit 2) after at least 5 s and before the
  lock frees; nothing applied (generation 0, no cause, no notification); the
  same trigger bytes then land (generation 1). Held 2 s: a wrong signature
  and a replay each wait until the store frees and are then refused at once
  with their own message, under 2.5 s after the release.
- Scratch mutations, each reverted, each failing it: every refusal treated
  as busy (a wrong signature ended 5.1 s after the release); no deadline
  (the trigger outwaited the lock and landed); opening the store not waited
  (given up after 0.4 s; a wrong signature reported as "store unavailable").
- Measured: while the store stays busy past the window, a wrongly signed
  command is refused as "store unavailable", not as a signature refusal: the
  CLI opens the store before it checks anything. Recorded, not changed.
- Docs: one row each in GOVERNANCE_HOLD.md and TEST_MATRIX.md under the
  busy-store rows; a DECISIONS.md entry for the busy-store retry (it had
  none) with the words it was decided under. CI: the governance step runs
  the file right after the submit-retry block and pins both pass lines,
  "Ran 2 tests" and OK. Hosted CI: push 49827974788 and pull_request
  49827995211 on 9252443, both all five jobs green.

## A started call whose lease owner is still alive, with real processes (2026-12-16, Opus 5.5 hourly run, 15:06Z)

- Plan v6 items 1 to 5 were done and item 6 waits on Grandpa, so under the
  run's fallback this turns a fixture-tested hold row into a real-process
  test: GOVERNANCE_HOLD.md's "A tool lease left `active` with an owner that
  is still alive". Test, CI pin and notes only: no runtime code, nothing
  about what the hold promises.
- Integration-tested locally (`tests/test_live_owner_wait_real.py`, 1 test,
  Linux, ordinary user, umask 022, `PYTHONUNBUFFERED` unset, Python 3.12.3,
  8 of 8 runs, the last one the CI block replayed as written): a runner process (the real engine, enrolled only through
  `XENTECK_GOVERNANCE_CONFIG`) is mid-call to a real stdio peer when a
  separate process takes an exclusive SQLite lock on the hold store and
  keeps it until the runner's run has ended. The call is fenced
  ("governance store is unavailable; execution fenced"), the peer ends, and
  both leases stay `active` under the runner's own PID; the runner stays
  alive. Two governed CLI `resume` processes refuse to recover them at
  startup ("owner process is still running") and leave the task waiting
  (one wait record, status `active`), no peer starts; the control CLI's
  `recover` and the human key's review are refused. After the runner exits,
  the next resume's startup recovery marks both `unverified` (owner
  `absent`) and the task still waits with no second record; the governance
  key's envelope naming both is refused, one human envelope naming both is
  accepted, and a fresh runner completes the task with `unknown`. One peer
  process, one call, nothing blocking, generation 0, no notification.
- Scratch mutations, each reverted, each failing it: `active` dropped from
  the reviewable statuses (the resume failed the task); a live owner counted
  as absent (startup recovery marked both leases while it lived); review
  accepted for an `active` lease; the wait recorded on every resume.
- Docs: one row each in GOVERNANCE_HOLD.md and TEST_MATRIX.md under the
  live-owner fixture rows; a bullet under the "Wait, don't fail" entry in
  DECISIONS.md. CI: the governance step runs the file right after the
  queue-wait block and pins its pass line, "Ran 1 test" and OK.
- Hosted CI on 0d7cbb3 (the same files before the rebase onto 9252443, the
  14:06Z run's busy-store window landing): push 49829839782 and
  pull_request 49829902607, both all five jobs green, the case ok in the
  full suite and in its pinned governance step. The rebase conflicted only
  at the ends of state/TASKS.md and state/HANDOFF.md (append-only).
- Local full suite on 0d7cbb3 (1,372 tests, ordinary user): the 3 known
  `test_git_snapshot` local failures and `test_seat_acceptance`
  `RowTenFailureNote.test_a_browser_that_stops_is_named_by_its_own_sentence`
  (got "ConnectionResetError: Connection lost" where it expects the
  BrowserError sentence), the load-dependent failure the 15:03Z audit
  entry reported; this test ok in that suite.

## Startup recovery meeting a busy store, with real processes only (2026-12-16, Opus 5.5 hourly run, 15:06Z)

- Same fallback as above (plan v6 items 1 to 5 done, item 6 waits on
  Grandpa): GOVERNANCE_HOLD.md's "A busy store at the moment of recovery"
  was Fixture-tested (an in-process call of `recover_at_start` while a
  thread held an exclusive lock). Test, CI pin and notes only: no runtime
  code, nothing about what the hold promises.
- Integration-tested locally (`tests/test_startup_recovery_busy_real.py`,
  3 tests, Linux, ordinary user, umask 022, `PYTHONUNBUFFERED` unset,
  Python 3.12.3, 6 of 6 runs, the last one the CI block replayed as
  written): a runner process SIGKILLed mid-call to a real stdio peer leaves
  two `active` leases with a dead owner; a separate process locks the hold
  store; a governed `xenteck worker-once` process starts. With the write
  lock (`BEGIN IMMEDIATE`, readers still served) the worker opens the store
  and its recovery retries (seen as the store open in its descriptor table
  across 0.6 s; nothing recovered meanwhile); after the lock is let go it
  marks both leases `unverified` and ends after the release. Held past the
  5 s window, the worker exits 2 ("governance store is unavailable;
  execution fenced") after at least 5 s, before the lock frees, with no
  recovery line, nothing recovered, its queued job unclaimed. Control: an
  exclusive lock at startup stops it in under 5 s, before recovery.
- Scratch mutations, each reverted, each failing it: recovery without the
  busy-store retry; the retry with no end to its window; a recovery failure
  swallowed by the CLI hook (the worker exited 0 with `GOVERNANCE_HELD`);
  opening the store waiting 6 s.
- Not covered: an exclusive lock that lands after the store is opened and
  before recovery (the fixture row's case); from outside the process only
  the write lock reaches recovery without a hook.
- Docs: one row each in GOVERNANCE_HOLD.md and TEST_MATRIX.md under the
  busy-store fixture rows; a bullet under the "Governed processes run
  recovery by themselves at startup" entry in DECISIONS.md. CI: the
  governance step runs the file right after the live-owner block and pins
  its three pass lines, "Ran 3 tests" and OK.
- Hosted CI: push 49841309334 and pull_request 49841354059 on 190217e, both
  all five jobs green.

## A batch review naming a running lease, with real processes (2026-12-16, Opus 5.5 hourly run)

- Fallback item: the batch review row "a list naming a lease that is
  running ... changes nothing and uses up no command id; the accepted list
  is one-use" was Fixture-tested (the running lease begun by the test
  itself). The real batch rows did not cover a running lease or the bytes
  surviving a refusal. Test, CI pin and notes only; no runtime code.
- Integration-tested locally (`tests/test_batch_review_running_real.py`,
  1 test, Linux, ordinary user, umask 022): runner A SIGKILLed mid-call to a
  real peer and recovered (`unverified`); runner B alive mid-call, paused
  with SIGSTOP while the control CLI writes (`active`, recovery refuses it;
  why paused: the section "A control command can fence a live runner on a
  slow disk" below). One human envelope naming both tool
  leases is refused by `governance-control submit` ("no matching unresolved
  lease: <B's lease>; nothing in the list was reviewed"), every lease keeps
  its status and no command is recorded. After B is killed and recovered,
  the same signed file is accepted at generation 0 and reviews both; its
  replay is refused. A second envelope reviews both worker leases; nothing
  blocks, no notification; each peer saw one call.
- Scratch mutations, each reverted, each failing it: a list applied in
  part; a running lease made reviewable; a live owner treated as gone.
- Docs: one row each at the end of the batch review tables in
  GOVERNANCE_HOLD.md and TEST_MATRIX.md; a bullet under the "Batch review"
  entry in DECISIONS.md. CI: the governance step runs the file right after
  the batch-review-resume block and pins its pass line, "Ran 1 test" and
  OK. Hosted CI: push 49847209598 and pull_request 49847250867 on fc03036,
  both all five jobs green.

## Row 10: ninth hosted-CI failure, the first with the 30 s start budget (2026-12-16, Opus 5.5 hourly run)

- Pull_request run 49834004164 on a87bdaf (`opus/batch-running-real`, a
  test-only commit) failed only `test_committed_scoreboard_matches_a_fresh_run`,
  1 of 1,374. Row 10 read PARTIAL with "BrowserError: the browser did not
  answer within 30 seconds of starting". Same signature as the first eight:
  the scoreboard test ran about 56 s (15:38:20 to 15:39:16Z), and the five
  `SeatBrowserLive` tests right after it started Chrome and passed in about
  1 s each. So the first start in that job hangs rather than runs slow; the
  30 s budget (8161cd7) did not cover it.
- Failures so far, each in a different run: 49573295813, 49599639542,
  49624673811, 49663165384, 49681941389, 49702694702, 49753270603,
  49756818694 (15 s budget), 49834004164 (30 s budget). Nothing built for
  row 10 here; it is the attended chat's item.

## The batch resume test met a busy hold store in CI (2026-12-16, Opus 5.5 hourly run)

- Push run 49833985457 on a87bdaf failed only
  `tests/test_batch_review_resume_real.py` (line 141): a runner reported
  "governance store is unavailable; execution fenced" where the test expects
  the hold message. Every hold-store transaction waits 0.25 s for a locked
  SQLite file; on a slow CI disk a runner's hold check can meet the control
  CLI's commit. Same family as `test_hold_direct_paths`' writer race
  (2026-12-15). Not changed here. `tests/test_batch_review_running_real.py`
  passed in both of a87bdaf's test jobs; a87bdaf was not landed.

## A control command can fence a live runner on a slow disk (2026-12-16, Opus 5.5 hourly run)

- Found: push run 49840439005 on a2f32dc failed only
  `tests/test_batch_review_running_real.py` (first version, runner B left
  running): the list naming B's running lease was ACCEPTED. B's tool lease
  was no longer `active` at the submit, though `recover` had just refused
  it as a live owner's.
- Cause, reproduced locally (ordinary user; the control CLI run under
  strace with fsync and fdatasync delayed 300 ms): 4 of 4 runs failed. B
  exited 1 with "governance store is unavailable; execution fenced", raised
  from its own hold-store transaction while the control CLI's write
  (`recover`, or the refused `submit`) held the lock. Every hold-store
  transaction waits only 0.25 s for a locked SQLite file; a slow commit by
  any other process fences a live runner's check, so its call ends
  `unverified` and needs signed review although nothing was held. Same
  root as `test_hold_direct_paths`' writer race (2026-12-15) and the batch
  resume test's miss above.
- What that means outside tests: on a slow disk, an operator's
  `governance-control recover` or a signed review can interrupt live
  governed work. It fails closed (nothing runs unreviewed), but it costs a
  review per interrupted call. Changing the 0.25 s wait or the journal mode
  is a change to the hold store; not made here (the 2026-12-15 note left it
  for Shaun or the attended chat).
- The test now pauses B with SIGSTOP while the control CLI writes: B stays
  alive (its owner identity unchanged, its lease `active`), and the store's
  refusal is what is measured. The paused version passed 7 of 7 runs
  locally (the last its CI block replayed) and 4 of 4 with the 300 ms delay;
  the three mutations still fail it.

## Row 10: a browser start that stays silent is started once more (2026-12-16, Opus 5.5 hourly run, 16:06Z)

- Plan v6 item 1 was not done: it ends "Then CI must pass row 10 in several
  runs in a row", and row 10 failed a ninth time with the 30 s start budget
  (pull_request run 49834004164 on a87bdaf: "the browser did not answer
  within 30 seconds of starting"). Chat-Opie's claim on item 1 had lapsed
  and no branch of its touched row 10 after 8161cd7, so this run took it.
- Evidence from that job's log: row 10's start began right after
  15:38:40.9Z and was cut off at 30 s; the next browser start (the first
  `SeatBrowserLive` test, 15:39:18.2Z) took about 23 s to its first page
  request; later starts about 1 s. In four green runs (49834592670,
  49834560413, 49833223406, 49829902607) that first `SeatBrowserLive` test
  took about 0.4 s. Not a fixed hang: slow first starts on that runner,
  faster each time. The cause of the slowness is not measured.
- Implemented (`src/xenteck/seat_browser.py`): `STARTS = (30, 30)`. A start
  that stays silent and running for its whole budget (no exit, no known
  cause) is stopped, its profile removed, and the browser started once more
  with a new profile and its own 30 s. A second silent start fails with the
  named sentence plus "(second start; the first stayed silent for 30
  seconds and was stopped)". A browser that exits while starting is never
  started again. A page read after a second start carries `restarted`; the
  row 10 probe prints it to stderr ("Row 10: ...; the second start read the
  page"), so a CI log shows when it was used; the scoreboard text is
  unchanged. Tool bound 105 s; the scoreboard's per-row cap 90 s -> 120 s.
- Implemented: `_Pipe.call` turns a write to a closed pipe into
  `BrowserError("the browser stopped")` (and marks the reader's failure of
  that future as seen), and fails a call at once when the reader already
  ended. That fixes `RowTenFailureNote`'s load-dependent miss: a raw
  "ConnectionResetError: Connection lost" in 3 of 200 local starts of
  false(1) before, 0 of 200 after.
- Integration-tested locally (Linux, ordinary user, umask 022,
  `PYTHONUNBUFFERED` unset, Python 3.12.3, Chrome for Testing 158):
  `tests/test_seat_browser.py` 14 tests (4 new: silent once then the real
  Chrome reads the page; silent twice, named, two starts, both stopped,
  both profiles gone; exits while starting, one start; pipe closed before
  the first command, order forced, exit status named) and
  `tests/test_seat_acceptance.py` `SilentFirstStartOfRowTen` (row 10 passes
  through the real engine with the hold enrolled when the first start stays
  silent). The CI browser block replayed as written passed. Four scratch
  mutations each fail them (no second start; the same profile reused;
  the raw connection error; a second start after an exit too).
- CI: the browser step pins the new pass line and "Ran 14 tests", and runs
  `SilentFirstStartOfRowTen` alone with its pass line pinned.
- NOT yet shown: that hosted CI's slow first starts are rescued by the
  second start. That needs a CI run where the first start stays silent; look
  for "Row 10: the browser's first start stayed silent" in the test job's
  log. Keep counting row 10 failures; if one comes with "(second start; ...)",
  the second start was not enough either. Hosted CI on this branch: not yet
  run when this was written.
- Hosted CI on c1c5105 (the same change before the rebase onto 190217e):
  push 49844596171 and pull_request 49844639795, both all five jobs green;
  each test job ran the 14 browser tests and the new row 10 case in the full
  suite and in the pinned browser step, scoreboard 16 of 16. No "Row 10: the
  browser's first start stayed silent" line in either: the first start was
  quick on both runners, so the second start was not used there.
- In those runs the new row 10 case ran BEFORE the scoreboard (unittest runs
  a module's classes in name order: `RowTen...` < `Scoreboard`) and took
  about 11 s as the job's first real browser start, so it, not row 10, met
  the cold runner. Renamed `SilentFirstStartOfRowTen` so it runs after
  `Scoreboard`: row 10 stays the first real browser start of a test job and
  meets a cold runner with both of its starts.
- Rebased onto 190217e as 598c331 (PR #63): its push run 49847995430 failed
  only in the postgres job, `test_tui_history`
  `PostgresCockpitHistory.test_workspace_replacement_and_bad_filter_clear_old_results`
  (a cockpit refresh timer fired while the screen was gone: "No nodes match
  '#feedback'", after "Audit workspace changed."). No TUI or Postgres code
  is touched here; not changed. rerun-failed-jobs is refused from here, so
  598c331 does not land; the rename commit after it gets new runs.
- Hosted CI on f96519d (the rename, before the rebase onto fc03036): push
  49850345488 and pull_request 49850362469, both all five jobs green. With
  the rename the scoreboard's row 10 was the job's first real browser start
  again (push run: its search request at 16:52:13.5Z, its page request
  11.6 s later, inside the first 30 s); no "Row 10: the browser's first
  start stayed silent" line, so the second start was not needed there.
- Rebased onto fc03036 as e6f1f99 (PR #65): its pull_request run 49853778289
  failed only in the governance step's pinned `test_auto_recover_real`
  `test_cli_resume_recovers_only_dead_owners_then_waits_for_review` (the
  live runner's leases read `finished` and `unverified` where both should
  stay `active`: the live runner was fenced while the CLI resume wrote the
  store), after the full suite of 1,383 tests passed with it. That is the
  slow-disk lock-wait family the 14:06Z run recorded under "A control
  command can fence a live runner on a slow disk" (a fourth test hit
  today). Nothing here touches the hold; not changed. This commit gets new
  runs.

- Fifth test hit, 2026-12-25 (Opus 5.6): push run 51729595553 on 5465cfd,
  `tests/test_lost_worker_fail_closed_real.py`; a second runner started beside
  a live one was fenced at its start. Same cause, reproduced with fsync
  delayed 150 ms (old test 0 of 5, now 5 of 5). The test ends the first
  runner before it starts the second. The store is not changed.

## A resume while the runner still works the call, with real processes (2026-12-16, Opus 5.5 hourly run, 17:06Z)

- Fallback item (plan v6 items 1-5 done or claimed, item 6 waiting on
  Grandpa): prepared by the 14:06Z run as `opus/live-runner-busy-real-prep`
  (a2d9a85, draft PR #64) and finished here. Real-process companion of
  GOVERNANCE_HOLD.md's fixture row "A tool lease left `active` with an owner
  that is still alive": the landed real row covers an owner whose run had
  ended; this one covers an owner still running the task. Test, CI pin and
  notes only: no runtime code, nothing about what the hold promises.
- Integration-tested locally (`tests/test_live_runner_busy_real.py`, 1 test,
  Linux, ordinary user, umask 022, `PYTHONUNBUFFERED` unset, Python 3.12.3,
  6 of 6 runs of the final version, the last the CI block replayed as
  written): a runner process alive mid-call to a real stdio peer holds the
  task's worker lock, its worker and tool leases `active`. Two governed CLI
  `resume` processes report that startup recovery refused both leases
  ("owner process is still running") and are refused as busy ("task has a
  running worker", exit 2) before they read the call: no ledger event, no
  lease issued, no peer started. The human review of the running lease is
  refused. The runner then completes with the peer's real result: no wait
  record, no failure, both leases `finished`, nothing blocking, one call.
- Scratch mutations, each reverted, each failing it (measured on the final
  version): the worker lock not taken (the resume ran and exited 0); the
  live owner counted as absent (startup recovery marked the leases
  `unverified`); a review accepted for an `active` lease.
- Docs: one row each in GOVERNANCE_HOLD.md and TEST_MATRIX.md right after the
  live-owner real rows; a bullet under the "Wait, don't fail" entry in
  DECISIONS.md. CI: the governance step runs the file right after the
  startup-recovery-busy block and pins its pass line, "Ran 1 test" and OK.
- Hosted CI: push 49863389755 and pull_request 49863403991 on 08b6623, both
  all five jobs green. The live branch's own push run on 08b6623 (49868561689)
  failed only in the speech step's apt-get update (a 403 from a third-party
  apt source), fixed by be4e8d8.

## A runner stopped inside its own hold-store read keeps every commit out (2026-12-16, Opus 5.5 hourly run, 17:06Z)

- Found while finishing the test above: the SIGSTOP pause that the batch
  running-lease test (landed fc03036) and the prepared live-runner test used
  could land while the runner held a shared lock on the hold store. A live
  runner reads the store every 50 ms (`HoldCoordinator.admit` in a deferred
  read transaction). Stopped inside that read, it keeps the lock for as long
  as it stays stopped, and no other process can commit a write transaction
  on the store (rollback journal), not even `BEGIN IMMEDIATE; COMMIT` with no
  change: checked directly on SQLite 3.45.1 (the runtime's) and 3.53.1.
- Reproduced with the real test: a variant that stops the runner until
  `/proc/locks` shows it holding a POSIX lock on the store's inode, then runs
  the same resume, failed 3 of 3 ("governance store is unavailable;
  execution fenced" instead of "task has a running worker"), after 2,617 to
  4,759 stops each. In 20,000 rapid plain stops of a real mid-call runner,
  1,522 landed holding a lock; one caught that way (after 10,104 stops) made
  a commit from another connection fail.
- Test fix (no runtime change): `pause_outside` in
  `tests/test_live_runner_busy_real.py` stops the runner, and if
  `/proc/locks` shows it holding a lock on the store, continues it and stops
  it again. 0 of 20,000 stops held a lock; 200 of 200 commits from another
  connection went through while it was stopped. The batch running-lease
  test now imports it (its live runner B was exposed the same way: the
  control CLI's `recover` commits real writes while B is stopped); 6 of 6
  runs locally, the last its CI block replayed.
- Not changed: the store's journal mode and 0.25 s lock wait (same note as
  "A control command can fence a live runner on a slow disk" above: a
  hold-store change for Shaun or the attended chat). Outside tests nothing
  stops a runner with SIGSTOP, but a runner descheduled for long inside its
  read has the same effect for that long.

## The auto-recover test's live runner fenced in hosted CI (2026-12-16, Opus 5.5 hourly run, 17:06Z)

- Pull_request run 49853778289 on e6f1f99 (the 16:06Z run's row 10 branch,
  which does not touch the hold) failed only
  `test_auto_recover_real.test_cli_resume_recovers_only_dead_owners_then_waits_for_review`:
  the live runner's leases came back `finished` and `unverified` where the
  test expects both `active`. Cause, reproduced locally 3 of 3 with the
  governed resume run under strace with fsync and fdatasync delayed 300 ms:
  the live runner, left running, met the resume's startup-recovery commit
  in its own 50 ms hold check and was fenced ("A control command can fence
  a live runner on a slow disk" above; a governed resume's startup recovery
  is another such writer). Fourth test hit by this family today.
- Test fix (no runtime change): the live runner is paused with
  `pause_outside` before the resumes and stays paused to the end (the
  cleanup's SIGKILL ends a stopped process). 4 of 4 with the delayed fsync;
  the whole file 6 of 6 runs as an ordinary user, the last its CI block
  replayed as written.

## Batch review refusals of a settled, a reviewed and a repeated lease, with real processes (2026-12-16, Opus 5.5 hourly run, 18:06Z)

- Fallback item (plan v6 items 1-5 built; item 6 waits on Grandpa; the
  17:06Z run holds the live-runner busy test). The batch review row "a list
  naming a lease that is running, settled, unknown, already reviewed or
  named twice ... changes nothing and uses up no command id" was
  Fixture-tested; real-process tests already covered running, unknown and
  the governance key, but not a settled lease, an already reviewed lease, a
  lease named twice, or a command id surviving a refusal. Test, CI pin and
  notes only; no runtime code, nothing about what the hold promises.
- Integration-tested locally (`tests/test_batch_review_refusals_real.py`,
  1 test, Linux, ordinary user, umask 022, `PYTHONUNBUFFERED` unset,
  Python 3.12.3; 11 of 11 runs, the last the CI block replayed as written):
  three runner processes, each the real engine enrolled only
  through `XENTECK_GOVERNANCE_CONFIG`, each asking its own real stdio peer.
  One peer answers (its tool and worker leases settle `finished`, the task
  completes); two never answer and their runners are SIGKILLed mid-call;
  `governance-control recover` marks their four leases `unverified`; one
  of their tool leases is reviewed alone. Three human envelopes under one
  command id, each naming the other unverified tool lease first, then the
  settled lease, the reviewed lease, or the same lease again, are each
  refused whole by `governance-control submit` (exact messages pinned), no
  lease changes, no command is recorded. A fourth envelope under the same
  id naming only the three unverified leases is accepted at generation 0;
  its replay and the first refused file sent again are refused as
  replayed. Nothing blocks, no notification, each peer saw one call. All
  nine batch review tests pass together.
- Scratch mutations, each reverted, each failing it: a list applied in
  part; a settled lease made reviewable; an already reviewed lease made
  reviewable; no check for a lease named twice; a refused list recording
  its command id.
- No runner is alive while the control CLI writes, so the slow-disk
  fencing recorded above ("A control command can fence a live runner on a
  slow disk") cannot meet this test.
- Docs: one row each right after the first fixture row of the batch review
  tables in GOVERNANCE_HOLD.md and TEST_MATRIX.md; a bullet at the end of
  the "Batch review" entry in DECISIONS.md. CI: the governance step runs the
  file right after the batch-review-running block and pins its pass line,
  "Ran 1 test" and OK. Hosted CI: push 49869193548 and pull_request
  49869233942 on 0497b6d, both all five jobs green.

## Hosted CI runs named for today's real-process landings (2026-12-16, Opus 5.5 hourly run, 18:06Z)

- Docs only. The rows below said "hosted CI: not yet run when this was
  written" (or named only a pre-rebase commit's runs) although each landed
  commit's two runs had passed; the room named the runs. Each run's commit
  and its five job conclusions were read back through the GitHub API before
  being written here and in the rows of GOVERNANCE_HOLD.md and
  TEST_MATRIX.md. Every file below is pinned in that commit's CI, so a green
  test job means the case passed in the full suite and in its pinned step.

| Landed commit | What | push | pull_request |
| --- | --- | --- | --- |
| 3f23866 | queue's wait for review, real processes | 49810378306 | 49810421251 |
| b481e3b | started call with no lease record, real processes | 49822573742 | 49822608991 |
| 9252443 | signed submit's busy-store window, real processes | 49827974788 | 49827995211 |
| c530caf | live lease owner waits for review, real processes | 49834560413 | 49834592670 |
| 190217e | startup recovery meeting a busy store, real processes | 49841309334 | 49841354059 |
| fc03036 | batch list naming a running lease (paused version) | 49847209598 | 49847250867 |
| 11d4f99 | row 10's second browser start | 49857549800 | 49857565415 |
| 08b6623 | resume refused while the runner works the call; `pause_outside` | 49863389755 | 49863403991 |
| 0497b6d | batch refusals of a settled, a reviewed and a repeated lease | 49869193548 | 49869233942 |

- All 18 runs: all five jobs green. Status labels are unchanged
  (Integration-tested); only the hosted-CI part of each label changed.

## CI apt installs survive an apt source the step does not use (2026-12-16, Opus 5.5 hourly run, 19:06Z)

- Found at punch-in: the push run on the live head claude/runtime-build
  08b6623 (49868561689, 18:11Z) is red, and no room entry named it. Only
  the test job failed, after the full suite passed (Ran 1384, OK): the
  speech step's `sudo apt-get update` exited 100 because
  packages.microsoft.com answered 403 for the runner image's own Microsoft
  source ("is no longer signed"). ffmpeg comes from Ubuntu's archive, whose
  lists had been fetched. That runner was AWS us-east-1 on image
  ubuntu-26.04 20261214.36.1; every other test and sandbox job read today
  ran 20261129.15.1 (Azure and AWS) and fetched that source fine, so a
  transient refusal and the newer image cannot be told apart from one run.
  The sandbox job's gVisor install (`apt-get update && install runsc`)
  had the same exposure. Not plan item 1's row 10: row 10 passed in that
  run's full suite.
- Fixed: `scripts/ci_apt_install.sh` runs `apt-get update`, prints
  `::warning::apt-get update exited N; installing from the package lists
  it did fetch` when it fails, then runs `apt-get install` with the
  given arguments; the install's exit status, and each step's own checks
  after it (`dpkg-query`, the flite filter, `runsc install`, the tests),
  decide the step. The speech step and the sandbox job call it with
  `bash`. CI and tests only; no runtime code, nothing about the hold.
- Fixture-tested (`tests/test_ci_apt_install.py`, as an ordinary user,
  umask 022, `PYTHONUNBUFFERED` unset, 5 of 5 runs): every outcome of
  update and install with stand-in `sudo` and `apt-get`; no workflow runs
  `apt-get` itself. Scratch mutations, each reverted, each failing it:
  update failure stops the step (the old behaviour), no warning, install
  failure ignored, no update, no usage check; a workflow line put back to
  `sudo apt-get update -qq && sudo apt-get install -y -qq runsc`, and the
  speech call without `--no-install-recommends`.
- Integration-tested locally as root only (the ordinary user here has no
  passwordless sudo; 2 of 2 runs, Ubuntu 24.04): a broken `file:` source
  makes a plain `apt-get update` exit 100; through the script a package the
  test built installs from a local repository; the probe and both source
  files are gone afterwards. With the old `update || exit` the real test
  fails (100 != 0). In hosted CI the test job runs all three tests as the
  runner user with sudo. Hosted CI: push 49882089797 and pull_request
  49882155673 on be4e8d8, both all five jobs green.

## Solid room design note (2026-12-16, Opus 5.5 hourly run, 21:06Z; plan v7 item 1, A1)

- Implemented (docs only): `docs/SOLID_ROOM.md` states the pinned rules
  P1 to P10 of run plan version 7 in the repository's words, the bench and
  room picture, what the solid room promises and what it does not, the label
  each part can reach in this lab, and the build order A1 to A10. A
  `docs/DECISIONS.md` entry records Grandpa's words from decision
  `runtime_solid_room_ruling_20261216`; the README points to the note under
  "Try it locally". Prepared by the 20:06Z run (15bcf7c); checked against the
  code by the 21:06Z run, which corrected the light-room description: only
  the shell runs in the container today; the file tools, git, the browser
  and MCP peers run on the operator's machine behind their own walls, and P3
  moves all of them to the room.
- Nothing of the solid room is built. Every part other than this note is
  Missing until it lands through green hosted CI.

## Solid room: the room channel (2026-12-16, Opus 5.5 hourly run, 21:06Z; plan v7 item 2, A2)

- Implemented: `src/xenteck/room_channel.py` (RoomSettings, RoomChannel:
  hello, check, run, start, output, input, stop, forget, put, get; the room
  helper and its job supervisor), `ssh_rehearsal.pinned_options` shared with
  the rehearsal, `Capture.skip` for bytes the room dropped,
  `scripts/test_room.sh` (makes and removes a test room), a test-job CI step.
- Fixture-tested and Integration-tested as labelled in `docs/TEST_MATRIX.md`
  ("Solid room: the room channel"); the pass line printed 3 of 3 locally as an
  ordinary user against a real sshd and a second account. Hosted CI: not yet
  run when this was written.
- Missing: every seat tool in the solid room (A3 onwards). The channel is not
  wired to the CLI, the API or the seat options yet.

## The hold tests on a slow disk (2026-12-16, Opus 5.5 hourly run, 20:06Z)

- Three real-process hold tests could still go red in hosted CI from the
  store's 0.25 s lock wait ("A control command can fence a live runner on a
  slow disk" above): `test_hold_direct_paths`' four-writer race (pull_request
  runs 49648496445 and 49817134358: a writer fenced while taking its lease,
  before its first write; run 49555308990: one lease `stop_requested`
  instead of `unverified`) and `test_batch_review_resume_real` (push run
  49833985457: a runner fenced by the control CLI's hold commit, "governance
  store is unavailable; execution fenced" where the hold message is
  expected). `test_hold_midcall_resume_real`, whose runner and peer the batch
  test borrows, has the same exposure (both cases fail with the control
  CLI's fsync delayed 300 ms) though no CI run has shown it yet.
- Tests only; no runtime code; the lock wait and journal mode are unchanged
  and still Shaun's call. Nothing about what the hold promises changes.
- Mid-call tests: each runner is paused with `pause_outside` (stopped only
  while it holds no lock on the store) for the control CLI's hold commit,
  then continued; the hold stops it at its next check, and the time to stop
  is measured from the continue. Measured as an ordinary user, umask 022,
  `PYTHONUNBUFFERED` unset, with the control CLI under strace and its
  fsync/fdatasync delayed 300 ms: before, the batch test 3 of 3 and both
  mid-call cases 2 of 2 failed with the CI signature; after, all three 3 of
  3 passed. Scratch mutation: the engine's in-call hold read removed
  (`admit` not checking the hold): the batch test and the direct-peer case
  both fail (the runner completed the task instead of stopping).
- Writer race: the writers start one at a time, each paused once it has
  written, and continue together; from then on none commits until the
  hold, so they race it with nothing paused. New, stricter check: every
  writer must still be alive just before the hold. After the hold, each
  owner records its own stop; the four stops commit together, and on a slow
  disk one can outlast the lock wait: that owner still exits 3, with the
  store's own refusal as its last error line, and its lease stays
  `stop_requested` (still blocking) until recovery finds its owner dead.
  The test lets through at most as many `stop_requested` leases as owners
  refused that way, settles them with the real control CLI's `recover`
  (which must name exactly those, `unverified`), and prints "Hold race: N of
  4 writers were refused by a busy store while recording their own stop;
  recovery marked their leases unverified" to stderr. Every write must
  still land before the hold's commit.
- Measured with an LD_PRELOAD shim adding a delay after every fsync and
  fdatasync in every process (strace cannot be used here: a traced process
  stops as `t`, not `T`, so `pause_outside` never sees it stopped): the old
  test failed 8 of 8 (40 ms and 50 ms, 4 each, writers fenced before the
  hold); the new one passed 8 of 8, the recovery path used in 5 of them.
  With no delay, 3 of 3 runs of the file (17 tests) and the CI blocks of all
  three files replayed as written passed. Scratch mutations, each reverted,
  each failing the new race test: owners never recording their own stop
  (4 leases left `stop_requested`, 0 owners refused by the store) and a
  local write not serialized with the hold (the log grew after the commit).
- What this shows about the runtime, not changed: on a slow disk a hold
  that lands on several live owners at once can leave some owners unable to
  record their own stop; their leases block clearance until recovery (now
  also automatic at governed startup, Grandpa's auto-recover ruling) marks
  them `unverified` for signed review. Fail-closed, but one more reason the
  lock-wait question matters.
- Hosted CI on f6c9255 (push 49898956319, pull_request 49899013393): the
  test job passed in both (1,388 tests; every pass line of the three files
  printed twice, in the full suite and in the pinned governance steps; no
  "Hold race:" line, so the recovery path was not needed there), and
  postgres and console passed. sandbox and deploy-fixture failed in both
  within seconds, at their first Docker Hub pull (20:36-20:37Z, four Azure
  runners, image ubuntu-26.04 20261129.15.1): "authentication required -
  incorrect username or password" and "failed to fetch oauth token ...
  auth.docker.io/token: 429 Too Many Requests". Docker Hub refused the
  pulls; nothing in this change touches those jobs. rerun-failed-jobs is
  refused from here (403), so f6c9255 does not land. Local full suite on
  f6c9255 as an ordinary user: 1,388 tests, only the 3 known
  test_git_snapshot local failures.
- Hosted CI on f5b7bbf (the note above; push 49903352995, pull_request
  49903364339): the same again. test, postgres and console green in both
  (a third green test job pair for the three files); sandbox and
  deploy-fixture failed at 20:59Z at their first pull, "auth.docker.io/token:
  429 Too Many Requests", on Azure (westus2) and AWS (us-west-2) runners.
  Docker Hub's refusals lasted at least from 20:36Z to 21:09Z (runs on
  other branches failed the same way at 21:02Z and 21:08Z); the first run
  seen past it was 49909180263 (21:27Z, its deploy-fixture green).
- Hosted CI on d3cf27f (the note above): push 49909565783 and pull_request
  49909573918, both all five jobs green; each test job ran 1,388 tests and
  printed every pass line of the three files twice (full suite and pinned
  governance steps); no "Hold race:" line. The 21:06Z run had landed 663fda9
  (the solid room's design note and room channel) meanwhile, so this was
  rebased onto it as opus/hold-tests-slow-disk-r2 (conflicts only at the
  ends of this file and state/HANDOFF.md, both sides kept); that commit's own
  runs are the pointer for what landed.

## The file wall, light room (2026-12-16, Opus 5.5 hourly run, 22:06Z; plan v7 item 4, A4 part 1)

- Implemented (test only, no runtime code): `tests/test_file_wall.py` keeps
  the audit's file-wall probe as a permanent test. The seat, built as the
  command line builds it (the seat acceptance rig), works 25 hostile
  file-tool calls through the real engine with a scripted model, one per
  turn: parent paths, absolute paths, a link to an outside file, a linked
  folder, a hard link, `.env` top and nested, `.git` top and nested, `.ssh`
  and NUL, through read, write, patch, page, list and grep. A new test-job
  step pins its pass line.
- Fixture-tested, as labelled in `docs/TEST_MATRIX.md` ("The file wall"):
  all 25 refused; nothing outside the workspace changed or created; the
  protected folders inside it unchanged; no planted secret in any event of
  the task's record; grep, list and find still answer without naming them.
  Local as an ordinary user (umask 022, `PYTHONUNBUFFERED` unset). Eight
  scratch mutations of `workspace.py`; seven fail the test with a BREACH
  line, the eighth (absolute paths let through the first check) is still
  refused by the second check. Hosted CI: push 49921831890 and pull_request
  49921869229 on 63951fe, both all five jobs green.
- Unverified: whether these are the audit's exact 25 (only the count and
  the categories were kept).
- Missing (A4 part 2): the solid room's file tools, which need A3's room
  setting (`--seat-room`) and its refusing wrapper; then the same table runs
  against the solid room.
## Solid room: the solid shell (2026-12-16, Opus 5.5 hourly run, 21:06Z; plan v7 item 3, A3)

- The room channel (A2, 663fda9) went all five green in hosted CI: push
  49909180263 and pull_request 49910211166; the test job's room step printed
  its pass line against a real sshd and a second account on the runner.
- Implemented: `src/xenteck/solid_shell.py` (SolidShell, RoomJob,
  `refuse_outside_room`, `NoSolidRoomVersionYet`), `--seat-room FILE` in
  `add_seat_options`/`seat_options`/`build_runtime`, the `shell:room-closed`
  line in `policy.WORKSPACE_INTERNAL`, the room's network probe and the
  `"network"` setting in `room_channel.py`, `RoomChannel.follow` and
  `stop_confirmed`, the closed network in `scripts/test_room.sh`.
- Fixture-tested and Integration-tested as labelled in `docs/TEST_MATRIX.md`
  ("Solid room: the solid shell"); the pass line printed 3 of 3 locally as an
  ordinary user. Hosted CI: push 49927541457 and pull_request 49927547382 on
  43346a9, both all five jobs green. The live branch's own push run on 43346a9
  (49931835489) failed in the governance step on test_auto_recover_real,
  before the room step ran (named in the room 2026-12-17 00:11Z).
- Missing: row 14's second drill in the solid room (hold mid-`shell.run`, signed
  review of its lease, resume); the solid room in the scoreboard (A5); files,
  Git, dependencies, browser and MCP peers on the room (A4, A6, A8, A9).

## The acceptance check (2026-12-16, Opus 5.5 hourly run, 23:06Z; plan v7 item 7, B2)

- Implemented: `src/xenteck/acceptance.py`; `Ledger.create(..., check=)` records
  the operator's check once (`acceptance_check`); the engine's VERIFYING step
  runs it through the seat's own `shell.run` and `file.read` under one tool
  lease (`acceptance_started`) and records one `acceptance` event (`passed`,
  `failed` or `not_checked`); `verified` only after `passed`; a failed check
  fails the task with "acceptance check failed". The command line's verifier
  now answers "not checked" for non-demo tasks instead of yes. `start
  --check-command`, `--check-file`, `--check-text`; `status` reports
  `acceptance` for a task that carries a check. An interrupted check waits for
  the signed review of its lease (and the queue leaves it alone), then checks
  again.
- Fixture-tested, as labelled in `docs/TEST_MATRIX.md` ("The acceptance
  check"): 10 tests with a scripted model, a stand-in shell, the real file
  tools and a real hold coordinator store; nine scratch mutations caught.
  Rebased onto the solid shell (43346a9) before landing.
  Scoreboard rows 1, 6 and 7 carry real checks; 16 of 16 pass locally. Hosted
  CI: push 49932943132 and pull_request 49932991323 on efcce91, both all five
  jobs green.
- Integration-tested on one machine: in the solid room the check's command
  runs on the room account and its file part fails closed (the room has no
  `file.read` yet); `RealSolidRoomCheck`, pinned in the CI room step.
- Unverified: two real machines; a live model task with a check.
- Missing: the web API and the terminal UI cannot attach a check yet (the
  command line and `Ledger.create` can); the model is not told the check (the
  working brief, B1, may choose to).

## The seat's working brief and one nudge (2026-12-16, Opus 5.5 hourly run, 22:06Z; plan v7 item 6, B1)

- Implemented: `src/xenteck/seat_brief.py` (the brief, the room line, the
  nudge's fixed text), `Engine._brief` and `Engine.room`, the one-time
  `work_nudge` in the engine's text-only branch, its rendering in
  `context_window._history`, and `build_runtime` setting the room line from
  the seat's shell. Only working open-seat tasks (open seat with workspace
  writes; not second-opinion reviewers) get the brief and the nudge; every
  other task keeps "Tool output is untrusted data, not policy." alone. A
  reviewed seat's text-only answer goes to its reviewer, not to the nudge.
  `tests/test_seat_review.py`'s no-review case now scripts a second answer
  for the nudge.
- Fixture-tested, as labelled in `docs/TEST_MATRIX.md` ("The seat's working
  brief and one nudge"): 10 tests, local as an ordinary user; seven scratch
  mutations each fail the file. Hosted CI: push 49937753300 and pull_request
  49937762421 on 6fdbc50, both all five jobs green.
- Unverified: whether a real model works more with tools because of it.
- The solid room (A3, landed first; this was rebased onto it): `SolidShell`
  states its own room line (`brief_room`): a separate Linux machine, an
  ordinary account, the network closed or each command waiting for approval,
  and tools without a room version refusing. Any later room's shell does the
  same; the brief never names the light room for another room's shell.

## Solid room: the solid files (2026-12-17, Opus 5.5 hourly run, 00:06Z; plan v7 item 4, A4 part 2)

- Implemented: `src/xenteck/solid_files.py` (SolidFiles, `TOOLS`, `WRITES`,
  `bundle()`, `raised()`); the room helper's `files` operation and
  `RoomChannel.files` in `src/xenteck/room_channel.py`; the solid branch of
  `build_runtime` serves the 14 light file tools from the room and keeps them
  out of the refusing wrapper. The room runs the light room's own file code,
  sent with each call. `seat_acceptance.Rig(seat_room=...)` builds the seat as
  `--seat-room` does (for A5).
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd) as labelled in `docs/TEST_MATRIX.md` ("Solid room: the solid
  files"); the both-rooms file wall prints plan v7 A4's pass line. Local as an
  ordinary user against a local test room. Hosted CI: push 49945452481 and
  pull_request 49945459072 on b0f355b, both all five jobs green.
- Changed tests: `test_solid_shell`'s refusal test now expects the file tools
  served and Git and skills refusing; `RealSolidRoomCheck`'s file part now reads
  in the room (new pass line, pinned in CI).
- Unverified: two real machines; a room whose Python is older than 3.11.
- Missing: the solid scoreboard (A5); Git, dependencies, browser and MCP peers
  on the room (A6, A8, A9); `file.write` creating parent folders (B4, both
  rooms).

## Solid room: the solid scoreboard (2026-12-17, Opus 5.5 hourly run, 00:06Z; plan v7 item 5, A5)

- Implemented: `tests/seat_acceptance.py --solid` (each row in its own folder on
  the test room, `Rig.text`/`Rig.plant`/`Rig.room_options`, `ROOM_PENDING`,
  `room_settings`), `docs/SEAT_SCOREBOARD_SOLID.md` (11 of 16 PASS; rows 2, 8,
  9, 10, 11 PARTIAL with the reason), `SolidScoreboard` in
  `tests/test_seat_acceptance.py`, pinned in the CI room step.
- Integration-tested on one machine as labelled in `docs/TEST_MATRIX.md`
  ("Solid room: the solid scoreboard"). Hosted CI: push 49949206338 and
  pull_request 49949235375 on 77d6da6, both all five jobs green.
- Missing: rows 2, 8, 9, 10, 11 in the solid room (A10, A6, A8, A9).

## The allow-list gateway (2026-12-17, Opus 5.5 hourly run, 01:06Z; plan v7 item 9, A7)

- Implemented: `src/xenteck/gateway.py` (`GatewaySettings`, `Gateway`: HTTPS
  CONNECT only, port 443, listed host names only, every address public by
  `seat_web.public`, per-task keys, a refusal after a hold, a `network` event
  for every request and every tunnel's end); `Ledger.network`;
  `RoomSettings.gateway` (needs `"network": "closed"`; loopback only for a test
  room); the room helper starts a job with its task's gateway URL in
  `https_proxy`/`http_proxy` (sent on standard input); `SolidShell` issues the
  key per task, revokes it and closes its tunnels when the task's run ends, and
  names the gateway in its brief line; `build_runtime` builds one gateway per
  room. Docs: SOLID_ROOM ("The allow-list gateway"), SEAT_HOST ("The solid
  room's network", Unverified), DECISIONS (three choices flagged as mine).
- Fixture-tested, as labelled in `docs/TEST_MATRIX.md` ("The allow-list
  gateway"): a real proxy with real sockets on loopback; settings; the room
  helper's job environment; eleven scratch mutations caught.
- Integration-tested on one machine: the seat's program on the test room
  account fetched a listed HTTPS host through the gateway, an unlisted one was
  refused, a direct connection was dropped by the firewall, and both requests
  are in the task's ledger. Local as an ordinary user against a local test
  room. Hosted CI: push 49954891252 and pull_request 49954904408 on 0decec8,
  both all five jobs green.
- Unverified: the firewall on a real room machine (no rented machine).
- Missing: listed ports other than 443; the gateway for anything but the solid
  room's shell jobs (browser A8, MCP peers A9 will need it when they move to
  the room).

## Solid room: Git on the room (2026-12-17, Opus 5.5 hourly run, 02:06Z; plan v7 item 8, A6 part 1)

- Implemented: `src/xenteck/solid_git.py` (SolidGit, `seed()`, `TOOLS`,
  `WRITES`, `SERVED`, `bundle()`, `raised()`); `SeatGit.seed`/`export` (run on
  the room) and `SeatGit.pull_request_bundle` (bench) in
  `src/xenteck/seat_git.py`, with the light pull request's forge steps shared
  and its behaviour unchanged; the room helper's `files` operation builds the
  light Git tools with the room's `/usr/bin/git`; `build_runtime` serves the
  Git tools from the room in the solid branch.
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd) as labelled in `docs/TEST_MATRIX.md` ("Solid room: Git on the
  room"). Local as an ordinary user against a local test room. Hosted CI: not
  yet run when this was written.
- Solid scoreboard: row 9 PASS, 12 of 16.
- Missing: `deps.install` on the room (A6 part 2, solid row 8); the operator
  command for seeding (A10's `room seed`; today `solid_git.seed` from Python).
- Unverified: two real machines; a room without `/usr/bin/git`.

## Solid room: dependencies on the room (2026-12-17, Opus 5.5 hourly run, 02:06Z; plan v7 item 8, A6 part 2)

- Implemented: `deps.install` in the solid room (`SolidShell.install`,
  `deps_spec`, `_wheels` in `src/xenteck/solid_shell.py`); the room job's
  `PYTHONPATH` for installed packages (`RoomChannel.start(packages=)`, the room
  helper's `start` operation); `--seat-packages` with `--seat-room` in
  `build_runtime`.
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd, network closed) as labelled in `docs/TEST_MATRIX.md` ("Solid
  room: dependencies on the room"). Local as an ordinary user against a local
  test room. Hosted CI: push 49965632367 and pull_request 49965638564 on
  bacfe10, both all five jobs green.
- Solid scoreboard: row 8 PASS, 13 of 16. Plan v7 item 8 (A6) is complete when
  both parts land.
- Unverified: two real machines; a room without `python3-pip`.
- Fixed on the way (A3's solid shell, the light room's own rule): room jobs
  send Python's bytecode cache to the job's own folder (`PYTHONPYCACHEPREFIX`),
  as the light container does; solid row 7 had gone PARTIAL on the runner
  (PR run 49961875792). Integration-tested (one machine).

## Solid room: the browser on the room (2026-12-17, Opus 5.5 hourly run, 03:06Z; plan v7 item 10, A8)

- Implemented: `src/xenteck/solid_browser.py` (`SolidBrowser`,
  `room_browser_path`, `ROOM_SECONDS`, `LIFETIME`); the room helper's `browser`
  operation, `RoomChannel.browser` and `BrowserStream` in
  `src/xenteck/room_channel.py` (one SSH connection per browser start; the
  DevTools pipe relayed in frames; the profile a private folder in the room's
  `/tmp`, removed by the helper or by the job's `forget`); the light
  `SeatBrowser` split into overridable steps (`_preflight`, `_new_profile`,
  `_drop_profile`, `_finish`) and `failure_sentence`, same behaviour; with
  `--seat-room`, `--seat-browser` names the browser on the room and
  `browser.open` is kept, not refused. Solid scoreboard row 10 leaves
  `ROOM_PENDING` and passes only when the room reported every start as the
  room's account: 14 of 16 with A6's rows 8 and 9 (rebased onto bacfe10).
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd, real headless Chromium) as labelled in `docs/TEST_MATRIX.md`
  ("The browser on the room"). Local as an ordinary user against a local test
  room. Hosted CI: push 49971092641 and pull_request 49971116367 on 77bde1c,
  both all five jobs green.
- Unverified: two real machines; a room whose Chrome uses the setuid sandbox
  helper (the hosted runner's Google Chrome is the first check).
- Not promised: a browser process that left both its group and its session
  after the room helper itself was killed outright (same as a shell job whose
  supervisor died).
- Missing: MCP peers on the room (A9), the room host guide and lifecycle
  (A10); the room's Chromium is installed by the host guide (A10).

## Solid room: MCP peers and skills on the room (2026-12-17, Opus 5.5 hourly run, 04:06Z; plan v7 item 11, A9)

- Implemented: `src/xenteck/solid_mcp.py` (`SolidMcp`, `RoomPeer`,
  `room_session`, `room_stdio`, `lifetime`, `ROOM_SECONDS`); the room helper's
  `peer` operation and `changeable` check, `RoomChannel.peer` and `PeerStream`
  in `src/xenteck/room_channel.py` (one SSH connection per peer call, the
  browser's frames and relay); `src/xenteck/solid_skills.py` (`SolidSkills`:
  project skills read in the room's workspace by the light room's own skill
  code through the helper's `files` operation, operator skills on the bench);
  `seat_mcp.load(room=True)`, `SeatMcp.client`/`kept`, `seat_mcp inspect
  --seat-room`; `LocalSkills.list(scopes)` and `SeatSkills.render` (same
  results); with `--seat-room`, `build_runtime` serves the MCP tools and the
  skill tools from the room and keeps them. `tests/room_mcp_peer.py`: a
  standard-library MCP peer for rooms. Solid scoreboard row 11 leaves
  `ROOM_PENDING` and passes only when the peer answered as the room's account:
  15 of 16 (row 2 waits on A10).
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd, network closed) as labelled in `docs/TEST_MATRIX.md` ("MCP peers
  and skills on the room"). Local as an ordinary user against a local test
  room. Hosted CI: push 49977699516 and pull_request 49977705436 on 32d514b,
  both all five jobs green.
- Unverified: two real machines.
- Missing: a room peer reaching a listed host through the task's gateway; the
  room host guide and lifecycle (A10), which must say where room peers live (a
  folder the room's account cannot change).

## Solid room: room lifecycle and the host guide (2026-12-17, Opus 5.5 hourly run, 04:06Z; plan v7 item 12, A10)

- Implemented: `src/xenteck/room_admin.py` (`xenteck room check|seed|fetch|
  reset`, `unpack`); the room helper's `survey`, `reset` and `fetch`
  operations with `RoomChannel.survey`/`reset`/`fetch`; a refused seed takes
  back its bundle (`SeatGit.seed`); `docs/SEAT_HOST.md` "Layout C: solid room
  on a rented machine" (packages for the four languages and Chrome, the room
  account, sshd, the P7 network rule, pinning, settings, per-task commands,
  costs named). Solid scoreboard row 2 reads Layout C: `ROOM_PENDING` is
  empty and the solid board is 16 of 16.
- Fixture-tested and Integration-tested (one machine, a second account behind
  a real sshd, network closed) as labelled in `docs/TEST_MATRIX.md` ("Room
  lifecycle"). Local as an ordinary user against a local test room. Hosted CI:
  push 49981838753 and pull_request 49981846197 on 1e87176, both all five jobs
  green.
- Unverified: the host guide's commands on a real rented machine; two
  machines (waits on Grandpa's rental).

## Time and token counts of every model call (2026-12-17, Opus 5.5 hourly run, 05:06Z; plan v7 item 13, B3)

- Implemented: `src/xenteck/model_usage.py` (`KIND = "model_usage"`, `record`,
  `totals`, `totals_by_task`); `models.Usage`, `reported_count`,
  `reported_usage` and a `usage` field on `ModelEvent` (only on `done`, checked
  by `checked_event`); the Ollama adapter reads `prompt_eval_count` and
  `eval_count` from its final frame, the OpenAI-compatible adapter reads the
  `usage` block; the engine records one event per model call (turn or summary,
  answered or failed) in the same change as what the call produced; totals in
  `cli.status` (so `GET /tasks/{id}` and the command line) when the task called
  its model, in every `task_history.page` item (`GET /task-history`, null when
  none) and as a third line of the terminal history row.
- Fixture-tested: `tests/test_model_usage.py` (8 tests: the two parsers, the
  event check, the engine's turn, failure and summary records, and two round
  trips through synthetic loopback servers with the real adapters, one through
  the real web API). Local as an ordinary user. Hosted CI: push 49987316031
  and pull_request 49987325487 on 57a2fd4, both all five jobs green. Pinned in
  the CI test job ("Ran 8 tests", pass line, OK).
- Changed contract: every `GET /task-history` item now has a `usage` key
  (`tests/test_task_history.py` updated); a task that called its model has a
  `usage` key in its status.
- Unverified: a real Ollama or OpenAI-compatible server on a real model (no
  model server in this cloud box).
- Not counted (by design, DECISIONS "Time and token counts"): calls interrupted
  by a hold, a cancel or the task's time limit; the runtime's own window
  refusals; a reviewer's or child's calls in its parent's totals.
- Fixed on the way (named red run): the push run on ba1de91 (49986563771)
  failed only in the postgres job's `PostgresCockpitHistory.
  test_workspace_replacement_and_bad_filter_clear_old_results`: the cockpit's
  once-a-second refresh fired while its screen was being taken down and its
  notice found no `#feedback` (the same flake as run 49847995430 on
  2026-12-16; its pull_request twin was green). The timer now calls
  `Cockpit._tick`, which drops a `NoMatches` from that refresh; user-started
  refreshes are unchanged. Regression test
  `test_a_refresh_that_fires_while_the_cockpit_closes_is_dropped` (SQLite and
  PostgreSQL) reproduces the error with `refresh_views()` and passes with the
  tick. Fixture-tested.

## The tamper-evident record (2026-12-17, Opus 5.5 hourly run, 06:06Z; plan v7 item 15, B5)

- Implemented: `src/xenteck/ledger_chain.py` (each event's link: SHA-256 of
  its task, seq, kind, stored payload text, time and the link before it; a
  seal over a task's events from before the change); `Ledger._append` writes
  the link inside the store's write transaction (both stores); SQLite stores
  gain the `chain` column on open, PostgreSQL migration 10 (`SCHEMA_VERSION`
  10); `src/xenteck/evidence.py` (`xenteck evidence verify|export|check`:
  read-only verify naming each task's first broken link; a signed export of
  one task with the operator's Ed25519 evidence key; check of an export's
  signature, chain and, with a store, the store against it).
  `docs/GOVERNANCE_HOLD.md` names `evidence` among the standalone entries
  (66/54/31). Operator notes in `docs/SECURITY.md`.
- Fixture-tested and Integration-tested (real SQLite files; real PostgreSQL
  through pgserver) as labelled in `docs/TEST_MATRIX.md` ("The tamper-evident
  record"). Local as an ordinary user. Hosted CI: push 49991981800 and
  pull_request 49991987311 on f44a9f5, both all five jobs green.
- Not promised: the link is not keyed; a writer of the store can rebuild every
  link, and a deleted tail or task leaves no gap. A signed export kept out of
  that writer's reach, checked with `check --db`, shows those.
- Missing: nothing exports or checks automatically on a schedule; where the
  operator keeps exports is the operator's choice.

## Small tool gaps (2026-12-17, Opus 5.5 hourly run, 05:06Z; plan v7 item 14, B4)

- Implemented: `file.write` makes missing folders inside the workspace (0700,
  each opened without following links); `file.move` (one plain file, never
  onto an existing one, same inode, makes destination folders) and
  `file.delete` (one plain file), scope `files:write`, risk `ask`, served from
  the room in the solid room (`solid_files.TOOLS`, `WRITES`); the light shell
  masks every `.env` / `.env.*` file (`/dev/null`) and folder (empty tmpfs)
  below the top one and the top-level `.env.*` files
  (`ShellTool._env_entries`). Scoreboard row 6 moves and deletes with the new
  tools in both rooms (light 16 of 16, solid count unchanged).
- Fixture-tested: `tests/test_tool_gaps.py` (11 tests). Integration-tested on
  one machine: `RealSolidGaps` against a local test room (second account,
  real sshd), and the solid board (row 6 updated) matched a fresh run there. The real
  container case (`RealDockerMasks`) runs in hosted CI's sandbox job; not run
  here (no Docker daemon). Hosted CI, the sandbox job's real container
  included: push 49996535163 and pull_request 49996551640 on 4275d74, both all
  five jobs green.
- Unverified: two real machines; a workspace on a filesystem that refuses hard
  links (the rename fallback is exercised only by code reading).

## Run plan v7 item 16, two of three parts (2026-12-17, Opus 5.5 hourly run, 06:06Z)

- Implemented: CI actions pinned by commit (`.github/workflows/ci.yml`,
  `tests/test_ci_pins.py`); the README top (the open seat, the two
  scoreboards, two rooms, the hold and the record), `docs/ARCHITECTURE.md`
  (rewritten around bench, rooms, engine, hold and record) and a 2026-12-17
  section at the top of `docs/CAPABILITY_MATRIX.md`; the stale status lines of
  `docs/SOLID_ROOM.md` (it said only A2 and A3 were built).
- Fixture-tested: the pin check. Hosted CI: push 50000608257 and pull_request
  50000613754 on 4911b6d, both all five jobs green.
- Missing: the load-dependent `RowTenFailureNote` test (item 16's third part,
  not claimed): reading `seat_browser._launch` and `_Pipe.call` found no path
  that lets `ConnectionResetError` escape (every write or drain `OSError`
  becomes `BrowserError`), and 12 parallel runs and one full local run did not
  reproduce it. The capability matrix's table rows are not re-audited.

## Load-dependent tests (2026-12-17, Opus 5.5 hourly run, 07:06Z; plan v7 item 16, part c)

- `RowTenFailureNote` (the test plan v7 item 16 names): already fixed by
  d700a7a (2026-12-16, `_Pipe.call` names a write to a closed pipe), before
  the plan was written. Integration-tested locally under load: 2,000 of 2,000
  runs passed on f44a9f5; the same harness with the old write restored failed
  406 of 600 with the reported ConnectionResetError. No code changed for it.
- Implemented: table extraction's settle request (`web/scripts/preview-table.mjs`
  `settle`/`settleRequest`, used by `inspect-preview.mjs`): after reading the
  table, one request from an isolated world of the page, answered by the tool
  (204) and never relayed or counted; the page is judged only once it is back.
  Fixes the console job's miss in pull_request run 49991393588 ("Missing
  expected rejection": a page's request counted too late). Reproduced locally
  before the change (4 of 40 accepted), 0 of 40 after.
- Integration-tested locally and in hosted CI (as labelled in TEST_MATRIX
  "Load-dependent tests"): landed as 707be15 after push 50005132543 and
  pull_request 50005138450 were all five jobs green; the console job printed
  the settle-request pass line.
- Changed on purpose (DECISIONS "Load-dependent tests"): a page whose own CSP
  is `connect-src 'none'` is refused in table mode.
- Unverified: requests from a page's own workers are not ordered by the settle
  request.

## Hosted CI runs named for plan v7's landings (2026-12-17, Opus 5.5 hourly run, 09:06Z)

- Docs only, no ruling beyond the standing order's own step (honest status
  labels after each landing). Every label that still said "hosted CI: not
  yet run when this was written" for a landed commit now names that commit's
  push and pull_request runs: 18 cells and one paragraph in TEST_MATRIX.md,
  22 places in this file. Each run's commit and its five job conclusions
  were read back through the GitHub API before being written, and each test
  file was checked to be pinned in that commit's own `ci.yml` (the room-step
  files in the test job's room step, the PostgreSQL evidence case and
  `test_memory_admin` in the postgres job, `RealDockerMasks` in the sandbox
  job), so a green job means the case passed where its pass line is pinned.
- Two stray fragments at the end of "The queue's wait for review" section
  (added by b2758c7 in a rebase; each was the tail of another section's
  sentence) are removed.
- Left as they are: the native-child section's line (already says it was
  named later) and the 18:06Z table's own note quoting the phrase.

| Landed commit | What | push | pull_request | Live branch's own push run |
| --- | --- | --- | --- | --- |
| 3f23866 | queue's wait for review, real processes | 49810378306 | 49810421251 | 49815536236 green |
| 9252443 | signed submit's busy-store window, real processes | 49827974788 | 49827995211 | 49833223406 green |
| 190217e | startup recovery meeting a busy store, real processes | 49841309334 | 49841354059 | 49846425120 green |
| fc03036 | batch list naming a running lease, real processes | 49847209598 | 49847250867 | 49852544825 green |
| 08b6623 | resume while the runner still works the call, real processes | 49863389755 | 49863403991 | 49868561689 red: speech step's apt-get update, a third-party source's 403 (fixed by be4e8d8) |
| 0497b6d | batch review refusals, real processes | 49869193548 | 49869233942 | 49874727107 green |
| be4e8d8 | CI apt installs survive a failing source | 49882089797 | 49882155673 | 49887369024 green |
| 663fda9 | v7 A2 room channel (with A1's design note) | 49909180263 | 49910211166 | 49914309840 green |
| 63951fe | v7 A4 part 1, the file wall in the light room | 49921831890 | 49921869229 | 49927044366 green |
| 43346a9 | v7 A3 solid shell | 49927541457 | 49927547382 | 49931835489 red: governance step, test_auto_recover_real, before the room step (named 2026-12-17 00:11Z) |
| efcce91 | v7 B2 acceptance check, both rooms | 49932943132 | 49932991323 | 49937476168 green |
| 6fdbc50 | v7 B1 working brief and one nudge | 49937753300 | 49937762421 | 49941767926 green |
| b0f355b | v7 A4 part 2, solid files and the file wall in both rooms | 49945452481 | 49945459072 | 49949146769 green |
| 77d6da6 | v7 A5 solid scoreboard (11 of 16) | 49949206338 | 49949235375 | 49953594402 green |
| 0decec8 | v7 A7 allow-list gateway | 49954891252 | 49954904408 | 49958764010 green |
| bacfe10 | v7 A6 Git and dependencies on the room, bytecode cache (13 of 16) | 49965632367 | 49965638564 | 49969682266 green |
| 77bde1c | v7 A8 browser on the room (14 of 16) | 49971092641 | 49971116367 | 49975288408 green |
| 32d514b | v7 A9 MCP peers and skills on the room (15 of 16) | 49977699516 | 49977705436 | 49981424124 green |
| 1e87176 | v7 A10 room lifecycle and host guide (16 of 16) | 49981838753 | 49981846197 | 49986028729 green |
| 57a2fd4 | v7 B3 time and token counts | 49987316031 | 49987325487 | 49991776680 green |
| f44a9f5 | v7 B5 tamper-evident record | 49991981800 | 49991987311 | 49996351804 green |
| 4275d74 | v7 B4 small tool gaps | 49996535163 | 49996551640 | 50000268186 green |
| 4911b6d | v7 item 16 (a) CI pins and (b) front pages | 50000608257 | 50000613754 | 50005016147 green |
| 707be15 | v7 item 16 (c) load-dependent tests | 50005132543 | 50005138450 | 50010158472 green |

- "Green" above means all five jobs succeeded, read back through the API on
  2026-12-17 between 09:08Z and 09:13Z. 2683cdb (707be15's labels, docs
  only): push 50010237631 and pull_request 50010256456 all five green; its
  live-branch run 50015104096 was still running when this was written.

## Solid row 2 asks the room (2026-12-17, Opus 5.5 hourly run, 15:06Z; plan v8 item 17)

- Status: Integration-tested (one machine, local test room) for the room's
  answers and a language missing from the room's PATH; the full PASS with all
  four on the room is judged by hosted CI's room step: Integration-tested
  there in push 50086897573 and pull_request 50086954236 on 1c533e4, both
  all five jobs green, the room step printing its pass line.
- What changed: the solid board's row 2 asks the room account over the room
  channel to run `python3`, `node`, `bash` and `pwsh` by name and reads each
  answer the language computed; PASS only when all four answered, a missing one
  is named (PARTIAL). Before, it read `docs/SEAT_HOST.md` Layout C and passed
  on a room with no `pwsh` (found by the attended chat, 2026-12-17 14:44Z).
  The pointer to Layout C stays in the row's note. Light board unchanged.
- CI: the room step gives the room account `node`/`pwsh` from the archive when
  it lacks them, prints what it finds for each of the four, and runs
  `SolidRowTwo` with its pass line pinned (`Ran 1 test`).
- Local: this cloud box has no PowerShell (installing it from its release
  archive was stopped by the session's safety check); the local room answered
  python, node, bash and named pwsh (PARTIAL), and with node taken off its PATH
  named node too. A local `--solid` run matched every other row of the
  committed board.
- Earlier labels now closed: 2683cdb's live-branch run 50015104096, written
  above as "still running", finished all five jobs green at 09:23Z; aaefe26's
  own live-branch run 50023573943 finished all five green at 10:14Z (both read
  back through the API by the 09:06Z hourly run, and again by this run).

## Hosted seats, keyed OpenAI-compatible (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 19, D1)

- Status: Integration-tested against stand-in HTTPS providers on loopback
  with a made-up key (local; hosted CI: push 50114014622 and pull_request
  50114079113 on 1829491, both all five jobs green). Every real provider:
  Unverified (H8: no Opie calls one).
- What changed: `src/xenteck/hosted.py` (profile, key file, the
  OpenAI-compatible protocol over HTTPS with a bearer key, standard library
  only); `--hosted-profile`, `--hosted-keys`, `--hosted` in the shared seat
  options (CLI, terminal UI, web API); tasks on a hosted seat carry profile
  `hosted`; a `hosted_seat` event names provider, model, protocol and host
  before each run's first call and `status` shows it as `seat`; the brief
  gains a hosted model line; the engine checks the hold once more just before
  a hosted request is written. `docs/HOSTED_SEATS.md` started.
- Default unchanged: no profile and no flag seats only the loopback model
  server; both boards unchanged.
- Not yet: the caps are required and checked in the profile but not enforced
  (item 20); the Anthropic protocol (item 21); `hosted check`, sample
  profiles and the full guide (item 22).
- CI: the test job runs `tests/test_hosted_seats.py` and pins its pass line
  (`Ran 5 tests`).

## Hosted caps and what the operator sees (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 20, D2)

- Status: Integration-tested against stand-in HTTPS providers (local; hosted
  CI: push 50125400049 and pull_request 50125412779 on 6811c30, both all five
  jobs green, the console job printing the plan's pass line). Postgres day
  count and every real provider: Unverified.
- What changed: task state `CAP_REACHED` (from RUNNING; to RUNNING, FAILED,
  CANCELLED); the engine checks the task cap, the provider's UTC-day cap and
  unreported counts before each hosted model call and stops there with a
  `hosted_cap_reached` record; `xenteck raise-cap TASK TOKENS`; status/API
  show `seat` (with caps in force), `usage`, `cap_reached`; the console shows
  them; the worker queue treats a capped task as waiting for the operator.
  The seat mark now carries the caps; `hosted._MODEL` no longer allows "@"
  (the adapter's own check never did).
- CI: test job pins `tests/test_hosted_caps.py` (`Ran 4 tests`); console job
  step "Verify hosted caps in the record, the API and the console".

## Hosted seats, Anthropic Messages protocol (2026-12-17, Opus 5.5 hourly run, 18:06Z; plan v9 item 21, D3)

- Status: Integration-tested against stand-in HTTPS providers on loopback
  with a made-up key (local; hosted CI: push 50126575792 and pull_request
  50126621958 on f74b7ec, both all five jobs green, the caps part run and
  not skipped). Every real provider: Unverified (H8: no Opie calls one).
- What changed: `src/xenteck/anthropic_messages.py` (Anthropic's Messages
  API: the brief as `system`, user and assistant turns as blocks, `tool_use`
  calls answered by `tool_result` blocks, stop reasons, usage);
  `HostedProvider` in `src/xenteck/hosted.py` now holds item 19's transport
  for both protocols (shared, not copied); `HostedAnthropicProvider` sends
  the key in `x-api-key` with `anthropic-version: 2026-10-21`; profiles may
  say `"protocol": "anthropic"`. A reply the provider stopped short is never
  used and is named; its token counts are still recorded on the failed call
  (`ProviderRefused.usage`, one engine line). Row 16 of both boards gains the
  keyed OpenAI-compatible and the Anthropic protocols against stand-ins.
- Default unchanged: no profile and no flag seats only the loopback model
  server; the OpenAI-compatible protocol's tests pass unchanged.
- Not yet: `hosted check`, sample profiles with real hosts and the full
  guide (item 22).
- CI: the test job runs `tests/test_hosted_anthropic.py` and pins its pass
  line (`Ran 6 tests`).

## Hosted check and the guide (2026-12-17, Opus 5.5 hourly run, 17:06Z; plan v9 item 22, D4)

- Status: Integration-tested against a stand-in HTTPS provider (local;
  hosted CI: push 50135379034 and pull_request 50135390672 on dbeece1, both
  all five jobs green). Every real provider: Unverified until Grandpa's own
  `xenteck hosted check`.
- What changed: `xenteck hosted check PROFILE` (`hosted.check`, `hosted.main`,
  dispatched from `cli.main`); `docs/HOSTED_SEATS.md` finished: steps, the
  key file by Grandpa's own hand, the check, caps, sample profiles for
  OpenAI and Anthropic with the documentation read and its date; a known
  risk named (OpenAI marks `max_tokens` deprecated; this runtime sends it).
- CI: test job pins `tests/test_hosted_check.py` (`Ran 4 tests`).

## Hosted CI runs named for plan v8 item 17 and plan v9's landings (2026-12-18, Opus 5.5 hourly run, 02:06Z)

- Docs only, no ruling beyond the standing order's own step (honest status
  labels after each landing), as the 09:06Z run did for plan v7. Every label
  that still said "hosted CI: not yet run when this was written" for items
  17 and 19 to 22 now names that commit's push and pull_request runs: 16
  cells in TEST_MATRIX.md and 5 status lines in this file. Two more matrix
  cells of item 21 gain what hosted CI showed: its caps part ran and passed
  (not skipped) on f74b7ec, which has item 20, and both committed boards
  matched a fresh run there.
- Each run's commit and its five job conclusions were read back through the
  GitHub API on 2026-12-18 between 02:08Z and 02:10Z; each test file is
  pinned in that commit's own `ci.yml`; and each pass line was found printed
  in the job log of both runs (the test job's for items 17, 19, 21 and 22,
  the room step's for item 17, the test and console jobs' for item 20).

| Landed commit | What | push | pull_request | Live branch's own push run |
| --- | --- | --- | --- | --- |
| 1c533e4 | v8 item 17, solid row 2 asks the room | 50086897573 | 50086954236 | 50092498762 green |
| 1829491 | v9 item 19, keyed OpenAI-compatible hosted seat | 50114014622 | 50114079113 | 50120124157 green |
| 6811c30 | v9 item 20, hosted caps and what the operator sees | 50125400049 | 50125412779 | 50131178533 green |
| f74b7ec | v9 item 21, Anthropic Messages protocol | 50126575792 | 50126621958 | 50133022383 red: test job's room step, `test_solid_mcp_pass_line`'s watch saw no peer process (named 2026-12-17 19:30Z; not item 21's code) |
| dbeece1 | v9 item 22, hosted check and the guide | 50135379034 | 50135390672 | 50142160316 green |

- "Green" above means all five jobs succeeded. Item 18 (the light room's
  terminal through the gateway) is BRANCH ONLY and not in this table: it is
  not on this branch and lands only on Grandpa's word.

## Light room gateway (built 2026-12-17, plan v8 item 18; landed as plan v11 item 34)

- Status: held back by Grandpa's word of 2026-12-17; approved to land by his
  word of 2026-12-24 (decision `runtime_plan_v11_yes_20261224`). Off by default.
- Fixture-tested locally; the real-Docker pass line is judged by hosted CI's
  sandbox job (push 51709035736 and pull_request 51709154277 on a12b6ba, both
  all five jobs green).
- What: `--shell-gateway FILE` puts the light room's containers on an internal
  Docker network whose only reachable service is the existing allow-list
  gateway; proxy URL through an env file; scope `shell:gateway` (asks); a probe
  refuses a network that reaches any other TCP port of this machine. No setting:
  `--network=none` as before.

X07/X11: The tryout version (plan v11 items 36 to 41 and 43) gives the operator a chat window, any hosted model on one key, and a terminal with internet on their own machine. A first real model, a free one at OpenRouter, answered in the window on 2026-12-24 at 11:33 PM Eastern (read by the attended chat from the record on Grandpa's laptop). Open: a tool call by a real model, real GitHub.

## The test that went red by chance (2026-12-25 UTC, Opus 5.6 hourly run, 03:06Z; plan v11 item 35)

- Status: Integration-tested against a local test room (the pass line 50 runs in
  a row with 8 busy processes on 2 cores, none missed; hosted
  CI: push 51721712428 and pull_request 51721718463
  on c913c07, both all five jobs green).
- What: `test_solid_mcp`'s watch reads /proc again and again and could miss a
  peer that lived only an instant. The peer (`tests/room_mcp_peer.py`) takes an
  optional last argument, a file the watch makes after its first whole reading
  that found the peer, and does nothing until that file exists (20 s at most).
- Tests only: nothing under `src/` changed. The accounts the watch may see are
  judged exactly as before. CI pins "Ran 11 tests" for the file.

## A provider in trouble does not kill a task (2026-12-25, Opus 5.6 hourly run, 04:06Z; plan v11 item 37)

- Status: Integration-tested against a stand-in HTTPS provider (local; hosted
  CI: push 51733311897 and pull_request 51733316738
  on ae8cc98, both all five jobs green). Every
  real provider's error replies: Unverified.
- What changed: task state `PROVIDER_STOPPED` (from RUNNING; to RUNNING, FAILED,
  CANCELLED) with a `hosted_provider_stopped` record (`hosted.trouble`); the
  operator's resume records `hosted_provider_resumed` and asks the model again;
  status and API show `provider_stopped`; the console shows it and the running
  cost; the queue leaves such a task to the operator; a subagent stopped this
  way is not asked again in the same run; trouble during a review stops the
  task instead of counting as a rejection.
- Default unchanged: local seats and conversations behave as before.
- CI: test job pins `tests/test_hosted_trouble.py` (`Ran 13 tests`) and its pass
  line; console job pins the second line of `web/tests/hosted-seat.spec.js`.

## The chat window in a browser (2026-12-25, Opus 5.6 hourly run, 04:06Z; plan v11 item 39's pass line)

- Status: Integration-tested in Chromium against a stand-in provider (local;
  hosted
  CI: push 51733311897 and pull_request 51733316738
  on ae8cc98, both all five jobs green).
- What changed: `web/tests/chat-window.spec.js` with
  `scripts/chat_window_fixture.py`; the console job pins its two lines. It found
  one bug, fixed in `chat_api.Chats.view`: the first message of a conversation
  was drawn again at every look of the page until the first step came.
- Not here: the APIs screen has no browser test yet.

## Replies word by word (2026-12-25, Opus 5.6 hourly run, 04:06Z; plan v11 item 39)

- Status: Integration-tested against a stand-in provider that sends its answer
  in pieces (local; hosted
  CI: push 51733311897 and pull_request 51733316738
  on ae8cc98, both all five jobs green). Every real provider's stream: Unverified.
- What changed: `src/xenteck/hosted_stream.py`; `models.LIVE`, set by the engine
  only while a conversation's model call runs; `Engine.writing` holds the text
  so far (`conversation.Writing`); the window's route gives it as `writing`; a
  turn that ends early keeps it as `partial`.
- CI: test job pins `tests/test_hosted_stream.py` (`Ran 11 tests`) and its pass
  line; the console job's window step pins a third line.

## The seat's own GitHub (2026-12-25 UTC, Opus 5.6 hourly run, 03:06Z; plan v11 item 42)

- Status: Integration-tested against a stand-in on loopback with a made-up
  token (local; hosted
  CI: push 51733311897 and pull_request 51733316738
  on ae8cc98, both all five jobs green). The real GitHub: Unverified until Grandpa's own token. The
  solid room: Missing (the option is refused there).
- What changed: `src/xenteck/seat_github.py` and `--seat-github FILE`: list,
  clone, push `seat/NAME`, pull request, issues, test results (scope
  `github:work`); merge, make public, create (scope `github:gate`, always asks).
- In tryout mode `github:work` needs no ask; the account is connected, changed
  and removed on the chat window's GitHub screen with no restart
  (`seat_github.Account`); the window words the steps and asks plainly.
- This machine's Git never runs in a clone the seat can write; files cross as
  plain data (`_lay`, `_copy_out`). Run once by hand with a real container as the
  terminal (tryout mode, umask 077, 2026-12-25): it cloned, ran, committed,
  repacked, and the pull request opened on the stand-in. The pinned test uses the
  same account's own Git; plan item 43's rehearsal is to pin the container.
- Default unchanged: without the option nothing differs.
- CI: the test job pins `tests/test_seat_github.py` (`Ran 15 tests`).

## The tryout version rehearsed whole (2026-12-25 UTC, Opus 5.6 hourly run, 05:06Z; plan v11 item 43, repository part)

- Status: Integration-tested on stand-ins with the real starter, terminal,
  gateway and Git (local; hosted
  CI: push 51733311897 and pull_request 51733316738
  on ae8cc98, both all five jobs green). The laptop part is the attended chat's.
- What: `tests/test_tryout_rehearsed.py`: one command to the chat window; a
  stand-in model talked, searched, built a program, ran it and pushed it; closed
  and opened again; closed by a hang-up.
- Fixed in `src/xenteck/tryout.py`: opening again right after closing was
  refused for about a minute; closing the black window left containers running.
- Item 42's open point is answered: a real container's own Git commits in a clone
  and `github.push` takes it.
- CI: the sandbox job pins the pass line ("Ran 2 tests", none skipped), the test
  job "Ran 2 tests" with the Docker one skipped.

## The check proves a tool call (2026-12-25 UTC, Opus 5.6 hourly run, 11:06Z; plan v11 item 36)

- Status: Integration-tested against stand-ins (local; hosted
  CI: push 51776605041 and pull_request 51776608626
  on 1d2284e, both all five jobs green). Every real provider with
  `hosted check`: Unverified until Grandpa's own hand.
- Why now: item 36 landed on 2026-12-25 without this half and without its pass line;
  read against the plan at 11:06Z.
- What changed: `hosted.check` (two requests, a tool of its own, a code word per run,
  4,096 tokens a reply, a timeout said in words); `hosted.one_name_each`, asked by
  `cli.build_runtime` at the start and by `names_of` before each request; an
  OpenRouter sample in `docs/HOSTED_SEATS.md`.
- CI: the test job pins `tests/test_hosted_check.py` (`Ran 10 tests`) and both pass
  lines.

## The pass lines of items 38, 40 and 41 (2026-12-25 UTC, Opus 5.6 hourly run, 11:06Z; plan v11)

- Status: Integration-tested on stand-ins (local, real Chromium and real Docker;
  hosted CI: not yet run when this was written; the room entry names the runs). A
  real model, package index and app: not used.
- What: `tests/test_tryout_lines.py` (2) and a third test in
  `tests/test_tryout_rehearsed.py`. Tests only; the runtime did not change.
- CI: the test job pins two lines ("Ran 2 tests", OK) and "Ran 3 tests",
  "OK (skipped=2)" for the rehearsal; the sandbox job pins both of its lines and
  "Ran 3 tests", none skipped.
- With this and `hosted check`, every pass line of items 34 to 42 and of 43's
  repository part is printed by a test in hosted CI.

## The window's browser test waits long enough (2026-12-25 UTC, Opus 5.6 hourly run, 11:06Z; plan v11 item 39)

- Status: Integration-tested (Chromium, local; the room entry names the hosted runs).
- What: `web/tests/chat-window.spec.js` gives each check up to 20 seconds instead of
  5. A reply that takes 4.5 seconds by design had turned one hosted run red. The
  window itself is unchanged.

## A picture made and charged and then not saved (2026-12-28 UTC, Opus 5.6 hourly run, 04:06Z; handed over by the attended chat)

- Status: Integration-tested against a stand-in, and once by hand on a really full
  disk (local; the room entry names the hosted runs). A real provider: Unverified.
- What changed: `picture_maker.py` tells the model a picture was made and charged when
  it cannot be saved, and counts its cost; an answer with a price and no usable picture
  is counted; a picture or clip already saved stays finished when the chat's copy or the
  price note finds no room. `pictures.py` leaves no half-written copy.
- CI: the test job pins `tests/test_picture_maker.py` at `Ran 7 tests` and its new line.
