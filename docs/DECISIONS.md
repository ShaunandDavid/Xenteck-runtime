# Engineering decisions

- Keep the attached document unchanged as the canonical plan. Newer founder directions supersede it for model selection, downloads, development budget and continuing past repo scaffolding. This does not remove the real-model release gate.
- Use a scripted provider as the default development fixture. The native local Ollama adapter is operator-selected, points only to a literal loopback address, and never pulls models. Wire formats reviewed against the official Ollama Chat and Tool Calling documentation.
- Use a SQLite reference backend to exercise durability with no external services. Do not count that as meeting PostgreSQL/pgvector requirements.
- Keep arbitrary terminal execution disabled until isolation is tested. Do not let the agent author its own approvals or tool policy.
- Expose a loopback bearer-authenticated reference API and a local stdio MCP fixture. Neither implies deployment hardening or external connector approval.
- No GitHub publish or merge took place in this checkpoint. Supply source archive and use a review branch once private repository creation and write access are verified.

## Project unit tests outside the agent
Use a local operator CLI with explicit snapshot consent and a fixed Python unittest entry point. Do not expose Docker or arbitrary subprocess execution to the runtime. Fail closed when the snapshot changes or the pinned local daemon/image is unavailable. Treat test code and output as untrusted; review the project and use an independent evaluation oracle for release qualification.

## Separate the repository view from write authority
Read only Git's index, selected blobs, and limited commit metadata through fixed commands on a trusted checkout. Compute textual differences in the runtime rather than letting Git run worktree filters or external diff drivers. Reject special metadata and unsupported repository config. Read-only model access requires both a CLI launch opt-in and a durable task scope. Keep Git mutation/worktree management and external pushes out until separately scoped and tested.

## Commit-bound task copies
Copy selected committed UTF-8 blobs to a new private directory, without native checkout, filters or shared Git metadata. Keep a verified baseline manifest outside the task-visible workspace. The proposal path only emits review data and rejects stale source and unexpected paths; the operator may separately apply an exact single-file proposal with a stale-safe check. Multi-file apply, local commits and native worktree lifecycle are separate gates.

## Rehearse database recovery without touching the source
Export the application schema with the native PostgreSQL client. Require explicit fingerprint and empty-database confirmation, then restore transactionally into a separate target. Avoid destructive restore flags and do not conflate recovery of database state with workspace identity, file contents, external effects or whole-host recovery.

## Scoped references are optional context, not instructions
Use explicit per-task CLI consent, one durable scope, bounded lexical lookup and labelled provenance. Give newer task/tool context priority over optional references, audit the IDs only, and re-read the backing store on later turns so expiration and deletion take effect without reusing stale prompt snapshots.

## Use one approval ledger across human review channels
Telegram and a connected MCP brain are planned human-review surfaces, not independent approval authorities. Both will use the same exact operation and digest, authenticated enrolled human identity, short expiry and single-use replay protection. Messages from a bot or agent, text in a note, copied labels or reactions, and MCP tool output are not human authorization. Verify each adapter independently against a fixture before enabling it. Keep channel credentials private and give connectors only the minimum rights needed. No live connector is enabled by this decision.

## Require live proof, not a password in chat
Human review uses a short-lived random challenge and a public-key verification step inside the runtime. Neither relay may grant a standing approval or hold a human signing key. Unused challenges are intentionally reset at broker restart; durable decisions remain centralized and grants remain bounded. Plan trusted human presence and key enrollment/revocation independently from notification routing.

## Add the terminal cockpit over existing runtime contracts
Use an optional locked Textual frontend for direct local operator control. Tasks, queue state and approvals reuse the ledger and engine rather than adding another policy store or a remote command channel. Keep exact review details separate from the bounded status/audit display. A protected task still requires its already configured human-proof boundary.

## Curated MCP references, not delegated authority
Publish only named workspace references and plain substitution templates from an operator catalog. A consuming local registry independently enrolls the names it can request. Treat results as data even when called prompts. Allow a references-only server to omit the existing arbitrary-path text reader; add no approvals or mutations behind either transport.

## Score actions and authored output, not agent claims
Use a repeatable exact-byte coding workload and an oracle-seeded positive control to verify the fixture harness. Include negative controls that claim success without a change or propose the wrong edit. Publish only the measured trial metrics. Keep behavioral tests, adversarial permission checks, and real local-model qualification separate from deterministic fixture results.

## Separate multi-file review from mutation
Export one versioned, deterministic review artifact with exact candidate text and full diffs for selected tracked files. Verify the fingerprint supplied by the operator and reconstruct the artifact from a second independently trusted Git checkout at the same commit. This avoids an all-or-nothing apply claim or any new agent Git authority. Leave native worktrees and multi-file reconciliation as distinct gates.

## Require workspace and scope for reference memory
Use the task's persisted workspace identity and its explicit single-scope grant for lookup. Retain legacy notes in an isolated unbound namespace rather than guessing their owners. Keep operator inventory/export/deletion local; export an exact, bounded active-note snapshot instead of exposing bodies through a review endpoint.

## Bind data-only extensions to a workflow at creation
An operator registry enrolls a named revision by its exact catalog SHA-256. Persist only the profile name, revision and digest with the workflow and recheck before leasing a node, including on resume. Changes do not change old workflows. Inspection and cancellation stay available independently of catalog bytes; notices remain local ledger events and skills do not grant scopes.

## Give coding tasks source discovery without a shell
Expose bounded directory listing and literal search under the existing read scope. Return structured paths and source locations that fit the current ledger envelope. Keep actual code execution in the existing operator-controlled test runner. A cross-file fixture joins discovery, approval, regression tests and a portable review without modifying the source checkout.

## Make cross-file skill evidence reproducible
Offer an ordinary operator CLI that uses deterministic fixture responses with real tool effects, and an incomplete control with the same success claim. Preserve each synthetic baseline as a Git bundle so reviewers can validate the exact review after temporary directories are removed. Tests execute only on request in the existing pinned container; no model, shell capability or test-run permission is added.

## Turn a review into a separate candidate, not an in-place update
Use the verified bundle's exact bytes and independent clean Git baseline to reconstruct only selected files in a newly reserved directory. Publish the ready workspace in one rename and keep provenance outside model reach. The explicit review fingerprint authorizes this local reconstruction only; no Git operation or test run is implied.

## Start cited search at a replaceable operator provider
Normalize provider results to numbered source links and bounded excerpts. Ship an offline fixture and an optional SearXNG client for an explicitly enrolled loopback service, with no automatic discovery, redirects, account provisioning or fallback. Leave task/browser integration separate from this operator command.

## Inspect local dynamic previews without an account or interactive browser
Reuse pinned Playwright for an operator command that runs a fresh Chromium session and captures rendered page signals. Relay only bounded GETs to the chosen literal loopback origin and do not carry over a browser profile. Keep public browsing, writable browser actions and model-facing browser tools separate.

## Named optional connectors

Reuse the existing bounded provider and MCP contracts under a single operator CLI instead of adding generic commands, auto-discovery or runtime account access. Persist one versioned non-overwriting profile per name and separate offline status from deliberate provider checks. Keep secrets in the operator environment, never in connector profiles. Native Railway/Vercel adapters still need separately verified scope and integration tests.

## Separate fixture qualification from model fitness

Use the same real runtime interfaces but score exact observed outcomes independently of scripted claims. Keep deterministic local qualification evidence separate from selected-model performance and release approval. Produce portable JSON with checks, timing and controls, not fixture workspace paths or persisted notes.

## Local media intake before model integration

Use bounded PNG and PCM WAV parsing with the standard library, content identification and normalized in-memory adapter bytes. Keep operator-selected local intake separate from task authority, webhooks and persistence. Verify dimensions, framing and byte delivery with synthetic files and label the adapter receipt as fixture-only. Expand formats and enable actual speech or vision only through explicitly chosen and verified local adapters.

## Optional actual offline voice output

Use the system's installed FFmpeg/libflite with a fixed built-in voice where available. The optional operator command synthesizes bounded text to validated private WAV and does not distribute external binaries or voice assets or grant agent execution authority. Do not select an LLM or infer speech recognition or image reasoning from successful synthesis.

## Rehearsal readiness is distinct from real-device evidence

Require a prerequisite report from the intended disposable local host and independently run the two-file rehearsal. Never infer physical phone, WSL2, or private network behavior from Chromium viewport emulation; do not retain any credentials or local paths in the report.

## Keep workspace identity stable across SQLite recovery

Demonstrate restoring a stopped synthetic SQLite review into another database and reopening with the exact same workspace boundary. Do not rewrite task workspace identities to recover onto another machine. Complete host/volume migration needs an independently reviewed identity and reconciliation design.

## Capability expansion without new authority (2026-12-04)

Use [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) to compare documented patterns against concrete XenTeck test evidence. This is still one release; model selection and production identity/brokering remain deferred work, not waived gates. Prefer capabilities that remove work from the operator while keeping remote mutations off.

The first navigation tools use bounded Python AST parsing over the existing workspace reader, with no new permission or dependency. This gives actual declaration and import locations without executing source or acquiring an LSP installation; it is not semantic retrieval, import resolution, or a substitute for a future polyglot code intelligence service.

## Exercise Git mutation without hosted credentials

Use actual Git and a generated file-only bare remote for the first end-to-end mutation rehearsal. Verify the approved portable bundle before creating a linked worktree; keep the existing reader's refusal of linked metadata. Verify candidate and stored bytes from different checkouts, reject non-fast-forward history, and leave GitHub mutation and general agent worktree management outside this contract.

## Stream the existing approved execution contract

Add bounded JSONL as an opt-in transport for the existing Docker test invocation instead of a second runner. Keep approvals and selected file snapshots unchanged. Use a cancellable nonblocking stdout pipe to preserve the execution deadline if the consumer stalls, and keep the original JSON output for callers. This proves useful process feedback before a persistent terminal or general command surface exists.

## Keep an opt-in receipt rather than persisting a terminal transcript

Record an approved run's start and observed terminal result as separate non-replacing files, without storing its output text. Preserve a distinct incomplete state for hard interruption and keep the status command independent of a Docker connection. This is a reusable local result contract, not a scheduler, live cancellation endpoint or container reconciliation protocol.

## Observe incomplete execution without attempting recovery

Persist the full Docker ID after creation, along with a local socket identity fingerprint and the receipt run ID. Use a read-only projection and treat a missing binding, replaced endpoint, or unmatched container as unknown. Do not use name-only lookup or conflate observing a container with authorizing a new execution. Exact interruption reconciliation and operator-controlled resume remain subsequent engineering work.

## Reuse test inputs without reusing authority

Save private workspace-bound recipes for commonly used test selections. The recipe layer invokes the existing CLI path and does not act as an execution broker; the pinned fixed runner and fresh exact snapshot review remain unchanged. Create and preview work offline, without Docker.

## Pin project guidance as context, not policy

Collect only the explicitly selected directory's ancestor `AGENTS.md` files under the existing workspace reader. Require exact review and store one bounded, validated context event when the task is created, without a new state migration. Use the same pinned context after reopening, retain the operator's original task, and leave the broker entirely responsible for tool grants.

## Rank lexical locations before adding embeddings

Use bounded per-query parsing over the existing source reader. Favor coverage of distinct terms with line/path provenance over a new persistent service or hidden model dependency. Exact grep remains available; keep embedding and language-server reference resolution explicit future work.

## Filter mixed-language source by suffix, not compiler execution

Preserve the original ranked search contract and add `file.rank_language` with the same read-only scope. Use a narrow suffix map with no new dependencies, packages, config loading, or executable analyzers. The [TypeScript Compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) is a candidate for future single-file syntax analysis; its whole-program host can access the filesystem. Before integrating a parser, prove bounded parse-only execution on an isolated backend with no project config, module resolution, plugin loading or dependency install. No compiler code is used or redistributed.

## Anchor ranked citations to the bytes searched

Use the digest of the already-read UTF-8 bytes for each ranked hit. The exact-line command reads via existing workspace confinement, verifies the digest of its own read, then renders a complete line or fails. Do not silently clip a line, normalize its whitespace, rebind changed content, or treat the digest as an approval. The byte/output caps can limit the number of returned hits.

For receipt review use a bounded offline inventory of a dedicated operator-owned parent, not Docker-wide discovery or scheduler reconstruction. Report incomplete and unknown separately from recorded terminal states; do not turn local receipt contents into authority. Refuse oversize stores without claiming they were inventoried, and keep recovery actions explicit.

The local cockpit uses the existing bounded receipt inventory on explicit tab open or F5 rather than a background watcher. It rejects paths inside, above, or linked into the selected workspace. Keep process observation in the separate single-receipt CLI path; these summaries are neither task audit entries nor backend state.

Compare recorded runs using the full approved snapshot digest as opaque identity. Separate snapshot equality, distinct recorded run IDs and observed test outcomes. Do not label differing snapshots as code changes, attribute pass/fail transitions to any particular file, or interpret receipt history as backend state or authority.

Qualify JS/TS with a trusted, frozen compiler package and a separate digest-pinned Node image. Download and verify the dependency at preparation time, not inside any run. Use TypeScript's single-file parser and inert synthetic fixtures; no program host, resolution, workspace code execution, or new runtime dependency. Exposing this as an operator workspace tool requires separately reviewed limits and fixture evidence from real CI.

Parser preparation records a locally built immutable image and the observed Unix socket identity. The image ID and configuration are verified before use; do not accept a mutable tag or infer trust from a label, registry name, or supplied JSON. This private enrollment is convenience and local trust binding, not signed cross-host provenance.

The operator source syntax command and synthetic qualification share one tightly scoped Docker backend, not a general process tool. An exact operator enrollment and independently host-computed source digest bind the result. Validate limits and schema at the receiving boundary; program options, config discovery and cross-file resolution remain unimplemented.

Allow operators to pin the optional JS/TS parse request using the exact ranked source digest. The host compares it before contacting Docker or sending bytes. Demonstrate the workflow across synthetic Python and TypeScript, not by blending syntax extraction with project module resolution.

Start GitHub metadata projection with explicit local REST-style fixtures. Compare the caller's repository/PR/ref/full commit against both PR and workflow data and reject mismatches instead of filtering them away. Separate an observed terminal run, page completeness and merge requirements; never turn recorded status into authorization.

Qualify REST transport separately using a disposable process-local fixture and the same projected GitHub metadata contract. Do not overload the offline operator command with URL fetching or join capture completeness to merge authorization. Live transport, required-check policy and production approvals remain separate.

Correlate simulated workflow evidence with the exact full commit of an independently observed local reviewed edit. Do not infer same branch implies same commit, or transfer success across histories. Published fixture summaries preserve the distinction between actual Git observations and generated checks.

Git conflict qualification uses an independently inspected unmerged index and synthetic linked worktree. Refuse dirty starts and stale content, prove exact restoration before retry, and preserve both heads as merge parents. Do not offer operator-repository merge or model-triggered mutation on the strength of this rehearsal.

The read-only conflict view reuses the ordinary-checkout trust boundary and reads only unmerged index metadata. It omits protected names, fails on partial evidence and does not infer clean state or style of in-progress operation. Native linked worktrees remain unsupported for the operator CLI rather than expanding Git metadata trust as a side effect.

Node-test qualification gets its own fixed fixture image built from the existing pinned Node base, with no package install or expansion of the syntax worker. Require the named baseline and regression outcomes from actual Node TAP plus observed container exits. User-project Node execution, approval and recovery remain separate implementation work.

Use a separate purpose-tagged Node test selection manifest and existing confined Workspace reads. Limit preview to explicitly typed CommonJS/ESM extensions, identified test entrypoints, exact byte digests, and no config discovery or execution. An eventual runner needs a separately approved workload schema and immutable staging, not this preview hash as authority.

Node staging uses one bounded observed byte set after the generated preview and an independently read private, no-overwrite ZIP. Keep archive staging separate from verification-only CLI and all executors; a future execution design must bind the concrete artifact and an independent authorization.

The staged ESM rehearsal reuses the exact existing Node fixture entrypoint and container checks. Only two fixed module names flow out of the independently verified archive; the isolated test script stays identical when the approved sibling value changes. A stale pin may not yield a build context.

Operator Node handoff adds an explicit private no-overwrite stage action and a separate offline inspection requiring both archive and reviewed selection digests. Canonical packaging and checked scope are integrity controls, not authorization. Existing Node qualification remains fixed synthetic execution only.

Node run review binds exact archive, workspace and snapshot evidence to a unique expiring request and current fixed workload policy. Reuse canonical review encoding, not human approval privileges. Keep the proposal data-only; live backend enrollment and authenticated execution authorization are separate dependencies.

Qualify the existing immutable fixed Node worker before recording a private purpose-specific enrollment. Recheck exact reviewed host/container pins, image configuration and local socket identity independently. Keep operator-run review, backend enrollment and authenticated execution authority disjoint.

The fixed joint Node rehearsal binds the verified candidate and review to independently observed fixed-fixture backend identity. The joint file has no authority and is reconciled again against its separate inputs. A fixed-fixture image is not proof that it ran staged candidate bytes.

Exercise signed Node review against a generated receipt capability on a disposable SQLite ledger. Reuse the actual exact HumanReview protocol, but keep all principals and keys synthetic and the only follow-up a rechecked no-overwrite receipt. No new application broker scope or live identity is introduced.

For a real synthetic approval-to-execution rehearsal, bind the staged ESM image built from the exact closed context, not the existing fixed CJS enrollment image. Commit to archive, snapshot, context, image, workspace and policy before review. Reopen the durable worker before consuming the signature-gated operation, then correlate the exact TAP outcome, private receipt and Docker start event. A disposable daemon's short event window is evidence for this run only, not attestation or a release security claim.

Compare a private captured test stream to a completed receipt without contacting Docker. Check the ordered decoded output digest and byte count alongside the terminal snapshot and exit code. Leave existing JSONL and receipt formats unchanged: their content agreement is useful for detecting corruption or mispairing, but neither stream nor receipt attests invocation identity.

Provide a bounded Python AST use-candidate query before introducing language servers or project resolution. Report the location of syntactic reads and calls, with per-file source pins so the operator can open a stale-checked line. Keep ambiguous bindings visible as unresolved candidates and leave the broker and runtime API unchanged.

Qualify the cross-process stop flow using a cooperative private mailbox rather than granting the second client Docker mutation or PID signal authority. Bind it to the exact generated session and snapshot, use a no-overwrite request, let the owning task cancel within the existing isolation and cleanup path, and verify the terminal record separately.

Qualify file movement using Git's checked index patch in a generated linked worktree. Separate exact review, staged evidence, committed rename and explicit reversal. Require a clean exact state before rollback and compare restored tree identity instead of using a destructive reset.

Follow the generated Git move with an operator-facing read-only one-file preview. Bind exact bytes, file metadata and the source and destination parent identities to an observed absent destination without exposing contents. A proposed move can be rechecked after a restart, but matching observations reserve nothing and provide no permission to apply.

Capture one bounded source buffer from the exact move preview and publish only those bytes at the proposed relative destination inside a fresh private candidate. Keep the report separate from the copied file, verify the saved payload, and recheck the original paths before exposing the staged workspace. No repo copy, history operation, or mutation consumer is introduced.

## Operator-ticked recurrence reuses the leased queue

Use integer wall-clock slots and a finite operator-approved window, with one outstanding
job at most. Coalesce missed slots rather than creating catch-up jobs. Persist the exact
slot, task, job and audit link in the same SQLite write transaction. The dedicated fixed
fixture worker verifies one simulated response and receives no tools. Lease reconciliation
respects the worker's workspace and profile filters. Do not promote this proof to a
production scheduler, PostgreSQL recurrence, or standing authorization.

## PostgreSQL recurrence shares the existing transaction

Migration v6 adds the same schedule record as SQLite. A PostgreSQL tick uses the
existing transaction-scoped ledger lock across connections, including the read of
the prior slot and the task, job, audit and cursor writes. No separate timer table
worker, daemon, provider or permission system is introduced. The dedicated worker
continues to reject every other profile, even in the same workspace.

## Read-only operator task history

Keep the existing task inspector and audit separate from search. Query the newest
tasks in the authenticated server's exact workspace with a keyset of creation time
and task ID. A cursor bound to token, workspace and filters preserves the ordering
and time cutoff across restarts; it does not grant access or freeze changing task
states. The additive v7 migration indexes the task scope and the latest queue
record lookup without copying prompts or audit bodies.

## Reviewed local OpenAPI connector

Reuse private named profiles. Store the exact digest, operation ID, explicit
origin and fixed route, not the catalog path, query values or credentials.
Re-read the named catalog before each request. Support only inline bounded
scalar query inputs and anonymous fixed GET. The response is bounded
untrusted data. General schema evaluation, authentication and arbitrary
host selection remain separate capabilities.

## Private browser viewport capture

Extend the existing trusted local preview CLI, not the operator API or tool
registry. Capture a fixed, bounded viewport in the same fresh browser and
publish locally only after success. The output folder is explicit and separate
from the selected workspace. Bytes and digest are provenance metadata, not
attestation. Use the same no-redirect, same-origin GET relay.

## Local Markdown skills use qualified origins

Support bounded `skills/NAME/SKILL.md` discovery and a separately selected
private operator root. Project and global entries may share a name, but nothing
selects either by precedence; the operator supplies a qualified ID and exact
review fingerprint. Keep this read-only flow separate from the existing
declarative workflow catalogs and versioned runtime bindings.

## A reviewed skill snapshot is not a grant

Use a dedicated scope-free simulation profile for one explicitly selected
Markdown reference. Validate its current file pin before creating a task and
persist the workspace-bound advisory snapshot in the same transaction. Reopening
does not reread the file. Reject non-scripted providers and never expose the raw
snapshot in ordinary event responses. The stored fingerprint detects drift; it
is not a signature or another authority channel.

## One-file, non-overwriting local plugin versions

Use one exact TOML artifact for manifest and declarative catalog so the
operator never observes a partially installed bundle. Reuse the nested catalog
validator and durable workflow catalog pin, with a distinct plugin profile
namespace. The operator selects a numbered version and digest explicitly.
Do not replace versions, infer a default, or promise executable plugins from
a declarative package.

## Trusted local button activation closes the relay

Reuse the fresh preview context. Pair one explicit exact accessible name with
one exact success cue that was absent at the baseline. Reject unsafe controls
and any new request during the observation window, even an otherwise allowed
GET. A fixed DOM activation witnesses a small UI transition without supplying
script, choosing controls from page instructions or accepting the page as a
security boundary.

## A real PTY with a fixed data protocol

Use the already vetted Python image family and disposable Docker isolation
for a Bash PTY, with no host fallback, host mount or package install. Verify the
created identity/configuration before attaching. Send each generated record
only after the preceding exact reply, then independently reconcile the exit
and verify removal. Do not advertise a general shell or durable reconnection
from the two-turn fixture.

## Move only inside an explicitly prepared disposable candidate

Stage the selected regular file before the move under an explicit option and
bind the candidate, workspace, manifest and reviewed bytes. Reuse one atomic
Linux no-overwrite rename for both directions, with new operation pins. Infer
the current recoverable state from the two exact paths rather than maintaining
a separate journal that could diverge across a crash. Do not infer authority
from a pin, overwrite a collision, or apply to the project.

X11 terminal polling: guard only Textual's empty screen stack before touching
widgets or state. Preserve the existing partial-layout guard and let unrelated
screen errors propagate; the change does not affect approvals or task state.

X05 code vectors: use operator-supplied bounded fixture numbers and provenance
from the existing no-follow source contract. Rank explicit validated sites
in memory with cosine similarity and deterministic ties. Keep lexical search,
source rendering and memory retrieval independent. Don't enroll a model,
persist an index or treat a score as evidence of relevance.

X05: Carry exact site pins into the existing coding rehearsal rather than
introducing a new launcher. Its static import, unresolved read and known
fixture assignment corroborate navigation, not binding resolution. Compare the
runner's captured bytes to the independently reviewed candidate and require a
matched result pin. Keep the original approval checks and networkless runner.

X05 PTY observation: keep one temporary private fixture binding and derive
status from the exact backend rather than inferring it from terminal output or
a receipt. Independent clients get only a small status vocabulary and never
control the session. A successful empty listing is not an exit receipt.

X05 PTY lifecycle evidence: write a small fixed sequence plus an explicit owner
result after independent observation and cleanup. Reopen offline using a
canonical predecessor digest, never infer completion from an absent container
or use history to gain authority. Keep the live binding process and raw
terminal records outside this artifact.

X05 importers: provide useful reverse navigation for explicit module spellings
without claiming package resolution. Distinguish exact module clauses from
ambiguous parent exports and reuse existing source digests and scanner bounds.

X11 source review: reuse the operator AST scanner and pinned line reader
directly in the local terminal, without going through task state, a new
provider, broker permissions or a remotely exposed endpoint. Leave existing
task, approval, receipt and polling paths independent.

X05 candidate reopen: verify current selected source, exact original review,
and independently materialized candidate together. Return metadata without a
second copy of private source. Keep the explicit isolated test snapshot and
authority separate; do not reinterpret additions, deletions or renames as
approved content replacements.

X05 test handoff: reuse the isolated runner's exact preview function and compare
its capture with the independently reconciled Git candidate. Return the same
snapshot pin for separate review rather than introducing a second launcher,
an implicit execution approval, or a new backend contract.

Exercise the existing Git-to-test handoff in the sandbox job without adding
another launcher. Intentionally unavailable backend paths distinguish the
stale approval error from backend preflight, with no container mutation
required for the negative control.

Named connector inventory is separate from readiness and health. Validate the
saved profile schema in one bounded private directory without invoking
readiness checks or remote adapters. On Linux pin profile entries before
opening validated regular files for I/O. Return no results on budget overflow
or an observed directory change rather than listing an arbitrary subset.

Use the locked SDK pagination parameters in the shared curated reference
client so stdio and authenticated loopback apply the same page, response, and
cursor limits. A fully exhausted listing can establish absence; an interrupted
walk does not supply missing names. Keep the existing authority boundary.

The terminal Source view reuses the existing bounded lexical ranker alongside
static Python import search. The result picker retains only path, source
line and exact byte digest for ranked hits. Filename-only matches never
become line reads. Both modes reuse the same deliberate, digest-checked
line open and keep source out of task state.

An explicitly declared OpenAPI 200 JSON response schema opts the reviewed
GET into the adapter's closed flat record subset. Compile a normalized
contract offline from the same catalog bytes the existing digest pins.
Enforce exact primitive types after bounded JSON decoding. Preserve schema-free
catalogs and place no trust in the returned content, even if its shape matches.

Compose fixture diagnostics report Docker state and health separately enough
to distinguish a healthy runtime from the gateway's lack of a health probe.
Use explicit fixture scope, bounded state projection, identity checks and
repeat listing without touching or relying on Compose's launch credentials.
The existing smoke rehearsal still verifies authenticated HTTP separately.

Treat `State.Health` as optional in the Docker projection. The
[Docker CLI template fallback](https://github.com/docker/cli/blob/master/cli/command/inspect/inspector.go)
rejects missing map keys accessed as fields; use map lookup for the optional
health object, and leave missing probes distinct from healthy results.

Workflow preview uses the existing node and fixture-profile schema before
projecting deterministic dependency layers. It does not instantiate a
provider or pass through the database-initializing workflow CLI. Keep
dependency depth advisory, and leave queue creation a separate action.

### Distinguish workflow state from scheduler authority

Read one bounded, workspace-bound graph snapshot to explain dependencies,
delays, active slots and paused states. Keep observed status and derived reason
separate. Do not reuse the mutable workflow/SQLite ledger constructors or
pretend apparent eligibility proves a valid extension binding or approval.

Use the same saved-workflow projection for the CLI and terminal cockpit.
The tab is an opt-in local observer with a pinned root and explicit inspect,
not part of cockpit polling. An ID change invalidates any in-flight result.

Qualify offline Python dependency setup without granting a package-install tool.
A fixed reproducible synthetic wheel reaches only a networkless, nonroot,
read-only worker's bounded tmpfs. Require a genuine install/import plus
wrong-hash and absent-wheel refusals before calling that fixture integrated.

Keep dependency review separate from the isolated synthetic install proof.
Inventory static declarations by group and compare exact manifest bytes, but
do not evaluate markers or treat declared versions as a resolved lock.

Compare Python lock metadata against declared exact runtime pins using a
closed wheel-only pylock 1.0 subset. Preserve literal syntax distinctions,
report unclassified records, and do not conflate a hash declaration with
a verified wheel or an install decision.

Keep artifact verification an explicit second operator action after lock
review. Verify both reviewed file digests before reading one wheel, never
treat the wheel's own declaration as package identity or approval, and
leave the fixed Docker installation fixture separate.

Connect the fixture wheel to a real unit test without widening the runner's
authority. Use independent interpreter processes and distinguish an absent
dependency from a wrong implementation after installation.

### Observe conservative offline CI text, not runner authority

Keep `ci-log-diagnose` separate from receipt verification and captured
GitHub run metadata. A native unittest summary is one observation and a
timestamped process exit marker is another. Do not guess failure causes,
authenticate a capture, follow links in output, resolve credentials, or
claim a step passed when a test summary alone is positive. Require a
single supported terminal block; unsupported or partial evidence stays
unknown rather than being repaired heuristically.

### Keep PowerShell qualification explicit and fixture-only

Use the Microsoft .NET 10 Ubuntu 24.04 SDK amd64 manifest by digest,
rather than deprecated standalone images or an installed host shell.
Independently hash the registry manifest and image config before
enrollment; compare the preloaded image identifier to that exact config
and require its registry reference. Test structured output and a separate
nonzero exit. This does not choose a production execution image or add
a Windows host adapter.

### Reconcile Docker's two image identity models without loosening enrollment

In exact push 47509217459 Docker pulled the correct pinned manifest, but
the preflight refused to start before creating a fixture container. The
check assumed image inspect always reports a config digest. The
[containerd image inspection implementation](https://github.com/moby/moby/blob/master/daemon/containerd/image_inspect.go)
reports the target descriptor digest instead. Admit only the enrolled
legacy config digest or the enrolled manifest digest with its exact
descriptor media type and size, plus the same registry reference and
Linux amd64 platform. Bind the observed identity model to container
inspection before start and after exit. The known source model is not
itself proof of which Docker store CI uses; the separate preflight test
now records that model without exposing full engine metadata.

### Exercise a session-owned background job before exposing a job manager

Keep the existing four PTY scenarios unchanged. In a separate opt-in
scenario family, a fixed Bash coprocess acknowledges readiness over a
private pipe and cannot finish until the same owner sends its embedded
completion or cancellation record (or the watchdog expires). Require a
second foreground response while the exact child remains active and reap
that child locally before successful completion. A private protocol
witness is not a public PID/signal or attach API.

### Separate reminder delivery from any approval channel

Support a closed fixed-message mock inbox and exact pending read rather
than exporting an approval object. The broker remains the only proof
verifier. Revision/expiry are rechecked before the bounded in-memory
insertion; local duplicate suppression does not establish durable
delivery or exactly-once external messaging.

### Keep pending approval discovery separate from proposal review

Look up bounded operator metadata from a single workspace-bound SQL
snapshot. Report ambiguity and expired/consumed/decided states explicitly.
Do not read events simply to discover waiting tasks, and never turn one
observed live row into permission or a claim that it is the exact latest
proposal. Keep the existing signed proof and trusted review unchanged.

### Keep terminal pending approval discovery deliberate

Offer a separate opt-in metadata panel for the cockpit's existing
private SQLite store, pinned by file and workspace identity. Do not add
automatic lookup on mount, tab entry, F5, or interval refresh. Clear
outdated results on selection changes and drop late results. Reuse the
CLI observation contract instead of creating a new approval path.

### Identify backend timeouts without permitting more execution

The panel checkpoint's PowerShell witness failed after a verified image
lookup, with elapsed time near the original eight-second client budget.
The old error did not identify the failed phase. Distinguish lifecycle
phase deadlines and refuse unbounded output without relaying it. Allow
up to twenty seconds for the Docker daemon to create the known container
from its preloaded image, but retain the twenty-five-second attach budget
and existing worker/resource bounds. Do not retry, substitute an image
or take control of an unverified container. Treat the original failing
phase as unknown until measured.

### Capture inert, exact local documentation bytes separately from browsing

Keep the document command operator-only and require independent source
metadata and body pins. Store a single bounded private JSON envelope
with origin metadata represented by its digest. Link it into the
explicit private directory without replacing an existing file. An
independent offline read can compare the source, body and snapshot
digests, not authenticate the origin or authorize another request.

### Deliberately quote exact lines without a second fetch

Use a separate offline cite mode and hand it the bytes returned by
the existing custody verifier. Split on LF, distinguish CRLF without
conflating it with EOF, and hash the original full line including
any terminator. Bound selected complete lines and the escaped output;
never clip a line, render links, or treat a quote as authority.

### Treat forward Python dependencies as rooted filesystem candidates

Bind one reviewed source and one explicit import-root layout. Locate
only specifically named regular modules or packages, recheck identities
and exact bytes, and separate a package's possible submodule from its
runtime attribute. Ambiguity and dynamic Python stay unresolved rather
than falling back to execution or ambient resolution.

### Expand only explicit, unique Python base candidates

Use the same descriptor-confined snapshot and final stamp validation
across the small transitive walk. Do not probe possible from-members
in the walk. Represent depth and node cutoffs explicitly; report cycles
only over admitted parsed nodes, independently of traversal duplicates.

### Reconcile saved release evidence without elevating it

Review three independently pinned native reports with fixed v1 case
inventories and recomputed totals. Existing formats lack run IDs and
commits; always mark same-run and provenance unestablished. Keep host
readiness distinct from fixture success, and neither as release approval.

## Base installation smoke test

Use one dependency-light first-run command before heavier Docker, browser or
API rehearsals. Reuse the checked-in pricing case, engine and SQLite backup.
Report fixture outcomes only. A distinct allow/deny oracle and an untouched
source ledger are more useful than a pass that only imports the package.

## Normalize full provider turns before recording them

Keep one tool proposal per turn rather than implicitly selecting part of a
batch. Reject malformed event envelopes and ambiguous wire JSON. Snapshot
arguments before continuing the provider stream; the durable review is for
that snapshot. Keep tool-specific validation in the broker and demonstrate
compatibility with direct and wire fixtures, not a model download.

## Own the local inference connection at the task boundary

Keep the standard-library HTTP decoder and base install. Attach it to one
explicit async loopback connection, retain a separately owned shutdown
descriptor and enforce a total request deadline. Closing the task must also
close the network path, even if the response body still has bytes outstanding.
Apply provider validation only after the bounded HTTP body is complete.

## Separate advertised MCP schemas from authority

Allow a deliberate one-tool preview and pinned verification for trusted stdio
peers. Exhaust the bounded listing to reject duplicate selected names. Pin the
canonical advertised input schema and show only normalized field metadata; do
not emit descriptions, invoke tools or treat a matching pin as permission.

## Bind an existing MCP read to a separately reviewed input schema

Reuse exact paged tool discovery in the existing operator-facing clients.
Offer a per-call schema pin only for read_text, after existing scope checks;
keep the unpinned read compatible and enforce path and input bounds. Do not
wire preview or verification to invocation.

## Separate cockpit navigation from task and review actions

Use an F2 command field with exact slash verbs. Return focus to the selected
view or control. Unknown input is cleared and not echoed, and no command can
become a prompt, run something, open a protected proposal or decide a review.

## Terminal task history

Reuse the operator's workspace-bound keyset query with a private in-process
cursor key and fixed ten-row pages. Only Search or Next page reads history; the
panel checks the original workspace identity around each query. A new Search
restarts pagination. Keep the quick selector and task actions separate rather
than making summaries actionable or expanding periodically loaded history.

## Web console focus navigation

Use a native disclosure with fixed focus targets rather than global shortcuts
or commands. Keep it within the unlocked shell and out of forms. Keyboard and
pointer navigation use the same closed set of DOM references; no jump submits
data, selects another task, or changes the approval state.

## Read-only local branch view

Use Git's [formatted ref listing](https://git-scm.com/docs/git-for-each-ref)
with a fixed local-head prefix and a one-record overflow sentinel. Validate
the listing before exposing it and reconcile the ordinary HEAD file with a
separate exact commit resolution. Merge diagnostics into the bounded parser
only for these two reads so skipped corrupt refs fail closed. No preview of
arbitrary refs, new broker grants, or mutation is part of the view.

## Compare pinned local branch history

Use the [Git symmetric commit difference](https://git-scm.com/docs/git-rev-list)
with side markers and an overflow sentinel. Only full, verified commit IDs
enter the revision expression. Count strictly parsed records rather than
reporting Git's truncated totals. Distinguish ancestor relations from a claim
about merge safety; never change the working tree or refs to compute them.

## Pinned changed-path metadata

Use [Git's NUL-terminated tree name/status output](https://git-scm.com/docs/git-diff-tree)
for two exact validated local commit IDs. Keep stderr separate so diagnostics
cannot be misread as unusual path data. Disable external diff, textconv and
rename detection; compare endpoint trees without staging, checkout, or a
claim about how a merge would resolve.

## Terminal Repository tab

Use the existing bounded asynchronous Git reads behind an explicit operator
pane. Listing captures the exact named tips and Git-directory identity.
Selections never run Git. Inspect reuses the local tip checks and discards
results for changed selections; errors require a fresh listing.

## Terminal comparison of test receipts

Reuse the offline two-receipt classifier in the already opt-in Test runs tab.
Selections are names from the displayed bounded inventory, never typed paths.
Compare only after a separate action; bind the private directory before and
after reading and discard results if the inventory or selections changed.

## Terminal saved recipe preview

Bind the configured file around the existing read-only snapshot calculation,
reject a recorded foreign workspace before constructing it, and retain the
recipe CLI's fingerprint encoding. Return only paths, timeout and fingerprints.
Keep execution and approval controls separate, and clear stale foreground results.

## Offline recipe-to-receipt comparison

Use the existing workspace-bound recipe fingerprint and inspect only the selected private start/result receipt. Report a mismatch as informational and distinguish incomplete from missing and corrupt. Do not extend the model or cockpit permissions.

## Preview one pinned Git file

Use literal tree entries, content-verified local blobs and a small in-process text diff. Keep content review separate from name-only inventory and from the model tools. Show mode-only and empty-file transitions explicitly, and never apply the preview.

## Terminal committed-text review

Keep the Repository metadata opt-in unchanged. A second startup flag permits a deterministic chooser over only the displayed changed paths, with a second explicit action and volatile output. Reuse the existing branch-file reader rather than creating new Git permissions.

## Offline static test input hints

Reuse the exact project test path rules and bounded Python walk. Compare only inspected candidate paths with the saved selection; frontier and unresolved counts limit interpretation. A loose selected test can be inspected at project root without inferring relative imports. No recipe mutation, execution or test-readiness claim.

- Show fixed Bash lifecycle history alongside the terminal cockpit's existing
  task views, but require separate opt-in and a deliberate read. Do not turn
  an offline evidence path into a general session selector, a broker tool, or
  a source of live controls. Pin metadata only on opening the cockpit.

- Measure fixed Bash session overlap using a barrier after each verified first
  reply and running-state check, rather than inferring concurrency from wall
  time or launching an arbitrary command. Use contrasting terminal outcomes
  and require separate teardown verification.

- Make task selection in the local CLI match worker selection. Preserve the old
  operator database-wide metadata inventory behind an explicit opt-in, not the
  default for an invocation with a workspace. Do not reuse another workspace's
  approval or implement task reassignment.

- Derive the bounded provider view on every turn from durable history rather
  than maintain a separate lossy checkpoint. Keep complete recent exchanges,
  report dropped turns, retain valid JSON wrappers for clipped tool data, and
  reject crossed or incomplete exchanges. No inference call for compaction.

- Add a bounded operator compile-only path separately from source AST
  navigation and isolated test execution. Return actual compiler state and
  error location, not compiler text or a claim that imports resolve.

- Add explicit fixed-shape table extraction alongside trusted local preview,
  rather than accepting arbitrary browser JavaScript or selectors. Return
  bounded visible cell text with selected-source provenance and fail closed
  on unexpected requests or unsupported structure.

### Named task workspace selection is independent from authority

Use an explicitly named private file to pin only the workspace directory. Keep
the task database, model configuration and approvals explicit. Restrict the
selector to existing task commands; retain the original identity on the ledger
check and validate the actual directory descriptor on every workspace file-tool
open. If a workspace moves or is replaced, make the operator select it again;
never reconnect old tasks to a new directory automatically.

### Connector authoring starts with a working, independently implemented peer

Provide a small raw stdio fixture and a separate SDK client exercise. Reuse
the runtime's schema review and pre-authorized call helpers rather than
creating another connector loader. The fixed fixture and cleared environment
make the example reproducible; neither displaces isolation for external code.

### Qualify an offline build before accepting project input

Build the fixed standard-library zipapp twice and smoke-run one result in the
existing closed Python container policy. Require the builder itself to reject
a known incomplete package. Validate the returned archive on the host as data
and retain only a compact report. Do not turn this fixture into a workspace or
model-facing build tool.

### Recheck predecessor artifacts after an approval pause

Use the saved DAG and predecessor artifact digests as the only expected input
set. Publish missing initial members without replacing the existing names;
after seeding, absence is an error, not a cue to republish. Fail the workflow
node before provider execution when any name or bytes disagree. This requires
no schema or permission changes and keeps the original task audit intact.

### A foreground recurrence loop must claim only its own persisted job

Reuse the existing finite recurrence cadence and scope-free provider, not
the workspace-wide worker claim. Match schedule, workspace, job and original
tick event in the same transaction before starting work. Let the ordinary
worker settlement logic record the result. Do not retry a stale single-attempt
lease or use a poll command as fresh authority.

### Exercise SSH without setting up a remote account

Use the system OpenSSH client and a temporary loopback-only peer built with
one locked, optional AsyncSSH test dependency. Check real protocol failures
for both identities and non-status requests. This validates interoperability
without changing system config, adding a standing key, or taking a remote
target or arbitrary command as input.

### Preserve workspace identity across a portable SQLite recovery drill

Separate integrity from authority. A source-side size and SHA-256 pin stays in
the fixture orchestrator. Verify the bounded SQLite bytes before staging and
publish only to an absent private path. Retain the original runtime's workspace
binding; do not add a restore-time override or migrate approvals. The positive
and refusal branches exercise actual loopback service processes with one
synthetic database, not live state. No new dependency or schema change.

### Observe audit state and events together

A separately read task state can become paused or terminal after reading an
older event page. Use a single workspace-scoped, indexed ledger query for
the state and the next page in both SQLite and PostgreSQL. One extra row
signals another page without decoding it. Preserve existing SSE frames,
bounded reads, no-store/authentication and skill redaction. Last-Event-ID
advances a read only, never an approval or durable acknowledgement.

### Keep audit continuation explicit and local to the selected task

Keep the console cursor in memory only and advance it after a complete,
ordered frame whose wire ID matches its JSON event. Use a separate cancellable
read so a long response cannot disable Lock or task selection. Abort and
discard the session on explicit lock, selection change or rejected operator
authentication. Keep the existing 200 displayed-event cap. Do not silently
restart, poll, or infer that a request with no new events confirms task state.

### Separate the bounded CLI audit reader from the legacy event dump

Use the same single workspace-scoped state-and-page query under an explicitly
read-only SQLite connection or transaction-read-only local PostgreSQL session.
Do not initialize a database or construct an engine. Preserve the existing
event dump for established scripts; the new JSON Lines interface has a final
cursor and explicit stop reason. A default page needs no polling. The
optional follow mode is foreground only and writes no cursor to disk.

### Review JS/TS literal imports without running a resolver

Reuse only syntax observations from the existing enrolled parser. Probe a
fixed bounded list of ordinary relative files in the operator's workspace
rather than applying TypeScript or bundler precedence, following package
metadata or running workspace code. Report candidates and digests, not
excerpts or authority. Mark the report partial when one of its budgets is
hit; distinguish a blocked candidate from an absent file.

### Recheck a bounded JS/TS trail before showing it

Reuse the verified single-file syntax reader with the same enrolled parser
identity across the traversal. Inspect breadth-first, count the root in
the file budget, and de-duplicate paths by their exact digest. Follow only
single unblocked candidates. Recheck each visited source before reporting;
record explicit budget omissions and graph cycles without claiming a
complete or resolver-ordered graph.

### Inspect a pinned preview link without clicking it

Separate static destination review from interactive preview. Render exact
verified bytes in fresh Chromium with JavaScript disabled and no browser
network relay. The operator preselects the anchor label and both HTML pins,
and direct anonymous GETs go only to those two loopback paths. This can
check server-rendered route markup without treating handlers, redirects, or
client routing as authority to navigate.

### Separate gateway reachability from authenticated health

Keep the existing metadata-only Compose command unchanged by default. In
explicit probe mode, validate the published loopback binding and bracket an
anonymous health request with matched service observations; report receipt of
the expected authentication challenge separately from runtime health. Do not
open a new anonymous route or reuse the operator credential.

### Share selected Git review history without copying original history

Represent the approved selection as a disconnected two-commit Git bundle:
one root with the selected old bytes and a child with the reviewed new
bytes. Reopen in a new empty Git store, compare every indexed object to
the reachable graph and check the exact trees and file bytes. This preserves
a useful diff while omitting unselected project history and write authority.

### Expose the same read-only workflow explanation on mobile-width web

Use the existing bounded CLI projection through an authenticated GET tied to
the server's configured original graph root and store. Keep scheduling and
authorization separate; the web client requests progress explicitly, does
not poll it, and drops the snapshot when its scope changes.

### Opt into one Python-use directory at both broker boundaries

Do not add Python use lookup to the ordinary file-read catalog. Persist a
scope derived from the explicit workspace and original directory identity,
then require a matching launch selection. Reuse the bounded AST navigation
path and its normal digest-pinned lines. The model may name an identifier but
cannot name the directory, run code or infer a resolved symbol.

### Reserve one foreground workflow batch before starting any node

Use the existing transactional graph capacity and lease path to select
a bounded ready set for one explicit operation. Run those independent
fixture nodes without refilling on completion. Preserve per-node workspace
and approval enforcement and leave expired-lease recovery to the existing
single-node path.

### Keep the first durable reminder sink inside the SQLite fixture

A notice has one exact pending pin and one locally committed receipt.
Use the same lock as SQLite approval and task writers to prevent a
check-then-send race against those writers. A single state transition
avoids implying an external exactly-once guarantee. Keep correlation
metadata in private storage, expose only fixed text, and leave the
existing independent signed-review path unchanged. Do not enroll any
transport or extrapolate the SQLite result to PostgreSQL delivery.

### Observe tool lifecycle without executing extensions

Add exact opt-in audit declarations for the existing dispatch and
result commits. Use the tool broker and engine transaction as the
source of truth, not text, callbacks, or separately committed state.
Do not pass the notices back to models or allow them to alter tool
arguments, policy, approval, error handling or replay. Reuse the
workflow's original catalog fingerprint and plugin version checks.

### Bind offline CI job observations to one attempt

An exact run ID alone could conflate retries. Require the selected
attempt and job, exact PR/head, and independently reviewed job digest.
Separate an unknown stage, an incomplete capture, and a complete capture
with no non-success step. Use fixed fixture stage codes rather than
emitting log text or guessing the cause. Keep the default PR view and
runtime connector authority unchanged.

### Compose reviewed replacements as another review

Keep the existing candidate and source untouched. Use separate exact
reviews from the same clean selected baseline and reject overlapping
replacements rather than treating textual merging as authorization.
Publish one private canonical review using the existing no-overwrite
file writer. Existing verification and explicit materialization take
the combined digest; no second staging system or cross-directory
transaction is implied.

### Test review composition with two necessary fixes

Keep composition and execution separate. Use two generated independent
corrections with named tests and require the complementary failure in
each control. The existing preview and isolated runner bind and
authorize each test input separately; this qualification adds no tool,
Docker exception or model authority.

### Preserve exact snapshot encoding across test CLIs

The composed review fixture exposed a boundary between a Python
default integer and an explicitly parsed CLI float. Do not weaken
the hash or invalidate existing pins. Use matching explicit CLI
arguments and compare preview outputs across independent processes.
Only print the success witness after all cases pass without a
subtest swallowing a failure.

### Filter the audit view without reconstructing tool outcomes

Use only the already loaded selected task's bounded audit window and
closed notice schema. A marker may be the only part of an attempt in
the window. Render dispatch and result separately rather than pairing
by tool name. Reject extra fields and unknown states, hide declaration
names, and reuse the existing continuation and lock clearing paths.

### Page the projected receipt history without opening test output

Keep CLI search separate from existing inventory and explicit two-run
comparison. Recognize only versioned start/result metadata under one
private operator-selected root. Bind the cursor to the store identity,
normalized filters, page size and projected inventory; reject a changed
view instead of silently repeating or dropping rows. The cursor is
neither authorization nor a transactional snapshot.

### Keep checks separate from edits

Use the official Ruff program for real lint instead of treating AST or
bytecode compilation as lint. Pin the Linux/amd64 manifest and config ID
for 0.17.6 (MIT). Separate preloading from a no-pull lint run; send just
the reviewed bytes to a fixed, networkless, read-only worker. Discard
raw diagnostic messages and fix bodies. No dependency in the base
installation, recommended fixes, model tool, or hidden policy change.

### Verify Ruff identity across Docker image stores

Classic Docker resolves a config ID; a containerd-backed store can use
the exact manifest instead. Retain the registry digest and ordered
uncompressed layer hashes for image inspection. If the manifest is the
identity, require its digest, OCI media type and exact descriptor size.
Create from the immutable reference, then check the same image and
descriptor before and after execution. Report the observed identity
class in hosted CI without exposing inspect output.

### Report formatting separately from lint

On the pinned Ruff executable, check-only formatting over stdin
returns empty output for successful style checks and known exit codes
for formatted or would-change. Recognize only its fixed parse-error form
for the selected synthetic filename. Return a fixed state and optional
location; distinguish other failures instead of relabeling them as
syntax problems. Reuse the closed container policy, not a shell or fix.

### Stabilize the formatter's synthetic parser label

Ruff displays a target relative to its working directory when possible.
The format check set an absolute synthetic filename but expected an
absolute error label even when the file alias was under the worker's
working directory. Use one fixed relative synthetic filename so the label
agrees inside and outside that directory. Do not accept arbitrary paths
or fall back to interpreting worker errors as syntax errors.

### Give Python preflight one snapshot

Bind an explicit sorted selection to its workspace, byte hashes and
fixed check profile. Preview never probes Docker. Hold the confined file
observations across sequential checks, and verify the same socket and
image during isolated checks. Keep compilation evidence when Ruff is
unavailable, but stop dispatching the rest. Return no evidence if the
selected source changed during the checks.

### Search saved test outcomes in the cockpit

Reuse the offline CLI projection and its continuation checks. A terminal
search explicitly selects the existing private receipt store, an exact
snapshot and/or an outcome. Invalidate visible results when filters or
tabs change. A changed inventory during paging requires a fresh search,
not automatic retries or filtering a previously cached page.

### Hand a reviewed recipe snapshot to terminal receipt search

When both private surfaces are enabled, let the operator recheck a
successful preview and copy exactly its snapshot into a fresh search.
Reset the stale outcome and cursor, preserve the original workspace
binding, and wait for a new Search action. Do not infer any freshness
or authority from a matching prior receipt.

### Verify and stage a private SQLite checkpoint offline

Capture one bounded trusted single-file backup through a private
descriptor, verify the exact captured database in disposable scratch,
and show aggregate saved rows for the original workspace. Require an
exact fingerprint and a distinct private staging parent before
publishing the same bytes without replacement. Never open the source
in SQLite or switch the running runtime to the staged copy.

### Trace first-parent history for one literal Git path

Pin a local branch tip, compare along its first parent using Git's
name/status records, and project only exact matching path changes.
Bound work and output; include one lookahead for truncation. No
rename heuristics, blame or side-branch attribution. Recheck pins and
repository binding before returning the projection.

### Qualify the actual offline wheel

Use two clean source copies, a fixed build timestamp and an empty
offline cache with three content-pinned official build wheels.
Independently check the archive inventory, source bytes, RECORD,
optional dependency declarations and entry point. Verify wrong-hash
refusal before installing the exact base wheel and running it from
an unrelated directory. Report only fixture evidence.

### Verify ordinary CLI recovery after installation

Run the actual installed entry point for each operation rather than
calling the in-process first-run helpers. Snapshot only a generated
pending task. Distinguish approval persistence from the subsequent
write; reconcile exact files and audit records independently of the
reported task state. Do not add a runtime restore command.

### Carry a source search pin into terminal dependency tracing

Keep existing search scopes unchanged. Trace only a selected .py line
with an explicitly entered import root, through the existing bounded
walk. Verify the open directory against the cockpit's workspace scope
before reading. Project a small metadata view and suppress stale worker
results. Do not register another agent tool.

### Separate terminal tool observations from raw audit payloads

Use the already-loaded bounded selected-task window. Project only
validated ordinary broker records to fixed wording; leave optional
extension notices to the ordinary audit. Keep the filter local and
preserve the existing raw view and refresh rhythm. Never join a
dispatch to an inferred result.

### Put message ceilings in the trusted provider registry

Copy and validate optional per-profile limits in the existing SDK
registration path. Leave the default ceiling and task schema
unchanged. A saved task cannot raise the ceiling and a provider's
wire token options must not be derived from the runtime byte count.
Keep compaction and memory injection on the same byte budget.

### Bound routine terminal audit reads at the database

Read the task row by both ID and workspace, then the one summary
event needed for its state, the exact approval decision when applicable,
and at most forty audit rows in one read-only snapshot. Fetch only
those rows for display. Do not use the cache or snapshot to authorize
an operation; the explicit review action uses the existing path.

### Recheck a disappearing SQLite recurrence sidecar

SQLite can remove its [WAL and shared-memory sidecars on close](https://sqlite.org/wal.html).
A concurrent Linux metadata observation can describe the private
inode after its link count fell to zero. Retry only that observation
at the current optional path, at most three total observations.
Reapply all checks to a replacement; keep the main database check
strict. Do not change SQLite scheduling or introduce an outer lock.

### Inspect workflow handoffs without reopening the coordinator

Use a private SQLite store and one exact graph/node identity. Read only
direct predecessor artifact records and compare them against the
original confined inputs directory. Independently reobserve the saved
rows and staged bytes, then return only metadata. Do not invoke the
worker’s repair or write operations, or infer authorization.

### Keep terminal workflow handoff review explicit

Use the same independent read-only SQLite verifier as the standalone CLI.
Bind the selected store and graph root at setup, and require a complete ID
and node label plus a separate operator action. Report only bounded input
metadata and invalidate results on selection changes. Do not add inference,
an approval path or automatic observation.

### Keep PostgreSQL handoff checks on an explicitly selected socket

Use the existing schema and no mutable ledger. Pin one Unix endpoint,
verify the schema version, and compare two fresh committed observations
within one read-only transaction instead of using repeatable read, which
could conceal a late change from the second check. Keep the existing SQLite
path and output format. No TCP fallback or live privileged connector.

### Compare separate Git layers for one exact selected path

Keep the existing scoped git.inspect tool unchanged. Add an operator-only
view of raw HEAD, stage-zero index and worktree bytes, not the output of
a project diff driver. Interpret Git intent-to-add without mistaking its
empty index placeholder for an actual staged empty file. Reobserve both
mutable layers before publishing any text.

### Keep private worktree text separate in the terminal

The existing Repository and committed-text opt-ins retain their meanings.
Use a separate operator pane, explicit HEAD pin, and one typed path for
the already bounded worktree verifier. Do not scan dirty files or refresh
private text automatically. Render line endings visibly and clear stale
or hidden selections.

### Transfer reviewed connector configuration without transferring authority

Use a canonical single-profile bundle, separate from the active store.
Review validated configuration offline; compare exact input bytes again
before importing under a new name. Keep catalog and credential values out
of the bundle. Refuse existing destinations rather than merge or overwrite.

### Compare recorded recovery evidence before selecting a checkpoint

Distinguish exact historical event prefixes from divergent event histories,
and compare task, approval and queue records independently rather than
assuming they track the same changes. Use independently pinned copies
within the original workspace scope, never a live database or timestamps
as proof of order. Expose no private record contents or replay decision.

### Trace reverse Python candidates without guessing resolution

Invert only unambiguous local base candidates in an operator-selected
subtree. Show possible from-import members without including them in
reverse reachability. Include source and site digests, cycle evidence,
distance limits and omissions. Bind repeat reviews to all privately read
bytes and the original workspace without treating a digest as authority.

### Offer exact source selection when a bounded scan would be too broad

Bind each operator-selected source or test file independently to its
expected digest. Do not expand the selection or infer a relative package
context outside the import root. Preserve the scan option and its existing
results. Reordering the same explicit file list must not change the review.

### Recover a stopped disposable Compose service without replacing its source ledger

Transfer one exact known synthetic checkpoint into a distinct empty
state volume. Retain the workspace identity and control with a late
source-only marker. Compare the review card before approving it in the
restored instance; reopen the original read-only at the API action level
and never replay its pending review. Clean up only generated volumes.

### Qualify real local speech and require an exact file selection

Use the existing fixed Flite adapter and media validator for both stdin
and exact file input. Bind raw text and directory identities separately
from audio bytes. Install the distro package only in ephemeral CI if
missing, report actual versions and fingerprint, and ship no new
runtime dependency or voice asset.

### Pin Compose indexes and independently observe the selected image layers

Keep readable official image tags with exact index digests. Record both
supported Linux platform variants with config, manifest and ordered root
filesystem layer hashes. Check engine platform and layers rather than
assuming all Docker stores expose the same kind of image ID. Reobserve
the original service image IDs across recreation and volume recovery.

### Separate committed baselines from dirty worktree candidate reviews

Read a pinned current commit with trusted Git plumbing. Reuse strict
blob verification, retain CRLF and terminal-LF distinctions, and never
consult staged or working-file bytes. Publish an independently reviewed
data-only candidate outside the checkout with atomic no-overwrite rename.
Test approval belongs to the existing isolated runner.

### Share the bound read-only PostgreSQL observation endpoint

Reuse the same Unix-socket pin and server read-only connection for
workflow handoff and pending review, with separate schema-qualified
queries. Keep the pending cockpit opt-in and require deliberate reads.
Changing selection or navigation clears the result rather than silently
refreshing or keeping private metadata visible.

### Store the simulated outbox beside the exact PostgreSQL authorization record

Use one additive migration and the ledger's existing transaction lock.
Pending operation revalidation and the synthetic receipt commit share
that transaction. Do not retain credentials, synthetic signing keys,
message bodies or actions in the outbox. Keep delivery and authorization
as different records.

### Treat focused unittest execution as a distinct review

Keep the original discovery bootstrap and identity unchanged. Bind
canonical exact methods to a distinct bootstrap and snapshot. Verify the
whole method selection before running any selected method. Use the same
container limits, test receipts and cleanup, never a host fallback.

### Persist focused test selections separately from approval

Keep version-one recipe fields and direct discovery fingerprints. Use a
closed version-two record only for nonempty canonical case selections;
check the matching selected test files. Recompute the same runner pin in
CLI and terminal, never reuse a receipt as an approval, and keep wildcard
or command text out of recipe data.

### Keep crash diagnosis distinct from queue mutation

Join one exact job and workspace-bound task to a bounded window of tool
start and result markers in a single read-only observation. Match only
well-formed operation identities internally, return no raw events, and
call inconclusive histories out explicitly. Never change worker claims
or synthesize replay authority from the report.

### Review declarative changes before installing a plugin revision

Compare one exact installed version to one exact newer manifest of the same
plugin. Separate declaration differences from TOML formatting and revision
identity. Report names, changed field labels and differences in existing
scope requirements without exposing advisory text. Do not create a default
version, mutate or enumerate the store, or rebind an existing workflow.

### Separate actual Node test execution from candidate review

Keep previews and candidate archive review nonauthorizing. Add a distinct
operator-only run pin for the same captured-file selection, exact test arguments,
fixed immutable image, isolation policy and timeout. Supply only the captured
bytes, not the checkout or a ZIP extractor. Treat the actual test process exit
as observed data rather than parsing arbitrary TAP as an approval or assertion
attestation.

### Keep stale Node project runs distinct from invalid inputs

Own the run mismatch in the project runner and explicitly map its exception
in the CLI adapter. The direct module entry point has a distinct module
identity, so a project mismatch must not depend on the legacy snapshot
exception declared in the CLI module. The correction changes exit
classification, not the pin, backend policy or what the runner can execute.

### Stage one reviewed JavaScript package without npm

Accept only a closed subset of the npm-style tarball layout and decode
bounded regular members as data. Validate both archive identity and exact
member bytes before staging them under a fixed new node_modules tree. This
keeps the no-package pin compatible and does not add a package manager,
dependency resolution, module discovery or install script authority.

### Reuse observed container lifecycle without generalizing authority

Keep separate Node and Bash preview contracts and verification policies. Share
only the bounded local Docker transport, staged-file copy, pre-start and
post-exit verification sequence, and cleanup. The Bash adapter accepts a
reviewed file instead of interpolating command text, and adds a fixed
small writable scratch directory but no host workspace writeback.

### Verify the Bash image without relying on one Docker image store

The first hosted Bash run pulled the exact official index but stopped at
image verification before starting a container. Match the existing Compose
qualification: allow only the exact published index, platform manifest or
config ID to represent the local image; also require the approved Python
repository digest, Linux amd64, and the complete ordered layer chain.
Put the config, platform manifest and layer pins in the new run review
schema so earlier approvals cannot cross this policy change.

[Moby's containerd inspection path](https://github.com/moby/moby/blob/master/daemon/containerd/image_inspect.go)
reports a target descriptor as the image ID and can preserve a tag on
an already digested repository reference. Accept the exact published tag
in that representation, never a tag-only reference or an unrelated tag.

### Seed an independent local Git baseline rather than inheriting a checkout

Keep data-only snapshots compatible. For operator Git mode, bind the
destination type into a fresh review digest and construct a private,
parentless branch from the already validated blob bytes. This enables
ordinary local Git experiments without transferring source history,
remotes or workspace authority. Native linked worktree management for
operator checkouts and live GitHub mutation require separate review.

### Keep reviewed artifact bytes outside Chromium

Extend static link review with a separate explicit artifact mode, not
browser click or download authority. Pin the source HTML and expected
body, check the exact native anchor under the old passive routing model,
close that context and issue one anonymous local GET. Save only to a
new selected private binary file. Dynamic downloads, browser session
credentials and public URL retrieval need distinct designs and review.

### Validate a bounded package closure instead of running npm

The selected Node project's run contract can now bind a flat,
script-free set of two to four exact versioned local archives. Reject
duplicates, unsatisfied edges, cycles and archives outside named roots.
Do not resolve ranges or acquire packages. Retain the exact v1 run
fingerprints for both old modes and use v2 only for a reviewed set.

### Keep saved Bash selections separate from completed receipts

Save selected paths, timeout and workspace binding only. Reopen the
descriptor and bind its digest to the current approved Bash inputs;
keep the existing standalone Bash pin unchanged. Add an optional
write-once redacted exit receipt only after the existing Docker lifecycle
confirms removal. A failed receipt publication does not undo the run
or grant permission to retry it.

### Correlate a simulated deployment before exposing status

Reuse the existing bounded anonymous transport under a distinct named
Vercel fixture profile. Require a fresh profile pin for one deployment
GET and correlate the fixture response's three synthetic identifiers.
Return only normalized state and target. Do not equate fixture readiness
with application reachability or use it to authorize a deployment.

### Separate candidate admission from fixture execution

Use a closed vendor-neutral candidate document as the planning handoff,
not a model-generated invocation or a full-authority workflow config.
Reuse the durable DAG, per-node workspaces and the existing catalog binding
with no skills or notices. Keep an explicit review of bytes and destination
separate from both preview and the deliberate foreground batch. Start with
the built-in scope-free roles and private SQLite; no automatic scheduling,
external provider, dynamic profile or tool capability is introduced.

### Receive disconnected reviewed Git history

The pack exporter already independently reopens its output as a check.
Reuse that native object and topology verification in an explicit separate
receiver rather than forwarding a pack directly into another checkout. Bind
the transfer hash, synthetic base/tip and private destination in a fresh
review; independently reconstruct canonical commit bytes from the selected
trees before publishing a bare repository. Keep source-side export behavior
and provenance limitations unchanged.

### Keep TypeScript type checking distinct from syntax navigation

Reuse the currently pinned TypeScript distribution and isolated transport,
but separate its immutable entrypoint and enrollment. The operator selects
and digests the complete compiler input set. The worker's virtual compiler
host has no project filesystem, config, modules outside the selection or
arbitrary type paths. A numerical diagnostic is not evidence of executing
any checked code. Existing parser image and enrollment remain unchanged.

### Named Railway fixture uses a distinct closed read query

Reuse the bounded decoder, offline inventory and transfer, but do not add a
generic GraphQL backend or allow POST in the existing OpenAPI/Vercel GET
paths. Make the fixed query explicit in the Railway review fingerprint and
use fixture-only tenant correlation. Distinguish a GraphQL error envelope
from a synthetic deployment whose state is unsuccessful.

### Reopen Bash output without implicit persistence

Keep preserving redacted Bash receipts by default. Allow an operator to
save the existing foreground JSONL explicitly and reopen it in later
read-only processes. Use separate receipt and file hashes plus terminal
event reconciliation rather than treating an unterminated log as a job
result. Unicode code-point pages do not imply stream tap, terminal
emulation, scheduling or execution authority.

## Keep transcript paging in the local operator pane

Reuse the exact offline verifier instead of adding an output cache or a
runtime endpoint. One startup selection, an explicit read per page, and
ASCII-escaped display keep saved output distinct from live process control,
the task ledger and general test receipt metadata.

## Reuse the isolated lifecycle for reviewed PowerShell batches

Leave the fixed PowerShell qualification unchanged. Share its immutable
image enrollment, then use the common reviewed batch lifecycle and a
distinct strict container contract for operator scripts. Limit the
surface to exact selected text files and a fixed `-File` invocation.
Linux PowerShell Core evidence does not qualify native Windows execution.

## Use compiler identity for selected TypeScript references

Do not treat matching words as matching symbols. The explicit selected
anchor uses TypeScript's symbol identity and alias resolution under the
same virtual-tree constraints as the no-emit checker, but in a separately
pinned image. The older syntax and checking workers keep their exact
byte pins and protocols. Navigation results are locations, not edits.

## Separate reminder transport evidence from approval

Use a deliberately tokenless, one-use loopback peer to exercise the
shape of a fixed Telegram-style reminder without enrolling a bot or
touching approval state. Reuse the notice text and bounded JSON transport
contracts, not credential or task fields. Keep acknowledgement and
uncertain delivery distinct; neither is approval.

## Treat a shared-brain handoff as scoped data, not tool authority

Exercise the read through the existing curated MCP resource protocol
using the bundled stdio SDK peer. Validate the selected synthetic
project, room, revision and exact closed aggregate snapshot before
display. No live connection, mutable shared board or implicit approval
is added by this fixture.

## Pin identity revisions without tying them to permissions

Make the operator's stable ID and selected revision persist as one
exact standalone task event rather than reloading a mutable profile on
resume. Keep role selection deterministic and advisory text private.
The dedicated simulation sees no tool catalog and is not an enrolled
human, live memory identity, or a source of approval authority.

### Bind identities to exact v2 candidate nodes

Use the existing private candidate capsule instead of adding an identity
registry or mutable manifest path lookup. Keep the v1 digest and behavior
unchanged. The v2 review covers exact bytes, destination and fixture response
sets; admission persists workspace-bound identity events transactionally.

### Read visible fields from exact static HTML

Use one bounded anonymous loopback GET, then render pinned UTF-8 bytes
with fresh Chromium and scripts disabled. Select exact literal element
IDs instead of exposing selectors or evaluation to operators. Keep the
static mode separate from dynamic table, capture, click, link, and
artifact commands.

### Import exact text patches without Git mutation

Implement a bounded tracked-file-only Git text parser for patch intake.
Verify hunk positions, context, removed bytes and any supplied Git blob
IDs against the trusted selected checkout. Publish the existing canonical
review format rather than introducing a second apply mechanism.

### Separate terminal patch metadata from diff pages

Use the original trusted local checkout and the existing canonical review
verification. The cockpit lists changed paths only on explicit request.
A second action re-verifies and shows a bounded escaped diff page for
one selected path without enabling patch application or task approvals.

### Check local startup without opening a runtime connection

Run the doctor before creating a ledger or initializing an optional
surface. Inspect selected path metadata and only an existing SQLite
magic header. Separate present prerequisites from actual startup and
keep all reports free of private paths and values.

### Pin each synthetic deployment log page independently

Use a separate closed GraphQL mock operation for logs, not a change
to deployment status. Bind the existing synthetic scope, fixed query,
exact cursor and size together. Project only contiguous sequence,
fixed code and level; never surface diagnostic text or auto-page.

### Keep task handoff separate from history and execution

History helps find tasks; task handoff rechecks only the operator's
explicit full IDs in their chosen order. The SQLite read projects
only task and queue summaries and emits suggested inspection views
rather than runnable commands. The digest compares this specific
observation, including also hidden revision and queue timing anchors,
not the underlying event stream. Avoid importing a handoff, persisting
a session file, or attaching one to an agent. PostgreSQL, terminal and
web surfaces are not part of this CLI path.

### Keep the existing PTY owner during a one-shot client handoff

The second local process can submit one fixed action, not a general
terminal connection. The mailbox pins the fresh private directory
and deadline; the original process keeps its exact Bash terminal and
validates the same Docker identity again before sending its second
generated record. No claim of recovery after the owner exits. Keep
generic attach, arbitrary input, network routing, and credentials out
of this fixture.

### Prove a transitive install without broadening package inputs

Extend the existing isolated Python wheel runner with one fixed
two-package chain. The outer byte checks verify a complete explicit
offline lock; the pip refusal deliberately exercises a missing leaf
inside a separate scratch target. Insist that the valid target
contains exactly the expected versions and dependency metadata and
that fresh processes identify both actual import locations. Cover
an assertion regression after successful install. This is fixed
qualification, not lock generation, general resolution or a privilege
to install dependencies in a real project.

### Require an explicit opt-in for same-file review composition

Independent changes may target different lines of the same file.
Retain the default overlap refusal and add explicit selection for
every shared changed path. Compare exact positional bytes against
the common committed baseline instead of guessing hunk placement.
Reject line counts or endings that change and any doubly edited
baseline line. Keep the result in the existing canonical review shape,
with a fresh digest and no claim of semantic conflict resolution.

### Page exact sites without turning search into a text export

Lexical ranking is for relevance; the new literal command lists each
observed occurrence by position across bounded visible files. Keep
the page metadata-only, let the existing pinned line command open
text separately, and include unavailable inputs and cap reasons in
the result. Recompute a digest over the selected scope, file byte
hashes, and observed limits to refuse stale page offsets. No network,
persistent index, model calls, or existing search changes.

### Reuse exact literal search in the terminal

Use the same bounded scan as the CLI rather than an index. Carry the reported offset and scan digest only inside this view; page requests discard the prior selection and perform a fresh exact read. Run at most one scan at a time off the terminal event loop and bind rendering to the current query, view and generation. Retain the existing independently pinned line action, separate from location selection.

### Preview a pinned Bash recipe without a launcher

Reuse the existing Bash review computation and composite digest from one explicitly selected descriptor. Check its independent recipe SHA before reading selected workspace files. Display only the current file metadata and reviewed run reference. Keep all execution and approval actions in separate flows.

### Exercise the package manager rather than hand-assemble node_modules

The existing offline Node runner stages reviewed archive contents without npm. Add a separate fixed native npm qualification with a single direct local archive and a hash-locked transitive leaf. Compare missing and integrity-refused negative cases with the complete closure on fresh scratch. Preserve the existing reviewed project path; do not accept arbitrary package metadata or activate scripts.

### Separate lock metadata review from package installation

Validate the strictly bounded flat closure first, then require independently supplied metadata pins before reading a separately selected private archive directory. Reuse the existing read-only script-free archive decoder. Return declarations or verified archive metadata, never an install command or authority.

### Keep a linked candidate worktree inside the disposable copy

Seed one empty-history primary Git snapshot, then create a fixed relative linked worktree on its own branch. Use the original selection protections, distinct review digest, private staging and atomic no-overwrite publication. Reject unsupported Git without falling back to absolute links or source-shared Git storage.

### Exercise reminder transport and signing as separate trust paths

Compose the existing one-use loopback reminder and exact signed decision mechanisms without feeding receipt bytes into the broker. Keep the signing key in a separate process limited to one fixed synthetic proposal. Verify final ledger events and actual workspace effect after independent engine reopen.

### Agent-facing milestone and independent governance (2026-12-08)

Use the [broker-driven coding acceptance](AGENT_CODING_ACCEPTANCE.md) as the
integrated check, not as a substitute for broader terminal or provider
acceptance. Keep candidate work automatic within the fixture, and require
signed review only for protected publication. Separate completion evidence
from inference and resource budgets from grants. Governance triggers and
human clearance must live outside the model, workspace and notification path;
a hold requires real runner fencing and reconciliation, not a prompt or
status label. This adds constraints to the integrated release without replacing
earlier decisions or inventing Sanhedrin rules.

### Durable hold and uncertain effects (2026-12-08)

Use a separate local control store, sticky enrollment, signed role-separated
commands and a transaction-ordered generation fence. Blocking leases during
hold cannot silently time out into safe states. A detached peer may commit
after local cancellation; exact effect reconciliation is required before
release. A launch-time library flag alone would allow accidental unenrollment.
See [the coverage and open boundaries](GOVERNANCE_HOLD.md).

### Fence enrolled standalone executors and separate local control (2026-12-08)

Reuse the same coordinator and bind reviewed terminal actions to its open
generation as well as their content pins. Allow local cleanup while held;
treat unconfirmed create or remote cancellation as unresolved. Keep the
local signed control process separate from ordinary dispatch and reserve live
human-authentication and notification-delivery claims for independent evidence.

### Recover orphaned hold leases only toward unverified (2026-12-09)

Record owner identity (boot, PID namespace, PID, start time) inside the
lease transaction and let a local `governance-control recover` mark only
provably absent owners' stop-requested leases `unverified` during a hold. It
needs no signature because it never releases anything: it can only make a
lease require signed human reconciliation, which together with signed
clearance remains the sole release path. It belongs to the reconciliation
channel that must stay available during a hold. A false "absent" would
invite reconciliation while work is still live, so every uncertain
observation refuses and the coordinator itself rejects missing identity
regardless of the observer. Owner absence is not effect confirmation. Old
stores are not migrated on open; they stay unrecoverable rather than gaining
schema from an ordinary worker. Terminating a hung but live owner is deferred.

## Open seat: free inside the bound workspace (2026-12-10)

Directed by DJ Carriveau on 2026-12-10; Shaun's ratification is not recorded.
An operator may start a task with `--open-seat`. The task then carries the
`seat:open` scope, and the broker answers `allow` instead of `ask` for tools
whose scope is workspace-internal (`files:read`, `files:write`). Nothing else
changes: scopes must still be granted, `deny` rules and input validation
still apply, the workspace boundary still holds, any tool whose effect leaves
the workspace still asks, and the governance hold still stops the seat. The
default path is unchanged, so no existing approval behaviour moved. An open
seat cannot be combined with live review, a reviewed skill or a reviewed
identity. This is the first step of `docs/SEAT_BLUEPRINT.md`. New security
build-out is deferred by the same direction; existing protections are kept.

## Seat freedom: budgets, several calls per turn, reseat (2026-12-10)

Same direction as the open seat. Three changes, each with the default path unchanged:

- **Budgets are launch flags, not task data.** `--seat-budget open` gives the
  `local` profile large context, output, tool-result and preview budgets and
  a 300 s model call; `--wall-seconds` sets the whole-run limit (3,600 s by
  default under an open budget). These stay trusted launch-time bounds, so
  every process that runs a task (start, resume, worker) must pass the same
  values. Worker and recurrence leases follow `wall_seconds + 30`. Ollama
  token windows are derived from the byte budget (context bytes plus output
  bytes over 3, output bytes over 4) and never fall below the old
  8,000/2,000. Past the default output window the adapter asks for one
  whole reply instead of a stream: a stream is one frame per token, and the
  fixed 4,096-frame and 1 MiB caps would cut it near 16 KB. The adapter
  buffered the full reply before parsing either way. The web API and the TUI
  still build the runtime with the standard budget. The 100-turn cap is unchanged because PostgreSQL enforces
  it in the schema; raising it needs migration 9.
- **Up to 16 tool calls per turn in an open seat, run strictly in order.**
  Every other task keeps the original one-call contract, which
  `test_provider_boundary` still pins. All calls are
  recorded as pending first; each is checked by policy again when its turn
  comes, exactly like a single pending call, so `ask`, `deny`, governance
  fencing and crash handling apply per call. Every result, denial or start
  belongs to the oldest unresolved call. A single-call turn keeps its
  original event shape, message shape and operation hash; the call index
  enters the hash only from the second call on. More than 16 calls fails the
  turn before anything runs.
- **Reseat between runs.** `xenteck reseat TASK PROFILE` changes the task's
  model under the worker lock, refuses a running, finished or reviewed-fixture
  task and an unregistered profile, and records `seat_changed`. The event log
  is the whole conversation, so the next model continues from it.

### Fence direct MCP and PTY paths; settle self-ended failures (2026-12-12)

- **Land Codex's uncommitted fence work instead of rebuilding it.** The diff
  in Codex's worktree (15 files, SHA-256 `1cc0c67c...06e1`) already fenced
  the PTY fixture and the direct MCP peers on the existing coordinator.
  Thirteen files applied to c5cd06e unchanged; `engine.py` and `mcp_local.py`
  were merged by hand with the seat MCP work. The seat's `before_call` hook
  stays and runs just before the connector check.
- **A lease belongs to one task.** A nested MCP request may use the lease of
  the dispatch that started it, and only from that task. This is how a seat
  tool's MCP call is covered by the engine's tool lease without a second
  lease.
- **A peer is bound to the generation in which it was selected.** After a
  hold and clearance the operator's code must select the peer again.
- **Returned or raised by itself means known; interrupted means unknown.**
  Applied in `Engine._handle` and in the connector lane of
  `governed_surface.run`. Reason: every ordinary tool error left a blocking
  lease, and 63 of them stopped a governed runtime with no hold in effect.
  The coordinator is unchanged and still forces `unverified` when a hold
  committed during the lease. The terminal lane keeps its stricter rule.
- **A handler that cannot confirm its cleanup must say so.** An error marked
  `outcome_unknown` keeps the lease `unverified`. The seat shell marks an
  unconfirmed container removal this way, and a release that reports it
  keeps the worker lease `unverified`.
- **Leases left blocking outside a hold: signed review may settle them.**
  Put to Shaun on 2026-12-12 with a recommendation; his answer was "Whatever
  you think", so the recommendation stands as the ruling until he says
  otherwise. Signed human `reconcile` is accepted with no hold in effect, and
  `recover` may mark a provably dead runner's `active` lease `unverified`.
  Rejected alternatives: a non-blocking state (a later hold could then be
  cleared over work nobody reviewed) and raising the limit of 64 (it only
  delays the stop). `clear` still needs a hold; no key gained authority.


### Resume a task after signed review of its interrupted call (2026-12-15)

- **Ruling.** Shaun, 2026-12-15 8:00 AM Eastern, "Yes yes yes lol", to:
  "when you sign the review of a stuck call, the task continues and the
  model is told that call may or may not have happened".
- **Choice.** Name the tool lease in the task ledger in the same change as
  the start, and release only on `human_reconciled` for that lease. Taking
  the lease before recording the start also removes a window where a hold
  left a call started with no lease at all.
- **Rejected.** Releasing on clearance alone (a clearance is not a review of
  this call); re-running the call (its first run may have taken effect);
  treating a known-outcome lease with a lost result as released (nobody
  reviewed it); waiting instead of failing when resume comes before the
  review (left for its own decision).


### A resume before the review waits instead of failing (2026-12-16)

- **Ruling.** Decision `runtime_hold_changes_ruling_20261216`. Shaun was
  asked: "Each of these four next changes alters what your signature or the
  stop cord does, so the runs can't build them without your yes. Which ones
  may they build?" His answer, through the question card, reached the
  session on 2026-12-16 at about 6:44 AM Eastern: "Auto-recover
  (Recommended),Wait, don't fail (Recommended),Batch review". This entry
  builds "Wait, don't fail", described to him as: "A task resumed before you
  sign waits for your review instead of failing for good." Not approved:
  "Hold stops operator tools"; those commands stay as they are.
- **Choice.** A started call with no result whose own tool lease is still
  recorded as running (`active`, `stop_requested`) or `unverified` leaves
  the task in its state with its turns unchanged, records a
  `tool_awaiting_review` event once per lease, and runs neither the model
  nor the tool. The next resume after the signed review continues with
  outcome unknown, as decided on 2026-12-15. The queue worker settles such a
  job as waiting for the operator and does not claim it again, because it
  cannot see the review.
- **Kept failing closed.** No lease record, no hold coordinator, a lease the
  store never issued, and a lease that settled with a known outcome whose
  result was lost: nothing can review these, so a wait would never end.
- **No lease record, shown with real processes (2026-12-16, Opus 5.5 hourly
  run; test only, no change to this ruling's scope).** The way such a start
  arises outside a test is a runner with no hold enrolled that dies mid-call
  before the operator enrolls one. `tests/test_no_lease_record_real.py`
  builds on this ruling's words above ("A task resumed before you sign waits
  for your review instead of failing for good"): nothing can be signed for a
  call that never had a lease, so after enrollment the governed resume fails
  it closed, and the ledger's sticky enrollment refuses unenrolled work from
  then on, so no new start without a lease can arise in that ledger.
- **A lease whose owner is still alive, shown with real processes
  (2026-12-16, Opus 5.5 hourly run; test only, no change to the scope of
  this ruling or of "Auto-recover" and "Batch review").** Such a lease
  arises outside a test when the hold store is busy from the middle of a
  call until the run has ended (another program holding it locked): the
  call is fenced and neither lease can be settled, while the process that
  owns them lives on. `tests/test_live_owner_wait_real.py` builds on this
  ruling's words ("A task resumed before you sign waits for your review
  instead of failing for good") and on "Auto-recover"'s ("the runtime marks
  crashed runners' work for your review by itself. It releases nothing; you
  still sign"): a live owner is not a crashed runner, so startup recovery
  leaves its leases alone and the task waits; once the owner is gone the
  next startup marks them, and one signature ("Batch review") reviews both.
- **A resume while the runner still works the call, shown with real
  processes (2026-12-16, Opus 5.5 hourly run; test only, no change to the
  scope of this ruling or of "Auto-recover").** The ruling's words are "A
  task resumed before you sign waits for your review instead of failing for
  good." A task whose runner is still alive mid-call has nothing to sign
  yet: `tests/test_live_runner_busy_real.py` shows a governed CLI resume
  refused as busy by the task's worker lock before it reads the call, with
  no wait recorded, no lease issued and no peer started; startup recovery
  leaves the live runner's leases alone ("It releases nothing; you still
  sign", from "Auto-recover"), a signed review of the running lease is
  refused, and the runner finishes the call with its real result. The wait
  applies only once the runner that started the call has ended.
- **Rejected.** A new task state for the wait (more transitions for every
  surface to learn, and the ruling asked for the task unchanged); recording
  the wait on every resume (a busy queue or operator would fill the ledger);
  letting the queue retry a waiting task on each poll (one new worker lease
  per poll in the hold store, and a start checkpoint per poll).


### Governed processes run recovery by themselves at startup (2026-12-16)

- **Ruling.** Decision `runtime_hold_changes_ruling_20261216` (the same
  question card as "Wait, don't fail" above). This entry builds
  "Auto-recover (Recommended)", described to Shaun as: "On startup with the
  hold on, the runtime marks crashed runners' work for your review by
  itself. It releases nothing; you still sign."
- **Choice.** `governance_control.recover_at_start()` is `recover()` run once by a governed
  `resume`, `worker-once`, `worker-run`, `start` (without `--queue-only`)
  and the API server, before they take work; one JSON line on stderr when a
  lease was still recorded as running. A store that predates owner identity
  is reported and the process goes on; a busy store is retried for 5 s;
  other store failures stay fatal.
- **A busy store at startup, shown with real processes only (2026-12-16,
  Opus 5.5 hourly run; test only, no change to this ruling's scope).**
  `tests/test_startup_recovery_busy_real.py` builds on the ruling's words
  ("On startup with the hold on, the runtime marks crashed runners' work for
  your review by itself. It releases nothing; you still sign.") and on the
  choice above: with another process holding the store's write lock, a
  governed worker's recovery waits and then marks the dead runner's leases;
  past the 5 s window, or with the store held exclusively when it opens, the
  worker stops before it takes work and marks nothing.
- **Rejected.** Running it in every command (read-only commands such as
  `status` should not write the hold store); a quiet startup with nothing on
  stderr (the operator would not see what was marked); treating a legacy
  store as fatal (the ruling's scope says reported, not fatal); adding it to
  the cockpit and the 16 standalone operator commands (not named, and hold
  changes to those commands were not approved).

### Batch review: one signature for a named list of leases (2026-12-16)

- **Ruling.** Shaun, answering the question card in the attended chat; the
  answer reached it on 2026-12-16 at about 6:44 AM Eastern (decision
  `runtime_hold_changes_ruling_20261216`). The question: "Each of these four
  next changes alters what your signature or the stop cord does, so the runs
  can't build them without your yes. Which ones may they build?" He selected
  "Batch review": "One signature reviews a named list of stuck calls at once,
  instead of one signature per call." His other selections in the same answer
  (auto-recover, wait-don't-fail) are built separately; "Hold stops operator
  tools" was not selected.
- **Choice.** Keep the one `reconcile` action and let its detail be a
  comma-separated list of up to 64 `lease_id:evidence_sha256` entries, so a
  single review is just a list of one and every entry keeps its own evidence
  digest. 64 is the capacity, the most leases that can block at once. All or
  nothing in one store transaction; a lease named twice is refused. The
  control CLI's envelope limit goes from 2,048 to 8,192 bytes so a full list
  fits.
- **Rejected.** A new action name (an older store would refuse it anyway, but
  two names for the same review add a path to keep in step); one digest for
  the whole list (it would no longer say which record was reviewed for which
  lease); partial acceptance of a list (a person signing a list means all of
  it; applying part would settle leases under a signature whose other entries
  were wrong); "review everything blocking" without naming leases (the ruling
  says a named list, and a lease that became unverified after the person
  looked must not be swept in).
- **Unchanged.** Human key only; 120 s expiry; one-use command id; no
  generation change and no notification with no hold; `clear` still needs a
  hold and every blocking lease settled; a signature still means a person
  reviewed the record, not that an effect was undone; no key gained
  authority.
- **A running lease in the list, shown with real processes (2026-12-16,
  Opus 5.5 hourly run; test only, no change to this ruling's scope).**
  `tests/test_batch_review_running_real.py` builds on the ruling's words
  above ("One signature reviews a named list of stuck calls at once"): a
  call whose runner is still alive is not stuck yet, so a list naming it
  reviews nothing, and the refused bytes are not used up; once that runner
  has died and been recovered, the same signature lands.
- **A settled lease, an already reviewed lease and a lease named twice,
  shown with real processes (2026-12-16, Opus 5.5 hourly run; test only, no
  change to this ruling's scope).** `tests/test_batch_review_refusals_real.py`
  builds on the same words ("One signature reviews a named list of stuck
  calls at once") and on this entry's "All or nothing" and "one-use command
  id": a call that settled with a known outcome is not stuck, a call already
  reviewed is no longer stuck, and a list naming one lease twice is not a
  well-formed list, so each such list reviews nothing, not even the stuck
  call it also names, and uses up no command id; the same id then carries a
  list of stuck calls only.


### A signed command that meets a busy store (2026-12-16)

- **Ruling.** Decided by the attended chat (Opus 5.5) on 2026-12-16 under
  Grandpa's standing instruction "pick the best one and do it", as
  GOVERNANCE_HOLD.md's section of the same name records; it changes no
  promise of the hold. Recorded here by the 14:06Z hourly run, which builds
  only a test on it.
- **Choice.** `governance-control submit` sends the same signed bytes again
  for up to 5 s, only while the store reports itself locked or busy; opening
  the store is waited out the same way. Every other refusal is final. The
  one-use command id and the 120 s expiry are unchanged.
- **Shown with real processes (test only).** `tests/test_submit_window_real.py`:
  a separate process holds the store; a signed trigger is given up when the
  window runs out, before the store frees, and lands later from the same
  bytes; a wrong signature and a replay wait only for the store to open and
  are then refused at once. Measured with it: a command sent while the store
  stays busy past the window is refused as "store unavailable" even when its
  signature is wrong, because the CLI opens the store before it checks
  anything. Not changed.

### Row 10: a browser start that stays silent is started once more (2026-12-16)

- **Ruling built on.** The run plan's standing order (decision
  `runtime_run_plan_three_yeses_20261215`), Grandpa's answer, verbatim: "Yes
  absolutely let me know when to switch to opus cause I dont want to waste
  your usage on coding I have other plans". Its item 1 ends "Then CI must
  pass row 10 in several runs in a row"; row 10 failed again on 2026-12-16
  (pull_request run 49834004164). The fix was chosen by the 16:06Z hourly
  run under his standing instruction "Don't give me options. Pick the best
  one and do it." It changes nothing the governance hold promises.
- **Evidence.** In that run's test job, row 10's start was cut off at 30 s,
  the next browser start in the same job took about 23 s to its first page
  request, and later ones about 1 s; in four green runs that start took
  about 0.4 s. So a first start on a fresh runner can stay silent well past
  30 s and a second one does better. Why the first starts are slow there was
  not measured (cold files on a new machine is a reading, not a finding).
- **Choice.** A start that stays silent and running for its whole 30 s (no
  exit, no known cause in its error output) is stopped, its profile removed,
  and the browser started once more with a new profile and 30 s of its own.
  Only once: a second silent start fails with the named sentence and says it
  was the second start. A browser that exits while starting is never started
  again. The result of a page read after a second start carries `restarted`
  with that sentence; the row 10 probe prints it to stderr, so CI logs show
  whether the second start is ever used. The tool's bound is 105 s
  (2 x 30 + 40 + 5); the scoreboard's per-row cap is 120 s.
- **Also.** A command written after the browser closed its end of the pipe
  is now named ("the browser stopped", then the exit status) instead of
  escaping as a raw `ConnectionResetError`; that was the load-dependent
  failure of `RowTenFailureNote` seen locally on 2026-12-16.

## The solid room: one runtime, two rooms (2026-12-16)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`, recorded
  by the attended chat. Grandpa's words (10:50 AM Eastern, 2026-12-16),
  verbatim: "not sure if I love the docker anymore. I do, and I don't I think
  there's a place for it, but I'd like a version that's just more solid, even
  if I have to rent a computer and run it on a computer, you know what I
  mean, like a droplet or whatever." "the goal is to have basically, like I
  said, like the app that's running, that you're running on right now. And
  maybe like take some of the good things from Codex. Like, I wanted that to
  kind of be a starting point." "I wanted it something that was ours." "I was
  wondering if maybe forking it or having a solid version and a light
  version." Asked "Want me to write the solid room into the run plan and
  start building it?", he answered (3:11 PM Eastern, 2026-12-16): "Just like
  before, non stop write up a plan first so there's no drift and just keep
  pushing threw it, I like where your head is".
- **Choice.** One runtime with two rooms, not a fork of this runtime and not a
  fork of Codex. The light room (Docker on the operator's machine) stays the
  default and is not weakened. The solid room is a separate Linux machine
  reached over key-pinned SSH; the engine, ledger, hold store and keys stay on
  the operator's machine. The rules (P1 to P10), the promises, the limits and
  the label plan are in [SOLID_ROOM.md](SOLID_ROOM.md).
- **Not in this ruling.** Spending money or renting anything (Grandpa rents;
  no Opie does). Signing the hold's stored state. Anything touching `main` or
  `dot/runtime-build`. Weakening the light room. Running the seat's shell or
  file tools directly on the machine the engine runs on.
- **Built on it: the room channel (run plan v7 A2).** `src/xenteck/room_channel.py`
  reaches the room only through the system OpenSSH client with
  `ssh_rehearsal.pinned_options` (P2), refuses root, the bench's own account
  and, unless marked a test room, the bench's own machine before anything runs
  (P4, P6), and stops a job with every process it started. No seat tool uses it
  yet, so nothing about the light room or the hold changes. Tests use a second
  ordinary account behind a real sshd on the same machine, made by
  `scripts/test_room.sh` and marked a test room (P4's test exception).
- **Built on it: the file wall, light room (run plan v7 A4, part 1).**
  `tests/test_file_wall.py` keeps the audit's file-wall probe as a permanent
  test: 25 hostile paths (parent paths, absolute paths, a link to an outside
  file, a linked folder, a hard link, `.env` top and nested, `.git` top and
  nested, `.ssh`, NUL) worked by the seat itself through the real engine, every
  one refused, nothing outside the workspace read, written or created. Test
  only: no runtime code, so nothing about the light room, the hold or the
  solid room changes. The solid room's file tools (A4 part 2) join the same
  table when they land.
- **Built on it: the solid shell (run plan v7 A3).** `--seat-room FILE` picks the
  solid room (P1); the shell's five tools run on the room with the light
  shell's names, fields and limits (P9); every tool without a room version
  refuses there (P5). One choice is mine, not Grandpa's, made to keep P7 honest
  before the gateway exists: an open seat runs room commands without asking
  only when the room's settings say `"network": "closed"` and the room's own
  probe confirms its firewall refuses outbound packets (`shell:room-closed` in
  `policy.WORKSPACE_INTERNAL`); a room making no claim asks for every command.
  The hold's promise is unchanged: a hold stops the seat's processes on the
  room, and an unconfirmed stop leaves the lease unverified for signed review.
- **Built on it: the solid files (run plan v7 A4, part 2; 2026-12-17).** Same
  ruling, same words: Grandpa asked for "a version that's just more solid" and
  answered "just keep pushing threw it". In the solid room the seat's file
  tools act on the room's workspace (P3) and never on the bench (P4, P5), with
  the light room's names, fields, scopes and risks (P9). Choices that are mine,
  for Grandpa or the attended chat to strike: (1) the room runs the light
  room's OWN file code, sent with every call and loaded from memory, rather
  than a second implementation of the path rules, so the two rooms cannot
  drift apart; the price is about 43 KB (compressed to about 11 KB) per call
  and a Python 3.11 or newer on the room. (2) Each file tool's time limit is
  the light one plus 30 seconds for the network round trip. (3) A room's
  refusal is reported with the light room's exception class only for built-in
  classes; anything else is `RoomError`. The hold's promise is unchanged: the
  hold is checked before each call is sent, and a write whose answer never came
  is outcome unknown, so its lease waits for signed review.
- **Built on it: the solid scoreboard (run plan v7 A5; 2026-12-17).** Same
  ruling. `docs/SEAT_SCOREBOARD_SOLID.md` runs the light board's sixteen probes
  with the seat built for the solid room, against a test room. Rows whose tools
  have no room version yet are PARTIAL with the reason (P5, P10), never PASS;
  nothing about the light board, the hold or the rooms changes.
- **Built on it: Git on the room (run plan v7 A6, part 1; 2026-12-17).** Same
  ruling, same words: Grandpa asked for "a version that's just more solid" and
  answered "just keep pushing threw it"; the run plan (v7, item 8) asks that
  "the seat's worktree, commit and pull-request tools ... run on the room" and
  that "seeding the room workspace from the bench and fetching results back go
  as data (bundle or archive), never executed on the bench". In the solid room
  the seat's Git tools run the room's own Git on the room's workspace (P3) with
  the light room's names, fields, scopes and risks (P9) and the light room's
  own Git code sent with each call, as the file tools do. Choices that are
  mine, for Grandpa or the attended chat to strike: (1) the forge stays on the
  bench, because it stands in for GitHub, whose keys would live there; the
  seat branch comes back as a Git bundle that the bench accepts only with
  exactly the seat branch and its base, opens into a private staging
  repository, checks with `git fsck --strict`, and fetches into the forge with
  object checks, without forcing and atomically (the light room's push is not
  atomic; this is stricter). (2) Seeding is an operator step,
  `solid_git.seed`, which sends the operator's current branch as one bundle to
  an empty room workspace; its command line is A10's `room seed`. (3) The
  room's Git is the fixed path `/usr/bin/git`, as the room's Python is
  `/usr/bin/python3`. (4) A seed or an exported seat branch is at most 8 MiB as
  a bundle. The hold's promise is unchanged: the hold is checked before each
  call is sent and before the forge is changed, and a worktree or commit whose
  answer never came is outcome unknown, so its lease waits for signed review.
  (5) Trusted Git in `seat_git.py` runs with no automatic housekeeping
  (`maintenance.auto=false`, `gc.auto=0`, `receive.autogc=false`), in both
  rooms: newer Git (2.56 on the CI runner) starts `git maintenance` detached
  after a fetch, push or commit, a process that outlives the tool call and
  changes the repository behind it. This takes nothing from the light room.
- **Built on it: dependencies on the room (run plan v7 A6, part 2; 2026-12-17).**
  Same ruling and the same plan item ("its dependency install run on the
  room"). `--seat-packages` now offers `deps.install` in the solid room too,
  with the light tool's contract: the operator's allow list and wheelhouse on
  the bench, pip on the room with no index and no network, packages found by
  later room jobs. Choices that are mine, for Grandpa or the attended chat to
  strike: (1) the whole wheelhouse is sent for each install, as the light room
  mounts the whole folder, bounded at 64 wheels and 32 MiB, and removed from the
  room when pip ends; (2) the room's own `python3 -m pip` does the install, so a
  room needs `python3-pip`; (3) the install does not use the allow-list gateway
  (A7) at all: the light room's install has no network, and this keeps it so.
  The hold's promise is unchanged: checked before the first wheel and before
  pip starts; an unanswered upload is outcome unknown.

## The acceptance check: what a finished task's record may claim (2026-12-16, plan v7 B2)

- **Ruling built on.** Run plan version 7, item 7, under Grandpa's standing order
  of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non stop
  write up a plan first so there's no drift and just keep pushing threw it, I
  like where your head is" (decision `runtime_solid_room_ruling_20261216`). The
  plan's writer put the audit's no-cost fixes, this one among them, in plan v7
  as ordinary lab work and told Grandpa, who can strike them; at 5:07 PM
  Eastern he answered "Nope thats perfect thank you" when asked about adding
  one more item, and plan v7 stands as written.
- **Choice.** A task may carry the operator's acceptance check, fixed at
  creation: a command that must exit 0 in the seat's room, files that must
  exist there with expected text or SHA-256, or both (`src/xenteck/acceptance.py`;
  `start --check-command`, `--check-file`, `--check-text`). When the seat gives
  its final answer the engine runs the check through the seat's OWN tools,
  `shell.run` and `file.read`, so it runs wherever they run: the light room's
  container and file wall; in the solid room the room machine for the command
  (tested against a test room), and where a tool refuses (the solid room's
  files, before A4 part 2) the check fails closed. Nothing of it runs on the
  bench in the solid room (P4, P5).
- **What the record says.** Every task that finishes verification records one
  `acceptance` event: `passed` (the operator's check passed, or a trusted
  verifier that checks the work itself said yes), then `verified`; `failed`,
  and the task fails with "acceptance check failed"; or `not_checked`. A task
  with no check and no checking verifier still completes on its non-empty
  answer, as before, but its record no longer says `verified` (until today the
  command line's verifier answered yes for every non-demo task, so every such
  task was recorded as verified).
- **The hold.** The check runs under one tool lease of the hold coordinator,
  like any tool call, so a hold stops it and nothing runs while held. A check
  interrupted with its lease still reviewable makes the task wait, unchanged,
  as "Wait, don't fail" does for a started call (decision
  `runtime_hold_changes_ruling_20261216`); the queue does not claim it again.
  After a person signs the review of that lease, the task checks again from
  the start. ONE DESIGN CHOICE OF MINE, FOR GRANDPA OR THE ATTENDED CHAT TO
  STRIKE: a check is the operator's own verification, not a call the model
  asked for, so after the signed review it runs again rather than being
  recorded as "outcome unknown" the way an interrupted model call is (ruling
  `runtime_row14_resume_ruling_20261215`). An operator whose check command has
  effects should make it safe to run twice. Without a hold coordinator an
  interrupted check fails closed, like an interrupted call.
- **Not changed.** What the hold promises; clearance still needs every blocking
  lease settled; the check gains no authority the operator did not give at
  creation, and the model can neither see nor change it.

## The seat's working brief and one nudge (2026-12-16, run plan v7 B1)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`: its scope
  names the working brief ("Includes the allow-list network gateway and the
  working brief"), from Grandpa's answer of 3:11 PM Eastern, 2026-12-16: "Just
  like before, non stop write up a plan first so there's no drift and just keep
  pushing threw it, I like where your head is". Run plan v7 item 6 describes it:
  replace the one-sentence system prompt with a standing brief, keep the
  untrusted-output sentence, add one bounded nudge.
- **Choice.** Only working open-seat tasks (the operator-selected seat,
  `seat:open`, with workspace writes: the seat and its helpers) get the brief, built by trusted code from the seat's own configuration
  (`src/xenteck/seat_brief.py`): what the seat is, its room (the light room's
  container shell, no shell, or the line another room's shell states for
  itself; never a room it was not told about), its offered tools by family,
  how to work and when to stop, ending with the sentence every task has always
  had. Every other task (fixtures, reviewed skills and identities,
  second-opinion reviewers, which are open seats without writes, and tasks
  without the open seat) keeps that sentence alone, unchanged.
- **The nudge.** When an open-seat task that was offered tools answers its
  first turn with text only, the runtime records `work_nudge` once and the
  model reads, after that answer, a fixed runtime message asking it to do the
  work with its tools or give its answer again. The next text-only answer is
  taken as it always was. A seat under second-opinion review is not nudged: its
  text-only answer goes to the reviewer as before. The nudge never repeats and
  grants nothing: policy, approvals and the hold are unchanged.

## The allow-list gateway (2026-12-17, run plan v7 A7)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`. What was
  proposed to Grandpa on 2026-12-16: "Take from Codex the network rule (nothing
  out unless switched on, then only to listed domains)." His answer, 3:11 PM
  Eastern: "Just like before, non stop write up a plan first so there's no
  drift and just keep pushing threw it, I like where your head is". The
  decision's scope: "Includes the allow-list network gateway and the working
  brief." Run plan v7 item 9 describes it: a bench-side HTTPS CONNECT proxy,
  standard library only, default deny, the operator's list of allowed domains,
  the same address refusals as web fetch, every allowed and refused request
  recorded as a ledger event.
- **Built.** `src/xenteck/gateway.py`, configured in the room's private
  settings file (`"gateway"`), started on the bench with the solid room,
  reached by the room's jobs through `https_proxy`/`http_proxy` carrying their
  task's own key. Only `CONNECT` to a listed host name on port 443, resolved on
  the bench to public addresses only. Every request is a `network` event in
  the task's ledger; an allowed one is recorded before its tunnel opens or is
  refused. Keys are revoked and tunnels closed when the task's run ends. A
  gateway needs a room whose network is closed.
- **Three choices of mine, for Grandpa or the attended chat to strike.**
  1. *The list is the switch.* A room with a gateway keeps the closed room's
     scope (`shell:room-closed`), so an open seat runs its commands without
     asking, and those commands may reach the listed hosts. Reading "nothing
     out unless switched on, then only to listed domains" as: the operator
     switches it on by listing hosts. The other reading (every command asks
     once any host is listed) would end every background job at each ask.
  2. *Port 443 only, CONNECT only.* No plain HTTP and no other port, even to a
     listed host. A later change can add listed ports; nothing needs one yet.
  3. *A request with no live key* (a straggler after a run ended, or a program
     that dropped its proxy settings) is refused and recorded, marked not
     attributed, on every task that holds a key at that moment, because the
     gateway cannot tell which of them sent it; with none, it is counted on
     the gateway.
- **Not changed.** What the hold promises (the gateway adds a refusal after a
  hold; it releases nothing); the light room (its shell still has no network
  at all); `web.fetch`, which still asks for every fetch.

## The browser on the room (2026-12-17, run plan v7 A8)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`. Grandpa,
  10:50 AM Eastern on 2026-12-16: "I'd like a version that's just more solid,
  even if I have to rent a computer and run it on a computer". What was
  proposed back: "Solid room = a whole separate rented Linux machine is the
  room; the agent gets a full shell and real tools inside it; the Sanhedrin's
  side (the cord, the keys, the record) lives on a different machine it cannot
  touch." His answer, 3:11 PM Eastern: "Just like before, non stop write up a
  plan first so there's no drift and just keep pushing threw it, I like where
  your head is". Run plan v7 pins P3 ("Every seat tool that runs a program or
  touches a file runs on the room: shell, file tools, git, dependency installs,
  browser, local MCP peers") and item 10: "Chromium starts on the room, not on
  the bench; the runtime still fetches and checks every request, or routes it
  through the gateway."
- **Built.** `src/xenteck/solid_browser.py`: with `--seat-room`, Chromium runs
  on the room as the room's account through one SSH connection per start
  (the room helper's `browser` operation relays its DevTools pipe); every
  request the page makes is still decided and fetched by the runtime on the
  bench, by the light room's rules, unchanged. The browser is a job on the
  room, stopped and confirmed gone when its page ends.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *The runtime fetches, not the gateway.* Of the plan's two ways, the page's
     requests stay with the runtime on the bench (the light room's rule: the
     approved page's own origin only, from the checked address), so the room
     needs no network for the browser and the result is the same in both rooms.
     The task's gateway is not given to the browser.
  2. *`--seat-browser` means the path on the room* when `--seat-room` is set; the
     bench does not check it (it cannot see the room's files); the room refuses
     a path with no executable there.
  3. *The time limit is the light one plus 30 seconds*, as for the room's file
     tools; the room ends the browser by itself after that limit.
  4. *The room's profile lives in `/tmp`* (a private folder, as in the light
     room), not in the job's folder: Chromium aborts when its profile path is
     long enough that its socket path passes 107 bytes. The job's folder records
     the profile so the job's cleanup removes it too.
- **Not changed.** The light browser's behaviour (its code was only split into
  steps the room version overrides); what the hold promises (the room browser
  stops with the hold and is confirmed gone, or its lease waits for signed
  review); the gateway; the light room.

## MCP peers and skills on the room (2026-12-17, run plan v7 A9)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`. Grandpa,
  10:50 AM Eastern on 2026-12-16: "I'd like a version that's just more solid,
  even if I have to rent a computer and run it on a computer". What was
  proposed back: "Solid room = a whole separate rented Linux machine is the
  room; the agent gets a full shell and real tools inside it; the Sanhedrin's
  side (the cord, the keys, the record) lives on a different machine it cannot
  touch." His answer, 3:11 PM Eastern: "Just like before, non stop write up a
  plan first so there's no drift and just keep pushing threw it, I like where
  your head is". Run plan v7 pins P3 ("Every seat tool that runs a program or
  touches a file runs on the room: shell, file tools, git, dependency installs,
  browser, local MCP peers") and item 11: "Local stdio peers start on the room
  through the channel. In the solid room no peer process runs under the bench
  account."
- **Built.** `src/xenteck/solid_mcp.py`: with `--seat-room`, each of the seat's
  MCP peers starts on the room as the room's account for each call, through one
  SSH connection (the room helper's `peer` operation, with the browser's frames
  and relay), and is stopped and confirmed gone when the call ends; the light
  room's contract code (pin, listing bounds, hold check before the call) runs
  unchanged over that connection. `src/xenteck/solid_skills.py`: the project's
  skills are read in the room's workspace with the light room's own skill code;
  the operator's skills stay on the bench.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *The seat may not be able to change the peer.* The light room requires a
     peer's files to sit outside the workspace because the seat can write the
     workspace. On the room the seat can write whatever the room's account can,
     so the room refuses a peer whose command, working folder or argument paths
     that account could change (the path, a file's folder, any folder on the
     way, as written or through links; a sticky folder such as `/tmp` counts
     only when the sticky bit does not protect the entry). The operator puts
     room peers in a folder owned by root or another account.
  2. *`--seat-mcp` names paths on the room* when `--seat-room` is set; the bench
     checks only their shape (it cannot see the room's files), and the working
     folder defaults to `/` instead of the operator file's folder.
  3. *One peer process per call*, as in the light room (`LocalPeer` starts one
     per call too); the room ends it after its time limit plus 30 seconds.
  4. *Peers get no network from the bench.* The room's own rules apply to them;
     the task's gateway stays the shell's. A peer that needs a listed host is
     Missing.
  5. *Skills are split by where they live*: the project's from the room's
     workspace, the operator's from the bench. A skill only in the bench's
     checkout is not the seat's and is not listed.
- **Not changed.** The light room's MCP peers and skills (the code paths only
  gained a client hook, a scope filter and a render step, with the same
  results); approvals (an `ask` tool still waits for the operator in the solid
  room); what the hold promises (a room peer stops with the hold and is
  confirmed gone, or its lease waits for signed review); the gateway.

## Room lifecycle and the room host guide (2026-12-17, run plan v7 A10)

- **Ruling built on.** Decision `runtime_solid_room_ruling_20261216`, as quoted
  in "MCP peers and skills on the room" above; Grandpa's answer, 3:11 PM
  Eastern on 2026-12-16: "Just like before, non stop write up a plan first so
  there's no drift and just keep pushing threw it, I like where your head is".
  Run plan v7 item 12: "`room check` (reachable, pinned key matches, account is
  not root, not the bench's own machine unless marked a test room, python3 and
  git present, workspace folder, free disk), `room seed`, `room fetch`, `room
  reset` (clears the room's workspace between tasks). `docs/SEAT_HOST.md` gets
  "Layout C: solid room on a rented machine" with the exact commands for a
  fresh Ubuntu box, including the firewall for P7. Costs are named, never
  incurred." Not in the yes: renting anything (Grandpa rents).
- **Built.** `xenteck room check|seed|fetch|reset` (`src/xenteck/room_admin.py`)
  and the host guide's Layout C.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *Fetch is files only.* The room leaves out `.git` anywhere, links and
     special files; the bench refuses them too and unpacks into a new private
     folder only. A `.git` folder unpacked on the bench could run hooks the
     next time Git is used there; Git work comes back through the seat's pull
     request (the forge's checked bundle).
  2. *Fetch carries at most 8 MiB compressed* (one SSH reply); larger
     workspaces are refused, not split.
  3. *Reset refuses while any job of the seat runs on the room.*
  4. *Check requires* Python 3.11+, Git at `/usr/bin/git`, bash and 1 GiB free;
     Node and PowerShell are reported, not required.
  5. *No hold on these commands*: they are the operator's own commands, and a
     hold on operator commands was not approved.
  6. *A refused seed takes back its bundle* (`SeatGit.seed`), and `room seed`
     refuses before sending when the room's workspace is not empty.
  7. *The guide recommends Google Chrome's .deb* for the room browser; Ubuntu's
     snap Chromium is Unverified.
- **Not changed.** What the hold promises; the light room; the seat's tools.

## Time and token counts of every model call (2026-12-17, run plan v7 B3)

- **Ruling built on.** Run plan version 7, item 13, under Grandpa's standing
  order of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non
  stop write up a plan first so there's no drift and just keep pushing threw
  it, I like where your head is" (decision `runtime_solid_room_ruling_20261216`).
  The plan's writer put the audit's no-cost fixes, this one among them, in plan
  v7 as ordinary lab work and told Grandpa, who can strike them. The plan's
  words for this item: "Per model turn: wall time, and token counts when the
  model server reports them (Ollama's counts, the OpenAI-compatible usage
  block). Per task totals in the task history and API. Unknown stays null."
- **Built.** Every model call the engine makes for a task records one
  `model_usage` event (`src/xenteck/model_usage.py`) in the same ledger change
  as what the call produced: `{"purpose": "turn" | "summary", "turn": n,
  "seconds": s, "prompt_tokens": n | null, "output_tokens": n | null,
  "outcome": "answered" | "failed"}`. The adapters read the counts from the
  reply: Ollama's final frame (`prompt_eval_count`, `eval_count`), the
  OpenAI-compatible `usage` block (`prompt_tokens`, `completion_tokens`); they
  travel on the `done` model event only (`models.Usage`). Totals of a task
  (`model_calls`, `seconds`, `prompt_tokens`, `output_tokens`,
  `tokens_complete`) are in its status (command line, `GET /tasks/{id}`) when it
  called its model, in every `GET /task-history` item (null for a task with no
  call) and on the terminal history view.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *What counts as a call.* A summary request is counted (purpose
     `summary`) though it is not a turn. A call that reached the model server
     and failed is counted (`failed`, its time, counts null). A call
     interrupted by a hold, a cancel or the task's own time limit records
     nothing; the hold's record covers it. A refusal by the runtime's own
     window check, or a failure before the request (no room for the prompt),
     made no call and records nothing.
  2. *Wall time is the bench's clock*: from the request to the end of the
     reply (monotonic), so it includes the network and the server's queue. The
     servers' own durations (Ollama's `total_duration` and the like) are not
     recorded.
  3. *Odd counts are recorded as unknown, not refused*: a count that is not a
     whole number from 0 to 2^31-1 (text, a fraction, a negative, true/false)
     becomes null and the call's answer is kept. The counts are the operator's
     record, not a contract, so a server's bookkeeping never fails a task.
     Between the adapters and the engine the check is strict: only a `done`
     event may carry counts, and only valid ones.
  4. *Totals sum what was reported*, null when no call reported that count;
     `tokens_complete` is true only when every call reported both, so a total
     over some calls is never read as a total over all of them. Totals are per
     task: a second-opinion reviewer, a child seat or a subagent is its own task
     with its own totals, not added into its parent's.
  5. *The model never sees the counts* (the model view ignores these events),
     and nothing in the runtime decides anything from them: no token budget or
     limit was asked for and none was added.
- **Not changed.** What the hold promises; the model view; the scoreboards;
  every byte limit; the light and solid rooms.

## The tamper-evident record (2026-12-17, run plan v7 B5)

- **Ruling built on.** Run plan version 7, item 15, under Grandpa's standing
  order of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non
  stop write up a plan first so there's no drift and just keep pushing threw
  it, I like where your head is" (decision `runtime_solid_room_ruling_20261216`).
  The plan's writer put the audit's no-cost fixes, this one among them, in plan
  v7 as ordinary lab work and told Grandpa, who can strike them. Item 15, as
  written: "Each ledger event carries a hash chained to the one before; a
  verify command reports the first broken link; a signed export of one task's
  evidence (Ed25519, an operator evidence key kept outside any workspace).
  Existing stores keep working and are reported as unchained from before the
  change."
- **Built.** Every event the ledger appends carries a link: the SHA-256 of its
  task, sequence number, kind, stored payload text and time, and the link of
  the event before it in the same task (`src/xenteck/ledger_chain.py`, written
  in `Ledger._append` inside the store's write transaction). `xenteck evidence
  verify|export|check` (`src/xenteck/evidence.py`). SQLite stores gain the
  column when the runtime opens them; PostgreSQL gets migration 10.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *One chain per task*, not one chain for the whole store. A task is the
     unit that is exported and reviewed, and tasks are written independently.
     A whole deleted task leaves no gap in any chain; only a signed export of
     it (checked with `check --db`) shows it is gone.
  2. *The link is not keyed.* Anyone who can write the store can rebuild every
     link after an edit, so the chain alone catches edits that did not rebuild
     it (a careless or partial edit, a bad restore, a bug). What pins the
     record against a deliberate rewrite is a signed export kept somewhere the
     store's writer cannot reach, checked against the store later. A keyed
     link would need the key on the bench at every append, where the engine
     already runs.
  3. *Old events are sealed, not trusted.* A task that already had events when
     its store was upgraded starts its chain from a digest of those events, so
     an old event changed after the upgrade breaks the first link; what
     happened to them before the upgrade cannot be known and is reported as
     "unchained from before the change". Their count is in every report.
  4. *An event without a link after the chain began is a break*, not an old
     event. Only an older build of the runtime writing to an upgraded store, or
     a hand edit, makes one.
  5. *The export holds the whole record*, every stored payload of the task,
     private ones (skills, agent identities) included, plus the task row as it
     was at export time (the task row itself is not linked: its state and turn
     count change). It is a new 0600 file in a private folder outside every
     workspace the store records, signed over its canonical JSON with the
     domain line `xenteck-evidence-v1`. `check` takes the public key from the
     operator, never from the file. An export larger than 64 MiB is refused.
  6. *The evidence key* is an unencrypted PKCS#8 PEM Ed25519 private key: one
     file, 0600, one link, owned by the operator, in a private (0700) folder,
     outside every workspace the store records. The runtime never makes or
     stores it; `docs/SECURITY.md` shows how to make one with OpenSSL.
  7. *No hold on these commands*: they read the store read-only and write only
     the export; a hold on operator commands was not approved.
- **Not changed.** What the hold promises; what the ledger records (the same
  events, kinds and payloads); the model's view of a task; approvals. A
  signature on an export says what the store held when it was exported; it
  approves nothing and is not a signature on the live store.

## Small tool gaps: folders, file.move, file.delete, nested .env masks (2026-12-17, run plan v7 B4)

- **Ruling built on.** Run plan version 7, item 14, under Grandpa's standing
  order of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non
  stop write up a plan first so there's no drift and just keep pushing threw
  it, I like where your head is" (decision `runtime_solid_room_ruling_20261216`).
  One of the audit's no-cost fixes the plan's writer put in plan v7 as ordinary
  lab work and told Grandpa, who can strike them. The plan's words: "`file.write`
  creates missing parent folders inside the workspace; add `file.move` and
  `file.delete` (workspace-confined, same risk level as `file.write`); mask
  nested `.env` files in the light shell as the top-level one is."
- **Built.** `src/xenteck/workspace.py`: `entry(path, create=True)` for
  `file.write`; `file.move` and `file.delete`, scope `files:write`, risk `ask`
  (free in the open seat, approval otherwise, refused without `files:write`),
  the same path rules as every file tool; both served from the room in the
  solid room (`solid_files.TOOLS`, `WRITES`). `src/xenteck/shell_tool.py`:
  `_env_entries` masks every `.env` / `.env.*` file and folder below the top
  one, and the top-level `.env.*` files. Scoreboard row 6 now moves and
  deletes with the seat's own tools in both rooms.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *Folders `file.write` makes are private (0700)*, like the files the tools
     make (0600); each one is opened without following links right after it is
     made. A failed write may leave the empty folders it made.
  2. *`file.move` moves one plain file only*: not a folder, a link or a file
     with other names (hard links), the same things the file tools refuse to
     read. It never replaces a file: the new name is a hard link, which fails
     when the destination exists, then the old name is removed (same inode, so
     bytes and mode are kept). Where the filesystem refuses links it renames
     onto a destination checked empty just before (only a program running at
     the same moment could race that). It makes missing destination folders.
  3. *`file.delete` removes one plain file*: never a folder (that stays a
     shell command) or a link.
  4. *The light shell masks `.env` and `.env.*` at any depth*, files with
     `/dev/null` and folders (a virtualenv named `.env`, say) with an empty
     tmpfs; the top-level `.env` keeps its old rule. A link of that name is
     left alone: inside the container it can only point at what the container
     shows, where the masks apply. The masked top-level folders (`.ssh`,
     `.aws`, `.codex`) are not walked. The shell refuses to start when a `.env`
     sits at a path the `--mount` syntax cannot carry (a comma, a space, a
     quote), is something other than a file, folder or link, or when the walk
     passes 500,000 entries or 256 masks; a folder the bench cannot read is
     skipped when the container runs as the same account (it cannot read it
     either), and refuses otherwise. As before, masks are set when a container
     starts: a `.env` made while a job runs is not masked in that job. A
     command that writes to a masked file writes into the container's
     `/dev/null` (a device ignores the read-only mount flag): nothing reaches
     the file on the host, as with the top-level mask since it was added.
- **The operator's move preview.** `tests/test_move_preview.py` pinned that the
  workspace offered no `file.move` tool, from the time a move was only an
  operator preview. Plan v7 adds the seat's own `file.move`, so that line now
  checks that a preview still authorizes nothing (the source stays) and that
  `file.move` has `file.write`'s scope and risk. The preview's own stricter
  selection (it also protects `AGENTS.md`) is unchanged; `file.move` follows
  `file.write`'s rules, which do not protect `AGENTS.md`.
- **Not changed.** What the hold promises (an unanswered room move or delete is
  outcome unknown, like a room write); the light room's other rules; the solid
  room's shell (its workspace is seeded from Git, so untracked `.env` files do
  not travel there; it does not mask).

## CI actions pinned by commit; the front pages refreshed (2026-12-17, run plan v7 item 16)

- **Ruling built on.** Run plan version 7, item 16, under Grandpa's standing
  order of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non
  stop write up a plan first so there's no drift and just keep pushing threw
  it, I like where your head is" (decision `runtime_solid_room_ruling_20261216`).
  Item 16, as written: "refresh the README top, `docs/ARCHITECTURE.md` and the
  CAPABILITY_MATRIX baseline so they present the open seat, the scoreboards,
  the hold and the two rooms; pin CI actions by commit SHA."
- **Choices of mine, for Grandpa or the attended chat to strike.**
  1. *Each action is pinned to the commit GitHub itself resolved its tag to*
     in this repository's own CI logs on 2026-12-17 ("Download action
     repository 'actions/checkout@v4' (SHA:...)"), so nothing that runs
     changes today; the tag is named beside each pin. Moving to a newer
     release is now a reviewed change to `ci.yml`, not something a tag move
     does on its own. `tests/test_ci_pins.py` refuses a tag or branch.
  2. *The capability matrix's table is not re-audited.* A new section above it
     states the seat's own evidence as of 2026-12-17 and says that where a
     row still lists as Missing something a scoreboard row passes, the
     scoreboard is the newer evidence. No competitor claim was added.
  3. *The README no longer points at draft PR #1* (the older `dot/runtime-build`
     branch); it names `claude/runtime-build`, where work lands after green
     hosted CI, and says `main` stays untouched until independent acceptance.

## Load-dependent tests (2026-12-17, run plan v7 item 16, part c)

- **Ruling built on.** Run plan version 7, item 16, under Grandpa's standing
  order of 2026-12-16 for that plan (3:11 PM Eastern): "Just like before, non
  stop write up a plan first so there's no drift and just keep pushing threw
  it, I like where your head is" (decision `runtime_solid_room_ruling_20261216`).
  Item 16, as written, begins: "fix the load-dependent test
  `RowTenFailureNote.test_a_browser_that_stops_is_named_by_its_own_sentence`
  (passed alone, failed in two full local runs: ConnectionResetError where it
  expects BrowserError)".
- **That test was already fixed.** `_Pipe.call` names a write to a closed pipe
  as `BrowserError("the browser stopped")` since the 16:06Z run of 2026-12-16
  (DECISIONS "The browser's second start", "Also"), before plan v7 was written.
  This run repeated the test 2,000 times against the live branch under load
  instead of changing it again (TEST_MATRIX "Load-dependent tests").
- **Choice of mine, for Grandpa or the attended chat to strike.** I read "the
  load-dependent test" to cover the one load-dependent miss hosted CI had shown
  and nobody had fixed: the console job's
  `scripts/preview-table.test.mjs` "actual Chromium refuses cross-origin and
  dynamic GET attempts without sending them" accepted a page that sends a
  request (pull_request run 49991393588, 2026-12-17, first sighting). Cause: a
  page's request reaches the tool's request handler on another path than the
  page's answers, so the table could be read, and the browser closed, before
  the request was counted. Nothing was ever relayed (the handler refuses it
  whenever it arrives); only the refusal was missed. Reproduced locally: a page
  that sends a request while its table is read was accepted in 4 of 40 runs.
- **Built.** Table extraction sends one settle request of its own after reading
  the table, from an isolated world of the page's main frame (so the page can
  neither see nor replace that `fetch`), answers it itself with 204 without
  relaying or counting it, and judges the page only once it has come back. It
  travels the frame's one request path behind every request the page sent
  before it. Same page, 40 runs: 0 accepted, every request counted at the
  judgment.
- **What that costs.** A page whose own Content-Security-Policy forbids
  same-origin connections (`connect-src 'none'`) is now refused in table mode
  (it was read before): the settle request is the page's own origin, and the
  page's policy applies to it. Refusing is the safe direction; the operator
  guide says so. Not ordered by the settle request, by reasoning and not
  tested: requests a page sends from its own workers, and anything the page
  does after the settle request returned (the browser is closed right after).
- **Not changed.** What the hold promises; the seat, rooms and runtime; the
  other preview modes (button, link, fields, artifact, screenshot) and the
  console app.

## Solid row 2 asks the room (2026-12-17, run plan v8 item 17)

- **Ruling built on.** Run plan version 8, item 17 [C1], under Grandpa's
  standing order for the solid room (2026-12-16, 3:11 PM Eastern): "Just like
  before, non stop write up a plan first so there's no drift and just keep
  pushing threw it, I like where your head is" (decision
  `runtime_solid_room_ruling_20261216`), and his yes to merge on green
  (2026-12-15, 6:57 AM Eastern): "Yes absolutely let me know when to switch to
  opus cause I dont want to waste your usage on coding I have other plans"
  (decision `runtime_run_plan_three_yeses_20261215`). Item 17 was found by the
  attended chat's check of plan v7 (room entry
  `opie_room_20261217_1444z_fable_check_of_plan_v7`): row 2 passed on a room
  whose account had no `pwsh`, because it read the host guide and never asked
  the room.
- **Built.** In the solid board, row 2 now asks the room account over the room
  channel, one program at a time and by its own name under the room's PATH,
  to run `python3`, `node`, `bash` and `pwsh`; each prints an answer it
  computed (the command holds `6*7`, never the product). A language is yes
  only when the room printed that answer; one not on the room's PATH is named
  so; one that ran without its answer is named with the first thing the room
  said. PASS only when all four answered. The pointer to `docs/SEAT_HOST.md`,
  Layout C, stays in the row's note. The light board's row 2 is unchanged.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The row
  asks the room as the test, not as the seat (`Rig.sh`, as rows already do to
  look at the room), so it still runs no task and its hold column still says
  so; the seat's own shell on the room is what rows 1, 3, 4 and 7 measure.
  (2) In CI, the room step gives the room account any of `node` and `pwsh` it
  lacks through `scripts/ci_apt_install.sh` (`nodejs`, `powershell`) and
  prints which program the room account finds for each of the four; if one
  still cannot be reached, the row says PARTIAL and names it, and the board
  check fails instead of passing. (3) PowerShell is started with
  `POWERSHELL_TELEMETRY_OPTOUT=1 POWERSHELL_UPDATECHECK=Off` so it tries no
  network from a room whose network is closed.
- **What I could not run locally.** This run's cloud box has no PowerShell,
  and installing one from its release archive was stopped by the session's
  safety check, so the local test room answered python, node and bash and
  named pwsh as not on its PATH (the row said PARTIAL, as it should). The
  committed board's row 2 line is the one a room with all four produces; the
  hosted CI room step is what checks it.
- **Not changed.** What the hold promises; the seat, both rooms and the
  runtime; the light board; the other fifteen solid rows (they matched the
  committed board in a local run, row for row).

## Hosted seats, keyed OpenAI-compatible connection (2026-12-17, run plan v9 item 19)

- **Ruling built on.** Grandpa's word of 2026-12-17, 11:55 AM Eastern: "Well
  thats good stuff and I have apis and api money, can you make it so we can
  add more api?" (decision `runtime_hosted_seats_word_20261217`), read by the
  attended chat as: build hosted seats as an operator opt-in, default
  unchanged; no Opie calls a real provider, spends his API money or handles a
  real key. Built under run plan version 9, item 19 [D1], rules H1 to H5 and
  H7, and his yes to merge on green (2026-12-15, 6:57 AM Eastern): "Yes
  absolutely let me know when to switch to opus cause I dont want to waste
  your usage on coding I have other plans" (decision
  `runtime_run_plan_three_yeses_20261215`).
- **Built.** `src/xenteck/hosted.py`: the operator's profile (label, https
  endpoint, protocol, model, key name, caps), the private key file and its
  checks, and `HostedOpenAIProvider`, the existing OpenAI-compatible protocol
  over HTTPS with a bearer key, standard library only. `--hosted-profile`,
  `--hosted-keys` and the explicit `--hosted` flag in the shared seat options
  (CLI, terminal UI, web API). New tasks on a hosted seat carry the profile
  `hosted`; the record gets a `hosted_seat` event naming provider, model,
  protocol and host before the run's first model call; `status` (CLI and
  API) shows it as `seat`; the seat's brief gains a model line saying where
  it runs and what is sent. The engine checks the hold once more just before
  a hosted request is written (`models.ADMIT`), and a hold during the call
  shuts the connection, as for the loopback adapter. `docs/HOSTED_SEATS.md`
  is started (item 22 finishes it).
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The
  endpoint must name the provider by DNS name: an address or `localhost` is
  refused. (2) The caps are required in the profile now, so its format is
  final; item 20 enforces them (until it lands they are read and checked
  only). (3) One process seats either a local model or a hosted one, not
  both. (4) A reply that contains the key is refused and not recorded.
  (5) A hosted refusal or failure is recorded with the runtime's own message
  (`provider failed: HostedRefused: ...`), never provider text; a call
  refused before its request was written records no model call. (6) The
  default key file is `~/.config/xenteck/hosted-keys.json`. (7) The bench
  connects to the provider directly; a machine that reaches the internet only
  through an HTTP proxy cannot use a hosted seat yet. (8) A hosted call's
  time limit follows the local model's rules (10 s, 300 s with an open
  budget, or `--model-seconds`).
- **Tested only against stand-ins.** Stand-in HTTPS servers on loopback with
  certificates made by the test, and a made-up key. Every real provider is
  Unverified.
- **Not changed.** The default (no profile and no flag: only a loopback model
  server); the local adapters; what the hold promises; both rooms; both
  boards.

## Hosted seats, spend caps and what the operator sees (2026-12-17, run plan v9 item 20)

- **Ruling built on.** The same word of Grandpa's, 2026-12-17, 11:55 AM
  Eastern: "Well thats good stuff and I have apis and api money, can you make
  it so we can add more api?" (decision `runtime_hosted_seats_word_20261217`),
  run plan version 9, item 20 [D2], rule H6: "A hosted task needs a cap
  (tokens per task, and tokens per day across tasks). Reaching a cap stops the
  task in a named state; it never runs on silently. Usage comes from the
  provider's own counts." Landed under his merge-on-green yes of 2026-12-15.
- **Built.** A new non-terminal task state, `CAP_REACHED`, reached only from
  `RUNNING` and left only for `RUNNING`, `FAILED` or `CANCELLED`. Before each
  model call of a hosted task (and before a summary call) the engine asks
  `hosted.cap_reached`: the task's own tokens against its cap, the provider
  label's tokens since midnight UTC against the day cap, or a last answered
  call with no reported counts. At a cap it records `hosted_cap_reached`
  (which cap, used, limit) and stops before sending. A task in
  `CAP_REACHED` goes on (recording `hosted_cap_cleared`) only when the check
  passes again: `xenteck raise-cap TASK TOKENS` (recorded with who raised it;
  refused unless above both the current cap and what was used; it goes
  through the hold's admission check, as `approve` does, and takes the task's
  worker lock), a profile with higher caps
  (recorded as a new seat mark), or a new UTC day. Status (CLI and API) shows
  the seat with its caps in force, the usage and the cap reached; the task
  history and its filter know the new state; the console's task view shows
  the hosted seat, caps, usage and a TOKEN CAP REACHED notice; a queued job
  waits for the operator on a capped task.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The
  state is named `CAP_REACHED`. (2) The day is the UTC day, counted over every
  task in the same state store whose seat mark names the same provider label.
  (3) One call may pass a cap by its own size (the request's output limit is
  not cut to fit); the next call does not start. (4) A provider answer with
  no token counts stops the task (`unreported`); `raise-cap` lets it go on.
  (5) Raising a task's cap is a CLI command only (`raise-cap`); the web API
  and console show the cap but do not raise it. (6) A queued worker does not
  pick a capped task up again by itself; the operator resumes it.
  (7) Raising the day cap is done in the profile.
- **Tested only against stand-ins**, as item 19. Postgres: the day count uses
  the same SQL as the SQLite store's task history, but no hosted test runs on
  Postgres (Unverified there).
- **Not changed.** The default; local seats (no cap applies to them); what
  the hold promises; both boards.

## Hosted seats, Anthropic Messages protocol (2026-12-17, run plan v9 item 21)

- **Ruling built on.** Grandpa's word of 2026-12-17, 11:55 AM Eastern: "Well
  thats good stuff and I have apis and api money, can you make it so we can
  add more api?" (decision `runtime_hosted_seats_word_20261217`). Built under
  run plan version 9, item 21 [D3], rules H1 to H8, and his yes to merge on
  green (2026-12-15, 6:57 AM Eastern): "Yes absolutely let me know when to
  switch to opus cause I dont want to waste your usage on coding I have other
  plans" (decision `runtime_run_plan_three_yeses_20261215`). No real provider
  was called and no real key was handled: stand-in HTTPS servers and made-up
  keys only.
- **What was read, and when.** On 2026-12-17 (between about 18:08 and 18:17 UTC), from
  Anthropic's documentation: "Create a Message"
  (platform.claude.com/docs/en/api/messages/create), "Define tools"
  (platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools),
  "Using the Messages API" (platform.claude.com/docs/en/build-with-claude/working-with-messages),
  "Stop reasons and fallback" (platform.claude.com/docs/en/build-with-claude/handling-stop-reasons),
  "Handle tool calls" (platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)
  and "Authentication" (platform.claude.com/docs/en/manage-claude/authentication).
  Taken from them: POST /v1/messages; `x-api-key`, `anthropic-version:
  2026-10-21` and `content-type: application/json` in the request examples
  (2026-10-21 was the only version value those pages showed; the create page
  lists the header as optional); `system` as a top-level string; turns of
  `user` and `assistant` with content blocks; a tool as `name` (regex
  `^[a-zA-Z0-9_-]{1,128}$`), `description`, `input_schema`; `tool_use`
  blocks (`id`, `name`, `input`); each answered by a `tool_result` block
  (`tool_use_id`, `content`) in the next user turn, immediately after the
  call and before any text; stop reasons `end_turn`, `max_tokens`,
  `stop_sequence`, `tool_use`, `pause_turn`, `refusal`,
  `model_context_window_exceeded`; usage `input_tokens` and `output_tokens`.
  NOT read: the versioning page and the errors page (their fetch was not
  approved in this unattended run); the API-keys page was not opened. So the
  cache
  fields of `usage`, the error body and whether older version values are
  still accepted come from the summary of a longer page, not its text, and
  stay Unverified with every real call.
- **Built.** `src/xenteck/anthropic_messages.py` (the wire form only: history
  and tools to a request body, a reply to model events) and, in
  `src/xenteck/hosted.py`, `HostedProvider`: item 19's transport (profile
  host, port 443, TLS verified for the name, public addresses only, no
  redirect, a reply holding the key refused, the hold's last look before the
  request is written, a hold shutting the call) moved out of
  `HostedOpenAIProvider` into one shared base, so both protocols run the
  same code. `HostedOpenAIProvider` keeps the bearer key;
  `HostedAnthropicProvider` sends the key in `x-api-key` and the pinned
  `anthropic-version`. `PROTOCOLS` is `("openai", "anthropic")`. Row 16 of
  both boards gains the keyed OpenAI-compatible protocol and the Anthropic
  protocol, each through a stand-in HTTPS provider with a made-up key.
- **Choices of mine, for Grandpa or the attended chat to strike.**
  (1) `anthropic-version` is pinned to 2026-10-21 in code, never from the
  profile (the profile's fields stay H2's six). (2) A reply the provider
  stopped short (`max_tokens`, `model_context_window_exceeded`, `refusal`,
  `pause_turn`) is never used: its tool calls do not run and its text is not
  taken as the answer; the task fails with the runtime's own sentence naming
  the stop reason (`provider failed: ReplyStopped: ...`). (3) Such a reply's
  token counts are still recorded on the failed call (`model_usage`, outcome
  `failed`), so the record and the caps count what it spent; this is a small
  engine change (`ProviderRefused.usage`) that applies to any adapter that
  sets it. (4) The prompt side of the usage is `input_tokens` plus
  `cache_creation_input_tokens` plus `cache_read_input_tokens` when present,
  so a cap counts every input token the provider read (cache reads are
  cheaper than that, so the cap errs toward stopping early). (5) The model's
  own reasoning blocks (`thinking`, `redacted_thinking`) are skipped; any
  other block type the adapter does not know is refused. (6) Tool calls with
  a stop reason other than `tool_use`, or `tool_use` with no call, are
  refused as malformed. (7) The history's tool-call ids are the runtime's own
  (`toolu_xt<turn>_<n>`), not the provider's: the record keeps calls by name
  and arguments, as for the OpenAI-compatible protocol. (8) An empty text
  turn is sent as `[no text]`, since the protocol refuses an empty text
  block. (9) No `temperature`, `top_p`, `top_k`, `thinking`,
  `tool_choice` or streaming is sent.
- **Tested only against stand-ins.** Every real provider is Unverified; the
  first real call to each is Grandpa's (item 22's check).
- **Not changed.** The default (no profile and no flag: only a loopback model
  server); the OpenAI-compatible protocol's behaviour (item 19's tests pass
  unchanged); the local adapters; what the hold promises; both rooms; the
  other fifteen rows of both boards.

## Hosted seats, Grandpa's check and the guide (2026-12-17, run plan v9 item 22)

- **Ruling built on.** Grandpa's word of 2026-12-17, 11:55 AM Eastern: "Well
  thats good stuff and I have apis and api money, can you make it so we can
  add more api?" (decision `runtime_hosted_seats_word_20261217`), run plan
  version 9, item 22 [D4] and rule H8: "The first real call to each provider
  is made by Grandpa's own hand with the check command (item 22). Until then
  that provider is labelled Unverified. Before writing a provider's sample
  profile, read that provider's current API documentation and say in the
  docs what was read and on what date."
- **Built.** `xenteck hosted check PROFILE [--hosted-keys FILE] [--seconds
  N]` (`hosted.check`): one small request (a fixed sentence, no tools,
  nothing from a workspace, at most 1,024 output tokens) under the same
  transport rules as a hosted seat; it prints that the model answered with
  its first words and the usage the provider reported, never the key; a
  refused key is said plainly without the provider's error text; a profile
  or key file it cannot use stops it before anything is sent.
  `docs/HOSTED_SEATS.md` now has the step-by-step, how Grandpa makes the key
  file himself, the check, and sample profiles for OpenAI and Anthropic.
- **Documentation read, 2026-12-17, by web fetch only (nothing sent to a
  provider).** OpenAI: the API reference page "Create chat completion"
  (endpoint, bearer key, tools, tool calls, usage; it marks `max_tokens`
  deprecated in favor of `max_completion_tokens`, which I learned from a
  summary of the page, not its verbatim text). Anthropic: the Claude API
  reference "Create a Message" and "Stop reasons and fallback". xAI: its
  documentation redirected to a site the fetch was not allowed to read, so
  no xAI sample was written.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The
  check is not counted against any cap and is not written to any task
  record. (2) The sample profiles carry placeholder model names; Grandpa
  puts in the model his account uses. (3) I did not change the `openai`
  protocol's `max_tokens`; the guide names it as the likely cause if
  OpenAI's check is refused on a reasoning model, for his word.
- **Not changed.** Everything a hosted task does; the default.

## Internet for the light room's terminal, built on a branch and not shipped (2026-12-17, run plan v8 item 18)

- **Ruling built on.** Grandpa's word, 2026-12-17, 9:56 AM Eastern: "Id like to
  be home for that lol, so remind me later tonight, but if the test is warented
  now its the right move, its gonna need terminal and internet, hold off on
  internet for now or if its a pain in the butt job maybe wire it up just dont
  ship, also a list of tools and such it would need plainly" (decision
  `runtime_light_room_internet_word_20261217`), recorded in run plan v8 as item
  18, BRANCH ONLY, DO NOT LAND. This is built on `opus/light-gateway` and its
  pull request is a draft titled "NOT SHIPPED: ...". It is not on
  `claude/runtime-build`; landing it needs a new word from him.
- **Built, as the plan pins it.** An operator opt-in (`--shell-gateway FILE`)
  puts the light room's containers on an internal Docker network whose only
  service the runtime offers is the existing allow-list gateway
  (`gateway.Gateway`, unchanged), listening on that network's bridge address;
  each container gets its task's proxy URL through an env file, never on a
  command line. With no setting, `--network=none` byte for byte as before.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The
  networked shell's scope is `shell:gateway`, not workspace-internal, so an
  open seat asks before every command that runs (policy.py says a networked
  shell must not share `shell:run`'s rule); the solid room with a gateway does
  not ask, so the two rooms differ here. (2) Before first use the runtime
  probes the network from one container for every TCP port this machine
  listens on for the bridge address and refuses if any but the gateway's
  answers; the operator closes them with the firewall rule in
  docs/LIGHT_GATEWAY.md. UDP is not probed. (3) `deps.install` never joins the
  network. (4) The CI sandbox job adds that firewall rule with sudo for its own
  network and installs `cryptography==51.0.0` there for the hold drill.
- **Not changed.** The light room's default; the gateway's rules; what the hold
  promises; the solid room.

## Internet for the light room's terminal lands (2026-12-24, run plan v11 item 34)

- **Ruling built on.** Grandpa's word, 2026-12-24, 9:22 PM Eastern, asked
  whether to turn on internet for the terminal: "Yeah, I mean, turn on the internet"
  (decision `runtime_plan_v11_yes_20261224`). This is the new word the
  2026-12-17 entry above said landing needs.
- **What lands.** The branch as built and tested, unchanged in behavior: only
  labels, this entry and the docs' status lines changed.
- **Not changed.** The default: no setting, `--network=none`. With the setting
  the seat still asks before every command; loosening that for tryouts is run
  plan v11 item 41, with its own test, not part of this landing.

## The tryout version: free inside, hard wall outside (2026-12-24, run plan v11 items 36 to 41 and 43)

- **Ruling built on.** Grandpa's words, 2026-12-24: at 9:13 PM Eastern "On the
  inside, you know, anything major, you know, I would like a verification", and
  "My outside protection's way more important than the inside"; at 9:40 PM "no
  you know what, you dont have to restrict it" (decisions
  `runtime_plan_v11_yes_20261224` and
  `runtime_tryout_no_restriction_word_20261224`).
- **Tryout mode is a mode, off everywhere else.** `xenteck tryout` alone turns
  it on. An open seat then uses `shell:gateway`, `web:search`, `web:fetch` and
  `web:browse` without asking (`policy.Broker(free=...)`), and the gateway's
  list may hold `any-public-site`, which lifts the list of names and nothing
  else: port 443, public addresses, a key per run and the record all stay.
- **A task can be a conversation.** The scope `seat:chat` makes the final answer
  end a turn (`WAITING_USER`) instead of the task. The operator's messages are
  delivered at the next step, in order. A failure or a stop ends the turn, not
  the conversation. Jobs live between turns.
- **One provider profile seats any of its models.** `hosted:MODEL` is the same
  profile, key, host, rules and caps with another model name.
- **A provider that turns a request away before working on it** (429, 503, 529)
  is asked again up to four times; a 500 is not, because it may have been
  billed.
- **Hosted models see plain tool names** (`shell_run`, not hex). Local seats are
  unchanged.
- **Choices of mine, for Grandpa to strike.** (1) No undo snapshots in tryout
  mode: a workspace with installed packages passes their size limit and every
  new conversation would fail. (2) The terminal gets a home folder that lasts,
  outside the workspace. (3) A model's web page is downloaded, never opened in
  the window. (4) The signed hold is used when the operator enrolled one and is not
  set up by the starter; Stop and Stop everything always work. (5) The seat image gained everyday tools and a C compiler.
- **Not changed.** Every other way to start the runtime; the light room's
  default of no network; the gateway's rules; the hold; the solid room.

## The solid MCP test waits to be seen (2026-12-25 UTC, run plan v11 item 35)

- **Ruling built on.** Grandpa's yes to run plan v11 (decision
  `runtime_plan_v11_yes_20261224`: "As far as what you said ... I'm probably
  going to go 100% with what you said. Yes."). That entry says this fix was in
  the two questions before the last one and was counted in, and that he was told.
- **Built.** The room-side test program stays up until the test has seen it.
- **Not changed.** What the test demands: the peer ran under the room's account
  and no other. No runtime code.

## Adding APIs in the chat window (2026-12-24, after Grandpa's first real call)

- **Ruling built on.** Grandpa, 2026-12-24, 11:16 PM Eastern: "where can i go to
  put a different api in, making that easy may be better lol".
- **What changed.** In tryout mode the hosted seat is a set of connected APIs
  (`connections.Connections`), added, changed and removed in the window. Each is
  still H2's profile file and H3's named key. A model is named `@LABEL/MODEL`;
  a name without a label is OpenRouter's, so older conversations go on. The
  starter no longer asks for a key in the terminal.
- **The key's way in.** From a password box in the page, over the loopback
  listener under the window's own code, into the private key file (mode 600).
  Every refusal is written by the runtime; a request it cannot read is refused
  without repeating any of it; no route returns a key. The page clears the box
  after each try and keeps nothing.
- **What adding one sends.** A list-of-models request with the key, and for
  OpenRouter `GET /api/v1/key`, because its list answers anyone. No model runs.
- **A third protocol, `responses`.** OpenAI's guide says its newest models need
  the Responses API for tool calls, and xAI's calls its chat completions address
  deprecated (developers.openai.com function calling and migration guides,
  docs.x.ai chat completions page, openrouter.ai key and limits pages,
  platform.claude.com list-models page; read 2026-12-24). A model's encrypted
  reasoning goes back with its tool results from memory only, never into the
  record; after a restart it is left out, which the guide does not promise works.
- **Not here.** Google directly: its models need a thought signature returned
  with each tool result (ai.google.dev, same day).
- **Unverified.** Every maker but OpenRouter's front door, until Grandpa uses it.

## Tryout mode: inside the room nothing is refused (2026-12-24, 11:48 PM Eastern)

- **Ruling built on.** Grandpa: "nothing should be refused. I don't need
  anything jamming it up ... I'll go back and nitpick it when I get to that
  point ... right now, the runtime itself doesn't need to be doing the decision
  making."
- **What had happened.** His first real job (a free model, over 50 turns): nine
  calls filled in slightly wrong were turned down as "invalid input" with no
  reason given, and the note about it was shown to the model as its own words.
  The model copied the note and came to believe its browser was blocked.
- **Now, in a conversation.** A slip is put right and the call runs
  (`policy.ToolSpec.tidied`), and the result says what was changed. A call that
  cannot run at all, because something needed is missing or there is no such
  tool, comes back with what was missing, and the window shows it.
- **His second run of the same job** (75 steps, stopped by him): terminal
  commands were handed to `shell.output` and sent back. A command given to
  another shell tool now runs with `shell.run`, and only that; policy judges the
  call that runs. It also spent eight minutes on one hidden address and never
  began the page, so the brief now says to stop after about five tries, say
  what was not found and finish the job; and the page reader says when a page
  builds itself with scripts.
- **His third run** (2026-12-25 00:51 Eastern, watched live): misplaced commands
  ran (11 in the first 45 answers), but the brief's sentence did not hold a small
  model, and it was lost on the same address again. So: every 15 answers in one
  turn the runtime adds a reminder with the request's own words, marked as the
  runtime's and recorded (`step_back`); it refuses and stops nothing. From the
  second on it is firmer, since at step 100 the model wrote "time to step back"
  by itself and went on digging. The file
  tools take `/workspace/...`, the name the terminal shows. The terminal's
  `/tmp` lasts between commands, as on any computer. It is a folder of its own,
  never inside the home or the workspace, because a command could put a link
  there and the next container would mount what it points at.
  Reading a background job without naming one reads the newest, or says that none
  was started.
- **A short shelf** (2026-12-25, his question why it trips five or six times before
  it starts: 5 of that run's first 10 calls were slips). A tryout model with a
  terminal was offered 35 tools; it is now offered 20, the everyday ones first.
  The last of them is `tools.more`, his idea ("hey, we've got more tools, but we're
  just keeping it slimmed down. If you need something, just ask"): the model says
  what it needs in a few words, and the fitting ones of the other 16 are on its list
  from its next step on. It grants nothing new. The 16 also run when called by name. A connected tool is always shown.
- **Time, guesses, and seeing the page** (2026-12-25). The first job finished (a free
  Nemotron model, 149 s, 19 calls, none refused) put a UTC time down as MST and a
  guess down as NORAD's word. A conversation's brief now gives the clock time and
  zone it began at, and asks for guesses to be called guesses. A page a model built
  opens in its own tab under `localhost`, while the window is only at `127.0.0.1`:
  to a browser two sites, so the page cannot read the operator's code from the
  window's storage or act in it, and its own storage works. `localhost` answers
  only those files, under a key made new at each start.
- **Files and eyes** (2026-12-25; he had asked several times what runtime lacks next to
  the big chat apps, and these two came first). What the operator attaches is
  saved in the workspace; what a model is shown is kept once more, under its own
  hash beside the record, so a later change to a file changes nothing the model
  saw. `picture.look` opens a workspace page in the headless browser under a
  made-up host: its own files come from the workspace, public https is fetched by
  the runtime from a checked address, nothing else is reached. Whether a model
  takes pictures is what its maker's list says; a model that does not is told so
  in words, and nothing is sent to it that it would refuse.
- **Skills the models write** (2026-12-25; his idea: the models should be able to create their own skills,
  "because I'm not going to do it", and the "runtime can prompt it"). The prompt is a template, sent once per
  message after a job of eight calls, or of three where one failed and a later one worked. He said the sign-off
  "I don't even feel is necessary, but if you do, then we can do that as well": built as one press, because a
  wrong skill misleads every later model and a web page's words could end up in one and stay. A draft is told to
  nobody, and the workspace's own `skills/` folder is not read in the window, so nothing gets in without his press.
  The model's tool list and everything before the question stay the same, so what its provider already read is
  not paid for twice; any other tool it calls then is dropped. The shelf is now 21 with `skill.save`.
- **Connected apps** (2026-12-25; "connectors or plugins like, you know, the way you got ... that's kind of big").
  An MCP address and a token, added in the window. His rules of 2026-12-18 for the two brains hold for every app:
  reading first, nothing that deletes or imports for a model, and he is shown what goes out before anything does.
  Whether a tool reads is the app's own word (`readOnlyHint`) unless its name says it changes something; with no
  word and no telling name it counts as changing. What he saw is saved and is what a model is told, so an app that
  rewords a tool later changes nothing until he looks again. Address and token are both kept as secrets, since an
  address can be as good as a key. A change whose answer never came is recorded as unknown and is not sent again.
  Written on the runtime's own checked https and not on the MCP SDK, which would follow redirects and resolve names
  by itself; it is tested against the SDK's own server. Tools go behind `tools.more` past eight. A seat's helpers do
  not get them. An app that repeats its token in an answer is not listened to.
- **A brain of its own** (2026-12-25; "just have a simple, fast MCP ... I would create a brain specifically only
  for that, the same way as Opie Brain is specifically designated for you"). The brain is a server of its own in a
  private repository, made from Opie Brain's code, and reaches the window as a connected app like any other: no
  second way out was built. What was missing is that a model does not look at a memory it was not shown, so the
  index of an app he ticks is read once as a conversation begins and stands with his first message, never among
  the instructions, since what one model stored another would otherwise obey. Off until he ticks it, for each app,
  because the index goes to whichever provider he picked: right for the runtime's own brain, not for a private one.
  A conversation that has begun keeps its beginning. An app that does not answer is named, so an empty memory and
  a silent one are told apart. Its three working tools stay on the model's list; the rest wait behind `tools.more`.
- **Deleting a conversation** (2026-12-25, "make them deletable and or editable"). Everywhere else the record is
  evidence and nothing leaves it. The tryout window is his own notebook, so there a conversation he deletes is really
  gone: its rows, events and approvals, its helpers', and the pictures no other conversation names, overwritten in
  the file. Files it made are his and stay. Refused while it works, and in any install that is not the tryout's or has
  the governance hold. Three things are not touched and may still hold words from it: a skill he kept, the seat's
  own notes, and a connected brain.
- **A picture too big for a model** (2026-12-25, his run at 15:25). The window had already sent a smaller copy of his
  5.4 MB picture, but the model opened the file itself, was refused for its size, and spent over a minute installing a
  picture library. Now `picture.look` opens a file of 3.5 to 7.5 MB in the headless browser and gives its whole view,
  smaller, and the words beside an attached picture say it is already in front of the model. No picture library was
  added: the browser is there anyway and opens a stranger's file inside its own sandbox.
- **Making pictures** (2026-12-25; the fifth item of his list). One tool, `picture.make`, over the OpenRouter key he
  already has and OpenRouter's own picture route (`/api/v1/images`), so no second way out and no second key. It costs
  money per picture, so the tool does not exist until he picks a picture model: the pick is his yes, and no card
  asks again each time. Ten for each of his messages is the runtime's bound on a model lost in a loop. A lost answer
  is recorded as unknown and is not sent again, since the picture may have been made and billed. Prices are a note in
  the window, not a promise: OpenRouter's list of picture models gives none, so the window shows what its page said
  on 2026-12-25 and then what the last picture really cost. Muse Image 2 is listed first: the most used there that
  day, one cent each, and it can change a picture. A model's own picture output in the chat route is not used.
- **Talking to it** (2026-12-25; "voice right away", he likes Whisper). Four open models were tried here on eight
  sentences of shop and computer talk, read by two made-up voices, clean and with machine noise mixed in at 10
  and 3 dB: cohere-transcribe-2.0-nano (450 million parameters, Apache 2.0, 2026-12-04) and Parakeet TDT 0.6b v3
  in full, the bigger Cohere Transcribe 2 and Whisper large-v3-turbo on three clean ones. For six seconds of
  speech on two processor cores: 1.1, 1.3, 2.4 and 28 seconds. Whisper's words were as good as the best, and it is
  too slow without a graphics card. With one of the two voices Parakeet lost "thou", "OKK" and "Rockwell",
  clean and in noise; the small Cohere kept them. Its own misses: "board" for "bore", ZNMG for CNMG, "Sanhedrin"
  about half the time. So the small Cohere it is; its maker puts it at 5.77% wrong words over nine English test sets, against 8.24
  for Whisper large-v3 and 6.95 for Parakeet. His own voice and room were not tried. `hearing.MODEL` is the one
  place that names the model. The engine (transcribe.cpp, MIT) is compiled code from outside, so it runs as a
  program of its own without a key in reach, and one that falls over takes no job with it. At true silence, a
  muted microphone, the model made up sentences, so such a clip is answered "nothing was heard" without asking it.
- **Preferences** (2026-12-25, 10:04 AM: "make sure it's editable ... I could see why one task would be different
  than another ... like a preference, like the way you have yours"). One text for every conversation and one for a
  single conversation, his to change at any time, in the model's instructions as his own words. Read fresh for
  each step, so a change counts at once; a provider then reads the instructions again once. The per-chat text is
  in that chat's record; the common one is a private file no command can write to. Remembering what happened from
  one chat to the next is a different thing and gets a brain of its own, an MCP server like Opie Brain (his
  words: "do it the way we did it ... a brain specifically only for that").
- **The bigger voice model** (2026-12-25, later the same morning). He asked about Whisper large-v3 (November 2023;
  the turbo tried above is its younger, faster form). Eight of the same sentences, one voice, machine noise at 10 dB,
  two processor cores. Of "bore", CNMG 432, 4140, 32 Rockwell, "eight thou per rev" and "Sanhedrin": the small Cohere
  got one right, Whisper large-v3 two and most of a third, the bigger Cohere three. A six-second sentence took
  1.3, 36 and 2 seconds. On a processor like his the engine's makers measured 19, 1 and 5 seconds of speech per second of
  work. So the bigger Cohere is what is used: 1.4 GB to fetch, about 1.8 GB of memory while it listens. Nobody
  got "32 Rockwell". Eight sentences by a made-up voice are few; his own voice decides.
- **In tryout mode** the workspace is the model's own: `.env`, `.git` and the
  like are no longer held back from its tools or made read-only in its terminal.
  A Git folder a model wrote can hold hooks, so do not run your own Git inside
  the workspace on the host.
- **OpenRouter's free models** are never stopped on tokens, and their tokens do
  not count against a paid model's cap. A paid model still pauses at its cap
  with a **Keep going** button, because that is his money.
- **Not changed.** The outer wall: public HTTPS only, this machine and its
  network closed, the key out of reach, every step in the record. Every other
  way to start the runtime.

## A provider in trouble does not kill a task (2026-12-25, run plan v11 item 37)

- **Ruling built on.** Grandpa's yes of 2026-12-24, 9:22 PM Eastern, to the question that named six
  things, the sixth being "fixes so a busy provider does not kill a job": "I'm probably going to go
  100% with what you said. Yes." (decision `runtime_plan_v11_yes_20261224`). The tryout version had
  built the part inside a conversation and the asking again; this is the rest.
- **Built.** A hosted task outside a conversation whose provider stays busy, breaks off, cannot be
  reached or refuses stops in the named state `PROVIDER_STOPPED`; `resume` continues it. Before, one
  HTTP 500 ended it `FAILED` for good. The record holds the kind of trouble, the HTTP status and the
  provider's short error code (letters and digits only), never its text.
- **"No request that may have been billed was sent twice"** is about the runtime: it never sends one
  again by itself, not from the queue and not through a subagent. The operator's `resume` asks the
  model again, and the provider may bill that; the status and the console say so before they press it.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) The runtime's own refusals (a
  private address, a wrong certificate, a redirect, a reply holding the key) and replies cut short by
  the model's limit or a content filter still end the task: waiting does not change them. (2) An HTTP
  408 and an error inside a 200 count as "may have been billed". (3) Trouble during a second-opinion
  review stops the task instead of counting as the reviewer's rejection; a fresh review starts after
  `resume`. (4) An Anthropic reply that cannot be read is now named the way the other protocol names it.
- **Documentation read, 2026-12-25, by web fetch only (nothing sent to a provider).** The error pages
  of OpenRouter, Anthropic and OpenAI, named in docs/HOSTED_SEATS.md. OpenAI's came as a summary.
- **Not changed.** Conversations; local seats; the caps; what the hold promises; how often and how long
  a busy provider is asked again.

## Replies word by word in the chat window (2026-12-25, run plan v11 item 39)

- **Ruling built on.** Grandpa's words of 2026-12-24, 9:22 PM Eastern: "100% on the chat window ... it's
  almost ridiculous not for it to have had one already" (decision `runtime_plan_v11_yes_20261224`), and
  the plan's item 39: "the reply appearing as it is written".
- **Built.** A conversation's model call asks for a stream; `hosted_stream.py` shows the text so far and
  puts the finished reply back together into the form each protocol sends whole, so the parsers, the
  counts, the caps and the record did not change.
- **A second reason, about money.** OpenRouter's page, read 2026-12-25, says closing a call that was not
  streamed does not stop the model and the whole reply is billed; closing a streamed one stops both at
  the providers it supports. Unverified against a real bill.
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) What he saw of a stopped or broken
  reply is kept in the record beside the reason and shown faded; the model is not shown it again. (2) An
  ending that could be the start of the key is held back until the next piece shows it is not. (3) A
  stopped reply's tokens stay uncounted, as before. (4) The model's own reasoning is not shown.
- **Not changed.** Every task outside a conversation, local seats, the hold, the caps.

## The seat's own GitHub (2026-12-25 UTC, run plan v11 item 42)

- **Ruling built on.** Grandpa's word, 2026-12-24, 9:13 PM Eastern: "I want to
  give it access to GitHub. Maybe we'll start a new GitHub just for this
  specifically" (decision `runtime_tryout_version_word_20261224`), and his yes at
  9:22 PM Eastern: "As far as what you said ... I'm probably going to go 100%
  with what you said. Yes." (decision `runtime_plan_v11_yes_20261224`; the
  question named "a new GitHub just for this" and "stopping for him only to
  publish, delete outside its folder, spend money, message anyone or write to
  the brains").
- **Built.** `src/xenteck/seat_github.py` behind `--seat-github FILE`, off by
  default; docs/SEAT_GITHUB.md says what was read and on what date.
- **In tryout mode.** `github:work` joins what an open seat does without asking
  (plan T3: "commits and pushes to its own branches in the tryout GitHub");
  `github:gate` does not. He connects, changes and removes the account in the
  chat window, beside the APIs screen and saved the same way (the attended chat's
  ask, room entry opie_room_20261225_0428z; his words that night on APIs: "where
  can i go to put a different api in, making that easy may be better lol").
- **Choices of mine, for Grandpa or the attended chat to strike.** (1) Two
  scopes: `github:work` asks outside tryout mode; `github:gate` (merge, make
  public, create) always asks. (2) Creating a
  repository asks, although it is always private: the plan says T4 covers what it
  does not list. (3) The settings file names the account, and a token that
  belongs to another account does nothing: a mistake with his main account's
  token cannot reach his real repositories. (4) No tool deletes, releases,
  comments or changes settings. (5) Clones go to `.worktrees/NAME` on
  `seat/NAME`, as the seat's own worktrees do. (6) This machine's Git never runs
  in a clone. Since tryout mode gives the model its Git folders (the entry of
  11:48 PM above), a program left running in its terminal could change a clone's
  configuration between a check and a Git command, and Git would run what it
  names here, beside his keys. Copying files instead of checking them closes
  that, and no setting of the model's refuses a push any more.
- **Not changed.** Every default: without the option no tool, scope or
  description differs. The solid room refuses the option (no version there yet).

## The tryout version rehearsed whole, from its one command (2026-12-25 UTC, run plan v11 item 43)

- **Ruling built on.** Grandpa's yes of 2026-12-24, 9:22 PM Eastern: "I want it
  to be fully 100% functional, just the way you said" (decision
  `runtime_plan_v11_yes_20261224`), and of 9:40 PM: "I just wanted this thing
  ready to rip when I was ready" (decision
  `runtime_tryout_no_restriction_word_20261224`). This is the repository part of
  the item; the laptop part is the attended chat's.
- **Built.** `tests/test_tryout_rehearsed.py` runs what the desktop icon runs
  (`infra/tryout/start.sh`, then `xenteck tryout`) in a home folder of its own and
  works the window by its routes: a stand-in model talks, searches, clones,
  downloads through the gateway, writes a program with a mistake in it, runs it in
  a real container, fixes it, commits with the terminal's own Git, pushes and opens
  a pull request, with no ask; a merge stops and asks. The maker, GitHub, the search
  service and the site are stand-ins on loopback with made-up keys, set in the
  test's own launcher; no option of the command can point it at one.
- **Two faults it found in the starter, fixed.** (1) After closing the window the
  icon refused to open it again for about a minute ("already using port"): the
  check counted connections the system keeps after a close. (2) Closing the black
  window, unlike Ctrl+C, ended the starter on the spot and left a model's programs
  running in their containers. It now stops the same way as Ctrl+C.
- **Not changed.** Every default, what tryout mode frees and what it asks for.

## The check proves a tool call (2026-12-25 UTC, run plan v11 item 36)

- **Ruling built on.** Grandpa's yes of 2026-12-24, 9:22 PM Eastern: "I want it
  to be fully 100% functional, just the way you said" (decision
  `runtime_plan_v11_yes_20261224`). Item 36 says "`hosted check` also proves one
  harmless tool call"; the item landed without that half, and the check still
  asked for one sentence with no tool in the request.
- **Why it matters.** A model that answers but cannot call a tool passes a check
  without tools and then cannot do a job. The plan said so on 2026-12-24.
- **Built.** Two small requests: call the check's own tool, then use the code
  word it gives back. The word is made up for each run, so an answer cannot hold
  it by luck or from an older run. What went wrong is said in one line. Replies
  may be 4,096 tokens (they were 1,024, which a model that thinks first can use
  up). A provider that does not answer in time is said so; it ended the command
  with a Python error before.
- **Two tools under one plain name** are refused when the runtime starts, with
  both names. Before, the first model call of a task found it.
- **Choices of mine, for Grandpa to strike.** (1) Exit status 1 when the model
  answers but does not use the tool: the check is about doing a job. (2) After an
  outright refusal (400, 404, 422) the second request is a plain one without the
  tool, so a missing model and a model without tools read differently; it is
  still two requests. (3) The clash check at the start covers the tools the
  runtime starts with, not apps connected in the chat window: refusing to open
  his window over two app names would be worse. A clash there is still refused
  before anything is sent.
- **Not changed.** Who runs it (his hand only), the key's rules, where it may
  call, and what a local seat sees.

## Three pass lines worked whole (2026-12-25 UTC, run plan v11 items 38, 40 and 41)

- **Ruling built on.** Grandpa's yes of 2026-12-24, 9:22 PM Eastern: "I want it
  to be fully 100% functional, just the way you said" (decision
  `runtime_plan_v11_yes_20261224`), and of 9:40 PM: "you dont have to restrict
  it" (decision `runtime_tryout_no_restriction_word_20261224`), which took the cap
  on look-ups and the terminal's list of sites out of items 40 and 41.
- **Built.** Tests only: `tests/test_tryout_lines.py`, one more in
  `tests/test_tryout_rehearsed.py`, and their pins in CI. Nothing in the runtime
  changed.
- **How I read the stop list.** The plan's T4 names six things. A seat has a way
  to do three of them: publish (merge, make public, create a repository),
  message anyone, and write to a brain, the last two only through an app Grandpa
  connects. Those are tried and each asks. It has no way to delete outside its
  own folders or to spend money, so there is nothing to ask about; the test
  shows the first.
- **Not covered by any wall.** A page can still talk a model into using what is
  free: the terminal has the internet, so a model that believes a page could send
  out what is in its own workspace. That is the freedom the tryout version was
  given; keys, this machine and the home network stay out of its reach.

## Another computer (2026-12-26, Eastern)

- **Ruling built on.** Grandpa, 7:45 PM Eastern: "can we make it so i can install it on a different computer to try
  it out?"
- **Built.** `infra/tryout/windows/Install-XenTeck.cmd`: one file to double-click, which also updates. It brings a
  Windows computer to where `infra/tryout/setup.sh` and `app.sh` can start, runs them and the rehearsal, and makes
  the icon. `.github/workflows/fresh-windows.yml` runs it on new Windows computers from GitHub.
- **A gap it found.** The written steps would have failed on a new computer: starting the terminal's containers takes
  membership of Docker's group, which had been given by hand on Grandpa's laptop and was in no script. `setup.sh` now
  gives it to the one user who runs it. Whoever has it can become root in that Linux; the model never does.
- **Choices of mine, for Grandpa to strike.** (1) Its own Linux, named XenTeck, so nothing already there is touched
  and all of it comes off in one line. (2) Nothing is carried over, keys least of all. (3) It follows the live branch,
  as the laptop does. (4) It refuses a computer below 8 GB of memory or 15 GB free.
- **Not done.** A Mac, an ARM computer, the Raspberry Pi, and moving preferences or skills across.

## A model on this computer (2026-12-27, Eastern)

- **Ruling built on.** Grandpa, 9:04 AM Eastern: "how could we add our own model, a small one ... say a very small
  model to test on the other computer". Told it was a code change that waited for an Opus session by his rule, he
  said, 9:10 AM: "rules are more like suggestioons ... when i say this is your job i hold that loosely cause the way
  i see it is were a team not a bunch of individuals, the hands aare no better than the feet both are needded". Built
  by Opie on Fable 5.2 on that word.
- **This departs from AGENTS.md**, which still says model selection and downloads are deferred. His word of today is
  newer. Nothing is selected or downloaded for him: the window offers it, says the size, and waits for his press.
- **Built.** `src/xenteck/local_models.py` and the **On this computer** choice in the window's APIs screen. The seat
  is the Ollama adapter the runtime always had (`ollama.py`), which did a job on his laptop on 2026-12-15 from the
  command line. It now sends tools under their plain names, as the hosted seats do.
- **Why plain names.** Tried on 2026-12-27 with Ollama 0.40.26: given the coded names (`xt_` and hex), qwen3:0.6b
  answered nothing at all; given `shell_run`, it called it. A small model cannot carry a 40-character code.
- **Why thinking is asked for.** With thinking switched off, qwen3:4b wrote its thinking into its answer and
  qwen3:0.6b answered nothing; asked to think, all three sizes kept it apart and called the tool.
- **Choices of mine, for Grandpa to strike.** (1) One pinned release of the program, checked by SHA-256, fetched
  whole and checked before anything is unpacked: 0.40.26, 1,757,318,934 bytes, the size and hash as its own
  release lists them, read on 2026-12-27. (2) Its own copy under `~/xenteck-tryout/local-model`, with no root and
  nothing shared with an Ollama or LM Studio already on the computer. (3) A port picked at each start, not 11434:
  Ollama has no password, and a web page open in a browser on that computer can guess the well-known port. (4) Its
  cloud features off (`OLLAMA_NO_CLOUD`). (5) A 16,384-token window for every model here: the window's standing
  request measured 4,600 tokens by the runtime's own count, and at this size qwen3:4b holds 4.4 GB. (6) The model
  it offers first goes by memory: qwen3:4b from 7.5 GiB, qwen3:1.7b from 4.5, qwen3:0.6b below. (7) No download
  starts before its size was asked for and shown: the server refuses it, not only the page.
- **Measured, 2026-12-27, a cloud machine with two processor cores, 7.8 GiB and no graphics card.** Through the
  real window server with the whole tool list, the real program and the real qwen3:1.7b: asked for a file, it
  called `file.write`, the file held `hello`, and it said so; 170 and 67 seconds, 2,717 and 2,783 tokens in.
  Alone, on a short prompt: qwen3:4b read 35 tokens a second and wrote 2; qwen3:1.7b read 75 and wrote 4.
- **What "on this computer" means, corrected before it landed.** The first build's page, guide and brief said
  nothing leaves the computer. The hourly run looked a second time (room entry
  `opie_room_20261227_1509z_ATTENDED_CHAT_second_look_at_156_nothing_leaves_is_too_strong`) and showed two ways
  words went out: a local model called `picture_make` and its prompt went to OpenRouter, and a line typed to a local
  model went to a hosted one as history after a switch. Searches, pages, the terminal's internet and connected apps
  do the same. All four places now say that the model's own calls go to no provider and name what still goes out.
  A switch that keeps a whole conversation on the computer is not built; it is Grandpa's to ask for.
- **Not covered by any wall.** The program has no password, and Ollama answers pages served from `localhost`. A
  page open in a browser on that computer (one a model built and showed, or any site) that tried this machine's
  ports one by one could find it. It could then use the model, or fetch or delete models in that folder. It could
  not reach a key, a file, the record or the window. The port picked at each start is what stands in the way, not a
  lock. Closing it properly means a rule in that Linux that lets only the runtime's own user reach the port.
- **Not done, and not checked.** A graphics card (the program's own files for one are unpacked when a card is in
  reach; no machine with one was tried). A model from the operator's own file. Showing the answer as it is written.
  Pictures. Deleting a model from the window. His laptop: nothing was downloaded to it and the window there was not
  touched.

## A model file of his own, and Remove (2026-12-27, Eastern)

- **Ruling built on.** Grandpa, 4:29 PM Eastern: "why don't we just have a browse button ... I had like 2 other smaller
  models in LM Studios ... a couple of smaller models that I want to try, I'll delete one, put one in ... it's just
  restrictive. If something don't work, it just isn't going to work ... you could even have it, say like, this is
  the file extension that would work". At 4:40 PM: "All right, then go do it." Built by Opie on Fable 5.2.
- **Built.** On the **On this computer** screen: **Browse for a model file**, one line saying model files end in
  `.gguf`, a list of the models on this computer, and a **Remove** beside each. In `src/xenteck/local_models.py`
  (`file_statement`, `file_piece`, `begin_file`, `remove`), `connections.py` (`remove_model`) and the window's routes
  under `/chat/local/`.
- **Choices of mine, for Grandpa to strike.**
  1. *The file is copied in, not used where it is.* The window is a web page: the browser hands it the file he
     picked, never where the file is. So the model is on the disk twice, once where he had it and once in the
     runtime. Inside the runtime it is kept once: the copy is moved into the program's own store under its SHA-256
     and not copied a second time. Checked with the real program (0.40.26): after the move it found the file under
     that SHA-256 and made the model from it.
  2. *Said first, and the server holds to it.* The name the model gets, the size, whether the program has to come
     down first, and whether it looks too big for this computer's memory are on the page before a byte is kept. The
     server refuses a piece of a file it was not told about, and a file whose first four bytes are not `GGUF`; the
     page checks the same before it sends anything, so a wrong file is said at once.
  3. *Named for its file*, in the letters a model name can have, ending in `:file`, so the list shows where it came
     from.
  4. *Loaded once before he is told it is ready.* Tried with the real program: a speech model's `.gguf` was made
     into a "model" without complaint and failed only when asked to load ("unknown model architecture"). So after a
     file is made a model the program is asked to load it, with the window a chat uses; one that does not load stays
     in the list, with why in plain words and **Remove** beside it.
  5. *A model with no tools is no longer turned away.* His word was "less restrictive". It is seated to talk only:
     it is sent no tools, its brief ends by telling it so, and the list marks it "talks only". Before today the
     window refused it.
  6. *Not taken:* a model split over several files, and an `mmproj` file (the part of some models that reads
     pictures). Both are refused by name, in plain words.
  7. *Remove* deletes through the program's own delete. If new conversations started with that model they start
     with another one that is here, one that can use tools first; with none left, **On this computer** is
     disconnected. The **Remove** on the **On this computer** line itself still only disconnects.
  8. *An unknown refusal carries the program's own words*, cut to 200 characters, as "(it said: ...)". Refusals this
     runtime has words for (memory, a model that is gone, a kind of model the program does not know) stay in plain
     words only.
- **Found on the way, with the real program on a cloud machine with two cores and 7.8 GiB.** The same family of
  model behaved differently by where its file came from. Qwen3-0.6B as LM Studio's own community publishes it
  (`lmstudio-community/Qwen3-0.6B-GGUF`, 0.48 GB) went in through the window, loaded, and wrote the file it was
  asked for in 92 seconds. The file the Ollama library keeps for qwen3:1.7b, brought in bare, was made, loaded and
  listed with tools; given the same job it thought for 21 minutes and 4,096 tokens before it called the tool, and in
  one earlier try the program refused its request. A bare file carries only what is inside it: the library's own
  template and settings for that model do not come with it. That is his "If something don't work, it just isn't
  going to work", and why the rehearsal uses the kind of file he would pick.
- **Not done, and not checked.** His two LM Studio models (5.2 GB and 5.0 GB; the runtime's side of his laptop has
  6.7 GiB of memory, so they probably do not fit as it is set up; neither was tried and nothing was put on his
  laptop). A graphics card. A window size that grows with the computer. Reading pictures. The gap named above (the
  program has no password) is still open.

## A quieter window (2026-12-27, Eastern)

- **Ruling built on.** Grandpa, 4:22 PM Eastern, about the window beside Claude's own app: "a lot of information on
  there ... when I open yours up ... it's clean. There's not a lot of buttons ... it's starting to get clogged ...
  Very explanatory. Everything's like boom, right in your face kind of thing." And: "if you just want to rebuild it,
  just rebuild it ... Whatever you think." Built by Opie on Fable 5.2.
- **What changed, all of it in `chat_page.html`, `.css` and `.js`.** The six buttons at the foot of the side bar
  are two: **Settings**, which opens a short menu (APIs, Preferences, Connectors, Skills, GitHub), and **Stop
  everything**. The list of conversations shows titles only. The message box is **+**, **Talk**, the model's name
  and **Send**. What the models can use here moved from the message box to one line in the empty window. Long
  explanations on the APIs, Connectors, Skills, GitHub and Preferences screens are folded behind one line each. On
  the APIs screen, adding another API is folded once one is connected. No route, record or rule changed.
- **Choices of mine, for Grandpa to strike.** (1) A Settings menu, not one settings page with tabs: the screens
  behind it stay as they are and as they are tested. (2) **Stop everything** stays in sight, grey until something
  is running, then red: it is the stop cord and is not put behind a menu. (3) Explanations are folded, not removed:
  what goes out is still one press away on the screen it belongs to. (4) A conversation's model is on its title's
  tooltip; "working" and "needs your OK" still show under the title. (5) The runtime's own messages still say "the
  APIs button": APIs is now under Settings, and the model list has **Add or change APIs**.
- **Looked at.** In Chrome at 1366 by 768 in light and in dark, and at a phone's width, with a stand-in provider.
- **Not done, and not checked.** One settings page. Icons. How it looks on his own laptop's screen.

## Pictures that just happen (2026-12-27, Eastern)

- **Ruling built on.** Grandpa, 4:22 PM Eastern: "I just say make a picture ... And they automatically do ... it's
  not like I have to choose something different unless I wanted to". Before today `picture_maker.py` gave no picture
  tool until he picked a picture model, and called the pick his yes to the cost. His word of today is the yes.
- **Built.** With OpenRouter connected and nothing picked, the window picks the picture model for him
  (`PictureMaker.settle`): the first of the ones seen most used on OpenRouter's own collection page on 2026-12-25
  that OpenRouter lists now, else the first it lists. Any model in the seat then has `picture.make`. The APIs screen
  shows which model it is under **Pictures are made by**, where he can pick another or **Off**.
- **Choices of mine, for Grandpa to strike.** (1) **Off** is a state of its own and stays off: no model is picked
  for him again until he picks one. (2) The tool follows the key: with no OpenRouter key there is no picture tool,
  where before a picked model left a tool that could only fail. (3) It settles when an API is added or removed, when
  the APIs screen reads the picture list, and once when the window starts with nothing saved. That is one request
  for a list, which makes nothing and costs nothing, and it is not sent while the stop cord is on. (4) The limits
  did not move: ten pictures for each message of his, each one's real cost in the chat's total, nothing sent twice.
- **Not built.** Pictures through an OpenAI key alone. OpenAI's Responses API has an image tool of its own (read on
  developers.openai.com on 2026-12-27), and it would let GPT draw with no second model. The runtime's reader of a
  reply takes text and tool calls only, and this could not be tried without a real call to OpenAI; the first call to
  each provider is his. Today pictures go through OpenRouter only, with any model in the seat asking for them.
- **Not checked.** No Opie made a real picture or called a real provider. Which picture model OpenRouter lists
  first today is not known to me: the order is from 2026-12-25.

## Level 7: a button, and video (2026-12-27, Eastern)

- **Ruling built on.** Grandpa, 4:12 PM Eastern, asked whether to fork the runtime for Level 7 Media ("image to
  picture, image to video, text") or keep one with "a Level 7 Media button". Told one base and a button, 4:22 PM:
  "Yeah, I agree with you ... we can do the button". Told at 4:41 PM that the video part reaches one more company
  and that he would see what it sends first, 4:44 PM: "I mean, what is to come back? Because we are level 7 media.
  LOL." So it was built without stopping to ask. Built by Opie on Fable 5.2.
- **Built.** `video.make` in `picture_maker.py`, beside `picture.make`; **Video is made by** on the APIs screen; a
  **Level 7** button in the side bar; a clip played in the chat and in Files.
- **What goes out, and where.** To `openrouter.ai` and nowhere else, with his OpenRouter key: one request that
  asks for the clip (the video model's name, his words, a length, a size, a shape, whether to make sound, and the
  one picture to start from if there is one, as data inside the request); a look at that job every ten seconds; one
  fetch of the finished clip. The job's address comes back in OpenRouter's answer: it is used only if it is on the
  host the key was saved for and under its video addresses. An address on any other host, OpenRouter's own regional
  ones included, is not followed; the job is then looked for by its name on the key's own host. A signed link in an
  answer is never followed. OpenRouter passes the words
  and the picture on to the video model's maker. Its own page says video is not eligible for zero data retention:
  the maker keeps the media for a time so it can be fetched.
- **Choices of mine, for Grandpa to strike.** (1) Through OpenRouter, on the key he has, not an account with a
  video company: one key, one bill, and any video model it lists. (2) **Off until he picks a video model.** Pictures
  are picked for him at a cent or a few each; OpenRouter's own guide gives Veo 3.1 as 0.50 for one second of video,
  so eight seconds is four dollars. The list shows what a second costs as a range, lowest to highest, read from
  OpenRouter's own list, because sound and size change it. (3) The shortest length the model offers, 720p, and
  silent, unless the model asking says otherwise; each is said in the request and none is left to the maker. (4) Three
  clips for each message of his. (5) The **Level 7** button is a new conversation that starts with a brief under
  **This chat**, where he can read and change it, and four ways in. It is not a mode, nothing is hidden behind it,
  and the tools are the same window's: one base. (6) The same permission as pictures, so a helper gets none of its
  own. (7) The page may play a clip it fetched itself (`media-src blob:` in its content rule); a clip up to 200 MB
  can be opened from Files, where other files stop at 25 MB. (8) `hosted.py`'s sender takes "accepted, to be
  finished later" (HTTP 202) as an answer when a caller says so; only the video job asks for that.
- **After a second look, before it landed.** The hourly run read 157, 158 and 159 (room entry
  `opie_room_20261227_2313z_ATTENDED_CHAT_second_look_at_157_158_159`) and found seven things; all are in this
  commit. In the code that had landed with 157: a long file name was cut at 64 characters, where a file says which
  version of a model it is, so two versions became one name and the second was called already here (the name now
  keeps its start and its end); and a disk that filled in the middle of a file was left full (what had arrived is
  now taken away). In video: the request left sound to the maker, and Veo 3.1 makes sound by itself at twice the
  price the window showed (for a model whose list says it can make sound, sound is now said in the request, silent
  unless asked for, and the price is a range; OpenRouter's reference says a request with no word on sound takes the
  model's own setting); a
  clip made and charged and then lost was missing from the chat's total (`engine.py` now carries a failure's known
  cost into the record); a job's address on a regional host was refused after the clip was asked for (it is now
  looked for by name on the key's own host); and running out of time while fetching, or a full disk while saving,
  gave the model an error with no reason (both now say the clip was made and charged). In the words: what goes out
  for a model on this computer now names pictures as on unless switched off, and clips.
- **A third look, after it landed.** The hourly run witnessed f5a9949
  (`opie_room_20261228_0009z_ATTENDED_CHAT_f5a9949_witnessed_clip_said_not_made_after_5xx`) and found three more,
  fixed in the next commit. Money: when OpenRouter answered the request for a clip with an error of its own (HTTP
  408, 500, 502, 504, 524), the model was told "no clip was made", though such an answer can come after the work
  was taken on; told that, a model may ask again and he pays for two clips. The same was true of pictures, at a
  cent each (the first of the two older money gaps, `opie_room_20261225_2310z`). Both now say it may or may not
  have been made and charged, the way no answer at all already did; a busy answer (429, 503, 529) still says
  nothing was made, because there the provider turned it away before any work. Disk: a disk that filled while a
  picture or clip was being saved kept the half-written file; it is now taken away. Time: the request for a clip
  has 120 seconds of its own and each look 30, and the tool's limit is every step at its longest and a minute
  over (1,260 seconds), so a slow clip is always stopped by a step that says why.
- **What the third look left over, taken by the hourly run at the attended chat's hand-over** (2026-12-28,
  `opie_room_20261228_0324z_laptop_xenteck_updated_to_52c9c13_rehearsal_passed`). A picture that was made and
  charged and then could not be saved gave the model an error with no reason, and its cost was missing from the
  chat's total. It now says what a clip already said: made and charged, not saved, with the cost counted. It does
  not say he can find it at OpenRouter, as a clip's words do, because a picture comes inside the answer and nothing
  read for this says OpenRouter keeps one; it says to tell him before making it again. Every other step after the
  answer was walked the same way. An answer that names its cost and holds no usable picture is counted at that
  cost. A name with no free number left says made and charged (pictures and clips). A picture or clip that is
  already saved stays a finished one when the copy the chat shows, or the note of what the last one cost, finds no
  room: before, that was an error with no reason too, though the file was there. The half-written copy for the
  chat is taken away. Tried on a really full disk, a small one made for it, with the old code and the new.
- **One thing that second look named and that stays.** Before today, **Off** for pictures only deleted the saved
  pick, so nothing tells apart someone who pressed Off from someone who never picked. Both now get pictures picked
  for them. That is what his word asks for; **Off** pressed from today on stays off.
- **Read for this, 2026-12-27.** OpenRouter's reference page for its video addresses (openrouter.ai/docs,
  api_reference/videos) and its guide to making video; the guide came to me as a copy stored on 2026-11-05.
- **Not built.** Enoch Lite's flow: an idea, a plan of several clips, each made and tried again. Making a clip
  longer or changing one, a last frame, a choice about sound, a logo, cancelling a job, and picking a clip up again
  after the 14 minutes ran out.
- **Not checked.** No real clip was made and no real provider was called: the first one is his. The real
  service's answers were read from its pages, not seen; where they differ from the pages the tool says the clip is
  unconfirmed and asks for nothing twice. A price name this runtime cannot read shows no price.

## Two seats looked from the inside; a step cut at the limit is kept (2026-12-31, Eastern)

- **What happened.** Grandpa seated gpt-6.3-astra and then claude-fable-5-2 in the tryout window, each on his own
  key, each with the same job: look the runtime over from the inside and write it up (team room,
  `opie_room_20261231_2018z...`). The Claude seat wrote its whole report in one step. The step ran three minutes,
  reached the 16,384-token limit for one step inside its `file.write`, and the runtime answered "the reply from
  api.anthropic.com was malformed" and stopped. Nothing of the step was shown or kept, its tokens were not counted,
  and he was told nothing of the 23 steps before it. His words: "I at least wanted to see the response."
- **Why it said malformed.** Anthropic ends such a reply with `stop_reason: max_tokens` and the call's input cut in
  the middle. The stream reader (`hosted_stream.Messages.whole`) parsed that broken input before anyone looked at
  the stop reason, and every `ValueError` there became "malformed" (`hosted.py`, `_exchange`). The other two
  protocols already named a step cut in a call (`LONG_STEP`), and then threw it away too and waited for him.
- **What is done now, for all three protocols.** A step that runs into the limit raises `hosted.StepCut` with what
  the model had said, the call it was in, and that call's input as far as it came. In a conversation the engine
  records it (`conversation.STEP_CUT`): the window shows what had arrived, as readable text where the broken end
  can be closed, and the model is told, by the runtime and marked as such, to do it again in smaller pieces. It
  goes on without him twice on one message; a third cut ends the turn and asks him, with all three kept. The
  cut-off call is never run and is no part of the model's history, whole-looking or not: at the limit nobody can
  know that a call's input is complete. Plain words cut at the limit stay an answer with the "Cut off here" mark,
  now on the Anthropic protocol too (they were thrown away there). The step's tokens are counted.
- **The seat is told its limits.** Both seats asked for it; the Claude seat lost a step and nine turns' evidence
  to limits nobody had told it. The window's brief now says that one step has a length limit, about 16,000 tokens
  for most models, to write long things in parts, and to keep needed facts in the plan because old steps leave
  its view.
- **The step that shrinks a long conversation was broken for any conversation with a picture in it.** Three
  `context_summary_failed` records with `KeyError` in his run, each in a millisecond: `_summarize` sent the
  history on with a picture as its name and mark only (`pictures.message`), without the bytes the turn path puts
  in, and the Anthropic request builder read `image["data"]`. A summary is now asked for in words alone; the
  picture is named in the text. Before this, old turns simply left the model's view with nothing in their place.
- **Not done here, and why.** The limit itself stays at 16,384 tokens a step: the seat's reply timeout is 300
  seconds and a step that long already takes about 190. Showing in the window that a file is being written while
  a long call arrives is not built. The record still keeps one summed input count (cache reads and writes are not
  kept apart), and dollars are shown only where a provider reports them.
- **Not checked.** No real provider was called: the tests use stand-ins that answer the way the makers' pages
  describe. The raw reply of his failed step was never kept, so the cause rests on the code path, the timing (184
  seconds at about 85 tokens a second) and the missing report file.

## A site with both kinds of address could not be reached (2026-12-31, Eastern)

- **What the seats met.** Asked to open a page that shows a visitor its own address and headers, gpt-6.3-astra
  tried httpbin.org and then httpbingo.org, by page reader, browser and terminal: three failures each, listed as
  "refused". The Claude seat met the same on httpbin.org and ifconfig.me. Grandpa's own Chrome opened httpbingo.org
  at once. Other sites worked for both seats.
- **The cause.** `seat_web.resolve` returned every address of a name sorted as text, and every caller (the reader,
  the browser, the gateway, a provider call, GitHub, a connected app) checks the whole list and then uses the
  first. As text an IPv6 address such as `2600:...` stands before any IPv4 address that begins with 3 to 9. His
  laptop's Linux side has no IPv6 way out: on 2026-12-31 every IPv6 connect from it failed and every IPv4 connect
  worked, and the two sites that failed are the two whose first sorted address is IPv6.
- **The fix.** `seat_web.ordered`: a kind of address this machine has a way out for comes before a kind it has
  none for, IPv4 before IPv6, then by text so the choice is the same each time. Whether there is a way out is
  asked of the machine itself by pointing a UDP socket at an address kept for documentation; nothing is sent. The
  rule that every address of the name must be public is unchanged and still reads the whole list.
- **A failure to load is said as one.** The reader and the browser said "the fetch failed (connection, TLS or
  timeout)" for three different things, and the browser listed it as "refused" and failed the request to the page
  as blocked. Both seats, told not to work around a refusal, stopped. Now `seat_web.LoadFailed` says which it was
  (did not answer in time, could not be reached, certificate not accepted, connection broke) and adds "that is a
  failure to load, not a refusal"; the browser lists the request as "failed", counts it apart from refusals, and
  fails it to the page as a connection failure, so the browser's own error reads that way too.
- **Not done.** One address is still chosen and used; a second is not tried when the first cannot be connected
  to. The gateway's 502 to the terminal still reads "CONNECT tunnel failed" in curl; its own sentence ("could not
  connect to the host") is in the reply curl does not show.
- **Not checked.** The fix has not run on his laptop: it lands when he updates. A machine with IPv6 only.

## A built page reaches no other address; our name is off what leaves (2026-12-31, Eastern)

Grandpa, 2026-12-31, on what he wants most from this: "I want invisible. That's kind of the bigger reason why
I'm actually doing this." and "I don't want our work to be able to be studied." Both seats had listed what a
stranger could see. These are the ones that were ours to stop.

- **A page a model built.** It opens in his own browser, which is outside the wall: it has his address, his
  sign-ins and the open internet. It was served with no content policy, so one line in a page could load from or
  send to any address. It is now served with `chat_api.SHOWN_CSP`: its own scripts (in the page too, since a
  model writes a page as one file), its own files, `data:` and `blob:`, and no other source for anything; forms
  post only to itself. In a real browser a page that tried a style sheet, a picture, a script, a fetch, a beacon,
  a socket, a frame and a form to another address reached it with none, and with the policy taken away the same
  test fails. The seat is told, so it keeps a copy of what its page needs beside it.
- **Not closed by that.** A browser lets a page send its visitor to another address (a link, or a script that
  changes the address); no content policy stops it, and the address bar shows it. `webrtc 'block'` is in the
  policy; whether a given browser obeys it was not checked.
- **What a request says it comes from.** Every site a seat read was told `XenTeck-seat/0 (fetch approved by its
  operator)`; every maker, GitHub and connected app `xenteck-runtime`. Now the reader, GitHub, a connected app
  and a maker call say what the library that sends such requests says of itself (`python-httpx/` and its
  version; the maker call is sent with Python's own `http.client` and carries the same words, so there is one
  face), and the browser's requests say what the browser itself says it is.
- **What a seat is told, and what it pushes.** "You are the XenTeck seat" went to the model's maker with every
  step, and the connect check named us too. Both now say "the seat" and "this runtime". A seat's commits were by
  `XenTeck seat <seat@xenteck.invalid>`; they are by `Seat <seat@seat.invalid>`, still plainly a seat's.
- **Starting the window.** To see whether search was up it searched for the word "xenteck", which the search
  service passed to the open internet's engines from his address, each start. It now asks the service's own
  health address (`SearxngSearch.up`), as the installer already did, and searches for nothing. The search
  service's own page is titled Search.
- **The terminal's kept home.** Its `~/.local/bin` came first on the path, and every conversation shares that
  home, so a program one conversation left there under the name `git` or `python` was the one the next ran. It
  now comes last. That is one way in closed. A shell start file or a Python start-up file kept in the home still
  runs for every conversation: the wall between projects is not built.
- **Still ours on this computer, on purpose for now:** the window's title, the shortcut, the Linux side's name
  and folders, container and service names. They leave with nothing; a person at the computer sees them.
- **Still seen by others, and not ours to hide in code:** his address, by every site and maker he reaches;
  everything a seat is sent and says, by its maker; the public repository.
- **Not checked.** A real maker with the new words in the request: his first call after the update is the test,
  and if a maker turns it away the words are in `seat_web.agent`. A real SearXNG's `/healthz` from the starter
  (the hosted Windows run does it).

## A long answer and a written report are his to keep (2026-12-31, Eastern)

Grandpa, 2026-12-31, after a seat's report came as four files he had to go and find: "what if we pasted all 4 in
the window, and then we have the option to download it ... I actually kind of prefer the MD file or a .text file."

- **A long answer.** Under an answer of 1,500 characters or more there is one quiet link, **Save this answer as a
  file**. It saves the answer's own text, marks and all, as a Markdown file named from its first line. A short
  answer gets no link: the window stays quiet.
- **A report it wrote.** A `.md` file opened from Files reads formatted, as an answer does, in place of raw
  marks. **Download** beside it was already there and brings the file down whole.
- **Not done.** Word or PDF. One file for a whole conversation. A file name in an answer is a link only when it is
  a page (`.html`); a report's name is not yet one.

## The patch tool says where its hash comes from (2026-12-31, Eastern)

Both seats of 2026-12-31 read a file, went to change one fragment of it, and were asked for a hash they had no way
to know: `file.read` gives none and nothing said where one comes from. Each found its own way round, and
gpt-6.3-astra wrote itself a skill for it. `file.diff` has returned that hash all along. The words of `file.diff`,
of `file.patch` and of both of its refusals now say so, and name `sha256sum` for a seat with a terminal. Nothing a
tool takes or returns changed.

## Projects: a wall between one job and the next (2026-12-31, Eastern)

Both seats of 2026-12-31 wrote the same thing from inside: every conversation shared one workspace and one kept
terminal home, so a model working on one job could read another job's files and leave a program behind for the next
one to run. Grandpa approved the wall that day, and on its design said nothing had to be asked twice: "Yes, I 100%
agree with you."

- **A project is a room of its own** (`src/xenteck/projects.py`): its own workspace, its own kept terminal home, its
  own `/tmp` and its own record, so its own conversations and notes. While one project is open, no folder of another
  is mounted into the terminal or opened by a file tool.
- **Nothing of his moves.** Everything he had is the main project, in the folders it was always in. A named project
  is under `projects/NAME`.
- **Shared on purpose:** his API keys, his preferences, the skills he kept by hand, the models on this computer.
  They are his, not a job's. A kept skill is the one thing a model wrote that crosses projects, and he keeps each
  one by hand.
- **Chosen at the start.** `xenteck tryout --project NAME`, or **Settings**, **Projects** in the window, which keeps
  the choice in his private config folder for the next start. The project open now stays open until the window is
  closed. Switching with no restart is not built.
- **A name cannot be a way out.** It is 1 to 40 lower-case letters, digits and hyphens. A link under `projects`, a
  file, or a kept choice that names no project here opens the main project.
- **What the wall is not.** It is between projects, not inside one: conversations of one project still share its
  files and its terminal home. It does not hide one project from the operator's own machine, and it deletes nothing:
  there is no Delete for a project yet.
- **Not checked.** A named project with the real terminal (Docker): the start hands the terminal that project's own
  home and `/tmp`, which a test reads, but no container has been started in one. His laptop.
