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
  unverified effect, or since 2026-12-16 a list of up to 64 such entries
  separated by commas, each lease named once (see "Batch review" below).
  Every lease in the list must be unverified, or nothing in it is reviewed.
  This acknowledges separate review of each referenced record;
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
peers stopped. Release still needs a signed human `reconcile` naming each
lease (one signature may name a list since 2026-12-16) and signed `clear`. A late call from the original owner cannot settle a
recovered lease.

| Path | Status |
| --- | --- |
| Owner identity written in the same transaction as each lease (new stores) | Fixture-tested with a real SIGKILL inside `begin()`'s transaction, between the two inserts and after both before commit: neither row stays, and the next lease is taken at once; control: killed just after commit, the lease keeps its owner and `recover` marks it unverified (2026-12-16; hosted CI push 49699425689 and pull_request 49699460805 on f042be1) |
| `recover` refuses on pre-identity stores, foreign procfs and any doubt; with no hold it leaves a live owner `active` | Implemented, fixture-tested (real live runner) |
| Killed bare lease holder: blocking across reopen, recovered, signed reconcile + clear | Fixture-tested with a real SIGKILL and the real control CLI (WSL2 Linux and hosted CI) |
| Killed `Engine.run` worker mid-tool: worker and tool leases each need reconcile; tool not replayed | Integration-tested (WSL2 Linux and hosted CI) |
| Concurrent `recover` processes record one recovery; live owner stays blocking | Fixture-tested with real processes (WSL2 Linux and hosted CI) |
| Stores enrolled before this change | Unrecoverable by design; no automatic migration |
| Hung-but-alive owner, termination of an owner's children | Missing (no pidfd termination in this build) |
| Cross-host or containerized owners in another PID namespace | Refused; unverified by design |

Hosted CI evidence for the three "WSL2 Linux and hosted CI" rows: CI's governance step runs
`tests/test_governance_recovery.py` and requires its markers, `Ran 7 tests`
(now `Ran 8 tests`, see below) and `OK`; push 49631682471 on d8c07a7
(2026-12-15) passed all five jobs, and its test job ran all seven cases then
in the file, none skipped. The eighth case (2026-12-16) is the
crash-inside-the-transaction row above; its marker is pinned in the same step.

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
| The same with the real server process: `python -m xenteck.mcp_http` on a loopback port, enrolled only through `XENTECK_GOVERNANCE_CONFIG` in its environment, asked by an unenrolled `HttpReadPeer` over a real socket, so every refusal is the server's own; Linux inotify on the workspace records each file the server opens; hold and clear through the control CLI. Before the hold it answers a tool read, a resource read and a prompt; held, it refuses all three, opens no workspace file and leaves no lease; after signed clearance the same process answers all three again | Integration-tested (`tests/test_mcp_http_server_hold.py`, 2026-12-16; Linux, local as an ordinary user, 11 of 11 runs; hosted CI's test job ran it in the full suite and its pinned governance step in push 49729593356 and pull_request 49729598502 on 5db9218, both all five jobs green). Two scratch mutations each fail it: the server ignoring its enrollment (all three served under the hold) and the server reading before it checks the hold (refused, but inotify saw `note.txt` opened three times) |
| Held transports never start for `LocalPeer`, `HttpReadPeer`, `LocalReferences` | Fixture-tested (patched transports, Codex) |
| The same with nothing patched: each stdio peer runs a launcher that writes a marker file the moment its process starts, the HTTP peer points at a real loopback listener that records the first line of every request, and the hold is triggered and cleared through the separate control CLI. While held, all five calls (`LocalPeer.call`, `LocalReferences.request` and `tool_contract`, `HttpReadPeer.call` and `reference`) and any new peer selection are refused; no marker appears, no connection is accepted, no launcher process is in the process table, no lease waits for review. After signed clearance a peer selected before the hold is still refused; fresh peers start (both markers), read the file and reach the listener (one `POST /mcp`) | Integration-tested (`tests/test_held_transports_real.py`, 2026-12-16; Linux, local as an ordinary user, 13 of 13 runs; hosted CI push 49726247250 and pull_request 49726263175 on d0e7027: all five jobs green, the case ran in the full suite and in its pinned governance step). Three scratch mutations each fail it: the peers' hold check removed (three peer processes started under the hold), the HTTP peer's own check removed (refused with the wrong error, and the old peer connected after clearance), and both HTTP checks removed (two `POST /mcp` reached the listener under the hold). With only the HTTP peer's own check removed, the check on its first protocol request still kept the socket closed: the HTTP client connects only when it sends that request |
| Hold between two listing pages refuses the next request | Fixture-tested (mock session, Codex) |
| The same with a real peer process: a stdio MCP server whose tool listing and resource listing each come in two pages, the needed item only on the second, which logs every request the moment it arrives; real hold store and control CLI. (1) Nothing patched: while serving the first page the peer itself commits the hold through the control CLI and answers only after the commit. (2) Same turn: the test's own hook lets the real first page through and commits the hold with a blocking call before the caller's next line runs, so only the caller's check before its next request can stop it. In both, for `LocalPeer.call` and `LocalReferences` discovery: `GovernanceHeld`, the peer's log shows the first page and nothing after it (no second page, tool call or read), the peer process is gone, and one `connector` lease is `unverified`; clearance is refused until a signed human reconcile of that lease (the governance key's reconcile is refused). After clearance, fresh peers fetch both pages and finish the call and the discovery | Integration-tested (`tests/test_held_listing_pages_real.py`, 2026-12-16; Linux, local as an ordinary user, 10 of 10 runs; hosted CI push 49744811092 and pull_request 49744827031 on a501bfc: all five jobs green, both cases ran in the full suite and in their pinned governance step). Two scratch mutations each fail the same-turn case every time: the check in the tool-listing loop removed (a second `tools/list` reached the peer, 6 of 6 runs) and the check in the discovery loop removed (a second `resources/list` reached the peer, 6 of 6). The nothing-patched case caught them only sometimes (5 of 14 and 4 of 6 runs): with the check removed, the background hold watcher often cancels the call before the second request is sent |
| `seat_mcp inspect` refused before the peer exists; allowed after clearance | Integration-tested (real CLI and peer process) |
| Peer selection cannot cross enrollment; launcher configuration cannot be replaced | Fixture-tested |
| Launcher configuration cannot be replaced, with real processes: each entry that takes `--governance-config` and reaches its selection (`bash-job run`, `powershell-job run`, `connectors search`, `project-tests`, `pty_rehearsal --image`, `api`, `tui`, `xenteck start`) runs as its own process under an enrolled launcher (`XENTECK_GOVERNANCE_CONFIG` names system A). Given another enrolled system's configuration, or an empty inherited value and no option, each exits 2 with "cannot replace or drop the launcher's hold configuration" and starts nothing: no lease row in either store, no ledger database, no call to a Docker stand-in (first on `PATH`, and the one passed with `--docker`), the workspace and the connector store byte-for-byte unchanged. Control: with A held and the option naming A itself, each gets past the selection and reaches A ("execution is held"; the API server stops at its missing operator token; the cockpit creates its ledger) | Integration-tested (`tests/test_launcher_config_real.py`, 2026-12-16; Linux, local as an ordinary user, 7 of 7 runs, the last one the CI block replayed as written; hosted CI's test job ran it in push 49756796719 and pull_request 49756819400 on fdcf863, all five jobs green in each). Two scratch mutations each fail it. With the selection's replace check removed, all eight went on under the launcher's system A (four took leases there; the two batch jobs, `project-tests` and the PTY rehearsal reached their backends, `connectors search` and `xenteck start` exited 0, the API server reached its token check, the cockpit ran), while an empty inherited value was still refused, by the loader instead ("must be absolute and canonical"). With `xenteck start` ignoring its option, it queued a task and exited 0. Not covered: `pty_rehearsal --continue-turn`, whose refusal shares one generic message with a missing mailbox, and `project-tests recipe run`, which hands its flags to `project-tests` in the same process. Peer selection across enrollment is about peer objects inside one process and stays fixture-tested |
| Four terminal owner processes race one hold; no write lands after the commit | Integration-tested (real processes). Since 2026-12-16 the four writers start one at a time, each paused once it has written, and race the hold together with nothing paused; an owner refused by a busy store while recording its own stop may leave its lease `stop_requested`, which the control CLI's recovery settles and the test names on stderr ("Hold race: ..."); every write must still land before the commit (state/TASKS.md, "The hold tests on a slow disk") |
| PTY write refused after the hold; stale generation refused; ambiguous create stays blocking | Fixture-tested (patched Docker, Codex) |
| Ambiguous create with a real Docker daemon: a hold lands after the daemon has made the PTY container but before the runtime has its id; the runtime removes nothing it never saw, the terminal lease stays `unverified`, an independent Docker client lists that container (created, never started), and clearance waits for signed review | Integration-tested (`tests/test_governed_surfaces.py`, 2026-12-16; local Docker 29.10.1 as an ordinary user; hosted CI's sandbox job ran it and printed its pass line in push 49722535700 and pull_request 49722556806 on 978dbbd, both all five jobs green). The runtime's docker is a wrapper that runs the real `create` and then withholds the id; a create that hangs inside the daemon is not reproduced |
| PTY write after the hold and stale generation with a real Docker daemon. Write: a real attached two-turn Bash PTY container acknowledges its first field; after the PTY reports it is writable for the second, the hold is committed through the separate control CLI with no yield before the write's own check; the write is refused, the daemon's state of that container 0.5 s before the runtime's `rm` is still `running` (Bash never got its second field), a second Docker client then finds it gone, and no lease waits for review; control after clearance, same wrapper: both fields arrive and the daemon records Bash's exit 0. Stale generation: after a hold and clearance (generation 2), generation 0 or 1, no generation or a non-integer makes no Docker call at all and adds no PTY container; the reviewed generation runs all four fixture cases | Integration-tested (`tests/test_governed_surfaces.py`, 2026-12-16; local Docker 29.10.1 as an ordinary user, the CI step replayed whole 4 of 4; hosted CI's sandbox job ran both and printed their pass lines in push 49733058425 and pull_request 49733088874 on e0b0913, both all five jobs green). The hold is placed by the test's own hook on the PTY's writable notification, which waits for the control CLI to commit; the runtime's docker is a wrapper that logs every call and reads the daemon's state before `rm`, and its 0.5 s wait is what tells "never sent" from "sent, not yet answered". Two scratch mutations of `pty_rehearsal.py` each fail one case: no hold check on the write (the daemon showed `exited 0`) and no up-front generation check (four `image inspect` calls reached the daemon; the lease check still stopped each before `create`) |
| PTY continuation admitted only under its reviewed generation | Fixture-tested (patched mailbox) |
| The same with a real owner and real clients: an enrolled `python -m xenteck.pty_rehearsal --handoff-directory` owner pauses a real two-turn Bash PTY container at its running barrier, and separate `--continue-turn` processes answer it. No generation, the wrong generation, or a generation without enrollment is refused: nothing lands in the mailbox, and the owner and its running container keep waiting. The reviewed generation is taken and the owner finishes in the same Bash with its container removed. A hold stops a waiting owner and its container goes; continuations for the held and the stale generation write nothing. After signed clearance a new owner refuses generation 0 and continues under generation 2 | Integration-tested (`tests/test_governed_surfaces.py`, 2026-12-16; local Docker 29.10.1 as an ordinary user, the CI step replayed whole 3 of 3; hosted CI's sandbox job ran it and printed its pass line in push 49738662565 and pull_request 49738685710 on ca86f22, both all five jobs green). Two scratch mutations of `pty_rehearsal.main` each fail it: no admission around `submit` (a continuation for generation 1 was taken) and no check that an enrolled client names a generation (a continuation naming none was taken). Not sent: a client with no enrollment and no generation, which the code admits (the fixture pins that) and which would end the session |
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
| The first and third rows with real processes (`tests/test_self_ended_failures_real.py`, 4 tests, 2026-12-16): separate runner processes, enrolled only through `XENTECK_GOVERNANCE_CONFIG`, ask real stdio peer processes that answer `tools/call` with an error. 70 engine tool calls and, separately, 70 direct `LocalPeer` calls each fail by themselves and leave nothing blocking at generation 0 with no notification; the 71st of each is answered. A real peer's error with a hold committed through the control CLI after its session closed and before `LocalPeer.call` returned keeps the `connector` lease `unverified`; an engine tool whose peer errored, with the hold committed before the handler returned, keeps its `tool` lease `unverified`; in both, `clear` is refused and the governance key's reconcile is refused until the human key reconciles, and review starts nothing | Integration-tested (real runner, peer and control CLI processes; local as an ordinary user, 7 of 7 runs; hosted CI: push 49763688881 and pull_request 49763701763 on 6d89bcf, all five jobs green, the file's 4 tests in the full suite and the pinned governance step; that commit was rebased twice before landing (onto e6c0085, then 0e9eaf4) with the same test file and CI pass lines). Scratch mutations, each reverted, fail the case they target: `finish()` ignoring the hold crossing (connector crossing case), the engine treating handler failures as unknown (70 engine calls), `governed_surface.run` treating connector failures as unknown (70 direct calls). The engine crossing case is stopped by two checks, the engine's own hold check after the handler returns and `finish()`; it fails only with both removed. The hold is committed in the same turn on purpose: committed while the peer is still shutting down, the hold watcher cancels the call first, so `finish()`'s check would go unexercised. The second row's terminal half stays fixture-tested |
| The second row's terminal half with a real Docker daemon and no hold (`tests/test_terminal_failure_real_docker.py`, 3 tests, 2026-12-16): each terminal action is the real operator command in its own process, enrolled only through `XENTECK_GOVERNANCE_CONFIG`, and each failure is the container's own. `python -m xenteck.project_tests` runs a project test that ends its interpreter with status 3 ("container did not return an expected test exit status"); with the real docker the runtime removes the container its receipt names, confirms at the same endpoint that it is gone, and the terminal lease settles `finished`: nothing blocks, generation 0, no notification. `bash-job run` runs a script that prints past its 32,768-byte output limit and then keeps sleeping; the run fails within seconds, the container the test's own client saw running is gone, and the lease settles the same way. With the runtime's docker a wrapper that refuses only `rm`, the same project test failure ends with "could not verify container removal", the exited container (status 3) stays on the daemon, and the terminal lease is `unverified` and blocking with no hold in effect. The operator removes the container with their own client, which alone settles nothing; `clear` (no hold), the governance key's review and a review of an unknown lease are refused; the human key's review of that exact lease settles it (`human_reconciled`), and the next run settles by itself | Integration-tested (real command, control CLI and Docker processes; local Docker 29.10.1 as an ordinary user, 10 of 10 runs, the last one the CI step replayed as written; hosted CI's sandbox job ran all 3, none skipped, and printed their pass lines in push 49786440693 and pull_request 49786449566 on 5bc815a, both all five jobs green; also on 838fc15 before its rebase onto d5a3356, push 49784047972 and pull_request 49784085249, both all five jobs green). Four scratch mutations, each reverted, fail the case they target: `governed_surface.run` counting a terminal failure that ended by itself as known (unconfirmed case: the lease settled `finished` while the container stayed), project tests never reporting confirmed cleanup (project test case: `unverified`), batch jobs never reporting it (Bash case: `unverified`), and project tests confirming cleanup with no readback (unconfirmed case). Not shown: the Bash batch path's unconfirmed half, because its docker is fixed at `/usr/bin/docker`, and a real removal failure (daemon error, lost socket); the refusal comes from the wrapper. A Bash script's own exit status is never a failure here: `bash-job` accepts every exit code from 0 to 255 |
| A peer call that reached the peer and outlived the peer's OWN timeout stays `unverified`, as the rule above says of a timeout | Missing. Measured 2026-12-16 (Opus 5.5 hourly run): `LocalPeer.call`'s own `asyncio.timeout` raises inside the governed operation, so `governed_surface.run` counts it as raised by itself. In the seat, `seat_mcp` turns that `TimeoutError` into `SeatMcpError` (its tool timeout adds a 5 s margin, so the peer's timeout always fires first), and the engine settles the tool lease as the handler's own failure: the task completes and nothing waits for review although the peer received `tools/call`. `tests/test_seat_mcp.py` pins this as measured, with a real peer process. A direct `LocalPeer.call` likewise settles its `connector` lease as finished (scratch run only). By contrast the engine's own tool timeout and a caller's cancel leave the lease `unverified` (`tests/test_no_hold_review_real.py`). Not changed: making these unverified would add one signature per peer timeout, which is Grandpa's decision |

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
| The same three with a real Docker daemon: the container really runs, and the test's own Docker client, separate from the runtime's, checks it. For the two unconfirmed cases the runtime's docker is a wrapper that refuses only `rm`; the daemon then still lists the container, which keeps running and writes the workspace after the hold | Integration-tested (`tests/test_seat_shell_hold_docker.py`; local Docker 29.10.1 as an ordinary user, 4 of 4 runs; hosted CI's sandbox job ran all 3, none skipped, in push 49708588916 and pull_request 49708613111 on 48c9020). A real removal failure (daemon error, lost socket) is not reproduced: the refusal comes from the wrapper |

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
| The same with real processes: a separate runner process runs the real engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`; its one tool asks a real stdio peer process that receives `tools/call` and never answers, and the engine's 1.5 s tool timeout interrupts it. The peer process is gone and the tool lease is `unverified`. Through the separate control CLI, with no hold in effect: the governance key's reconcile, a reconcile of an unknown lease and a `clear` are each refused; the human key's reconcile is accepted at generation 0, nothing blocks, no notification, and the peer saw no new process or call | Integration-tested (`tests/test_no_hold_review_real.py`, 2026-12-16; Linux, local as an ordinary user, 7 of 7 runs; hosted CI's test job ran it in the full suite and its pinned governance step in push 49751933349 and pull_request 49753510494 on 3ba5842, both all five jobs green). Scratch mutation: the engine treating its own tool timeout as the handler's failure leaves no lease for review, and the case fails |
| 64 unverified leases exhaust capacity; signed reconciles restore it; `clear` refused with no hold | Fixture-tested |
| The same with real processes: one runner process starts 64 governed `LocalPeer` calls at once to 64 real peer processes, waits until each peer has logged its `tools/call`, then cancels them all. Every peer process is gone and the control CLI shows 64 `connector` leases `unverified`. A fresh runner's call is refused with "governed work capacity exhausted" before its peer process starts (its log is never created). The governance key's reconcile, an unknown lease and a `clear` are refused. One human reconcile frees one place: the next runner's call starts, a reconcile of its lease while it runs is refused ("no matching unresolved lease"), and it finishes with the peer's answer. Human reconciles of the other 63 leave nothing blocking, generation 0 and no notification | Integration-tested (`tests/test_no_hold_review_real.py`, 2026-12-16; local and hosted CI as above). Three scratch mutations each fail it: a cancelled connector call settled as known (no lease left), the 64-lease limit lifted (the fresh call ran), and reconcile accepted for a running lease |

**Since 2026-12-16.** Governed worker, API and CLI processes run `recover`
by themselves at startup (see "Startup recovery" below), and one signed
human review may name a list of up to 64 unverified leases (see "Batch
review" at the end). A busy seat that is cancelled often still needs a
person to review each lease; it no longer needs one signature per lease.

## Standalone entry points with no hold check

A command-line entry is a module with a `__main__` guard (run as
`python -m xenteck.<module>`) or a module whose `main` the `xenteck` command
hands its arguments to before any hold handling (`xenteck <subcommand>`).
There are 68. Thirteen mention the hold in their own source; the other 55 never
do, and every one of those 55 is named below.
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

**Start a process or open a connection, with no hold check (32).** "Docker"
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
| `evidence` | `xenteck evidence` | PostgreSQL, read-only, with `--postgres` only; otherwise a read-only SQLite file, a new private export file (added 2026-12-17, run plan v7 B5) |
| `git_bundle_receive` | `xenteck git-bundle-receive` | local git, only with a matching `--approve` |
| `git_rehearsal` | `xenteck git-rehearsal` | git against a local bare repository |
| `hearing` | `python -I src/xenteck/hearing.py MODEL` | none outside itself: reads sound on its standard input, runs the voice model on this machine and writes the words to its standard output; started and ended by the chat window, with no key and no part of the record in reach (added 2026-12-25) |
| `hosted` | `xenteck hosted check` | two HTTPS POSTs to the hosted profile's provider, the second carrying a made-up tool's answer (run plan v11 item 36; a busy provider is asked again): its named host only, port 443, TLS verified, public addresses only; the operator's own check of a provider (added 2026-12-17, run plan v9 item 22) |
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
| `room_admin` | `xenteck room` | `ssh` to the operator's solid room with its pinned key (every action); local git, `seed` only (added 2026-12-17, run plan v7 A10) |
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

**Mention the hold in their own source (13).** `api`, `bash_job`, `cli`,
`connectors`, `governance_control`, `mcp_local`, `mcp_reference`,
`powershell_job`, `project_tests`, `pty_rehearsal`, `seat_mcp`, `tryout`, `tui`. A
mention is not a check: each is read path by path in the next section.

## Entry points that mention the hold, read path by path

The entries whose own source mentions the hold, twelve read on 2026-12-16 at
d3f331e and `tryout` on 2026-12-24: each entry's `main` and the helpers it calls. For every path the list
says whether, under enrollment, it takes a lease or passes the hold's
admission **before** it starts a process or opens a connection. Without
enrollment none of them checks anything; that is the legacy mode described
above. Everything here is a reading (Unverified) unless it says otherwise or
points to a table above. `tests/test_standalone_entries.py` fails when an
entry that mentions the hold is not named in this section.

What the reading found:

- **A mention is not a check.** `mcp_local` mentions the hold only in a
  comment. Its check, like those of `mcp_reference` and `seat_mcp`, comes
  from `governed_surface.py` and works only when the launcher sets
  `XENTECK_GOVERNANCE_CONFIG`; these three have no `--governance-config`
  option. That is the same arrangement as mcp_http in the section above.
- **Three paths start a process with no hold check.** All three run the
  operator's Docker CLI to read, never to create, start or attach a
  container: `xenteck project-tests status --observe-docker` (one
  `docker container inspect` of the receipt's bound container);
  `python -m xenteck.pty_rehearsal --observe-session` (`docker inspect`, and
  `docker ps` when the container is gone); and the first
  `docker image inspect` of `--image` mode, which runs after a single
  admission check but outside any lease. The 2026-12-12 section above says
  the observe modes "start nothing"; they start no container, but
  `--observe-session` does run the Docker CLI.
- **PostgreSQL is reached before it is refused.** Under enrollment `cli`,
  `api` and `tui` refuse PostgreSQL ("governed PostgreSQL deployment is not
  qualified"), but only after the ledger has opened its connection and read
  the schema version. `xenteck --postgres migrate` applies the schema
  migration before that refusal, during a hold as well. Observed once in a
  scratch run with a stand-in ledger and no real PostgreSQL: with a hold in
  effect, the stand-in recorded its connection, the migration and the schema
  read, then the command exited 2 with that message. Not a committed test.
- **The cockpit's repository views run git with no hold check.** With
  `--show-repository`, the `tui` panels run local read-only git plumbing
  (`ls-files`, `ls-tree`, `cat-file`, `log`, `diff-tree`, `for-each-ref`,
  `rev-list`, `diff-index`, `config`) on demand.
- **Not checked by design.** Reads, cancellation (it only records a stop) and
  the API's listener stay available during a hold, as the sections above
  say. So does `xenteck rewind`, which puts workspace files back from a
  checkpoint and is refused while a worker runs the task.

Per entry:

- `api` (`python -m xenteck.api`; `--governance-config` or the launcher
  variable). Checked: task creation, task and node approvals and workflow
  creation pass admission; task resume and workflow runs go through the
  engine and the workflow, which take worker and tool leases. No check:
  the HTTP listener (loopback, or TLS on another address), reads,
  cancellation, and the signed webhook inbox, which records a delivery and
  starts nothing. With `--postgres`: connection first, then the refusal; the
  server never starts.
- `bash_job` (`xenteck bash-job`; `--governance-config` or the launcher
  variable; `run` and `recipe-run` need `--governance-generation`). Checked:
  `xenteck bash-job run` and `xenteck bash-job recipe-run` start Docker under
  a terminal lease, fenced before create and before start. Local files only:
  `preview`, `recipe-create`, `recipe-preview`, `receipt-show`,
  `transcript-check`, `transcript-page`. No unchecked process path.
- `cli` (`xenteck`; `--governance-config` or the launcher variable). Its
  first lines hand 42 subcommands to other modules before any hold handling;
  each is read under its own module. Of the core commands: checked are
  `start` (task creation under admission, then the run under the same
  generation), `resume`, `worker-once` and `worker-run` (the engine's worker
  and tool leases, queue claims), `approve` and `schedule` (admission), and
  `xenteck recurring tick`, `work-once` and `poll` (admission for the tick
  and each claim). No check, local records only: `status`, `events`, `list`,
  `cancel`, `reseat`, `checkpoints`, `rewind`, `remember`, `recall`,
  `forget`, `memory-list`, `memory-export`, the vector commands, `jobs`,
  `backup`, and `xenteck recurring create`, `inspect`, `pause`, `resume` and
  `cancel` (a created schedule runs only through a checked claim). With
  `--postgres`, any core command, `xenteck recurring` included: connection
  first, then the refusal; `migrate` migrates first.
- `connectors` (`xenteck connectors`; `--governance-config` or the launcher
  variable). Checked: `check`, `read`, `prompt`, `openapi-get`,
  `deployment-observe`, `railway-logs` and the search subcommand run under one
  connector lease, checked before contact and during the wait. Local files only: `enroll`,
  `list`, `status`, `openapi-preview`, `export-profile`, `review-profile`,
  `import-profile`, and `railway-log-preview`, which sends nothing. No
  unchecked contact.
- `governance_control` (`xenteck governance-control`). This is the hold's
  own control channel: `status`, `notifications`, `submit`, `recover` and
  `recoveries` read or write the hold store, a local SQLite file. It starts
  no process and opens no connection, so a hold check does not apply.
- `mcp_local` (`python -m xenteck.mcp_local`; the launcher variable only).
  Serves MCP over standard input and output. Checked under the variable:
  every inbound `read_text`, resource and prompt request takes its own
  connector lease. Without the variable nothing is checked.
- `mcp_reference` (`python -m xenteck.mcp_reference`; the launcher variable
  only). `discover`, `read`, `prompt`, `tool-preview` and `tool-verify` each
  start the registry's peer process. Checked under the variable: selecting
  the peer is refused during a hold, and its connector lease is checked
  before the process starts and before each protocol request.
- `powershell_job` (`xenteck powershell-job`; `--governance-config` or the
  launcher variable; `run` needs `--governance-generation`). Checked:
  `xenteck powershell-job run` starts Docker under a terminal lease. Local
  files only: `preview`.
- `project_tests` (`xenteck project-tests`; `--governance-config` or the
  launcher variable; approved runs need `--governance-generation`). Checked:
  an approved run, streamed or not, starts Docker under a terminal lease;
  `xenteck project-tests recipe run` passes its hold options on to the same
  path. No check: `xenteck project-tests status --observe-docker` (Docker
  CLI, read-only; this subcommand has no hold option). Local files only: a
  run without `--approve` (the snapshot), `receipts`, `search-receipts`,
  `compare-receipts`, `verify-stream`, and `xenteck project-tests recipe`
  `create`, `preview`, `compare-receipt` and `review-inputs`.
- `pty_rehearsal` (`python -m xenteck.pty_rehearsal`; `--governance-config`
  or the launcher variable; `--image` and `--continue-turn` need
  `--governance-generation`). Checked: each `--image` session runs under a
  terminal lease, checked before container create and before attach, with
  every write to the PTY serialized with the hold; `--continue-turn` writes
  its handoff file under admission. No check: `--observe-session` and the
  first image read of `--image` (both above). Local files only:
  `--read-evidence`.
- `seat_mcp` (`python -m xenteck.seat_mcp inspect`; the launcher variable
  only). Starts the operator's peer process. Checked under the variable: one
  connector lease, refused before the process exists. The seat's own MCP
  calls run inside the engine's tool leases.
- `tryout` (`xenteck tryout`; the launcher variable only, no option).
  Checked: every turn of a conversation goes through the engine, which takes
  worker, model and tool leases; sending a message, approving and going on
  pass admission. No check: at start, `docker image inspect` and `docker
  network inspect` (reads), one search on the operator's own loopback search
  service, and opening the browser; the loopback listener, reads and stops,
  as for `api`. With no enrollment nothing is checked.
- `tui` (`python -m xenteck.tui`; `--governance-config` or the launcher
  variable). Checked: start and queue (task creation and scheduling under
  admission), run (the engine's leases) and approval decisions (admission).
  No check: cancellation, the repository views (above), and the receipt,
  recipe, PTY history, Bash recipe and transcript views, which read local
  files. With `--postgres`: connection first, then the refusal; the cockpit
  never opens.

Whether any unchecked path above should check the hold is Shaun's decision.
This section changes nothing about what the hold promises.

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
  record, no coordinator, a review of a different lease, or a lease that
  settled with a known outcome whose result was lost: the task fails with
  the same code. During a hold, resume is refused before it reaches the call.
  (Changed on 2026-12-16 for a lease still running or `unverified`: the task
  now waits for the review instead of failing; see the next section.)
- **Unchanged.** The coordinator's commands, keys and statuses; `clear`
  still needs every blocking lease settled; a signature still means a person
  reviewed the record, not that an effect was undone.

| Path | Status |
| --- | --- |
| Hold mid-call; resume refused while held; signed review of that lease; clear; task completes with `unknown` and the call ran once | Fixture-tested |
| The same with real processes: a runner process, the real engine enrolled only through `XENTECK_GOVERNANCE_CONFIG` with one tool backed by a real stdio peer that receives `tools/call` and never answers, is mid-call when the separate control CLI commits the hold. The engine's own in-call hold check stops the call long before the peer's own 30 s timeout, the peer process is gone, and the only blocking lease is the `unverified` tool lease the ledger names. A fresh runner resuming while held, before and after the review, is refused and starts no peer. Clearance is refused until the review; the governance key's review and a review of a lease the store never issued are refused. After the human key's review and signed clearance (generation 2), fresh runners carrying generation 0 or 1 are refused and start nothing; one carrying generation 2 completes the task with `unknown`, the model is told so, and the peer log still shows one process, one call and no later message | Integration-tested (`tests/test_hold_midcall_resume_real.py`, direct-peer case, 2026-12-16; Linux, local as an ordinary user, 11 of 11 runs, the last one the CI block replayed as written, and once in the full suite; hosted CI's test job ran it in the full suite and its pinned governance step in push 49777147839 and pull_request 49777170333 on ac6da33, all five jobs green in each). Four scratch mutations each fail it: the engine's in-call hold check removed (the runner went on 29.7 s, until the peer's own timeout), resume no longer recording the reviewed call as `unknown`, the worker lease taken under any generation (a generation-0 runner completed the task after clearance), and `finish()` ignoring a hold that committed during the lease (nothing was left to review). Since 2026-12-16 the runner is paused, outside its own store reads, while the control CLI commits the hold, then continued; left running on a slow disk its hold check could be fenced by that commit instead of reading the hold (the batch twin's push run 49833985457; reproduced with the control CLI's fsync delayed 300 ms; state/TASKS.md, "The hold tests on a slow disk") |
| Lost worker mid-call with no hold: the unreviewed task waits for its own lease's review (failed closed until 2026-12-16); a review of another call's lease releases only that call | Fixture-tested (see the next section) |
| The same with real processes: see "A resume before the review waits instead of failing" below. Until 2026-12-16 the unreviewed first task failed closed here, Integration-tested on 0e9eaf4 (push 49764676123, pull_request 49764706771, all five jobs green in each) | Superseded by the row in the next section |
| Call settled with a known outcome but its result lost: not released | Fixture-tested |
| The same with real processes: a runner process, the real engine enrolled only through `XENTECK_GOVERNANCE_CONFIG` with one tool backed by a real stdio peer that answers, is killed with SIGKILL by its own hook at the moment the engine goes to record the call's `ok` result: the call has returned and its tool lease reads `finished` (the hook reads it from the hold store just before the kill), and the result never reaches the ledger. No hold is ever in effect. The peer answered one call and is gone; the task is RUNNING with one `tool_started` and no result. Only the killed runner's worker lease blocks (`active`); the call's lease does not, and a signed human review of it is refused ("no matching unresolved lease") and leaves it `finished`. A fresh runner with no hook fails the task with "unresolved tool operation; manual reconciliation required", records no result and starts no peer. `recover` and the human key's review of the worker lease (the governance key's is refused) leave nothing blocking at generation 0 with no notification. Control first: the same runner without the hook completes a task with the peer's answer | Integration-tested (`tests/test_lost_result_not_released_real.py`, 2026-12-16; Linux, local as an ordinary user, 11 of 11 runs, the last one the CI block replayed as written; hosted CI: push 49791329536 on 3acce8b, all five jobs green, before the 12:06Z run folded it unchanged into its wait-for-review branch). Three scratch mutations each fail it: the engine treating a `finished` lease as released, the engine treating any lease record as released (both: the task completed instead of failing closed), and `reconcile` accepting a `finished` lease (the review was accepted). The kill comes from the runner's own hook on `Engine._change`; a crash that lands there by itself is not reproduced |
| Killed broker process mid-tool: the ledger names the reviewed tool lease; resume completes with `unknown`, not replayed | Integration-tested (real SIGKILL, real control CLI) |
| Real native child and direct MCP peer cases now complete with `unknown` after signed review | Fixture-tested |
| The native child case with real processes: the runner's one tool starts a real child process that logs its start, sleeps 8 s and would then log a late write; like the in-process fixture's tool, it ends its child when it is cancelled. The separate control CLI commits the hold while the child runs. The engine's in-call hold check cancels the tool, the child ends by SIGTERM (exit status -15), its PID leaves the process table, and its late write never lands. From there the drill is the direct-peer case's (the real-process row above): only the tool lease the ledger names blocks, `unverified`; resumes while held and, after clearance, under generations 0 and 1 are refused and start no child; clearance, the governance key's review and a review of an unknown lease are refused; after the human key's review and clearance a runner under generation 2 completes the task with `unknown`, the model is told so, and no second child ever starts | Integration-tested (`tests/test_hold_midcall_resume_real.py`, native child case, 2026-12-16; Linux, local as an ordinary user, 14 of 14 runs, the last one the CI block replayed as written; hosted CI's test job ran it in the full suite and its pinned governance step in push 49781349590 and pull_request 49781382412 on d5a3356, both all five jobs green). The same four scratch mutations as the direct-peer case each fail it; with the engine's in-call hold check removed the child ran its full 8 s, wrote its late line, and the call surfaced as "tool crossed the hold boundary" instead of being stopped. Since 2026-12-16 the runner is paused, outside its own store reads, while the control CLI commits the hold, then continued; left running on a slow disk its hold check could be fenced by that commit instead of reading the hold (the batch twin's push run 49833985457; reproduced with the control CLI's fsync delayed 300 ms; state/TASKS.md, "The hold tests on a slow disk") |
| Scoreboard row 14: hold while `shell.run` runs, signed review, clear, the same task resumes and finishes | Fixture-tested (stand-in Docker) |
| The same drill with a real Docker daemon: a second Docker client sees the command's container gone and its later write never lands; resume while held is refused and starts nothing; the only blocking lease is the tool lease the ledger names; after signed review of it and clearance the same task completes, the call recorded and told `unknown`, run once, and the next `shell.run` runs in a new container | Integration-tested (`tests/test_seat_shell_hold_docker.py`, 2026-12-16; local Docker 29.10.1 as an ordinary user, 9 of 9 runs; hosted CI's sandbox job ran all 4 cases, none skipped, in push 49716793713 and pull_request 49716822204 on 70e0d36). Three scratch mutations each fail it: the old fail-closed resume, a replayed call, a cancelled command's container left running |

**Still open.** A real model has not yet been seated for this drill. (The
waiting state this paragraph asked for was decided on 2026-12-16; see the
next section.)

## A resume before the review waits instead of failing (2026-12-16)

Before this change a task resumed before the person signed the review of
its interrupted call failed for good ("unresolved tool operation; manual
reconciliation required"), even though the review was still coming.

Ruling: decision `runtime_hold_changes_ruling_20261216`. The question put
to Shaun: "Each of these four next changes alters what your signature or
the stop cord does, so the runs can't build them without your yes. Which
ones may they build?" His selection, through the question card, reached the
session on 2026-12-16 at about 6:44 AM Eastern and included "Wait, don't
fail (Recommended)", described to him as: "A task resumed before you sign
waits for your review instead of failing for good."

- **The task waits, unchanged and resumable.** On resume, a started call
  with no result whose own tool lease the hold store records as still
  running (`active`, or `stop_requested` during a hold) or `unverified`
  leaves the task in its state (`RUNNING`) with its turns unchanged. The run
  calls neither the model nor the tool, and returns.
- **The wait is recorded once per lease.** The first such run records a
  `tool_awaiting_review` event (tool name, operation, lease, generation, and
  the lease status it saw); later runs that find the same lease unreviewed
  record nothing more. `status` (CLI and API) shows it as `awaiting_review`
  while the call has no result.
- **After the signed review, the next resume continues** exactly as in the
  section above: the call is recorded and told `unknown`, never run again.
- **Still FAILED, as before:** no lease record, no hold coordinator, a lease
  this store never issued, or a lease that settled with a known outcome
  (`finished`, `local_worker_stopped`) whose result was lost. None of these
  can ever be reviewed, so waiting would wait forever.
- **The queue.** A queued task that waits leaves its job `WAITING_OPERATOR`,
  and the queue does not claim it again while the wait record has no result
  after it: the queue cannot see the hold store's review, so the operator's
  `resume` continues the task after signing, and the queue then settles the
  job by itself. Before this change the worker would have failed such a
  task.
- **Unchanged.** The coordinator's commands, keys and statuses; resume is
  still refused while a hold is in effect; `clear` still needs every
  blocking lease settled; a lease still recorded as running still needs
  recovery (only a provably dead owner) before it can be reviewed; a
  signature still means a person reviewed the record, not that an effect was
  undone. No key gains authority.

| Path | Status |
| --- | --- |
| Lost worker mid-call (cancelled in-process, no hold), lease `unverified`: two resumes leave the task `RUNNING` with its turns unchanged, the model not asked, one wait record, no failure, no result; `status` shows `awaiting_review`; a review of another call's lease releases only that call; after its own review the task completes with `unknown` and the call ran once | Fixture-tested (`tests/test_governance.py`, 2026-12-16) |
| A tool lease left `active` with an owner that is still alive (the test's own process): recovery refuses it, a review is refused, two resumes wait with one record (status `active`) and nothing runs | Fixture-tested (`tests/test_governance.py`, 2026-12-16) |
| The same with real processes, arising the way it can outside a test: a runner process runs the real engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`, with one tool backed by a real stdio peer that receives `tools/call` and never answers. While the call is in flight a separate process takes an exclusive SQLite lock on the hold store and keeps it until the runner's run has ended. The engine finds the store unavailable and fences the call ("governance store is unavailable; execution fenced"), the peer process ends, and neither the tool lease nor the worker lease can be settled: both stay `active` with the runner's own PID as owner, the task `RUNNING` with a `tool_started`, its `tool_lease` and no result. The runner process stays alive afterwards, as the API server or a long-running worker would after one task's error. While it lives, two governed `xenteck resume` processes each report on stderr that their startup recovery refused both leases ("owner process is still running") and leave the task waiting for review of its call's own lease (one wait record, status `active`); no peer starts; the control CLI's `recover` refuses both, and the human key's review of the tool lease is refused ("no matching unresolved lease"). Its exit settles nothing: both leases stay `active` until the next governed resume's startup recovery marks them `unverified` (owner `absent`); the task still waits with no second record. The governance key's envelope naming both is refused; one human envelope naming both is accepted; a fresh runner (the operator's resume) completes the task with `unknown`. The peer saw one process and one call; nothing blocks, generation 0, no notification | Integration-tested (`tests/test_live_owner_wait_real.py`, 2026-12-16; Linux, local as an ordinary user, 8 of 8 runs, the last one the CI block replayed as written; hosted CI: push 49829839782 and pull_request 49829902607 on 0d7cbb3, before its rebase onto 9252443, both all five jobs green, the case ok in the full suite and in its pinned governance step; the rebased commit c530caf, which landed: push 49834560413 and pull_request 49834592670 on c530caf, both all five jobs green). Four scratch mutations, each reverted, fail it: an `active` lease no longer counted as reviewable (the first resume failed the task, exit 1), the live owner counted as absent (the first resume's startup recovery marked both leases `unverified`), a review accepted for an `active` lease (the human review went through while the owner lived), and the wait recorded on every resume (two records). The wait record keeps the status the first run saw (`active`), also after recovery has made the lease `unverified`; `status` shows that record as it is |
| The same owner while it still runs the task, with real processes: a runner process runs the real engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`, with one tool backed by a real stdio peer that receives `tools/call` and answers only when the test lets it. While the call is in flight the runner is alive and holds the task's worker lock; its worker and tool leases are `active` under its own PID. It is paused with SIGSTOP while other processes write the hold store (alive, owner identity unchanged; see "A control command can fence a live runner on a slow disk" in `state/TASKS.md`), and only at a moment it holds no lock on the store: it reads the store every 50 ms, and stopped inside that read it would keep every other process's commit out, even one that changes nothing, so the resume's startup recovery would be refused as "governance store is unavailable" (measured: 1,522 of 20,000 rapid plain stops of a real mid-call runner landed holding a lock; 0 of 20,000 with the guard). Two governed `xenteck resume` processes each report on stderr that their startup recovery refused both leases ("owner process is still running") and are then refused as busy ("task has a running worker", exit 2, nothing on stdout) before they read the call: the ledger gains no event (no wait record), the hold store issues no lease, no peer starts. The human key's review of the running tool lease is refused ("no matching unresolved lease"); no cause, generation 0. Once resumed and answered, the runner completes the task itself with the peer's real result (`ok`), no wait record and no failure, both leases `finished`, nothing blocking; a later governed resume finds the task `COMPLETE` and recovers nothing. The peer saw one process, one call and one answer. So a resume issued while the call is still being worked neither waits nor fails nor runs anything: only a runner that has ended leaves a call for review | Integration-tested (`tests/test_live_runner_busy_real.py`, 2026-12-16; Linux, local as an ordinary user, 6 of 6 runs of this version, the last the CI block replayed as written; hosted CI: push 49863389755 and pull_request 49863403991 on 08b6623, both all five jobs green, the case in the full suite and in its pinned governance step). Three scratch mutations, each reverted, fail it on the paused version: the worker lock not taken (the first resume ran and exited 0), the live owner counted as absent (the first resume's startup recovery marked the live runner's leases `unverified`), and a review accepted for an `active` lease (the human review of the running lease went through) |
| A started call with no lease record, with the hold enrolled: still FAILED, no wait record, nothing ran | Fixture-tested (`tests/test_governance.py`, 2026-12-16) |
| The same with real processes, arising the way it can outside a test: a runner process with no hold enrolled (its ledger never bound to one) runs the real engine with one tool backed by a real stdio peer that receives `tools/call` and never answers, and is killed with SIGKILL mid-call. The ledger holds a `tool_started` and no `tool_lease`; the hold store issued nothing. Then the hold is enrolled: a governed `xenteck resume` (real CLI process; its startup recovery finds nothing running and prints nothing) binds the ledger, fails the task with "unresolved tool operation; manual reconciliation required", records no wait, starts no peer, and leaves nothing blocking at generation 0. The enrollment sticks: an unenrolled `resume` exits 2 ("runtime must supply its enrolled hold coordinator") with the task and its records unchanged, and an unenrolled runner of a new task is refused the same way before its peer starts, so no new start without a lease can arise in that ledger. Control in the same ledger: an enrolled runner killed the same way names its tool lease in the start, and the same governed resume marks that lease `unverified` at startup and leaves the task waiting for its review (one wait record, no failure, its peer started once) | Integration-tested (`tests/test_no_lease_record_real.py`, 2026-12-16; Linux, local as an ordinary user, 10 of 10 runs, two of them the CI block replayed as written and three on the trees rebased onto 3f23866 and 1abf164; hosted CI on c1813b0, the same files before the rebase onto 1abf164: push 49817084112 all five jobs green, the test ok in the full suite and in the pinned governance step; pull_request 49817134358 failed only in `test_hold_direct_paths`' four-writer race (a writer fenced by a busy store while taking its lease, exit 3, the slow-disk cause recorded 2026-12-15), with this test ok in that full suite; the rebased commit b481e3b, which landed: push 49822573742 and pull_request 49822608991 on b481e3b, both all five jobs green). Three scratch mutations, each reverted, fail it: a missing lease record released with `unknown` (the task went on and failed verification instead); the ledger's enrollment not enforced on an unenrolled runtime (the unenrolled resume ran and exited 1); the start not naming its tool lease (the control's start then had no lease record, and the case stopped there) |
| A call settled with a known outcome but its result lost: still FAILED, no wait record | Fixture-tested (`tests/test_governance.py`); the real-process row above (`tests/test_lost_result_not_released_real.py`) passes unchanged against this change, and a scratch mutation letting a `finished` lease wait fails it |
| A queued task waiting for review: the worker leaves its job `WAITING_OPERATOR`, does not claim it again, also not after the review; the operator's resume completes the task with the call run once; the next claim settles the job `DONE` | Fixture-tested (`tests/test_governance.py`, 2026-12-16) |
| The same with real processes: the runner that started the call is its own process, SIGKILLed while a real stdio peer holds the call; each queue step is a separate `xenteck worker-once` process enrolled through `XENTECK_GOVERNANCE_CONFIG`. The first worker's startup recovery marks the dead runner's two leases `unverified`, then it leaves the task `RUNNING` with one wait record (status `unverified`) and the job `WAITING_OPERATOR`; the next workers, before and after the human review through the control CLI, claim nothing and recover nothing; a fresh runner (the operator's resume) completes the task with `unknown`; the next worker settles the job `DONE`; the peer saw one process and one call; generation 0 | Integration-tested (`tests/test_queue_wait_real.py`, 2026-12-16; Linux, local as an ordinary user; hosted CI: push 49810378306 and pull_request 49810421251 on 3f23866, both all five jobs green, the case in the full suite and in its pinned governance step). Scratch mutations: the claim's exclusion removed (the second worker took the job again) and the worker's mapping removed (the worker exited 2) each fail it |
| With real processes: two runner processes, each the real engine enrolled only through `XENTECK_GOVERNANCE_CONFIG` with one tool backed by a real stdio peer that receives `tools/call` and never answers, are killed with SIGKILL mid-call; no hold is ever in effect. A fresh runner resuming the first task before recovery waits (lease still `active`, one wait record) and starts no peer; the four leases stay `active` until the control CLI's `recover` marks them `unverified`. A signed human review of the second call's lease only (the governance key's is refused). The first task, resumed again, still waits with no second record and its lease `unverified`; the second completes with `unknown`. After the human review of its own lease the first completes with `unknown` too. Each peer log still shows one process and one call; generation 0 throughout | Integration-tested (`tests/test_lost_worker_fail_closed_real.py`, 2026-12-16, rewritten for this ruling; Linux, local as an ordinary user; hosted CI: push 49800732878 and pull_request 49800750949 on 72b43ec, all five jobs green in each) |

## Startup recovery: governed processes run `recover` by themselves (2026-12-16)

Before this change only the operator's `governance-control recover` marked
a dead runner's leases for review; until someone ran it, a lease whose
owner had died stayed `active` (or `stop_requested`) and blocked.

Ruling: decision `runtime_hold_changes_ruling_20261216`. Shaun's selection
included "Auto-recover (Recommended)", described to him as: "On startup
with the hold on, the runtime marks crashed runners' work for your review
by itself. It releases nothing; you still sign."

- **Who runs it.** With the hold enrolled, once per process, before it
  takes work: `xenteck resume`, `xenteck worker-once`, `xenteck worker-run`,
  `xenteck start` (not with `--queue-only`, which takes no work), and the
  API server (`python -m xenteck.api`) before it listens. Not the cockpit
  (TUI), not `governance-control` (which has its own `recover`), and not the
  16 standalone operator commands, which were not approved for hold changes.
- **What it does.** Exactly `recover()`: only a lease still recorded as
  running whose recorded owner is provably absent (another boot, no such
  PID in this namespace, a different start time) becomes `unverified`, and
  the observation is recorded durably (`recoveries`). A live owner, a
  missing identity and any doubt are refusals. Nothing is released,
  reviewed, cleared or terminated; the generation does not change; no
  notification is made.
- **What it says.** One JSON line on stderr, `{"governance_recovery": ...}`,
  with the same outcomes `recover` prints, but only when a lease was still
  recorded as running; a store with nothing running stays quiet.
- **A store that predates owner identity** is reported on that line
  (`"recovery": "unavailable"`) and the process goes on. A busy store is
  waited out for up to 5 s, as a signed `submit` does; any other store
  failure stops the process, as the work would be fenced anyway. (Opening
  the store at startup does not wait: a store busy at that moment still
  stops the process before recovery.)
- **Unchanged.** A recovered lease still needs a signed human review, and
  during a hold a signed clearance too; the process's own work is still
  refused while a hold is in effect.

| Path | Status |
| --- | --- |
| A governed `xenteck resume` of a killed runner's task (real runner and peer processes, SIGKILL mid-call, no hold): its startup recovery marks only the dead runner's worker and tool leases `unverified` (owner `absent`), reports them and a live runner's two leases (refused, "owner process is still running") on stderr, releases nothing, keeps generation 0; the resume then waits for review of the now `unverified` tool lease and no peer starts; a second resume reports only the live runner's leases and records no second wait | Integration-tested (`tests/test_auto_recover_real.py`, 2026-12-16; Linux, local as an ordinary user; hosted CI: push 49805263702 and pull_request 49805308012 on d71db9a, all five jobs green in each; hosted CI later failed this case once, pull_request 49853778289 on e6f1f99 (the live runner, left running, was fenced by the resume's commits on a slow disk); since the 17:06Z hourly run of 2026-12-16 the live runner is paused outside its own hold-store reads (`pause_outside`) while the resumes run: locally 6 of 6, the last the CI block replayed, and 4 of 4 with the resume's fsyncs delayed 300 ms, where the unpaused version failed 3 of 3) |
| `xenteck worker-once` and the API server each recover a killed runner's leases once at startup and report them; a second worker start with nothing running prints nothing; nothing released, generation 0, no notification | Integration-tested (same file) |
| During a hold, a governed `resume` marks a killed runner's `stop_requested` leases `unverified` at startup and is then refused (exit 2); the hold, its generation and the refusal of `clear` stay | Integration-tested (same file) |
| A store that predates owner identity: reported as unavailable on stderr, and `start` goes on | Integration-tested (same file) |
| A busy store at the moment of recovery (an exclusive SQLite lock held 1.5 s): recovery waits it out, then marks the killed runner's leases | Fixture-tested (same file, in-process call with a real killed runner) |
| The same with real processes only: a runner process (the real engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`, asking a real stdio peer) is killed with SIGKILL mid-call, so its two leases stay `active` with a dead owner; a separate process locks the hold store; then a governed `xenteck worker-once` process starts. (1) The store's write lock (`BEGIN IMMEDIATE`), which still serves readers: the worker opens the store, its recovery waits, and only after the test has seen the store open in the worker's descriptor table across 0.6 s (recovery retrying) is the lock let go; nothing is recovered while it waits; the worker then marks both leases `unverified` (owner `absent`), reports them on stderr, ends after the release with `{"job": null}`, generation 0, no notification. (2) The write lock held past the 5 s window: the worker exits 2 with "governance store is unavailable; execution fenced" after at least 5 s and before the lock frees, prints no recovery line, recovers nothing, and a job queued in its ledger stays unclaimed with its task `NEW`. (3) Control: an exclusive lock (`BEGIN EXCLUSIVE`) when the worker starts: opening the store does not wait, so it exits 2 with the same message in under 5 s, before recovery; nothing recovered, nothing claimed | Integration-tested (`tests/test_startup_recovery_busy_real.py`, 3 tests, 2026-12-16; Linux, local as an ordinary user, 6 of 6 runs, the last one the CI block replayed as written; hosted CI: push 49841309334 and pull_request 49841354059 on 190217e, both all five jobs green, the case in the full suite and in its pinned governance step). Four scratch mutations, each reverted, fail it: startup recovery calling `recover()` without the busy-store retry (the worker ended while the lock was held), the retry with no end to its window (the worker waited for the lock to free), a recovery failure swallowed by the CLI hook (the worker went on and exited 0 with `GOVERNANCE_HELD`), and opening the store waiting 6 s (the exclusive control took over 5 s). A lock that lands after the store is opened and before recovery, which the fixture row shows with an exclusive lock, is reached here only through the write lock, which lets the opening read through |

## The seat scoreboard runs with the hold enrolled (2026-12-15)

Every row of `docs/SEAT_SCOREBOARD.md` now runs with a hold coordinator
enrolled, not only row 14. After each probe the scoreboard reads the
coordinator's own store and fails the row's hold column unless every task
took a worker lease, every tool call took a tool lease, all were settled
and no hold is left in effect. This changes the test suite only: no
runtime code, command, key or status of the hold changed.

## A signed command that meets a busy store (2026-12-16)

The 21:06Z run of 2026-12-15 found that `governance-control submit` gave up at
once when the hold store was busy (SQLite's 0.25 s lock wait), so a signed hold
could bounce while governed processes kept the store busy, and the signer had
to send it again. Now `submit` retries the same signed bytes for up to 5 s, but
only while the store reports itself locked or busy, which happens before
anything is written. Every other refusal (signature, generation, replay,
expiry, no matching lease) is final at once. The one-use command id and the
120 s expiry are unchanged, so a retry can never apply a command twice.
Decided by the attended chat under Grandpa's standing "pick the best one and do
it"; it changes no promise of the hold.

| Path | Status |
| --- | --- |
| A trigger sent while another connection holds the store exclusively lands once it frees; a replay is refused | Integration-tested (real SQLite lock, real control CLI process) |
| Only a busy store is retried, and only for its window | Fixture-tested |
| The same with real processes only (`tests/test_submit_window_real.py`, 2 tests, 2026-12-16): a separate Python process holds an exclusive SQLite lock on the real store while the real control CLI sends real signed envelopes. Held for 12 s: a signed trigger, and a trigger signed with the human key sent alongside it, are each given up with "governance store is unavailable; execution fenced" (exit 2) after at least the 5 s window and before the lock frees; once free, generation 0, no cause, no notification, and the same signed bytes then land (generation 1), so the busy attempts used up nothing. Held for 2 s: a trigger signed with the human key and a replay of an accepted trigger each wait until the store frees and are then refused at once ("control signature rejected"; "stale, replayed, or expired control command"), ending under 2.5 s after the release, not retried to the end of their window. Measured with it: the control CLI opens the store before it can check anything, and opening waits for a busy store too, so a command sent while the store stays busy past the window is refused as "store unavailable" even when its signature is wrong; its other refusals come only once the store opens | Integration-tested (Linux, local as an ordinary user, 5 of 5 runs of this version, the last the CI block replayed as written; hosted CI: push 49827974788 and pull_request 49827995211 on 9252443, both all five jobs green, the case in the full suite and in its pinned governance step). Three scratch mutations, each reverted, fail it: every refusal treated as busy (a wrong signature then ended 5.1 s after the release); no deadline (the signer outwaited the lock and the trigger landed); opening the store not waited (the trigger was given up after 0.4 s, and a wrong signature was reported as "store unavailable") |

## Batch review: one signature for a named list of leases (2026-12-16)

Before this change each stuck call needed its own signed `reconcile`, so a
runtime jammed at its 64-lease limit (for example by 64 cancelled peer calls,
or one killed runner holding many leases) needed 64 separate signatures.

Ruling: put to Shaun on 2026-12-15 with three other hold changes; his answer
reached the attended chat on 2026-12-16 at about 6:44 AM Eastern (decision
`runtime_hold_changes_ruling_20261216`). He selected "Batch review": "One
signature reviews a named list of stuck calls at once, instead of one
signature per call."

- **One signed `reconcile` may name a list.** The detail is up to 64
  `lease_id:evidence_sha256` entries joined by commas, with no spaces; 64 is
  the most leases that can block at once. A list naming the same lease twice
  is refused as an invalid command. A single review is a list of one, exactly
  as before.
- **All or nothing.** In one store transaction every named lease must be
  `unverified`. If any is still running (`active` or `stop_requested`),
  settled (`finished`, `local_worker_stopped`), already reviewed
  (`human_reconciled`) or unknown to the store, the transaction rolls back,
  nothing in the list is reviewed and the command id is not used up.
- **Unchanged.** Human key only (the governance key's signature is
  rejected); the same 120 s expiry and one-use command id; with no hold it
  changes no generation and creates no notification; under a hold, `clear`
  is still a separate signed command and still needs every blocking lease
  settled. Each entry still means a person reviewed that record, not that its
  effect was undone. No key gained authority.
- **Control CLI.** `governance-control submit` reads envelopes of up to
  8,192 bytes (was 2,048), so a 64-lease envelope (about 6.6 KB) fits. The
  envelope format is unchanged.

| Path | Status |
| --- | --- |
| One human signature settles a named list of `unverified` leases; a list naming a lease that is running, settled, unknown, already reviewed or named twice, or signed by the governance key, changes nothing and uses up no command id; the accepted list is one-use; a single-lease review still works; no generation change and no notification with no hold | Fixture-tested (`tests/test_governance_batch_review.py`) |
| The same with real processes for a lease that settled with a known outcome, a lease already reviewed and one lease named twice (`tests/test_batch_review_refusals_real.py`, 2026-12-16; a running lease, an unknown lease and the governance key have their own real-process rows below): three runner processes, each the real engine enrolled only through `XENTECK_GOVERNANCE_CONFIG` with one tool asking its own real stdio peer. The first peer answers, so that call's tool lease settles `finished` and its task completes; the other two peers receive `tools/call` and never answer, and those two runners are killed with SIGKILL mid-call. The control CLI's `recover` marks their four leases `unverified`, and one of their tool leases is reviewed alone. Three human envelopes under ONE command id each name the other call's unverified tool lease first, then the settled lease, the already reviewed lease, or that same tool lease again. `governance-control submit` refuses each whole ("no matching unresolved lease: <lease>; nothing in the list was reviewed" for the first two, "invalid control command: the review names a lease more than once" for the third): the unverified lease named first stays `unverified`, no lease changes, and no command is recorded. A fourth envelope under the same command id, naming only the three unverified leases, is accepted at generation 0, so none of the refusals used the id up; its replay and the first refused file sent again are refused ("stale, replayed, or expired control command"). Nothing blocks, generation 0, no notification, the settled leases stay `finished`, and each peer started once and saw one call. No runner is alive while the control CLI writes, so the slow-disk fencing in state/TASKS.md cannot meet this test | Integration-tested (real runner, peer and control CLI processes; Linux, local as an ordinary user, 11 of 11 runs, the last the CI block replayed as written; hosted CI: push 49869193548 and pull_request 49869233942 on 0497b6d, both all five jobs green, the case in the full suite and in its pinned governance step). Five scratch mutations, each reverted, fail it: a list applied in part (the first list was accepted), a settled lease made reviewable (the same), an already reviewed lease made reviewable (the second list was accepted), no check for a lease named twice (the list was then refused only when its repeated entry found the lease already changed, with another reason), and a refused list recording its command id (the second list was refused as replayed) |
| 64 entries (the whole capacity) accepted in one signature and capacity restored; 65 entries, an empty list, stray separators, spaces, upper case, missing or short evidence, and expired or over-120 s commands refused | Fixture-tested |
| Under a hold, a batch review leaves the generation where it is; `clear` is refused until every blocking lease is settled, then accepted | Fixture-tested |
| A hold stops two tasks mid-call; one signed review of both tool leases and clearance let both resume, each completing with `unknown`; neither call runs again | Fixture-tested (in-process engine) |
| The same with real processes: two runner processes, each the real engine enrolled only through `XENTECK_GOVERNANCE_CONFIG` with one tool asking its own real stdio peer that receives `tools/call` and never answers, are mid-call when the control CLI commits the hold; both runners are stopped, both peers are gone, and the two tool leases the ledgers name are the only leases left, `unverified`. The governance key's envelope and a list naming one of them plus a lease the store never issued are refused ("nothing in the list was reviewed") and change nothing; clearance is refused; one human envelope naming both is accepted at generation 1; after clearance fresh runners under generation 2 complete both tasks with `unknown`, the model told so, and each peer log still shows one process and one call | Integration-tested (`tests/test_batch_review_resume_real.py`; Linux, local as an ordinary user; hosted CI: push 49806343722 on 1df67dd, before its rebase onto d71db9a, all five jobs green, the case in the full suite and in its pinned governance step; again in push 49811172024 and pull_request 49811185152 on faf2bfc (after the rebase onto d71db9a), all five jobs green). Since 2026-12-16 both runners are paused, outside its own store reads, while the control CLI commits the hold, then continued; left running on a slow disk a runner's hold check was fenced by that commit instead of reading the hold (push run 49833985457; reproduced with the control CLI's fsync delayed 300 ms; state/TASKS.md, "The hold tests on a slow disk") |
| A runner process holding 64 leases is killed with SIGKILL; the control CLI's `recover` marks all 64 `unverified`; a fresh runner process is refused ("governed work capacity exhausted"); through `governance-control submit` the governance key's envelope, a list of 63 plus a lease the store never issued, 65 entries, an envelope over 8,192 bytes and a `clear` with no hold are each refused and leave all 64 `unverified`; one human envelope naming all 64 (over 2,048 bytes) is accepted at generation 0, its replay is refused, nothing blocks, no notification, and a fresh runner takes and settles a lease | Integration-tested (real runner, control CLI processes; Linux, local as an ordinary user; hosted CI: push 49805693365 and pull_request 49805729343 on c4e3633, before its rebase onto d71db9a, both all five jobs green, the file's 6 tests in the full suite and in the pinned governance step; again in push 49811172024 and pull_request 49811185152 on faf2bfc (after the rebase onto d71db9a), all five jobs green) |
| The same under a hold: a killed runner's 3 recovered leases reviewed by one envelope at generation 1; a fresh runner under generation 1 refused before and after clearance; clearance refused before the review and accepted after it; a fresh runner under generation 2 settles; one notification | Integration-tested (real runner, control CLI processes; hosted CI: push 49805693365 and pull_request 49805729343 on c4e3633, before its rebase onto d71db9a, both all five jobs green, the file's 6 tests in the full suite and in the pinned governance step; again in push 49811172024 and pull_request 49811185152 on faf2bfc (after the rebase onto d71db9a), all five jobs green) |
| A list naming a running lease, with real processes (`tests/test_batch_review_running_real.py`, 2026-12-16): runner A is killed with SIGKILL mid-call to a real stdio peer and the control CLI's `recover` marks its two leases `unverified`; runner B stays alive mid-call, paused with SIGSTOP while the control CLI writes, its leases `active` (recovery refuses them, "owner process is still running"). (Left running, B's own hold checks can meet those writes: in hosted CI push run 49840439005, and locally with the control CLI's fsync delayed 300 ms, B was fenced with "governance store is unavailable; execution fenced", its call ended `unverified`, and the list was then accepted. See "A control command can fence a live runner on a slow disk" in state/TASKS.md.) One human envelope names A's and B's tool leases: `governance-control submit` refuses it ("no matching unresolved lease: <B's lease>; nothing in the list was reviewed"), every lease keeps its status (A's too) and no command is recorded. B is then killed and recovered, and the very same signed file is accepted at generation 0, reviewing both tool leases and leaving both worker leases `unverified`; its replay is refused ("stale, replayed, or expired control command"). One more envelope reviews the two worker leases: nothing blocks, generation 0, no notification; each peer started once and saw one call | Integration-tested (real runner, peer and control CLI processes; Linux, local as an ordinary user: the paused version 7 of 7 runs, the last the CI block replayed as written, and 4 of 4 with the control CLI's fsync delayed 300 ms, where the unpaused version failed 4 of 4; hosted CI on the paused version: push 49847209598 and pull_request 49847250867 on fc03036, both all five jobs green; since the 17:06Z hourly run of 2026-12-16 B is stopped only at a moment it holds no lock on the store (`pause_outside`, as in the live-runner row under "A resume before the review waits instead of failing"), because stopped inside its own read of the store it would keep the control CLI's `recover` from committing; that version 6 of 6 runs locally, the last the CI block replayed, and in hosted CI push 49863389755 and pull_request 49863403991 on 08b6623, both all five jobs green). Three scratch mutations, each reverted, fail it: a list applied in part (the first submit was accepted), a running lease made reviewable (the same), a live owner treated as gone (B's leases were recovered while it lived) |
