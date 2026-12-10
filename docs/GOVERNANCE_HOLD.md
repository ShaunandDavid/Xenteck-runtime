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
  clear an active/stop-requested lease or replay any request.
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
is refused; existing ungoverned behavior is unchanged. Other standalone executors, direct connector SDKs, any external/subagent runner
not launched in the enrolled workflow, and broader actuator-specific
cancel/receipt integration still need wiring. Track final independent checks inside each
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

During a hold, a separate local process can run
`xenteck governance-control --config /absolute/private/launch.json recover`.
For each `stop_requested` lease it moves the lease to `unverified` **only**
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
| `recover` refuses outside a hold, on pre-identity stores, foreign procfs and any doubt | Implemented, fixture-tested |
| Killed bare lease holder: blocking across reopen, recovered, signed reconcile + clear | Fixture-tested with a real SIGKILL and the real control CLI (WSL2 Linux) |
| Killed `Engine.run` worker mid-tool: worker and tool leases each need reconcile; tool not replayed | Integration-tested (WSL2 Linux); hosted CI pending |
| Concurrent `recover` processes record one recovery; live owner stays blocking | Fixture-tested with real processes (WSL2 Linux) |
| Stores enrolled before this change | Unrecoverable by design; no automatic migration |
| Hung-but-alive owner, termination of an owner's children | Missing (no pidfd termination in this build) |
| Cross-host or containerized owners in another PID namespace | Refused; unverified by design |
