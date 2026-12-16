# Independent governance hold

This is a single-host SQLite implementation for **enrolled** runtime paths.
It has no point or vote engine. A separately trusted Sanhedrin service
classifies a threshold or required-unanimity failure and signs the result.
The runtime does not infer either classification. It uses a different enrolled
public key for signed human clearance. No model, connector payload, ordinary
operator bearer token, task approval, or memory record can clear the hold.

## Enrollment and boundaries

- Use one private service-owned directory outside every workspace. A trusted
  initializer calls `HoldCoordinator.initialize(path, system, governance_public_key, human_public_key)`
  once with a unique 32-character lowercase hex system ID and two distinct raw
  Ed25519 public keys. Keep the private signing keys out of the runtime.
- For the core CLI, use `--governance-config /absolute/private/launch.json`.
  That mode-0600 file contains only `system`, `store` (absolute path in the
  same directory), `governance_key` and `human_key` (lowercase hex of the
  raw public keys). Trusted API embedding passes a coordinator to
  `create_app(..., governance=coordinator)`. Do not use a project-controlled
  file for launch settings. Stop/drain old ungoverned workers before enrollment.
- The task database pins enrollment, separate from the hold database. Losing
  the flag or selecting a different control store does not reopen enrolled
  workers. Opening a coordinator does not create a missing file. Restart
  with the same enrollment; the database is not an anti-rollback trust anchor.
- Ordinary core CLI and API admission, broker tasks, durable queue claims,
  workflow node dispatch and recurrence ticks/claims use the same generation.
  Atomic local claim boundaries are serialized with the hold. Workers register
  leases, and broker handlers check the generation before dispatch and while
  awaiting work. A hold blocks new claims and requests cancellation of active
  work without relying on model consent. It leaves task/audit state readable.
- A saved unstarted tool request is bound to its original generation. It
  cannot run after a hold and clearance, even if the task ledger shows an old
  approval. Interrupted effects are not replayed. Evidence may still be
  recorded while held; this is distinct from starting another effect.

## Control protocol

A signed `ControlCommand` includes the system, exact current generation,
action, detail, a unique command ID and an expiration of at most 120 seconds.
Trusted ingress calls `submit(command, signature)`. There is no network
control ingress in this build. Accepted control events are recorded durably.

- `trigger`: governance signature with `threshold_reached` or
  `required_unanimity_failed`. The transaction advances the generation, latches
  the hold, requests stop on all tracked active leases and creates a durable
  notification record. `notifications()` retains outbox data even after clearance, not a delivered
  alert. Delivery to Shaun is not implemented here.
- Under hold, finishing a local worker can report local stop. A started tool
  interrupted during transition is **unverified**, even if its local coroutine
  was cancelled. It may have already sent a request or the peer may still act.
- `reconcile`: human signature with `lease_id:evidence_sha256` for one
  unverified effect. This acknowledges separate review of a referenced record;
  the digest does not prove cancellation, completion or reversal. It does not
  clear an active/stop-requested lease or replay any request. Since
  2026-12-12 it is also accepted with no hold in effect (see the last
  sections); it then changes no generation and creates no notification.
- `clear`: human signature with `human_clearance` for the held generation.
  Clearance fails while any tracked lease is active, stop-requested or
  unverified. Old grants remain stale after the generation advances. A runner
  that dies before acknowledging stop remains blocking; supervisor-backed
  recovery of those leases is not implemented here.

## Verified and still open

The focused tests exercise independent real CLI processes against persisted
state, both triggers, address and role binding across restarts, stale approval,
queue and recurrence admission, graph claims, and a fixed native child whose
own handler reaps it on cancellation. A detached synthetic peer can still
commit after the local wait is cancelled; that case remains unverified and
cannot clear. The operator HTTP token can inspect, not grant clearance.

This is **not** completed system-wide enforcement. PostgreSQL governed mode
is refused; existing ungoverned behavior is unchanged. Other standalone executors
(listed under "Standalone entry points with no hold check"), any external/subagent runner
not launched in the enrolled workflow, and broader actuator-specific
cancel/receipt integration still need wiring. The interactive PTY fixture and
direct MCP peers are covered below (2026-12-12). Track final independent checks inside each
privileged actuator and verify actual process/container/remote identity and
cleanup. Multi-host authenticated control, anti-rollback storage, human
presence, delivery to Shaun and independent Vault acceptance remain mandatory.
Do not use this coordinator to claim that a remote operation was stopped.

## Standalone execution and separate local control

An enrolled service launcher can set
`XENTECK_GOVERNANCE_CONFIG=/absolute/private/launch.json`. Covered entry points
reject a conflicting explicit selection. This is trusted launch configuration,
not protection against an administrator starting a separate ungoverned
deployment or rewriting the service environment. Keep the launcher and
configuration inaccessible to agent code. Legacy standalone use without
enrollment remains possible and must not be offered to governed agents.

- `bash-job run` / `recipe-run`, `powershell-job run` and approved
  `project-tests` (including recipe runs) use a tracked terminal lease and
  require an explicit `--governance-generation` from the exact open review
  generation in addition to their existing content hash. A fresh generation
  is not an approval. Offline previews remain nonauthorizing.
- Docker batch adapters fence creation and start separately. Interruption
  during creation can be ambiguous even if a name lookup is empty. Only an
  observed full container ID, unchanged endpoint and post-cleanup absence
  checks permit recording local cleanup. This does not claim something that
  ran before the hold was reversed. The hosted Bash witness independently
  observes the exact previously running container; it does not qualify native
  Windows or every Docker actuator.
- Named connector CLI operations participate before contact and during the
  wait. A cancelled client never declares a contacted peer stopped. Offline
  profile metadata and catalog review remain available. Direct SDK peers,
  other executors and real external operation reconciliation are not qualified.
- The enrolled operator API and Textual cockpit use the same coordinator.
  Core task admission and approvals are fenced; audit and hold state remain
  readable under normal authentication. An operator bearer token is not a
  clearance credential.

A separate local process can use `xenteck governance-control --config
/absolute/private/launch.json status` or `notifications --after-generation N`
during a hold. Neither creates work. Notification records remain available
after clearance, but reading them does not prove delivery to Shaun. For an
already signed command, an independent signer supplies a private mode-0600
JSON envelope containing `command` (the exact ControlCommand fields) and
`signature` (lowercase hex for the 64-byte signature). The local
`submit /absolute/private/envelope.json` entry point authenticates and checks
the command against the same store. It does not hold a private key, open a
network listener or enable ordinary execution. Production notification
delivery and independent live human presence remain open.

## Orphaned lease recovery after restart (2026-12-09)

A runner that dies (SIGKILL, crash, reboot) before `finish()` used to leave
its lease `active`/`stop_requested` forever, so clearance was impossible
with no signed way to resolve it. New stores now record an owner identity
in the same transaction as each lease: Linux boot ID, PID namespace, PID and
process start time from `/proc`. If the host cannot provide all four, the
lease is still admitted but can never be recovered.

A separate local process can run
`xenteck governance-control --config /absolute/private/launch.json recover`,
during a hold and, since 2026-12-12, with no hold in effect.
For each lease still recorded as running (`stop_requested` during a hold,
`active` otherwise) it moves the lease to `unverified` **only**
when the recorded owner is provably absent: a different boot, `ENOENT` for
the PID in the same namespace, or a different start time (PID reuse). Every
doubt is a refusal: missing identity, unreadable or malformed `/proc`, a
different namespace, or a live (including unreaped zombie) owner. Each
recovery is recorded durably (`recoveries`). It never sets `finished`, never
terminates anything and never claims that children, containers or remote
peers stopped. Release still needs a signed human `reconcile` per lease and
signed `clear`. A late call from the original owner cannot settle a
recovered lease.

| Path | Status |
| --- | --- |
| Owner identity written in the same transaction as each lease (new stores) | Implemented (atomic by construction; no crash-between-inserts test) |
| `recover` refuses on pre-identity stores, foreign procfs and any doubt; with no hold it leaves a live owner `active` | Implemented, fixture-tested (real live runner) |
| Killed bare lease holder: blocking across reopen, recovered, signed reconcile + clear | Fixture-tested with a real SIGKILL and the real control CLI (WSL2 Linux and hosted CI) |
| Killed `Engine.run` worker mid-tool: worker and tool leases each need reconcile; tool not replayed | Integration-tested (WSL2 Linux and hosted CI) |
| Concurrent `recover` processes record one recovery; live owner stays blocking | Fixture-tested with real processes (WSL2 Linux and hosted CI) |

Hosted CI evidence for the three rows above: CI's governance step runs
`tests/test_governance_recovery.py` and requires its markers, `Ran 7 tests`
and `OK`; push 49631682471 on d8c07a7 (2026-12-15) passed all five jobs, and
its test job ran all seven cases, none skipped.
| Stores enrolled before this change | Unrecoverable by design; no automatic migration |
| Hung-but-alive owner, termination of an owner's children | Missing (no pidfd termination in this build) |
| Cross-host or containerized owners in another PID namespace | Refused; unverified by design |

## Interactive PTY and direct MCP paths (2026-12-12)

Codex wrote these fences on `codex/runtime-build` and never committed them.
They were ported unchanged from its worktree (diff SHA-256 `1cc0c67c...06e1`)
onto `claude/runtime-build` at c5cd06e, then reviewed and tested. All of it
applies only under an enrolled launcher (`XENTECK_GOVERNANCE_CONFIG` or
`--governance-config`); without enrollment these paths behave as before.

- **Direct MCP clients.** `LocalPeer`, `HttpReadPeer` and `LocalReferences`
  record the enrollment and generation in which they were selected. Selecting
  a peer during a hold is refused. Each call takes a `connector` lease (or
  uses the engine's tool lease when a seat tool makes the call), checks the
  hold before the transport starts and again before every protocol request,
  and is cancelled by the hold. A peer object selected before a hold cannot be
  used after clearance; select it again. A peer selected outside enrollment,
  or under a different enrolled system, is refused.
- **MCP servers.** An enrolled `python -m xenteck.mcp_local` or
  `xenteck.mcp_http` server takes its own lease for each inbound tool,
  resource or prompt request and refuses them during a hold, whoever the
  client is. The MCP SDK does not pass the launcher's environment to a stdio
  child, so a server started by an outside client is enrolled only if that
  client's server configuration sets `XENTECK_GOVERNANCE_CONFIG`.
- **Inspection.** `python -m xenteck.seat_mcp inspect` is one connector
  operation and is refused before the peer process is started.
- **Interactive Bash PTY fixture.** `python -m xenteck.pty_rehearsal --image`
  needs `--governance-generation` under enrollment, takes one `terminal`
  lease per session, checks the hold before container create and before
  attach, and serializes every write to the PTY with the hold transaction. A
  hold cancels the attached owner, which removes its container; the lease
  settles without blocking only after the exact container ID is verified
  absent at an unchanged Docker endpoint. A create interrupted before an ID
  was observed stays `unverified`. `--continue-turn` is admitted only under
  the current generation. `--observe-session` and `--read-evidence` stay
  available during a hold; they start nothing.
- **A lease cannot be lent.** A connector lease is bound to the task that
  holds it. A child task that tries to use it is refused, and a fence is
  unusable after its dispatch ends.

| Path | Status |
| --- | --- |
| Hold ends a real stdio peer process during a direct `LocalPeer` call; the sent request stays `unverified` until signed review | Integration-tested (real processes, process table checked; Linux, no Docker) |
| Runner of a direct call killed with SIGKILL: blocking, `recover`, signed reconcile and clear | Integration-tested (real processes) |
| Enrolled `mcp_local` server process refuses reads for a plain SDK client during a hold, serves again after signed clearance | Integration-tested (real server process) |
| Enrolled HTTP MCP app refuses tool, resource and prompt requests during a hold | Fixture-tested (in-process ASGI transport, Codex) |
| Held transports never start for `LocalPeer`, `HttpReadPeer`, `LocalReferences` | Fixture-tested (patched transports, Codex) |
| Hold between two listing pages refuses the next request | Fixture-tested (mock session, Codex) |
| `seat_mcp inspect` refused before the peer exists; allowed after clearance | Integration-tested (real CLI and peer process) |
| Peer selection cannot cross enrollment; launcher configuration cannot be replaced | Fixture-tested |
| Four terminal owner processes race one hold; no write lands after the commit | Integration-tested (real processes) |
| PTY write refused after the hold; stale generation refused; ambiguous create stays blocking | Fixture-tested (patched Docker, Codex) |
| PTY continuation admitted only under its reviewed generation | Fixture-tested (patched mailbox) |
| Real attached Bash container interrupted by a hold and verified absent by a second Docker client | Integration-tested in hosted CI with native Docker (sandbox job, runs 48978296661 and 48979626813); skipped locally |
| MCP peers reached over a network, credentials for peers, remote effect of a cancelled call | Missing. A cancelled call never proves the peer stopped. |

## Failures that end by themselves (2026-12-12)

Finding on c5cd06e, measured: with an enrolled coordinator and **no hold**,
every tool handler that raised an ordinary error (for example a missing
file) settled its lease as `unverified`. Unverified leases block. After 63
such failures the coordinator refused all new governed work ("governed work
capacity exhausted"), and the only exit was to trigger a hold and sign one
human reconcile per lease. A connector operation that failed after first
contact behaved the same way.

Rule now applied by the callers (the coordinator itself is unchanged): an
operation that **returned or raised by itself** was not interrupted, so its
local outcome is known and its lease settles. An operation that was
**interrupted from outside** (hold, cancel, timeout) is unknown and stays
`unverified`. The terminal lane keeps its stricter rule because it can leave a
process behind: only verified cleanup settles it. `finish()` still returns
`unverified` whenever a hold committed while the lease was active, so a
failure that crosses a hold is still held for signed review.

| Path | Status |
| --- | --- |
| 70 ordinary tool failures leave no blocking lease | Fixture-tested |
| Connector failure after contact leaves no blocking lease; terminal failure still does | Fixture-tested |
| A tool or connector failure that crosses a hold stays `unverified` | Fixture-tested |
| A real peer that returns an error three times leaves no blocking lease | Integration-tested (real peer process) |

A handler that cannot confirm its own cleanup says so by raising an error
marked `outcome_unknown`, and its lease stays `unverified`. The seat shell
does this (`ShellUnconfirmed`) when Docker does not confirm that a container
was removed. Before this change a background job whose removal failed was
swallowed by `ShellTool.release`, and the engine settled the task's worker
lease as stopped: a hold could be cleared while the container might still be
running. `release` now reports it and the worker lease stays `unverified`.

| Path | Status |
| --- | --- |
| Hold stops a running background shell job; removal confirmed; process gone; nothing waits for review | Fixture-tested (stand-in Docker client, real local Bash process) |
| Unconfirmed job removal under a hold keeps the worker lease `unverified` | Fixture-tested (stand-in Docker client) |
| Unconfirmed removal after a foreground command keeps the tool lease `unverified` | Fixture-tested (stand-in Docker client) |
| The same three with a real Docker daemon | Unverified |

## Settling leases with no hold in effect (2026-12-12)

With no hold in effect, a tool that hits its own timeout, a cancelled
operation, an unconfirmed cleanup or a killed runner still leaves a blocking
lease (`unverified`, or `active` for a killed runner), and all lanes share the
limit of 64. Until this change nothing could settle such a lease outside a
hold, so enough of them stopped governed work until someone triggered a hold.

Ruling: asked on 2026-12-12 whether his signature should be able to clear
these without a hold, Shaun left the decision to the recommendation
("Whatever you think"). The recommendation is applied here:

- **Signed human `reconcile` is accepted with no hold in effect.** Same
  human key, same command format, same one-use and 120-second rules. It
  applies only to an `unverified` lease, never to one still recorded as
  running. It changes no generation, so existing grants stay valid, and it
  creates no notification. The governance key cannot do it.
- **`recover` works with no hold in effect.** It moves an `active` lease to
  `unverified` only when the recorded owner process is provably gone, by the
  same four-part identity as during a hold. A live owner is left `active`
  and settles normally afterwards. Recovery still frees nothing by itself:
  the lease stays blocking until the signed reconcile.
- **Unchanged.** `clear` still needs a hold. During a hold nothing is
  different. The limit of 64 stays. Signed reconcile still means a person
  reviewed the record, not that an effect was undone.

| Path | Status |
| --- | --- |
| Runner killed with no hold: `recover`, signed reconcile, capacity back, generation still 0, no notification | Integration-tested (real SIGKILL, real control CLI) |
| `recover` with no hold leaves a live runner `active`; signed reconcile cannot settle it; it then finishes normally | Integration-tested (real runner process) |
| Interrupted tool with no hold settled by signed reconcile; governance key and unknown lease refused | Fixture-tested |
| 64 unverified leases exhaust capacity; signed reconciles restore it; `clear` refused with no hold | Fixture-tested |

**Still open.** One signature per lease, with no batch form: a busy seat
that is cancelled often will ask for many signatures. Nothing runs
`recover` automatically after a restart. Both need a decision before a real
model is seated with the hold enrolled.

## Standalone entry points with no hold check

A command-line entry is a module with a `__main__` guard (run as
`python -m xenteck.<module>`) or a module whose `main` the `xenteck` command
hands its arguments to before any hold handling (`xenteck <subcommand>`).
There are 64. Twelve mention the hold in their own source; the other 52 never
do, and every one of those 52 is named below.
`tests/test_standalone_entries.py` fails when a new entry that never mentions
the hold is not named here, or when this section names a module that is no
longer an entry. The test checks only the names. The "starts or opens" column
comes from reading each entry's `main` and the helpers it calls
(2026-12-16). None of these commands was run for this list.

The 2026-12-12 list came from a text search, not from reading each file. It
named 16 modules, and the reading confirmed all 16. The search missed 13 more,
mostly entries whose process or connection lives in a helper file:
PostgreSQL in `postgres_readonly.py`, FFmpeg in `speech.py`, git in
`repository.py`, Docker in `js_parser_image.py`. Two of the 13 are guards
written without spaces.

These lists cover each module's own command-line entry. Some of the modules
are also used inside governed paths. As commands they are operator tools: a
governed agent must not be able to reach them, and a hold does not stop them.
Whether any of them should check the hold is Shaun's decision. This list does
not change what the hold promises.

**Start a process or open a connection, with no hold check (29).** "Docker"
means the operator's `docker` CLI talking to the Docker daemon's Unix socket.
The Python process only checks that socket's identity, and the containers run
with `--network=none`. "PostgreSQL" means a Unix socket or a literal loopback
address, with the DSN taken from the operator environment.

| Module | Command | Starts or opens (read, not run) |
| --- | --- | --- |
| `agent_coding` | `python -m xenteck.agent_coding` | spawned worker interpreters, git, Docker |
| `audit_cli` | `xenteck task-audit` | PostgreSQL, with `--postgres` only |
| `benchmark` | `python -m xenteck.benchmark` | the local Ollama on 127.0.0.1, with `--allow-local-model` only |
| `checkout` | `python -m xenteck.checkout` | local git, network protocols off |
| `compose_status` | `xenteck compose-status` | Docker (`ps`, `inspect`); TCP GET `/health` to 127.0.0.1 with `--probe-port` |
| `dependency_rehearsal` | `xenteck dependency-rehearsal` | Docker |
| `document_capture` | `xenteck document-capture` | HTTP GET to 127.0.0.1, `capture` only |
| `git_bundle_receive` | `xenteck git-bundle-receive` | local git, only with a matching `--approve` |
| `git_rehearsal` | `xenteck git-rehearsal` | git against a local bare repository |
| `host_preflight` | `xenteck host-preflight` | `node --version` and a Playwright dry run; binds (never listens on) 127.0.0.1:8876 and 8878 |
| `media` | `xenteck media` | FFmpeg, `speak` and `speak-file` only |
| `node_tests` | `xenteck node-tests` | Docker, `project-run` only |
| `npm_rehearsal` | `xenteck npm-rehearsal` | Docker, except with `--check-fixture` |
| `pending_review` | `xenteck pending-review` | PostgreSQL, with `--postgres` only |
| `postgres_backup` | `python -m xenteck.postgres_backup` | `pg_dump` or `pg_restore`; PostgreSQL |
| `powershell_rehearsal` | `xenteck powershell-rehearsal` | Docker |
| `qualification` | `python -m xenteck.qualification` | the local Ollama on 127.0.0.1, with `--allow-local-model` and an Ollama profile |
| `queue_recovery` | `xenteck queue-recovery` | PostgreSQL, with `--postgres` only |
| `rehearsal` | `python -m xenteck.rehearsal` | git; Docker with `--image` |
| `repository` | `python -m xenteck.repository` | local git, network protocols off |
| `sandbox` | `python -m xenteck.sandbox` | Docker |
| `search` | `python -m xenteck.search` | the operator's SearXNG on loopback, with `--searxng` only |
| `source_cli` | `xenteck source` | Docker, for the lint, format, syntax, dependency and TypeScript subcommands only |
| `ssh_rehearsal` | `xenteck ssh-rehearsal` | `ssh` to 127.0.0.1 and a loopback SSH listener |
| `telegram_fixture` | `xenteck telegram-fixture` | HTTP POST to 127.0.0.1, `send` only |
| `workflow_cli` | `python -m xenteck.workflow_cli` | PostgreSQL with `--postgres`; the local Ollama with `--allow-local-model` |
| `workflow_handoff` | `xenteck workflow-handoff` | PostgreSQL, with `--postgres` only |
| `workflow_progress` | `xenteck workflow-progress` | PostgreSQL, with `--postgres` only |
| `zipapp_rehearsal` | `xenteck zipapp-rehearsal` | Docker |

New since the 2026-12-12 list: `agent_coding`, `audit_cli`, `benchmark`,
`checkout`, `git_bundle_receive`, `media`, `pending_review`, `qualification`,
`queue_recovery`, `source_cli`, `workflow_cli`, `workflow_handoff`,
`workflow_progress`.

**Check the hold only when an enrolled launcher sets it (2).** Their own files
never mention the hold. They reach it through `governed_surface.py`, which
reads `XENTECK_GOVERNANCE_CONFIG`. `brain_fixture` (`xenteck brain-fixture`)
starts `brain_fixture_peer` over standard input and output. `mcp_http`
(`python -m xenteck.mcp_http`) serves HTTP on 127.0.0.1. Without that
variable, neither checks the hold.

**Local files only (21).** These start no process and open no connection;
SQLite files and temporary folders count as local. They are `agent_context`,
`brain_fixture_peer`, `ci_log`, `dependency_inventory`, `extension_profiles`,
`first_run`, `github_fixture`, `local_skills`, `lock_review`,
`npm_lock_review`, `plugin_store`, `policy_checks`, `release_evidence`,
`runtime_checks`, `sqlite_checkpoint`, `startup_doctor`, `task_handoff`,
`wheel_check`, `workflow_intake`, `workflow_preview`, `workspace_profile`.

Several of these entries, among them `workflow_cli`, `workflow_intake`,
`first_run` and `rehearsal`, build the engine with no hold coordinator. The
engine still refuses a ledger that was enrolled with one before. That refusal
is a sticky enrollment, not a hold check.

**Mention the hold in their own source (12).** `api`, `bash_job`, `cli`,
`connectors`, `governance_control`, `mcp_local`, `mcp_reference`,
`powershell_job`, `project_tests`, `pty_rehearsal`, `seat_mcp`, `tui`. This
pass did not re-read whether every path of each one checks the hold.

## Resuming a task after signed review of an interrupted call (2026-12-15)

Before this change a hold that landed while a tool was running stopped
everything correctly, but the task could never finish: on resume the engine
found the call started with no result and failed the task ("unresolved tool
operation; manual reconciliation required"). The person's signed review of
the lease in the hold store never reached the task ledger.

Ruling: put to Shaun on 2026-12-15 ("when you sign the review of a stuck
call, the task continues and the model is told that call may or may not
have happened"). His answer at 8:00 AM Eastern: "Yes yes yes lol".

- **The ledger names the call's lease.** The engine takes the tool lease
  before it records the start, and records a `tool_lease` event (operation,
  lease, generation) in the same ledger change as `tool_started`. A hold that
  lands before the lease is taken now leaves the call unstarted, so it is
  refused as "execution grant predates governance" on resume instead of
  being stuck.
- **Only a signed review of that exact lease releases the call.** On resume,
  a started call with no result continues only if the hold store records its
  own lease as `human_reconciled`. The engine then records a `tool_result`
  with status `unknown` and a fixed reason, never runs the call again, makes
  up no completion notice, and lets the model go on. The model is told the
  call was interrupted, a person reviewed it, and whether it took effect is
  unknown.
- **Everything else still fails closed, exactly as before.** No lease
  record, no coordinator, a lease still running or `unverified`, a review of
  a different lease, or a lease that settled with a known outcome whose
  result was lost: the task fails with the same code. During a hold, resume
  is refused before it reaches the call.
- **Unchanged.** The coordinator's commands, keys and statuses; `clear`
  still needs every blocking lease settled; a signature still means a person
  reviewed the record, not that an effect was undone.

| Path | Status |
| --- | --- |
| Hold mid-call; resume refused while held; signed review of that lease; clear; task completes with `unknown` and the call ran once | Fixture-tested |
| Lost worker mid-call with no hold: unreviewed lease fails closed; a review of another call's lease releases only that call | Fixture-tested |
| Call settled with a known outcome but its result lost: not released | Fixture-tested |
| Killed broker process mid-tool: the ledger names the reviewed tool lease; resume completes with `unknown`, not replayed | Integration-tested (real SIGKILL, real control CLI) |
| Real native child and direct MCP peer cases now complete with `unknown` after signed review | Fixture-tested |
| Scoreboard row 14: hold while `shell.run` runs, signed review, clear, the same task resumes and finishes | Fixture-tested (stand-in Docker) |

**Still open.** A resume before the person signs fails the task (as before)
instead of waiting for the review; a waiting state would be kinder to a busy
seat and needs its own decision. A real model has not yet been seated for
this drill.

## The seat scoreboard runs with the hold enrolled (2026-12-15)

Every row of `docs/SEAT_SCOREBOARD.md` now runs with a hold coordinator
enrolled, not only row 14. After each probe the scoreboard reads the
coordinator's own store and fails the row's hold column unless every task
took a worker lease, every tool call took a tool lease, all were settled
and no hold is left in effect. This changes the test suite only: no
runtime code, command, key or status of the hold changed.
