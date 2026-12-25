# Threat model and current boundaries

Trusted: the local operating-system account, its launch configuration, trusted code/package set, a private database directory, explicitly configured MCP peers and the operator.
Untrusted: prompts, model replies, fixture/workspace text, tool replies and any future external content.

Implemented: fail-closed scopes and validation, operation-specific expiring single-use approvals, no assistant ability to modify approval records via tools, audit sequencing, conservative output/context budgets, no symlink or hardlink reads, no parent/absolute path access, denial of standard credential paths and no host shell tool. SQLite database and its backups must be outside the tool workspace and treated as sensitive plaintext. Tool results and proposed edits may appear in operator-only audit; secret scanning and redaction are not complete. The workspace must not be mutable by a hostile local process or shared with a concurrent shell. Filesystem confinement is not a sandbox for executing host code.

The HTTP operator endpoint is localhost-only. Do not expose it through a reverse proxy or tunnel on this checkpoint. A local MCP peer executable is trusted code under the caller's OS identity, not a sandbox. The local Ollama server must be separately configured for local-only inference with cloud mode disabled. Until process-group cancellation, egress restrictions, OS-level isolation and security review are verified, arbitrary commands, external mutations and untrusted plugins stay disabled.

The optional Docker-based syntax checker invokes only a fixed AST parser, offers no automatic model capability and refuses host fallback. See [sandbox limits](SANDBOX.md). PostgreSQL and pgvector state remains sensitive; limit the application to a dedicated local database and keep DSN values out of chat, code, and the tool workspace.

The operator project-test CLI executes explicitly approved source snapshots with a fixed unittest entry point in a digest-pinned, networkless container. The broker stages selected files only; no checkout mount, remote inputs, dependency install, or agent/API access. Approval is a local snapshot fingerprint, not a cross-user credential. Container and daemon isolation are not robust against all hostile code, and test output and process success can be forged by the submitted code. Host crash reconciliation and an independent trusted evaluation oracle remain release gates.

The local Git view accepts an explicitly trusted, ordinary local checkout. It does not parse worktree-controlled external diff drivers or invoke Git's worktree diff; bounded previews use regular Git blobs and guarded UTF-8 workspace reads. Repository config, metadata links, alternate/remotely fetched objects and broad pathspecs are rejected before inspection. Defense in depth here is not an OS sandbox for untrusted Git objects or concurrent metadata mutation.

Local CLI tasks may explicitly opt into the separate `git:read` scope. The worker also has to load that catalog. The API does not load Git tools and there are no Git write handlers. Check indexed or historical source for sensitive content before granting Git read access.

The commit-bound task copy writes only to a new private destination. Git metadata and provenance stay outside model reach, and the task ledger binds the worker to the copy's workspace identity. Proposal generation independently verifies the source Git entries, base hashes and destination identity and does not write the original. This assumes the operator controls both directories, and is not containment for concurrent operating-system processes.

Optional operator apply recomputes the approved proposal, checks the selected candidate and Git baseline again, and atomically replaces one original file only if its expected bytes still match. The approval fingerprint is not a credential and this command is not an agent tool. Applying never writes Git metadata.

Native PostgreSQL recovery is operator-only and accepts only local connection settings and private, fingerprint-confirmed archives. Credentials are not printed or passed as process arguments; the matching native client runs with a restricted environment. An archive can contain executable database definitions: restore only trusted backup output, never an uploaded or unverified dump. An empty dedicated target, compatible extension installation, operator-controlled directory and quiescent workers are prerequisites.

CLI reference memory is off by default and uses one operator-granted scope persisted per task. Excerpts stay in the model input as labelled untrusted data, not policy. The audit records IDs and turn numbers only; the model may still echo private inputs in its normal outputs. Deletion affects future retrieval and does not redact prior outputs. Only grant necessary content to an authorized local provider.

The local worker accepts no network requests and cannot create or approve tasks. It claims only its configured workspace and profiles. A re-claimed job with an uncertain started tool operation fails closed for operator reconciliation, unless a person signed the review of that call's own tool lease; then the call is recorded as outcome unknown, never run again, and the task continues (2026-12-15). With the hold enrolled, a call whose own lease can still be reviewed leaves the task waiting and the job waiting for the operator instead of failed (2026-12-16). Planned Telegram and MCP brain review surfaces must authenticate a human actor and bind the approval to the exact operation; bot/agent text and memory are never approval.

The optional signed human-review broker defaults to no enrolled actor. It requires an independently authenticated human transport identity plus an operation-, digest- and channel-bound expiring signature. Only public verifier keys reside in the broker. Every accepted grant is short-lived and consumed once through the same approval ledger. Fixture integration does not establish production transport trust, enrolled identity or actual human presence; do not treat it as deployment approval or an absolute security guarantee.

MCP reference catalogs and peer registries are operator-controlled local configuration, not writable by tasks. Only use vetted local stdio executables. Resources and rendered prompt templates are untrusted text and never run commands or grant access. Use references-only mode to omit the general workspace path tool; HTTP remains literal loopback with separate bearer authentication.

Portable review artifacts contain full candidate text and diff context. Treat them as sensitive source, keep them outside task reach, and exchange the expected fingerprint independently. Export publishes a complete, private, non-overwriting file. Verification only reads a bounded artifact and checks it against the trusted source; it never applies it. The hash detects mismatched bytes, not author identity or permission. Operate without concurrent task or Git writers.

Memory has both a workspace identity and an exact scope, including vector attach/search and deletion. An explicitly granted workspace-bound task never falls back to unbound legacy data. Exports are private plaintext for a trusted local operator, not browser/MCP downloads or credentials. Keep them out of agent workspaces, logs and Git. Deleting a live row is not deletion of old exports, backups, or data a model has already seen.

Declarative workflow extensions are trusted operator configuration and not agent-writable files. A catalog must live outside graph workspaces, be bounded and not writable by group/other, and may not use links or invoke code. A named revision pins exact bytes, not publisher identity. Creation binds the workflow to that catalog fingerprint, and a missing or different profile cannot lease its nodes. Keep the registry and catalog parent in private operator storage. Skill text is untrusted reference data; requirements never grant tool access.

Source discovery stays within the selected workspace, skips hidden and common generated/vendor directories, and does not follow symlinks or expose hardlinked file contents. It uses no shell and adds no write or execution authority. Found text is untrusted data and excerpts can appear in the private audit, like other tool results.

The coding rehearsal only stages the hardcoded synthetic projects in temporary repositories. It has no input for external source, model access, Git transport or arbitrary test commands. An optional operator-selected pinned container runs the built-in tests; the ordinary rehearsal does not run fixture source code on the host. Exported evidence concerns only these synthetic projects.

Approved multi-file candidate reconstruction is operator-only. The same bounded verifier rechecks the exact approval fingerprint and selected clean baseline before reserving a new private output. It stages without Git metadata, never overlays a directory, does not apply to source or authorize code execution, and keeps candidate provenance outside the tool workspace. Keep candidate directories in trusted operator storage until ready for use.

Operator search uses an explicitly selected local origin and one fixed SearXNG operation, with no proxy environment, redirects, credentials, or arbitrary page fetch. It doesn't authorize the service's upstream egress: only use a local search provider you trust, and keep sensitive text out of queries. A numbered source URL or snippet is untrusted evidence, not a URL XenTeck has fetched or an instruction. The current search command is not part of the model's tool catalog.

The headless preview inspector handles only a trusted local preview explicitly named by the operator. It routes bounded GETs to that origin without forwarding cookies or following redirects; it does not use an existing browser profile. Routing and browser flags are not network or process isolation for hostile pages. Keep the operator report private if the preview contains sensitive text; page content and errors are untrusted. It does not grant a model or MCP browsing capabilities.

Named connector profiles are operator-only, private and deliberately outside task workspaces. Enrollment and status do not send requests. MCP profiles hold only fixed local endpoints and exact reference/prompt names; the client reads the separate MCP credential from its environment for the configured trusted local peer. Profile use never launches an executable, authorizes arbitrary MCP tools, or adds model scopes. The local user must control the profile directory and its ancestors; process identity and loopback are not guarantees against another hostile local process. A search health check requires an explicit search query to avoid unexpected upstream disclosure.

Local media intake reads only an explicitly selected bounded regular file and does not follow a final-component symlink. It uses bounded parsing, drops optional PNG and WAV container metadata in the adapter copy, and does not send media to a model, API or task. It does not remove private content from the actual image or waveform. Reports contain fingerprints and should be treated as private when sourced from private media. Use only trusted files and operators' directories; this is not a production upload boundary or a general media sanitizer.

Offline voice output is an explicitly selected operator feature. It uses a fixed Flite filter and built-in voice on a trusted preinstalled FFmpeg, with a minimal child environment, bounded input/output/time, no caller-supplied filter expressions and no shell. The child receives neither task authority nor raw credentials. Speak only from trusted local input; the WAV still contains what you asked it to say. The trusted executable and its libraries run under the operator's OS account, not inside an isolation sandbox.

Python source navigation uses the existing confined reader; no code is executed or imported from the workspace and no new scope or network authority is granted. AST results describe untrusted source, including inactive import statements, and can be present in private audit records. The parser and workspace reader are not an isolation boundary for running project code.

The read-scoped text pager does not follow links, open devices, or change files. Cursors bind a byte offset to a file identity and metadata version; they do not expand the existing workspace or credential boundaries and are not approval proofs.

The Git rehearsal is operator-only and accepts no repository path, URL or command input. Its only mutations are in generated repositories using fixed Git commands and file-only transport; the child process does not inherit ambient Git settings or credentials. The ordinary operator Git reader still rejects linked worktree metadata. General agent Git writes and hosted GitHub actions remain disabled.

The operator's streaming test command covers the existing fixed, approved Docker invocation only. Chunked output and exit/error events do not add execution authority, and the broker bounds output before delivery. The JSON lines escape control characters but still carry untrusted and potentially private test output. A closed or stalled consumer does not relax the container deadline or cleanup checks.

Execution receipts are private operator metadata under a new, operator-owned directory outside the selected workspace. They contain no raw test output and are not proof of authorization or container state. The status command is read-only. A hard stop can leave an incomplete receipt; it must never be treated as a safe replay or proof of cleanup.

Opt-in observation of an incomplete project-test receipt queries only its full recorded container ID on a matching local Unix socket. It reports a validated ID/name/purpose match and lifecycle state, not container configuration, logs or environment. A socket fingerprint is a local change detector, not daemon authentication; observation assumes trusted local operator storage, executable and service. Unknown never authorizes retry, deletion or reattachment.

A project test recipe is private data in operator-owned storage, not an instruction or grant. It binds a fixed workspace identity and stores only known input fields. It cannot change commands, credentials, daemon configuration, or approval policy. Do not share recipe files: they include local workspace and selected file names.

Project guidance is opt-in on CLI task creation. The operator previews exact workspace-bound bytes, and task creation atomically records the accepted snapshot. It remains untrusted repository text in the user context, never a system prompt or permission grant. Raw reviewed text is present in the private ledger, backups, and authorized task events. Do not include sensitive text in these files or select them for an inappropriate inference endpoint.

Ranked source search uses the existing workspace scanner and read scope. It does not create an index or run project files. Matching excerpts remain untrusted, and can be copied into private tool events just like literal grep.

Language filtering for ranked discovery only excludes files from the existing bounded workspace reader. It never loads project modules or settings, starts a parser process, or grants additional tool permissions. As with unfiltered discovery, matching source excerpts can appear in private task audit.

Digest-pinned line reads stay inside the existing read scope. A mismatch reveals no line content. A matching digest attests to the read snapshot's content, not an unchanged filesystem after reading, a trusted source, or permission to edit it.

The operator-only receipt list reads a selected private directory's immediate real children. It does not follow linked receipt directories, inspect container bindings, contact Docker or move files. Unknown receipts reveal no payload. A recorded receipt is local metadata, not proof of current process state or permission to resume.

The terminal cockpit's receipt tab is opt-in through an explicit startup flag. It reads a private real store separately from the chosen workspace only when opened or refreshed by the operator. It exposes no filesystem selector to tasks, no transcript, no container IDs and no process control.

Receipt comparison reuses the private reader on two explicitly named immediate children. It omits snapshot digests, raw outputs and backend bindings, and reports unreadable records as unknown without exposing their payload. It does not contact a daemon or accept authority from a record.

The JS/TS syntax qualification uses only committed synthetic stdin. The fixed parser does not evaluate source text, use a TypeScript compiler-program host, or load project modules. CI launches the known entry point in a networkless, read-only container without mounts, with a non-root UID, Node filesystem permissions and resource limits. No model/API ability or host fallback is introduced.

The parser preparer accepts a new private output path, not a caller-supplied image or command. Enrollment verifies known build inputs, image metadata and local Docker socket identity; no workspace bytes or runtime credentials are sent. Do not share an enrollment or treat it as authentication. The trusted operator, build code and daemon are still required.

Operator syntax inspection passes only a confined single-file UTF-8 snapshot to the enrolled parser via stdin. It rechecks the Docker endpoint before attach and validates container identity and policy. The container has no workspace mounts, network, privilege, or retained Docker log driver; its response is byte- and schema-limited. There is no fallback parser on the host and no agent/API syntax scope.

When provided, the syntax command's expected SHA-256 must match the selected UTF-8 snapshot before any parser launch. The digest is a content binding, not authorization. The mixed-language rehearsal creates only disposable synthetic files and never takes a target repository.

The offline GitHub fixture reader uses two private fixed filenames in its default mode. It rejects links, oversized bodies and repository/ref/commit inconsistencies. It uses no HTTP or credentials and never exposes rich PR content, logs, or a model tool. Fixture digests and statuses are not live provenance or merge authority.

Synthetic GitHub transport rehearsal has no caller-selected destination. It uses a self-created literal loopback socket, fixed GET endpoints, finite deadlines and body caps, and no ambient proxies or credentials. Redirect, compressed, and non-200 responses are rejected without use. The offline production-facing fixture command remains data-only.

The Git metadata correlation rehearsal has no repository or remote arguments. It links fixture-only bare-remote observations to generated metadata and rejects mixed, stale and unpublished heads. A matched simulated result does not grant merge or production authority.

The Git conflict rehearsal uses only fresh generated repositories and known file-only Git commands. It accepts no caller paths or refs. Stage and preview digests are evidence, not authorization. No agent, hosted GitHub, or operator repository mutation is exposed.

The operator conflict view bounds the unmerged index stream and validates mode, stage, and object-ID shape. It neither opens blob contents nor follows working paths. It refuses linked worktrees under the existing ordinary-checkout policy, suppresses protected path names, and is not registered as an agent tool. A successful read is metadata, not permission or proof of a clean checkout.

The Node test fixture accepts no external input or credentials. The temporary build context is three exact checked-in files and the immutable base. It verifies the container before attach and after exit: nonroot, network and IPC none, no mounts, read-only root, dropped capabilities, no-new-privileges, limits, fixed environment and no retained Docker logs. The worker independently asserts its identity, loopback interfaces, capability mask and denied filesystem operations. This does not authorize arbitrary JavaScript or enroll a production backend.

Node test selection preview is operator-only and reports metadata, not source. Explicit CJS/ESM paths go through the same no-symlink, single-link, confined reader; file count and byte totals are capped. Verification compares observed selected bytes, roles and workspace binding only. It does not resolve dependencies or convey execution permission.

The Node staging rehearsal creates private data, not an executable workflow. It refuses mismatched scope, read-time redirection, existing outputs and unexpected archive contents. A same-user writer can still replace private data; its digest is integrity evidence only. No extraction or Node process is exposed.

Fixed staged Node qualification uses a closed, verified build context containing only hash-pinned worker glue and the exact synthetic test plus sibling. It never extracts archives into the host, evaluates project config, mounts a workspace, or accepts supplied candidates. Stale, altered, linked and wrong-case bytes are denied before Docker. Production authority remains unchanged.

Operator Node archives contain selected source. Keep them in private owner-controlled directories separate from projects. Inspect only against independently obtained exact snapshots and archive digests. The inspector caps input, requires canonical stored entries, and never extracts or runs the archive. Matching digests do not authenticate an approver.

Node run reviews are private nonauthorizing records with an independent digest and ten-minute local-clock lifetime. Verification rejects changed backend policy, future/expired review and candidate substitution, but provides no identity, replay protection for actions, daemon attestation, credential or approval. No executor consumes the record.

Fixed Node backend enrollment is tied to short-lived exact host inputs, fixture-only observations, immutable local image and socket identity. Verification is read-only and rejects a wrong-purpose, stale or changed record. The local root and daemon remain trusted. Neither the record nor its fingerprint enables an operator or agent to execute code.

The fixed Node joint record is generated data and depends on separately pinned private inputs. A verified binding still has authorization not_granted and candidate_executed false. Mismatched reviews, candidate scope, backend purpose and policy cannot be promoted through checksum-only evidence.

Signed Node fixture approvals are intentionally independent from candidate and enrollment checksums. The fixed handler rechecks those inputs before creating a receipt. No candidate code, external transport, credentials or live identity is used. Synthetic signature tests are not acceptance of the production Vault or an operator launcher.

Signed staged execution is fixture-only. Its isolated worker rechecks the generated run review, candidate workspace, expected build files, immutable staged image and local endpoint before use. It uses an ephemeral synthetic reviewer and accepts no external input. A short local daemon event window detects observed early or duplicate starts; Docker keeps a bounded event history, so this is not a general audit guarantee or production Vault acceptance. No CLI path to operator archive execution is opened.

Keep captured JSONL private and separate from shared results. Offline test stream verification requires an operator-owned private regular file, bounds input and record sizes, rejects links and incomplete streams, and returns metadata only. It checks agreement with a local receipt, not origin, invocation identity, authorization, or live container state. Do not confuse an authentic-looking transcript with an independently trusted receipt.

Python use navigation scans only the existing confined visible-source scope, returns no excerpts, and inherits the file, depth and result caps. It does not import modules, resolve project configuration, execute source, expose an agent tool, or confer authority to act on a matching digest.

The separate-client cancellation mailbox is a trusted same-user Linux fixture only. It matches the generated receipt's run ID and snapshot and cannot launch, attach, or signal a process. Only the owner cancels its in-memory task; external lifecycle authority and crash recovery remain unimplemented. No live receipt, API, cockpit or agent permissions change.

The fixed Git movement rehearsal writes only inside newly generated trusted repositories and accepts no caller paths. The SHA-256 review and patch are fixture integrity checks, not authority to modify a real worktree. Existing content, links, dirty state and wrong pins fail before mutation; no production broker scope or delete operation is added.

Move preview rejects protected paths, AGENTS.md, redirected ancestry, multi-link or nonregular source files, existing destinations and different devices. Observation uses confined no-follow directory descriptors and a bounded byte read with rechecks. It is neither an atomic reservation nor authorization; the destination can change after success. No files, ledgers, permissions or repository state are written.

A move candidate is sensitive staged data. Its owner-private root must be outside and separate from the workspace. Staging refuses existing or redirected output, consumes only the exact reviewed source bytes and copies no unrelated files or execute bits. Publication does not grant authority or reserve the actual workspace destination. Keep the entire candidate off shared drives and out of public evidence.

Local recurrence is an explicit trusted-operator command, not an agent/API or
third-party ingress. It requires owner-private SQLite outside the workspace or an
explicitly configured migrated local PostgreSQL ledger. Ambient PostgreSQL service
and host-address overrides are refused. Both use the exact workspace identity. The one permissible fixture has empty scopes, no
tools, no user prompt, no configurable model and no connector. Approval of its finite
window is not a Vault grant. Scope and expiry checks assume a trusted local clock and
operator account; pause and cancellation stop later enqueues, not already created jobs.

Operator task history uses the existing local bearer and host checks. Workspace
identity is never accepted from the request, including on later pages. An opaque,
filter-bound cursor is a pagination guard, not standalone authorization. The
projection omits raw task text, audit payloads, approval details, workspace paths,
worker leases and credentials. It is not a public activity endpoint.

The OpenAPI operator connector validates one unique fixed GET on a literal
loopback origin and rechecks the exact operator-reviewed catalog bytes. It does
not resolve references or send authorization headers, cookies, ambient proxy
traffic or redirects. Bear in mind that a trusted local server can still
return sensitive or misleading data or implement side effects behind GET.
The connector cannot certify server behavior and adds no agent/network scope.

Optional local preview screenshots can contain sensitive page data. They are
bounded PNGs published without overwrite in a separate trusted owner-private
directory. Do not share captures or place them under agent workspaces. This
continues to use the existing preview relay and is not OS-level isolation for
hostile pages. A digest checks file contents, not who rendered the page.

Local Markdown skills are bounded files viewed by an explicit operator command.
Project and private global scope are not authority levels. Opens are no-follow,
including directories; previews recheck the selected workspace, origin and
fingerprint. Neither text nor a fingerprint can grant tools, run hooks, or
authorize installation. Do not put secrets in descriptions or Markdown.

A reviewed Markdown note may be explicitly attached to one scope-free scripted
fixture task. The exact review pin is checked before task creation; database
snapshots are bounded and validated against the bound workspace before entering
the simulation as advisory user data. No live/local model, tool scopes, memory,
or other project guidance can be selected with this path. The normal task event
interface redacts the entire snapshot payload; protect the actual database and
backups. A digest is not approval, authentication, or a defense against an
attacker with arbitrary database writes.

The local plugin store is operator-only and separate from workflow workspaces.
It validates bounded source bytes and a closed manifest, then publishes the
reviewed exact bytes without overwriting a version. Component traversal and
file opens refuse links; reopening verifies the private location, package ID
and digest. The installed package may emit data-only workflow notices and
supply explicitly selected hints, never executable hooks or new scope grants.
This relies on a trusted operator and local filesystem and does not certify
publisher identity.

Preview button activation names exactly one native non-submit control on a
trusted disposable page and checks for a new exact visible cue. No caller code,
selectors, input payloads, sessions or browser authority are added. The preview
relay is sealed against all new requests before the interaction baseline and
stays sealed until browser shutdown. Flagged navigation, popups, file chooser,
downloads, dialogs or WebSocket attempts prevent reporting success or publishing
a screenshot. This is not prevention of arbitrary local page script effects or
OS/process containment.

The fixed Bash PTY fixture accepts only an approved, locally present immutable
official Python image, a trusted Docker CLI and the local Unix daemon. Its
generated records cannot become Bash commands. The host side uses an empty
temporary Docker client configuration and a bounded printable protocol rather
than forwarding terminal control output. No workspace, credential, service,
arbitrary input or code is exposed to the container. Cleanup checks are not
proof against daemon failure, abrupt host termination or hostile workloads.

A candidate move can rename only the one prepared regular file between its
two reviewed relative paths inside a separate private disposable directory.
Workspace/manifest and directory bindings, byte fingerprint, normalized mode,
absence and a fresh direction-specific pin are checked. The kernel must supply
atomic no-overwrite rename. Candidate locks coordinate these commands, not
other processes with the operator's filesystem privileges; do not edit or
mount over a candidate concurrently. A late sync or verification error requires
reconciliation instead of automatic rollback. Pins are not signatures,
release authorization or permission to alter the original checkout.

The source-vector rehearsal takes bounded synthetic numbers and explicit site
bindings through an operator CLI. Every scored site must pass the existing
bounded no-follow source read and match the chosen workspace and snapshot
digest. No excerpt, source text, vector, token, or absolute path is returned.
The digest detects drift, not authenticity, authorization, or embedding
provenance. No tool or external connector is registered.

The built-in case rehearsal now verifies its observed source site pins before
patching and compares the approved candidate bytes to the isolated test
snapshot. The runner rechecks that snapshot before starting Docker, including
when a candidate changed after capture. The evidence is fixture-only, not
permission to execute a project or proof of resolved Python dependencies.

The optional separate Bash PTY observer uses a private same-user fixture record
and runs only bounded local inspection/list commands against exact identifiers.
It validates the fixed fixture config and socket identity, returns no backend
details or terminal streams, and treats a missing listing as unconfirmed
completion. It is not an OS privilege separation mechanism or a reconnect
capability; normal operator permission to the local Docker socket still applies.

The opt-in PTY history is private bounded fixture metadata. It stores no
terminal records, PIDs, container identities, image identities, paths or
credentials. A canonical hash chain detects crossed or missing intermediate
records on offline reopen, not coordinated same-owner rewriting, removal of
a suffix, or storage power loss. Historical status grants no live authority.

Operator Python importer lookup uses the existing confined, no-follow source
scan and bounded AST parser. It returns only static location metadata and
exact source digest anchors, does not execute modules or read project
configuration, and is not registered as an agent or privileged connector tool.

The terminal Source tab can only search the selected local workspace and open
a candidate's pinned source line on deliberate operator action. It checks the
workspace identity before and after reads, renders text as escaped inert data,
and does not store source in task state or expose it through the API.

The optional materialized-candidate check is an operator-only read. It verifies
the original review and selected baseline, reconstructs the exact manifest,
and reopens only bounded regular private candidate files using no-follow
reads. It exposes only scoped metadata, not content, grants, or any claim that
the entire source tree is clean. Do not run concurrent writers during checks.

The candidate test preview joins the exact review to the existing test snapshot
only after independent file hash and workspace checks. It does not grant a
task scope, open the Docker socket, invoke project code or mark execution as
authorized. The existing runner must still recapture the pin before any run.

The opt-in approval witness executes only a generated ordinary test in the
existing locked-down runner. The negative control uses absent backend paths
and checks that drift stops before backend preflight. It is not evidence of
production Vault authorization or permission to run an arbitrary checkout.

Connector inventory is an explicit offline operator command. It opens the
selected private directory once and uses metadata-only Linux descriptor opens
for its entries before reading eligible private regular files by pinned
descriptor. It emits no endpoints, credentials, credential variable names,
catalog details or raw content, and adds no task permission. Detected directory
changes suppress results; this is not an atomic filesystem snapshot.

Curated reference pagination returns enrolled names only. Opaque continuations
are bounded, never logged or returned by discovery, and sent only back through
the existing configured session. Invalid, repeated or excessive pagination
fails without partial discovery. Listing is not authorization to fetch or run.

In the terminal Source tab, ranked search inherits the workspace's confined
read policy. The UI discards result excerpts, only showing scoped locations
until an explicit exact-line open. A search setting change invalidates the
selection. There is no automatic background source read or new tool scope.

Optional OpenAPI response-shape validation uses only the pinned catalog's
inline closed record contract. It may refuse malformed, extra, missing or
out-of-bounds data without displaying the body. Passing never makes returned
content authoritative. The same fixed anonymous loopback GET is the only
network action.

Compose status is an explicit operator-only read of two labeled services in
a named local fixture project. It uses a bounded ID list and fixed state,
health and label projection, not full inspection, logs, environment, or
tokens. Crossed labels, a moving container set or backend pointer changes do
not imply health. Status carries no process-control authority.

Offline workflow preview reads only explicitly selected local files. It
validates simulated provider definitions without constructing providers and
shows bounded graph metadata rather than prompts, events or skill text.
It opens no runtime database or network socket, creates no workspaces, and
does not grant any of the scopes it lists.

Workflow progress is an operator-only projection for one exact workflow ID
and original directory identity. SQLite refuses absent and linked database
files and uses read-only/query-only mode; migrated PostgreSQL uses a read-only
transaction and existing local connection restrictions. Only scheduling
metadata is returned. The snapshot cannot create a schema, change state,
launch inference, access approval records or confer any execution authority.

The terminal workflow view must use the operator-selected local store and
original graph root. It does not enumerate or poll workflows. Editing the
selection clears prior output, and a late response for the previous selection
is discarded. Render plain scheduling metadata and generic read errors only.

The offline wheel fixture verifies the closed wheel pin before contacting the
trusted local Docker daemon. Its only write area is a container-local tmpfs.
It has no host filesystem mounts, registry path, external package selection,
credentials or operator-supplied requirement input. No new agent security
scope or execution permission is implied.

Dependency inventory returns bounded, normalized declaration metadata from
one confined manifest. It omits raw URLs, source paths, marker expressions and
arbitrary version labels. It has no resolver, package install, network, build
backend invocation or new broker scope. The digest is a byte anchor only.

The local lock comparison reads only the selected workspace's two root
metadata files and rechecks both. It neither reads artifact locations nor
returns raw paths, URLs, marker expressions or hash strings from lock entries.
Manifest and lock digests bind bytes for review, not execution permissions.

The separate wheel-byte command rechecks the reviewed metadata pair before
and after a bounded stream read from `wheelhouse/`. It rejects links, alias
selections and changes in file identity, and never follows lock locations,
opens an archive or changes permissions. A match is only byte equality
against a declaration.

The synthetic dependency project reuses the isolated wheel worker with no
host mounts. It gates the run on fixed reviewed metadata, wheel and source
bytes, then sends only the baked test program. Neither its hash report nor a
passing fixture grants installation or execution rights to a project.

CI log diagnosis opens one selected private regular file relative to a
no-link absolute directory, checks owner, mode, link count and byte
bounds, and rechecks both identities and the file stamp. It launches
nothing, retains no capture, and emits fixed categories and numeric
anchors, never the original lines. Untrusted text may imitate a footer;
the digest is a byte anchor, not a signature, approval or proof of origin.

The PowerShell Core qualifier selects only the pinned Microsoft Linux
image and two baked programs. It checks Docker's exact configuration
before start and each fixed child checks its own effective UID, zero
effective capabilities, no-new-privileges and an active seccomp filter.
No host mounts, injected environment secrets, network, or host command
fallback are available. Bound output and verify cleanup before a report
can claim either case. Do not infer native Windows isolation from Linux.

The PowerShell qualifier treats Moby's classic config identifier and its
containerd target descriptor as distinct pinned forms of the same image.
A manifest-based ID must come with the exact descriptor at image inspect
and at both container observations. No tag, architecture substitution, or
unrelated ID is accepted, and no runtime privileges were changed.

The background PTY fixture uses the unchanged inspected networkless
profile and a separate exact Bash program. Only generated tokens and
fixed terminal records are typed by the owning harness. A coprocess
receives its completion or cooperative cancellation through private
pipes, not terminal commands or host signals. Unknown records fail
closed; exact child status, terminal exit and Docker cleanup are checked
without disclosing the session nonce or internal PIDs.

Fixture review reminders query only the selected workspace/task/operation
and read revision and expiry, never proposal content or event payloads.
The recipient must match existing synthetic enrollment; using that
binding does not construct an authenticated actor. An inbox message or
receipt grants nothing. No network, key release, durable outbox, live
credentials, or workflow writes are enabled by this path.

Pending approval discovery is read-only at the ledger boundary. It does
not query prompts, proposal/event bodies, approval actors, operation IDs,
lease tokens or proofs. SQLite uses an existing private file outside the
workspace with read-only database access and ordinary SQLite WAL
coordination. PostgreSQL uses an explicitly selected local Unix socket
and a read-only transaction. Neither result changes runtime state or
grants authority.

The terminal Pending review view must be explicitly enabled and click
to read; the cockpit's normal task refresh does not inspect its
snapshot. It pins the SQLite file and workspace and renders only closed
state labels and bounded metadata. No network, approval controls or
new mutation path is enabled by this view.

PowerShell Docker phase errors contain only fixed labels and bounded
status text. A create timeout gives the owning process no new container
ID and does not authorize start or removal. If cleanup cannot be
verified, report it without disclosing client output or raw identities.

Local document capture accepts only one pinned private enrollment
and one scripted anonymous GET to a literal IPv4 loopback `/docs/`
route. It does not follow links, redirects or content encodings, use
environment proxies or carry cookies. It rechecks the enrollment and
private directory before atomic no-overwrite publication. Offline verify
never opens a socket or prints raw content. Neither hashes nor a matching
snapshot grant execution, approval or further retrieval.

The explicit document cite mode uses only the confined and fully
verified local snapshot. It never contacts the enrollment endpoint,
writes or prints an unselected line, and reports out-of-range/stale
evidence without partial output. Its result contains private selected
text as inert JSON, not an executable instruction or proof of origin.

The operator forward Python view inspects only exact visible paths
under one explicit relative import root, with no-link directory walks,
bounded regular-file byte reads and before/after identity checks. It
parses the selected source only, hashes candidate files as data, and
does not execute or import any module, emit source bodies, inspect
ambient paths, or confer execution authority.

The optional Python dependency walk starts from the same pinned source
and explicit visible import root. It parses at most twelve admitted
files and limits depth, edge count, descriptor probes, aggregate bytes
and output. It neither evaluates import hooks nor follows attributes or
ambiguous targets. The shared snapshot is rechecked before any result.

Offline release evidence review accepts only three fixed private file
names, exact independent digests and known schemas. It emits bounded
derived summaries, not report text or paths, and runs no generator,
network request or write. Passing reports never attest provenance, grant
authority or satisfy an independent production security assessment.

The first-run smoke path accepts no project files, operators, credentials,
connectors or commands. It admits a trusted absolute private local scratch
parent, creates an unpredictable temporary child and uses only generated files
and built-in scoped simulated tools. Its automatic decisions apply solely to
those disposable ledgers. The result is not signed review or release authority.

Provider turns are not execution authority. Normalized event envelopes are
validated before assistant output or proposals are committed. Tool arguments
are bounded plain JSON copied on receipt; the broker independently enforces
its schema, scope and exact approval. The local adapter fails closed on
ambiguous JSON; no new transport or privilege is enabled by these checks.

Local inference retains an operator-selected literal-loopback port and one
fixed anonymous route. No client credential forwarding, redirect, proxy lookup
or implicit reconnect is allowed. Cancellation and total deadline shut down
the socket before the task exits. An incomplete or ambiguously framed response
does not create a proposal. This adds no model, connector or tool authority.

Stdio tool review reads an operator-owned private registry and invokes only
initialize and bounded tool listing on the selected trusted peer. It emits
only the enrolled tool's supported input fields and pin, omits peer free text
and cannot invoke, register or authorize a tool. SDK decoding precedes page
validation; this path must not be used as a sandbox for untrusted programs.

The optional MCP input pin only constrains the already allowed read_text path.
Complete same-session listing, exact-name selection and a local copy of the
call arguments precede dispatch; client checks do not replace the server
workspace boundary, review authority, or trust in the configured peer.

Terminal slash commands are a closed set of UI navigation actions in a
separate modal field. They do not run tasks, open review payloads, authorize
anything or enable an optional pane. The Review shortcut focuses the existing
button; opening the proposal and recording a decision remain separate actions.

Terminal history reads only saved task and latest queue summary fields for the
original workspace on explicit Search or Next page. It does not read task
payloads or lease data through the history query; results and cursors are
discarded when filters change. Navigation and refresh do not invoke history.
The local cursor is not a credential or permission to act on a task.

The unlocked web console's Jump to section control only moves DOM focus. It
cannot request data, open a new inspector, acknowledge an operation, or apply
a decision. Locking removes the control with the rest of the console.

The branch view lists only validated direct local heads through the existing
no-transport Git runner. It checks the ordinary HEAD file against that view and
a commit resolution, refuses corrupt or overflowing results, and never returns
Git diagnostics, commit messages, remote-tracking refs, or config. It applies
only to explicit trusted checkouts with no concurrent writers.

Local branch comparison uses two explicit, rechecked local commit pins and
the existing no-transport Git runner. Truncated, malformed, stale or shallow
results fail without counts. No branch is selected or changed; no commit
messages, intermediate commit IDs, or Git diagnostics appear in the result.

The changed-path view rechecks two explicit local branch pins. It outputs only
bounded visible path/status metadata, an omission count, and those pins.
Protected or unrepresentable names, raw diagnostics, file contents and commit
messages do not appear. No transport, rename detection or Git mutation runs.

The opt-in terminal Repository view never contacts Git from mount, navigation,
selection, polling or refresh. It rechecks the workspace and Git directory
around deliberately requested reads, then shows only the operator CLI's
metadata. It does not register capabilities for agents or change the ledger.

Terminal receipt comparison uses two distinct names from the current
authorized private store inventory after an explicit action. It verifies the
store identity around the read and displays no run IDs, fingerprints, logs or
backend details. Refresh clears the selections and never compares a pair.

The opt-in terminal recipe pane reads one explicit private file for the
original workspace and rechecks both identities during preview. It hashes
only the existing selected project inputs and displays no source bytes,
absolute source path, config or raw errors. It does not start a runtime or
grant approval.

Recipe-to-receipt comparison validates an immediate receipt name, keeps the store outside the workspace, and rechecks private directory and metadata identity around the selected read. It reads only start and result metadata and emits an allowlisted saved state and snapshot relation, not digests, source, logs, or live backend state. This is not attestation or evidence of current liveness.

The operator-only branch file preview checks one confined path at two pinned local heads. Only ordinary tree blob modes are accepted; captured bytes must hash back to their recorded Git blob ID. It makes no worktree or index content read and does not invoke Git diff drivers. Output can contain private committed text and is never an approval or patch.

The terminal requires an independent committed-text flag in addition to the Repository metadata flag. The current bounded path list, exact pins, workspace identity and Git directory anchor control a single deliberate preview. Navigation and refresh invalidate selection and suppress in-flight results; output remains private literal text, not instructions or apply authority.

Offline test input review checks the original workspace and private recipe identity before and after a bounded static dependency walk for one explicitly pinned selected test. It returns projected path hints and counts, no source, digests, import names, runner authority or execution.

The optional terminal Bash history view opens only six fixed filenames relative
to the pinned private record directory. The reader rejects replaced directories
and observed file entries that change. Stored observations and the fixed result
are historical fixture claims, not current status, cryptographic attestation,
process identity, or authority to attach, send input, or start another run.

Paired PTY rehearsal uses exactly two generated fixture members on the
standard local Docker socket and cannot combine with other modes. Names,
container IDs and slot-specific input values remain internal. A member gets
no cleanup-by-ID operation before its own inspected identity and policy have
been bound. A paired result requires both scoped cleanup checks, and cannot
authorize general process management.

Local CLI task inspection, review and cancellation must identify the bound
workspace. A known foreign task and an absent task produce the same refusal.
An operator can still explicitly list bounded database-wide task metadata,
which neither exposes pending operation arguments nor delegates authority.
Anyone with direct filesystem or database access is outside this boundary.

The compacted provider view never authorizes an action. The omission marker
includes only a runtime-derived count; clipped output remains data and raw
operation IDs stay in the durable ledger. Compaction does not rewrite history
or transfer grants. The broker, pending operation and durable approval must
still match separately.

Compile-only Python reads only selected confined UTF-8 file snapshots and
rechecks their identities. It discards code objects, does not invoke project
code or load project codecs/dependencies, and publishes no diagnostic source
excerpts. It adds no agent-facing execution permission.

Structured preview extraction inherits the explicit trusted literal loopback
preview boundary and further narrows its relay to the selected HTML document
and same-origin scripts/stylesheets. It refuses unexpected browser activity
and does not collect surrounding page text, links or form values. Browser
output is untrusted data. Digests bind observed content, not site identity,
permission or host isolation.

Named task workspace profiles are local operator data, not credentials or an
authorization source. Profiles are single-link 0600 files created without
overwrite in a separate operator-owned private directory. Profile paths and
workspace roots use no-follow descriptor traversal; the root descriptor must
match the saved device/inode when preparing a task and when opening its files.
Keep profiles outside Git and tool workspaces. This is not protection against
the operator's own OS account and does not provide durable tenant identity.

The contributor stdio exercise launches only trusted checkout fixture code in a
temporary directory with no inherited caller variables. A fixture-side check
also rejects unexpected environment variables. This is not an OS sandbox.
The virtual catalog never reads selected filesystem names; advertised tool
metadata grants nothing. No model, scheduler or credentials are connected.

The zipapp rehearsal accepts no project-controlled input. The daemon
configuration and created container must match the closed Python policy,
with non-root UID/GID, no network or host mounts, no new privileges, resource
limits and non-executable scratch storage. Only fixed source bytes execute
inside the fixture. Archive bytes returned to the host are checked and
discarded, not extracted, executed, or treated as approval.

Workflow handoff reconciliation checks the saved node directory identity on
the opened descriptor, opens only direct declared predecessor copies with
no-follow rules and rejects linked, changed or additional names. Publication
never replaces a file, and the exact set is rechecked before starting a
worker or resuming an approved node. The trusted operator account still owns
the filesystem and database; this is not live tamper resistance or new agent
authority.

The foreground recurrence poller is limited to one original local workspace
and one already approved fixed schedule. The exact job, task fixture and tick
provenance are checked under the same ledger transaction as the claim; an
inactive schedule gets no new claims. Results are metadata, not a grant.
A poll does not install a daemon, expose model/tool authority or claim
arbitrary work.

The SSH rehearsal generates only synthetic Ed25519 keys, binds a fresh port
on literal IPv4 loopback, and requires a matching pinned host key and one
client key. It ignores SSH user and system configuration, does not use an
agent, and permits only its fixed status request. Other commands, shell
and forwarding are rejected without running shell code. Temporary key
files and listener are removed; there is no live remote access.

The portable SQLite recovery drill uses synthetic state only. Its in-memory
size and digest pin checks the transferred bytes; it is not an external
signature, encryption, trust in a new directory or authorization to resume an
operation. Valid bytes reopen only with existing workspace access controls.
A different workspace and a byte-identical replacement directory at the same
path cannot list, approve or resume the pending task. The rehearsal does not
import an operator's backup or automatically rebind approvals.

The local audit stream checks operator authentication and exact workspace
binding, including on each bounded ledger page. The cursor strictly selects
later events and conveys no authority. Malformed or repeated cursor fields
are refused. Private skill attachment content stays redacted; other audit
content remains sensitive. Do not expose this loopback endpoint publicly.

The console continues task audit reads only after an explicit click. A
cursor belongs to the selected task and current unlocked tab; new selections
and locking abort and discard it with the displayed rows. An expired
operator session clears the console. The browser stores neither the token,
audit rows nor cursor in Web Storage. These are UI privacy controls, not a
substitute for server authentication or protection against a compromised
browser.

The task-audit CLI only reads one explicit original workspace and task.
It requires a private existing SQLite file outside the workspace or a
local PostgreSQL Unix socket with confirmed read-only transactions. It
does not create tasks, approve operations, launch workers, or update
ledger rows. SQLite may manage its ordinary WAL sidecars in the existing
private store. Output is operator-private and can contain sensitive task
events; do not redirect it into a shared workspace or publish it.

The operator-only JS/TS dependency review requires the source digest and the
existing pinned isolation policy. It only probes bounded visible relative
JS/TS paths and uses confined no-follow reads. It does not expose candidate
source bytes, follow non-relative specifiers, read configs or execute
workspace code. The report is not an authorization or filesystem snapshot.

The JS/TS dependency trail does not add an execution capability. It follows
only single confined candidates pinned by the previous observation, keeps
the same inspected parser identity and checks the workspace and visited
source bytes again before returning. It does not read package metadata,
infer alias targets or load project configuration.

Static preview link review takes two operator-selected document addresses and
independent SHA-256 pins. A bounded anonymous Node GET checks the source; the
destination is fetched only after Chromium sees one exact visible native
anchor to that canonical route. Chromium receives only verified bytes and has
no request relay in this mode. It does not click, execute page scripts, carry
browser headers, or use redirects. Trust the selected loopback app and its
GET semantics; this is not OS-level network isolation or an agent capability.

The optional disposable Compose gateway observer binds the labeled two-service
deployment, exact loopback port, local Docker socket and service lifetimes
around one fixed anonymous health request. It neither sends credentials nor
changes route authentication. It rejects redirected or mismatched responses
and retains no response bodies, Docker logs, container IDs, or local socket
details. A matching response is not endpoint authentication or production
deployment authority.

Git review export publishes one private, non-overwriting bundle after
reconstructing the exact pinned review against the selected original state.
Its root and child contain only the approved selection; Git independently
reopens and checks all packed objects, paths and bytes in an empty private
store. It copies no refs, config, remotes or originals' commit objects and
does not run hooks or check out content. Bundles contain private before/after
source and must not leave operator storage without deliberate review.

The console workflow progress GET uses only the configured store and exact
original graph directory identity. Its no-store response is a bounded
read-only projection without task IDs, prompts, approval or audit material.
The web view starts only on explicit inspection and aborts and discards
obsolete requests without storing them or altering scheduling state.

The optional CLI model-facing Python use lookup requires both a task scope
and a matching operator-configured workspace directory. No model path
argument is accepted. The directory descriptor must match before parsing
and the original workspace and directory are checked again before results.
Only bounded unresolved location metadata and file content hashes are
returned. Ordinary file-read grants, replaced directories, the web API and
workflow tools do not get this capability implicitly.

The foreground workflow batch accepts only selected built-in fixture profiles
and the existing file scopes. A single reservation respects the exact graph
root, eligibility, extension binding, and capacity. Each reserved node goes
through its ordinary task and approval boundaries in its own workspace; no
new credentials, tools or peers are exposed. There is no auto-refill or
automatic reclaim. Asynchronous overlap is not a stronger isolation boundary.

### Durable synthetic review reminders

The explicitly invoked SQLite fixture stores only the workspace/channel,
task/operation, original revision/deadline and a delivery bit in its
private ledger. It opens no network or route and has no approval or task
mutation API. The approval ledger's existing write transaction makes
the exact pending check and synthetic receipt atomic with respect to
decisions and task changes. Refuse foreign, ambiguous, stale and
expired pins; the 32-record workspace/channel quota includes old
receipts and provides no silent pruning or reset. Only constant text
leaves the internal correlation view. Receipt history is not proof of
current pending work, authenticated delivery, human presence or approval.

### Declarative tool lifecycle history

The existing private pinned catalog may label one exact trusted tool at
each of the committed dispatch and result boundaries. Labels cannot
register or invoke tools; there is no callback, command or user content.
Notices exclude arguments, output, operation IDs, private paths,
approvals and error details. They never enter model context. An
interruption after the dispatch marker does not create a result notice,
does not prove whether the side effect occurred, and cannot enable replay.

### Offline job evidence

An exact job read adds only one optional private, regular, bounded
`job.json` under explicit operator selection. Bind its reviewed digest
and exact PR/head/run/attempt/job before producing observations. Return
only stage categories, ordinals and known states. Discard unknown step
names and raw fields. An observed failing stage is not a causal finding,
live provenance, privilege, or authorization to retry or merge.

### Private review composition

Only explicit local composition is supported. Verify both owner-private
single-link review files, two fingerprints, the selected clean commit
union and the original private candidate anchor/layout/content. Refuse
stale, crossed or overlapping edits and output collisions. The new
bundle contains private text and goes only to a separate private
operator directory. No worktree or index mutation, execution, merge or
lock across independently writable inputs is claimed.

### Composed review test qualification

Only the fixed generated test fixture uses the three-run qualification.
The test runner receives an independently selected exact approved
snapshot for each candidate. Reusing a control's snapshot on the
combined candidate fails before backend access. Composition, candidate
materialization, and preview remain separate from execution authority.

### Console tool activity filter

A read-only presentation of already loaded task audit records, not a
new endpoint or a change to the raw audit API. Validate the exact closed
marker schema and omit names of declarations, output bodies, arguments,
challenge material and identifiers beyond the audit position. Malformed
markers produce only a fixed notice. Selection, refresh and lock clear
this view with the existing audit state. No background requests, browser
storage, model context or implicit action.

### Offline receipt history search

Open only a selected absolute private store and immediate candidate
directories, with directory-relative no-follow opens. Read at most 128
entries and two bounded, owner-private, single-link metadata files per
receipt; reject observable root changes. Project recognized timestamps,
outcomes and exit codes only. Invalid metadata is unknown and cannot
match a snapshot. No raw metadata, run or backend identifiers, output,
automatic lookups, live status checks, or replay crosses this surface.

### Read-only isolated lint

The fixed operator CLI verifies the same local socket and exact Ruff
image, then inspects a nonroot read-only, no-network, no-mount container
before sending up to 48 KiB of pinned input. It accepts no backend or
command override, has bounded stdout and time, checks recorded exit state,
requests container cleanup, and rejects source/workspace drift. Only
known rule codes and positions cross the output boundary; this is not
an execution approval or a way to run project code.

Ruff recognizes only two immutable identity representations belonging to
the same release. The manifest representation requires the exact OCI
descriptor, not a registry alias. Image inspection also binds the ordered
root layer hashes. A crossed identity or descriptor suppresses evidence,
even after container exit.

### Check-only formatting

The same verified isolated image runs a separately allowlisted check-only
format command. Bound both output streams and treat them as untrusted.
For syntax errors, project only a recognized line and column associated
with the synthetic filename. No raw stderr, replacement bytes or diff
is displayed; stale input or an unrecognized result fails closed.

The check uses a fixed relative synthetic label to avoid Ruff changing
diagnostic path spelling under its working directory. Arbitrary paths,
raw parser text, and extra records remain disallowed.

### Snapshot-bound Python preflight

Require explicit selection and a fresh exact pin before dispatching.
The fixed check plan caps source and output, rechecks the combined set
before and after isolated work, and treats a changed root or file as a
whole-report refusal. The same pinned socket and image gates apply.
No mount, source execution, auto-fix, privilege or connector action.

### Terminal outcome search

The opt-in cockpit view reads only saved metadata from the configured
private store, separate from the bound workspace. Pin the directory
identity through the descriptor-bound read and pagination; a replacement
before opening must not expose the new directory. Discard stale UI
results on view or filter changes. Unknown entries are not attributed to
a snapshot. Do not display raw logs, run IDs or backend bindings, and do
not authorize actions from saved receipts.

### Recipe-to-search handoff

The opt-in handoff checks the original private recipe and workspace
again before moving only the exact snapshot digest into the local
search field. A changed input, refresh or navigation invalidates the
transfer. Filling the filter does not open a receipt, call Docker or
grant test approval.

### Private SQLite checkpoint verification

Accept only trusted local backup files with private ownership/mode,
one hard link and no sibling SQLite sidecars. Bound capture to 16 MiB,
inspect only the captured disposable read-only copy, disable trusted
schema execution, and require ordinary runtime tables, SQLite integrity
and foreign-key checks. Project counts only for the selected original
workspace. Stage the full private copy only with an exact digest, a
distinct private destination and no overwrite. This cannot attest the
backup origin, prove a worker is alive, grant approval or activate the
saved database. Never publish its contents.

### Exact local Git path history

Use the trusted local repository reader with a full branch pin,
literal protected-path validation, no external diffs, no text
conversion, no lazy fetch or rename traversal. Project only the
expected path's validated commits, times and change kinds. A drifted
branch, changed checkout, Git diagnostic or unexpected record refuses
the whole result. Do not add this path to the model's tool registry.

### Offline wheel acceptance

The trusted-checkout-only rehearsal stages an explicit bounded package
inventory and verifies each build wheel before use. No repository
state, private artifacts or source outside the package enters the wheel.
Build and install have no index access, no optional dependencies in
the installed environment, and no publication or live connector runs.
The report does not attest cross-host reproducibility or release approval.

The installed recovery case uses two synthetic workspaces and new
private SQLite paths. It proves selected-workspace denials, a mismatched
operation refusal, and no replay of its completed fixture. The copied
database is not a workspace-rebind operation and must not be used as a
production restore procedure or live authority.

The terminal trace copies the selected source digest and local import
root into a bounded read-only worker. It checks the already-open
workspace directory against the original cockpit scope before reading.
The UI displays paths and location metadata only. A candidate does not
authorize additional access, imports, changes, or execution.

The terminal tool-only audit projection omits prompts, arguments,
result and error bodies, reasons, and operation fingerprints. Invalid
shapes are hidden. No filter interaction requests another ledger
read or authorizes any action. A scoped read failure clears the cached
audit; the ordinary operator audit remains unchanged when not filtered.

Per-profile message ceilings are trusted runner configuration, not
data read from tasks, workspaces, model frames or memory. They only
tighten an existing limit and do not grant permission or change an
approval. An oversized prompt is refused before a provider receives it.

Routine terminal display reads the selected task by ID and workspace
in a read-only transaction. It redacts private skill payloads in SQL
before decoding a bounded audit tail. A display snapshot is not
permission, is not used to approve, and clears if the workspace changes.

SQLite recurrence startup still rejects public, foreign-owned,
nonregular and multiply linked files. An optional sidecar seen with
zero links is not accepted as a file: it is observed again at the
same path with a fixed attempt limit. The main database does not
get that exception.

Workflow handoff inspection uses an existing operator-owned private
SQLite store with read-only queries and binds graph and node to their
original directories. It only compares the bounded direct input set.
Artifact bodies, absolute paths and task identifiers are not reported.
A match is not permission to seed, resume or execute.

The optional terminal Workflow inputs panel binds the original graph root
and private SQLite file at startup and rechecks both surrounding each
explicit observation. It discards late results across selector and tab
changes. It does not enroll a store, authorize a worker or export artifact
contents; the PostgreSQL option is restricted to the local socket below.

PostgreSQL handoff inspection also supports a preselected local Unix
socket outside graph workspaces. The reader pins the socket identity and
refuses TCP or ambient address/service selection. Both observations use
one connection in a server-enforced read-only, read-committed transaction.
No migration or worker handle is created. This is local operator access,
not a production credential or database authorization mechanism.

Pinned worktree review uses the trusted local Git allowlist, one literal
tracked path and descriptor-relative reads without following links. It
verifies blob identity and rechecks HEAD, the selected index row and
worktree bytes; any detected drift refuses the whole display. It does
not run Git filters or external diffs, refresh the index, or grant a
new agent tool.

The terminal Worktree pane requires its own operator opt-in in the same
trusted checkout. Pinning reads HEAD metadata only; comparing one exact
path is separate. Text is rendered without markup and discarded on
selection and view changes, including late results. No stage, apply,
approval or agent tool is exposed.

Connector transfers accept one closed, canonical profile and use
descriptor-relative private reads and no-replacement publication. The
review shows only validated configuration, and import requires the exact
bundle SHA-256. Export, review and import neither resolve credentials nor
contact a provider. An imported profile is local configuration, not an
approval, proof of peer safety or capability granted to an agent.

### Compare two private SQLite recovery points

The operator supplies two independently retained SHA-256 pins and one
exact task in its original workspace. Only trusted bounded offline copies
reach SQLite's immutable reader. Both original files and the workspace
identity are rechecked before reporting. Event content and the selected
records are compared privately; output is relationship and equality flags.
The command starts no worker, grants no authority, and does not infer that
a duplicated or missing recorded action is safe to repeat.

### Operator reverse Python impact review

The explicit scope is one conventional Python subtree and one pinned
target inside the same configured import root. Read with descriptor
relative no-follow paths, hold the workspace identity, bound directory
entries, source bytes, probes, import sites and output, and reobserve the
inventory and inspected files. The report does not show source bodies.
There is no runtime inference, project execution, dependency loading,
network, writes, agent permission or authorization to edit.

The Python impact command's exact-file mode never scans directories.
It accepts only a bounded list of separately pinned, visible workspace
files and validates every selected source without following links. The
target and conventional import probes remain bound to one import root.
It infers no package context outside that root and grants no authority.

### Synthetic Compose checkpoint transfer

Only the disposable smoke script feeds generated SQLite bytes to the
fixed container helper. Backup reads the active source through SQLite's
online backup API. A bounded digest-pinned pipe is staged into an empty
separate state volume; no current volume is overwritten and no relative
workspace path is rebound. The original pending review cannot be
interpreted as permission to replay the edit after the shared workspace
has changed. Never pass operator backups or a real deployment to this drill.

### Private text-to-WAV file rendering

The explicit operator file path requires owned 0700 directories and a
single-link 0600 regular input. Linux descriptor-relative lookups reject
aliases and special files. A raw SHA-256 pin is verified before rendering;
source and output directory identities are rechecked before no-replace
publication. Neither the phrase nor its paths appear in the JSON or the
synthesizer arguments. Treat the actual WAV as private source contents.
No credentials, broker grant, or hosted request is involved.

### Compose image identity in the deployment drill

Only the three checked-in Docker Official Image references are pulled.
The fixture targets the local Unix daemon rather than ambient Docker
routing. Each actual platform and ordered root filesystem layer list
must match independently. The pinned gateway and built runtime identities
are rechecked after recreation and restore. Content pins are not signatures
or authorization, and no production image is published.

### Operator-only committed Git baseline staging

Git metadata validation precedes exact committed path lookup. Source
checkout and Git directory identities plus current HEAD are rechecked.
Selected committed blob IDs are verified; linked files, submodules,
binary content, known protected names and conflicting path spellings
are refused. The private candidate omits executable bits and Git metadata.
No branch mutation, host execution, credential access, or execution
authority follows from the saved review digest.

### PostgreSQL pending review metadata

The pending-review CLI and explicitly enabled terminal panel pin an
existing local Unix socket outside the selected workspace. Explicit
socket routing refuses ambient host-address and service overrides.
Verify the current schema and server-enforced read-only transaction
before issuing one narrow qualified query. Return no prompts, operation
arguments, actor, proof or challenge. Neither observing a row nor showing
it grants a decision or permission to resume.

### Durable PostgreSQL review reminder fixture

Schema v8 adds only the same closed notice table used by SQLite. Exact
workspace, recipient, task, operation, revision and deadline are checked
inside the existing ledger transaction before queueing or recording
a receipt. Only an existing synthetic enrollment can use it. Neither
enqueue, retry nor delivery creates a challenge or records an approval.
No real Telegram, MCP, transport or credentials are configured.

### Focused operator Python test selection

Only plain exact unittest identifiers tied to explicitly selected test
files are accepted. The fixed bootstrap treats case names as operands,
not executable code or shell flags, and loads only exact named test
modules itself. Existing kernel probes, resource limits and isolation
apply. The snapshot binds the canonical case list and all file bytes.
A missing case or a stale approval never expands execution to discovery.
The project test code is still trusted by the operator.

### Exact-case saved test recipes

Focused recipes keep the same private filesystem and workspace controls.
The versioned record accepts only a canonical exact case list tied to
the selected test modules, refuses duplicate JSON keys and unknown fields,
and stores no Docker authority, credentials, code, shell command or
approval. Receipt matches are offline evidence only. Changing the
selection changes the review pin before any backend action.

### Queue recovery observation

Only the existing private SQLite store or a pinned local PostgreSQL
Unix socket is accepted. The exact job must belong to the original
workspace. The bounded read projects event kind, sequence and an
operation identifier for internal matching only; no payload or lease
token is returned. A missing or uncertain result never triggers
re-execution, reauthorization, release of a lease or an approval.

### Declarative plugin upgrade preview

The offline command accepts an exact private installed manifest and exact
external candidate, observes both again under the store's shared advisory
lock, and refuses an occupied revision slot. It prints no manifest bodies,
hints, notice messages or hook destinations. Neither matching pins nor an
unoccupied slot authorize installing, activating or rebinding anything.
A later install independently rechecks its manifest and acquires its own lock.

### Exact Node test execution

Only an explicit trusted disposable project and a preloaded published Node
digest are supported. Use a single local Unix Docker endpoint and a blank
client configuration; do not inherit proxy or credential variables. One
read-only bind contains only the captured and reviewed modules. The container
has no network, runs nonroot with dropped privileges and bounded resources,
and cannot reach the Docker socket. Check the actual configuration before
attaching; require inspection after exit and verified removal before reporting
success or test failure. This is neither untrusted-code isolation certification
nor production authorization. Raw process output stays with the operator.

### Offline JavaScript package custody

Only an explicitly selected owner-private archive outside the workspace is
read. Recheck the exact archive SHA-256 and filesystem identity before
staging. Reject unsupported metadata, links and ambiguous paths; no archive
extractor writes a caller-selected destination. Existing Node Docker
controls still apply to imported code. The archive cannot grant new scope,
supply a credential, run package scripts, change other projects or authorize
its own use.

### Reviewed Bash batches

The script and each selected input contribute to a fresh operator run digest.
Only the captured bytes are mounted read-only; no shell initialization file,
user/client environment, live credentials, checkout mount or network access
is configured. One exact bounded tmpfs scratch directory is ephemeral.
The lifecycle checks the exact image/configuration and verifies that the
container was removed before reporting completion. Do not pass untrusted
scripts or treat partial output as a verified result. This stays operator-only.

For the Bash image, different Docker image stores may report different
immutable descriptor IDs for the same exact image. Accept only the
closed reviewed set and require the repository digest, platform and exact
ordered filesystem layers as separate checks. A matching tag, image ID
alone or a different layer order is insufficient.

### Standalone Git snapshots

An explicit new snapshot mode produces a private repository with one
parentless commit; it does not clone or attach to the source. The trusted
Git binary runs fixed, local plumbing with no templates, hooks, signing,
ambient Git config or allowed Git transport. Only explicitly selected
committed text is hashed into the index. Candidate files are nonexecutable
and metadata outside the workspace stays private. Subsequent manual
actions are the operator's responsibility; no runtime Git write grant is
created, and the OS account must control the private destination.

### Reviewed preview artifact transfer

The closed artifact mode reuses a static pinned loopback page review with
JavaScript disabled. There is no click, browser download event or browser
request forwarding. The separate GET carries no browser metadata or
credentials and cannot redirect. Binary attachment type, deadline,
size and exact bytes are checked before a mode 0600 write in a bound
private directory on Linux. The selected local filename is independent
of response headers. The output is untrusted, not parsed, extracted,
executed or enrolled as a tool. Use only known safe routes on a trusted
disposable app; this is not a sandbox for hostile pages.

### Closed Node package dependencies

The additional operator mode accepts only bounded private archive
selections bound to a distinct preview digest. Each manifest may add a
small exact-version dependencies map; all package names are unique and
reachable from reviewed roots. No scripts, version solving, registry
access, or filesystem extraction is used. Declare and pin all bytes,
then assess them independently: the flattened Node lookup is not an
authorization boundary between packages. The original reviewed
nonroot, read-only, networkless Docker policy is unchanged.

### Bash selection and exit evidence

A Bash descriptor stores a private input selection, never approval.
The dedicated runner compares the canonical descriptor and independently
captured Bash run contract against the exact operator pin. Private
directories and selected files are checked without following aliases;
publication is no-overwrite. Receipt verification is read-only and
checks the exact previously observed digest, not signer identity or
live backend status. Only the completed process and removal can produce
a receipt; unfinished work is not replayed. The native container policy
does not change.

### Named simulated deployment inspection

Only an exact operator-selected, locally enrolled Vercel fixture profile
can make the fixed anonymous GET. The transport has no environment
proxy, redirects, credentials or request body. It enforces bounded JSON;
the adapter refuses crossed identities and applies a closed projection.
The synthetic peer may still lie, so its result is untrusted and no
status or profile digest grants mutation or live cloud access.

### Reviewed candidate intake

Candidate JSON comes from an untrusted proposer. It cannot specify a tool,
provider, grant, output path, scheduler, extension or instruction priority.
The private operator CLI rejects aliases, duplicate fields, unbounded data
and dependency cycles. It binds exact bytes to the selected destination and
fixed response policy; an empty catalog binding persists that exact choice
on the graph. Admission and bounded worker execution are separate explicit
actions. Tasks have no scopes; raw objectives are private advisory ledger
data, not returned by intake metadata. This local review fingerprint is
neither a signature nor single-use authorization. It does not replace the
production Vault or protect an operator-modifiable ledger.

### Exact private Git transfer receive

The receiver is operator-only for trusted tool-generated exports, not a Git
pack sandbox for untrusted downloads. A separately obtained bundle SHA-256
and exact base/tip precede native Git, along with strict bounded local
header and pack framing checks. Git runs with the existing clean environment
in private staging, with no remote or checkout. Verify strict Git object
integrity plus the exact canonical two-commit graph, selected regular UTF-8
paths and reachable objects. Review and stage outside existing projects,
recheck the original private bytes and destination binding, then publish only
with atomic no-overwrite. This preserves disconnected review history and
does not grant write or execution authority elsewhere.

### Reviewed TypeScript no-emit checker

The type checker is operator-only on trusted disposable files. Preview
contacts no backend, and a stale source/destination selection fails before
sending source. The exact dedicated enrollment and runtime inspect enforce
the fixed Node entrypoint, no mounts, no network, read-only root, CPU,
memory and process bounds; the worker uses Node's permission model and
a controlled compiler host. No project module, config, plugin or ambient
package is read or executed. The operations return only selected paths,
hashes and numeric diagnostic locations, not compiler messages or source.
The driver confirms cleanup before returning status, and refuses late
source drift. This is not a general untrusted compiler service or sandbox
certification.

### Scoped Railway GraphQL observation

The named Railway fixture cannot route to a hosted endpoint. A fixed
anonymous POST carries one read-only GraphQL query, not user-authored
GraphQL or a generic HTTP extension. Its review digest covers method, route,
query and exact synthetic scope. Proxies, cookies, redirects, inherited
auth and follow-up operations are disabled. Reject nonempty, null or
malformed GraphQL errors, even with partial data and HTTP 200. Return only
a closed state and nonauthorizing receipt metadata after correlating all
IDs. The shared response decoder does not give OpenAPI or Vercel POST
authority.

### Private completed Bash transcript review

Operators can explicitly verify an existing captured JSONL against the
exact completed receipt without calling Docker. Both paths are private
regular files outside the workspace. The complete receipt, stream
digest, terminal result and decoded output length and digest must match
before any requested page is written. Read-only identity rechecks catch
late replacement. Metadata-only check never returns output. Pages are
bounded and JSON-escaped; the original capture and returned text are
private. Reconciliation is not a signature, independent run identity
proof, or permission to attach, execute or replay.

### Local cockpit transcript paging

`--bash-transcript` chooses exactly one private receipt and capture with two
required pins. No discovery or content reads occur on startup or dashboard
refresh for this pane. Each explicit action reuses the offline verifier,
and only a bounded JSON-escaped plain-text page is rendered. Unfocused,
stale or superseded results are not displayed. Other runtime surfaces do
not receive these bytes. This does not erase a previous terminal recording
or independently authenticate a receipt.

### Reviewed Linux PowerShell batch

The separately named operator CLI rechecks the workspace and exact selected
script and input bytes against the reviewed image, policy, invocation and
deadline before touching the local daemon. Only the read-only temporary
selection is mounted, and the container configuration is checked before
attach and after exit. No network, long-lived scratch, automatic image
pull, PowerShell profiles, host fallback, or model/API tool exposure is
introduced. Input suffixes are selection limits, not a promise about how
trusted script code interprets those bytes. Keep outputs private.

### TypeScript selected-symbol locations

Reference lookup identifies one source anchor and exact private file
selection, rechecking both before and after lookup. Its separate pinned
worker sees source bytes through bounded stdin, with no mounts or
network and only a virtual selected tree plus its bundled compiler
library. Results are closed location metadata; they neither disclose a
source line nor authorize editing. Syntax and no-emit checker enrollment
cannot be repurposed for this worker.

### Exact synthetic Telegram-style reminder transport

The offline review binds the fixed notice, synthetic recipient and
server instance to a literal IPv4 loopback HTTP origin and one closed
POST path. Only the explicit exact digest can start one attempt; no
ambient credentials, proxies, redirects or response actions are used.
The one-use sink is memory-only and not an authenticated service.
A lost or mismatched reply is unconfirmed, with no automatic retry.
The wire carries no actual task, operation, signer, proposal or token.

### Synthetic shared-brain handoff reading

The operator's offline review binds one known synthetic project, room,
revision and expected counts digest to one MCP stdio resource. A fresh
bundled child process exposes that resource only. The consumer checks
the exact URI, bounded closed payload and canonical snapshot digest
before revealing metadata. No arbitrary endpoint or command, project
file, external token, task details, model registration or permission
surfaces are involved; a digest is not authentication or authorization.

### Private standalone agent identity snapshots

Only an explicit operator preview and exact workspace-bound digest
can admit a private one-file JSON revision to the standalone agent
fixture. The selected record and task are stored atomically. On resume,
the original private record and its fingerprint must still agree; no
source manifest or external provider is consulted. Drift, conflicting
context, nonempty scopes, injected pending tools and other providers fail
closed. The fixed fixture cannot request a tool. Default audit and
terminal views redact the record; keep databases and backups private.

Candidate DAG v2 treats inline identity advice as private advisory data.
Preview reveals ID, revision and role, not advice. Foreground claims
compare scoped-off task settings and exact workspace-bound identity events
before leasing any selected node. Private candidate files and database
backups remain sensitive. This is not principal enrollment or authentication.

Static field review pins exact bounded HTML from a trusted canonical
loopback route. It never relays Chromium traffic and refuses unsupported
or ambiguous field shape as a whole. The one selected GET comes before
byte validation and may reach the trusted app even when review refuses.
These restrictions are not OS-level containment of hostile documents.

Patch intake reads only exact operator-selected committed, indexed, and
working files and a pinned private patch. The patch cannot select new
paths or execute a program. Intake publishes one private, no-overwrite
review, never a Git or source change. Review hashes do not grant authority.

The opt-in terminal patch view rechecks the private exact bundle and all
selected clean baseline files for each explicit page. It renders escaped
text only for the chosen change and drops it on blur, reload or tab/task
change. It exposes no approval, apply, file write, or Git mutation control.

Local startup doctor checks descriptor-confined workspace and private
state paths. For a regular existing state file it reads only the SQLite
magic header, never records, sidecar contents, lock contents, or
credentials. It does not connect, write, launch, or repair.

Simulated Railway log reads accept only one explicitly pinned cursor
and local fixture scope. They never use credentials or proxies, follow
redirects, mutate a service, or expose raw diagnostic strings. Refuse
partial or out-of-scope responses as a whole.

### Private coding-session handoff

The local operator CLI takes one to twelve full ordered task IDs and
one explicit existing workspace/SQLite store. A bounded read-only
SQLite statement selects task/queue metadata only. SQLite's authorizer
rejects reads outside allowlisted columns and denies views, functions
and writes. Require a private, single-link regular database outside
the workspace, check any sidecars, and recheck the file and workspace
bindings before returning output. Missing or foreign IDs reject the
whole report. The private comparison digest is not authentication,
does not attest to events or effects, and cannot resume or authorize a
task. A read-only connection may still use SQLite WAL sidecars.

### One-shot fixed PTY continuation

The original operator process owns the attachment and the container
identity throughout one bounded two-turn fixture. The later client
uses only private files in a new owner-controlled directory: a fresh
nonce and window bind the exact pin to that directory, and atomic
no-overwrite publication prevents replay. The client cannot submit
command text, attach to Docker, or infer an outcome from submission.
The original owner revalidates the pinned running container and
fixed isolation after the wait, then checks the continuation and
cleanup. This is neither remote authentication nor generic reconnect.

### Exact two-wheel dependency qualification

The one built-in package chain is synthetic. Verify the closed wheel
set, manifest, lock and test bytes before Docker inspection, and pin
the exact isolated container configuration. Pip may search only the
fixed scratch wheel directory with hashes, not a package index; the
negative test deliberately withholds the leaf in a separate scratch
target. Only reviewed source runs under the fixture. Report typed
outcomes after exact Docker exit and removal observations; do not
expose raw pip logs, add a package installer, or infer live authority.

### Exact same-file review composition

Same-file changes still fail closed by default. An operator can name
the exact shared changed paths to combine line replacements measured
from the reviewed committed baseline. The merge uses per-line
positions, not fuzzy search or first-writer precedence. It rejects
count or terminator drift, double-edited lines, oversized output,
and stale source, bundle, or candidate. The result is a new private
nonauthorizing bundle; it does not write Git, mutate a candidate, or
run code.

### Exact local literal match pages

The operator selects one visible subtree and literal; optional
language selection filters suffixes. Reuse descriptor-confined
workspace reads, exclude hidden/generated/linked paths, and bound
walk, file, site, and page work. Only paths, source digests and
positions are returned; opening text remains a separate pinned action.
Continuation re-observes the bounded scope and requires the exact
earlier digest. The digest does not authorize changes and does not
claim atomicity across a live workspace.

### Terminal exact literal review

This local-only Source mode wraps the existing bounded, descriptor-confined scan. It retains only location labels, source digests and the next exact continuation. No source is read on tab activation, polling, F5 or selection. Changing input or leaving Source invalidates pending renders. Only the explicit exact-line action may render an escaped line after independently comparing its file digest. No task, broker scope, network, execution, or write path is added.

### Terminal review of one private Bash recipe

Startup remembers the explicit path and digest without opening the file. Preview rechecks private, descriptor-bound storage and compares the recipe pin before capturing any selected source bytes. It uses the existing read-only confined review, renders allowlisted metadata only and discards delayed output on focus change, refresh or navigation. No subprocess, Docker, network, persisted review or new authority is added.

### Fixed npm install rehearsal

Hash-check the generated fixture inputs before Docker. Use the exact preloaded Node image, read-only stage, closed environment, disposable cache, no network, unprivileged uid and disabled lifecycle hooks. The worker may read only the built-in scenario inputs; no operator archive, shell argument, project config or package registry is exposed. Treat its outcome markers as fixture evidence, not installation authority.

### Operator npm lock metadata and archive review

Read fixed metadata names via directory descriptors; reject links, duplicate keys and unsupported schema. After verifying both SHA-256 pins, map only closed local archive names into an explicitly selected separate private directory. Match SHA-512 before interpreting bounded script-free package manifests in memory, and recheck metadata and archive identities before returning. No network, subprocess, install, extraction, mutable output or new permission.

### Disposable linked worktree publication

Apply the reviewed source blob selection only to a fresh private local repository. Run fixed Git commands with stripped ambient environment, disabled hooks and network protocols. Recheck exact relative administrative pointers, branch/HEAD, staged selection, and committed file bytes before and after the no-overwrite rename. Never write the source repository. A late readback failure preserves the visible candidate for inspection instead of deleting it or retrying.

### Composed synthetic reminder and decision witness

Only fixed text crosses anonymous loopback HTTP. The exact signed proof crosses a private local process pipe, the broker receives only the public key, and the signer checks the closed reviewed proposal, identity and decision. Neither acknowledgement nor a copied actor label grants anything. Invalid and replayed proofs fail. The fixture accepts no external destination, credentials or caller workspace, and does not assert human authentication or production readiness.

### Broker-driven acceptance and governance boundary

The generated coding workflow enrolls only its closed edit/test envelope.
The signer stays in a separate synthetic review process. The exact review
and runner snapshots are checked before publishing to one new disposable
destination. No live identity, credentials, daemon access for model tools,
or general publication authority is added. See
[hold and fencing requirements](AGENT_CODING_ACCEPTANCE.md#governing-boundary):
point threshold and failed required unanimity both mandate a system-wide
hold, authenticated human clearance only; independent adversarial and Vault
acceptance are still open.

### Enrolled local hold coordinator

[Governance hold](GOVERNANCE_HOLD.md) adds separate signed roles and durable
generation fencing for enrolled SQLite runtime work. A request already in
flight can outlive cancellation. Keep it unresolved until independent review;
an operator token, replayed approval or alert cannot clear the hold. No
verified remote stop, production identity, or Vault acceptance is claimed.

### Standalone governance boundary

The enrolled terminal/batch and named connector entry points use the same
hold. Preserve their separate review and confinement controls. Exact Docker
cleanup requires the known resource ID and bound daemon; a readback of an
empty name alone cannot settle unconfirmed creation. Control reads and signed
commands remain available locally during hold without granting task authority.

### Orphaned lease recovery boundary

`recover` trusts the host's `/proc` within one PID namespace and boot. It
cannot see children, containers or peers that outlive an owner, so a
recovered lease always needs signed human reconciliation. Any process with
the service's OS identity can still tamper with the store; that limit is
unchanged. Never treat a recovery record as proof that work stopped.

## Open seat boundary

`--open-seat` removes the per-action approval for file writes and patches
inside the task's bound workspace and nothing else. It is an operator choice
recorded on the task, not something a model or a project file can request.
The seat can now overwrite any writable file in that workspace without a
human seeing the change first, so bind an open seat only to a workspace
whose contents may be lost. It gives no network, credential or
out-of-workspace reach; its only command reach is the optional container
shell described under Seat shell boundary. This is not a sandbox and not a security claim.

## Seat freedom boundary

Large budgets let one model call run up to 300 s and one task up to a day,
and let a tool result of up to 65,536 bytes reach the model. Several calls
per turn do not batch policy: each call is evaluated and fenced on its own.
Reseat changes which registered model reads the task's history; it does not
register models, so an operator controls who can take a seat.

## Seat shell boundary

`shell.run` runs model-written Bash in a container with no network, no
capabilities, a read-only root filesystem, the host user's uid (never root),
and only the workspace mounted, with `.git` read-only and `.env`, `.ssh`,
`.aws` and `.codex` masked at the workspace root only. Nested copies, such
as `app/.env`, are readable inside the container even though the file tools
hide them. Each call is removed afterwards, including on
timeout and cancellation. An open seat runs it without approval only because
the network is off; a networked shell must not inherit that rule. The
container shares the host kernel, so this is isolation for an operator's own
work, not a boundary against a hostile model. Each container carries its owner
process (pid and kernel start time). A process's first shell command removes
shell containers whose owner has died, such as one left by a killed worker,
and leaves containers of live workers alone. Until that first command runs,
an orphan can keep running.

Background jobs (`shell.start`) use the same container with the same limits.
They live in the runtime process, belong to the task that started them (a job
id from another task is refused), are capped at four per task, and are all
stopped and removed when that task's run ends for any reason: finished,
cancelled, timed out or stopped by a governance hold. They are stopped before
the run's governance lease is released, so a released lease does not leave a
job of that task running. A cancel that arrives while Docker is still
launching waits for the launch and then removes the container; this also
applies to `shell.run`. A runtime process that dies leaves its jobs' containers
to the next process's sweep. The governance record of the `shell.start` call
itself closes when the call returns, while the job keeps running; only the
run's worker lease covers a running job.

## Seat MCP boundary

`--seat-mcp` (`seat_mcp.py`) lets the seat call tools on local MCP stdio
peers that the operator lists in a private file. A peer runs on the host
with the operator's trust; it is not inside the shell sandbox. So the file,
the peer executable (as written and where its links lead), every argument
that names an existing path, and the peer's working directory must be
outside the workspace, which the seat can write. The peer gets the MCP SDK's
minimal environment (no runtime secrets), and the operator file accepts no
`env`. The model sees only the operator's description and argument names,
never the peer's own text, and each tool is pinned to the input schema the
operator reviewed. MCP scopes are `mcp:<peer>`, outside the open seat's
workspace-internal set, so calls default to operator approval. Calls run in
the engine's tool lane: a hold or cancel stops them, the hold is checked
again just before the call is sent, and the peer process is ended. Subagent
children and the reviewer never get MCP scopes. Every peer failure is
recorded as the single code `SeatMcpError`, so peer text does not reach the
ledger. Peer output is returned to the model marked `untrusted`.

Known gaps: a call that finishes after a hold commits is recorded "ok" in
the task ledger while governance marks the effect unverified (true of every
tool); standalone connector surfaces (`xenteck connectors`, the MCP server
side) still lack a nested hold fence; HTTP peers and peer credentials are not
offered to the seat; this is not a security claim about any peer.

## Seat checkpoint boundary

`--checkpoint-dir` (`seat_checkpoints.py`) keeps checkpoints in a private
(mode 700) folder outside the workspace, so the seat cannot edit its own
history. Saving and restoring walk the workspace with directory descriptors
and never follow links: a link is saved as its text and recreated as a link,
and a restore that meets a link where a directory belongs removes the link
before writing, so it cannot write outside the workspace. The private names
the file tools hide are never saved, restored or removed, and special files
are left alone. Saved contents are content-addressed and every one is checked
against its SHA-256 before a restore changes anything. Children cannot
restore (they get no checkpoint scope). Known gaps: a shell job running
during a restore can write at the same time; a restore stopped part-way by a
hold or cancel leaves a mix (running it again finishes it); checkpoints are
not encrypted, so the folder holds copies of workspace files.

## Seat web fetch boundary

`--web-fetch` (`seat_web.py`) offers `web.fetch` in scope `web:fetch` with
risk `ask`, so every fetch waits for the operator, who sees the exact URL (a
URL can carry workspace data out). Only `https://` on port 443 without
credentials in the URL. The name is resolved once and every address must be
public: loopback, private, shared, link-local (including cloud metadata),
multicast, reserved and IPv4-mapped forms of those are refused before any
connection. The request goes to the checked address with TLS verifying the
certificate for the host name, so DNS rebinding cannot redirect it. Redirects
are returned, not followed; no cookies, credentials, proxies or environment
settings are used; at most 2 MB is read and 48 KB of text returned; only
text, JSON and XML are shown; results are marked untrusted. The hold is
checked again just before sending. Children and the reviewer never get the
scope. Known gaps: no per-host allow list (every fetch is approved); HTML is
reduced to text, so pages built by JavaScript show little; an approved URL can
still carry data the operator did not notice in it.

## Post-edit parse checks

After `file.write` and `file.patch`, `edit_check.py` parses `.py`, `.json`
and `.toml` files and adds a runtime-written verdict (`check`) to the tool
result. Python is parsed to an AST only, never compiled to code, imported or
run; deep nesting is caught and reported as not checked. The verdict is
feedback to the model, not an acceptance gate.

## Hold on direct MCP and interactive terminal paths (2026-12-12)

Under an enrolled launcher, direct MCP clients (`LocalPeer`, `HttpReadPeer`,
`LocalReferences`), the enrolled MCP servers, `seat_mcp inspect` and the
interactive Bash PTY fixture now take a lease and check the hold before they
start a process or send a request; details and evidence are in
GOVERNANCE_HOLD.md. What this does not give you:

- Enrollment is launch configuration. A process started without
  `XENTECK_GOVERNANCE_CONFIG` or `--governance-config` is not held. The
  boundary is that agent code cannot start host commands; the hold does not
  create that boundary.
- The MCP SDK gives a stdio child only HOME, LOGNAME, PATH, SHELL, TERM and
  USER. A server started by an outside MCP client is enrolled only if that
  client's server entry sets the variable.
- A cancelled call never proves the peer stopped. A request that had been
  sent when the hold arrived stays `unverified` until a signed human
  reconcile. Signed reconcile records that a person reviewed it, not that
  the effect was undone.
- A list of standalone commands with no hold check is at the end of
  GOVERNANCE_HOLD.md.
- Capacity: an interrupted tool, a cancelled operation or a killed runner
  leaves a blocking lease even with no hold in effect, and 64 of them stop
  governed work. Ordinary self-reported failures no longer do. Since
  2026-12-12 the human key can settle such a lease with no hold in effect,
  and `recover` can mark a dead runner's lease for that review. This adds no
  authority to any other key and does not let anything clear a hold.


### Resume after signed review of an interrupted call (2026-12-15)

Approved by Shaun on 2026-12-15. A started call with no result is released
only by a signed human `reconcile` of the exact tool lease the task ledger
names for it. Release records an `unknown` outcome, runs nothing again and
synthesizes no completion; the model is told the effect is unknown and may
act on that. This widens what one human signature does (it now lets that
task continue), not what any key may sign. Anything that can write the task
ledger could already change what the engine does next; the lease record
gives it no new authority, because the hold store, not the ledger, decides
whether that lease was reviewed.

### A resume before the review waits (2026-12-16)

Approved by Shaun on 2026-12-16 ("Wait, don't fail": "A task resumed before
you sign waits for your review instead of failing for good."). A started
call with no result whose own tool lease is still recorded as running or
`unverified` now leaves its task unchanged and resumable instead of failing
it; the run records one `tool_awaiting_review` event per lease and runs
neither the model nor the tool. Nothing is released by waiting: only the
signed human review of that exact lease, read from the hold store, lets the
next resume continue with an unknown outcome. A lease still recorded as
running can only reach review through recovery of a provably dead owner.
A missing lease record, a missing coordinator and a known-outcome lease
whose result was lost still fail closed. A waiting task keeps its worker
lock only while a run is in progress, and each waiting run takes and settles
its own worker lease, so waiting holds no governed capacity. The ledger's
wait record is a note for operators, not evidence: anything that can write
the ledger could already add or remove it, and it never decides release.

### Startup recovery (2026-12-16)

Approved by Shaun on 2026-12-16 ("Auto-recover": "On startup with the hold
on, the runtime marks crashed runners' work for your review by itself. It
releases nothing; you still sign."). Governed `resume`, `worker-once`,
`worker-run`, `start` and the API server run the existing `recover()` once
before taking work. This adds no authority: `recover` was already open to
any local process that can open the private store, it only moves a lease
whose recorded owner is provably absent to `unverified`, and a review, a
clearance or a release still needs the human key. What it changes is that
a crashed runner's lease reaches the review list without the operator's
step. The stderr report is local and carries lease ids and owner verdicts
only.

### Batch review of unverified leases (2026-12-16)

Approved by Shaun on 2026-12-16 ("Batch review": "One signature reviews a
named list of stuck calls at once, instead of one signature per call."). One
signed human `reconcile` may name up to 64 `lease_id:evidence_sha256`
entries. It is all or nothing: if any named lease is not `unverified`, nothing
in the list is reviewed. The human key, the 120 s expiry and the one-use
command id are unchanged, and `clear` is still its own signed command. What
this changes is how many leases one human signature can settle, not what any
key may sign: a person who signs a list is attesting to having reviewed every
record on it. The signer's tooling should show each lease before signing; a
list assembled by a process the person does not check could carry a lease
nobody reviewed, which is the same risk as a single review signed blind. The
control CLI reads envelopes of up to 8,192 bytes (was 2,048).

### Seat memory (2026-12-15)

`memory.save`, `memory.search` and `memory.forget` let an open seat keep its
own notes across tasks. They read and write only the fixed scope `seat` of
the memory store, namespaced by the bound workspace identity: another
workspace never sees them and operator notes in other scopes are never read
or changed. A note is the model's own earlier text; it comes back as tool
output, untrusted data, and grants nothing. The scope `seat:memory` is
granted only with an open seat. A workspace keeps at most 500 seat notes of
up to 4,000 characters. A note written by one task can steer a later task's
model the same way a file in the workspace can; it cannot widen what the
later task is allowed to do.

### Seat Git and the local forge (2026-12-15)

`git.worktree` clones the workspace repository into `.worktrees/<name>`
inside the workspace, a standalone clone and not a linked worktree, so the
operator's repository gains only one line in `.git/info/exclude`. `git.commit`
commits in that clone as the fixed identity "XenTeck seat".
`forge.pull_request` exists only when the operator passes `--seat-forge`, a
private folder outside the workspace; it pushes the seat branch and its base
into a bare repository there without forcing and records the request as a
file. Nothing contacts GitHub or any other host.

The seat's shell mounts the workspace read-write, so it can change the
clone's `.git`. Host Git therefore runs with no system or global config,
hooks off, fsmonitor off, no credential helper, every transport refused
except local files for the clone and the forge push, and before each command
the clone's own configuration must pass the same allowlist as the read tools
(no filters, includes, hooks paths or external object stores); a `.git`
that is not a real directory, a clone moved off its seat branch, or a
`.worktrees` that is a link is refused. Commit messages travel on stdin.

### Seat image and allow-listed installs (2026-12-15)

The seat image recipe pins both base images by digest and PowerShell by the
SHA-256 Microsoft publishes; Debian packages are not version-pinned, so the
operator pins the image they built (`--shell-image sha256:<id>`, now accepted
beside `name@sha256:...`; both are immutable). The seat never builds or pulls.

`deps.install` takes one package name, checks it against `allow.txt` in the
operator's wheelhouse (a folder outside the workspace, owned by the operator
and not writable by others, as is the list) before any container starts, and
runs pip with `--no-index --find-links /packages` in the same networkless
container as `shell.run`, with the wheelhouse mounted read-only for that one
container. Dependencies resolve only from that wheelhouse: whatever the
operator puts in the folder is the whole supply, and only listed names can be
asked for. Installed code runs only inside the seat's container.

### OpenAI-compatible model servers (2026-12-15)

`--model-protocol openai` keeps the Ollama adapter's limits: one connection to
127.0.0.1 on the operator's port, no redirects, no reconnects, the same
response framing and size checks, no API key or Authorization header, no
cloud endpoint. Replies are parsed strictly (duplicate keys, NaN and
non-object tool arguments refused). A model reply is a proposal; the broker
still decides every tool call.

### Seat skills (2026-12-15)

`skill.list` and `skill.load` read only the project's `skills/` folder and the
operator's `--seat-skills` folder (private, outside the workspace), one
bounded single-link SKILL.md per skill, rechecked for origin and bytes while
read. The Markdown returns as tool output, untrusted reference text; no
snippet runs, nothing installs and no permission follows from it. A project
skill is project text the seat itself could have written.

### Serving the web API beyond loopback (2026-12-15)

Default unchanged: 127.0.0.1. `--host` with any other address requires
`--tls-cert`, `--tls-key` (a regular file, owned by the operator, mode 600)
and at least one `--server-name`, which joins `localhost` and `127.0.0.1` in
the trusted Host list. The operator token (32 or more characters) still
guards every route. TLS here means a certificate the operator provides; the
runtime issues none, pins none and does not ask clients for certificates.
Exposing the API puts the token on the network path: use a long random token
and a network you control.

### Seat web search and controlled browser (2026-12-15)

`--seat-search ORIGIN` (`seat_search.py`) offers `web.search` in scope
`web:search`, risk `ask`: every query waits for the operator, who sees its
exact text (a query can carry workspace data to the search engines behind
the service). The runtime talks only to the operator's own SearXNG at a
literal loopback origin, through `search.SearxngSearch` (no redirects, proxy
or environment settings, credentials, a 256 KB reply limit), and returns at
most 8 results with public http(s) URLs, marked untrusted.

`--seat-browser PATH` (`seat_browser.py`) offers `browser.open` in scope
`web:browse`, risk `ask`: every page waits for the operator, who sees the
exact URL. The URL and its host follow web.fetch's rules (https, port 443,
no credentials, every resolved address public). The operator names the
Chromium binary; the runtime never looks for one. The browser runs with
Chromium's own sandbox (the tool refuses root), a new empty profile that is
deleted afterwards, an empty environment apart from HOME, PATH, LANG and
TMPDIR, and no debugging port: it is driven over its pipe. It has no network
of its own: every host name resolves to nothing, all traffic (loopback
included) goes to a proxy that does not exist, and WebRTC may not send UDP
around it; extensions, sync, background updates and downloads are off. Every
request the page makes is paused and decided by the runtime: a GET on the
approved page's own origin is fetched by the runtime from the one public
address checked before the browser started, with no cookies or credentials
and redirects handed back to the browser (which asks again); everything else
is refused. At most 48 requests, 2 MB per response and 8 MB per page. The
result lists every request with its decision, and the page's title, rendered
text (48 KB) and links, all marked untrusted. The hold is checked before
each fetch; a hold stops the page and the browser is killed. Children and
the reviewer never get either scope.

Known gaps: the page runs its own scripts inside Chromium's sandbox on the
host (not in a container); requests made by workers and other windows are not
listed, though they reach nothing (no network); the approved origin sees
whatever the page's scripts put in same-origin GET URLs; there is no per-site
allow list, cookie jar, form filling, clicking or downloads.

### The seat's own GitHub (2026-12-25)

`--seat-github FILE` (`seat_github.py`, docs/SEAT_GITHUB.md) gives an open seat
tools for one separate GitHub account. The everyday ones (scope `github:work`)
ask; merging, making public and creating a repository (scope `github:gate`)
always ask. Only the named account's repositories are written, only on branches
`seat/NAME`, never forced, and only when the token belongs to that account. The
token stays in the runtime's process and in a memory file handed to one Git
process that runs outside the workspace. The bench's Git never runs in a clone
the seat can write, since a clone's configuration can name programs and a check
beforehand can be raced: files cross as plain data, folders opened one inside the
other, links never followed. Subagents and the reviewer never get these scopes. Known gaps: the bench's
Git parses packs from public repositories (object checks on, three harmless old
flaws tolerated); a seat may push whatever its workspace holds to the account's
own repository; the real GitHub is Unverified.

### gVisor as an optional seat runtime (2026-12-16)

`--shell-runtime runsc` runs every seat container under gVisor, whose own
kernel stands between the seat's code and the host's, so a kernel bug inside
the container meets gVisor instead of the host. Every other container setting
is unchanged (no network, read-only root, no capabilities, ordinary user,
limits). runsc must be installed and registered with Docker by the operator;
only `runsc` is accepted. The default stays Docker's own runtime. This hardens
the defendants' cell; the trusted side (hold store, keys, control CLI) never
runs in these containers.

### Tamper-evident record (2026-12-17)

Every event the ledger appends carries a link: the SHA-256 of its task,
sequence number, kind, stored payload text and time, and the link of the
event before it in the same task (`src/xenteck/ledger_chain.py`). A store
from before the change keeps working; its older events have no link, are
counted as "unchained from before the change" and are sealed by the task's
first new link, so changing one of them afterwards breaks that link.

    xenteck evidence verify --db STATE.db            # or --postgres; --task ID for one task
    xenteck evidence export --db STATE.db --task ID --key KEY.pem --out NEW.json
    xenteck evidence check NEW.json --public-key HEX [--db STATE.db | --postgres]

`verify` opens the store read-only and names each task's first broken link
(an edited payload or time, a missing or swapped event, an event written
without a link after the chain began, a task with no record); it exits 0 only
when nothing is broken. `export` writes one task's whole record and the
verify report into a new 0600 file in a private folder, signed with the
operator's Ed25519 evidence key; the key and the export must both sit
outside every workspace the store records. Make a key once, for example:

    umask 077 && mkdir -p ~/.xenteck-evidence && openssl genpkey -algorithm ed25519 -out ~/.xenteck-evidence/key.pem
    openssl pkey -in ~/.xenteck-evidence/key.pem -pubout -outform DER | tail -c 32 | od -An -tx1 | tr -d ' \n'

The second line prints the public key that `check --public-key` takes (also
printed by every `export`). `check` refuses an export whose signature does not
match the key the operator names, re-walks the exported chain, and with a
store reports whether the store still holds exactly the exported events.

Known gaps: the link is not keyed, so a writer of the store can rebuild every
link after an edit; a deleted tail or a deleted task leaves no gap in any
chain. Only an export kept where the store's writer cannot reach, checked
against the store later, shows those. An export holds every stored payload of
the task, private ones included: it is operator-only and never published.
