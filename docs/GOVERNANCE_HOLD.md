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
is refused; existing ungoverned behavior is unchanged. Standalone terminal
and connector commands, TUI startup enrollment, any external/subagent runner
not launched in the enrolled workflow, and actuator-specific cancel/receipt
integration still need wiring. Track final independent checks inside each
privileged actuator and verify actual process/container/remote identity and
cleanup. Multi-host authenticated control, anti-rollback storage, human
presence, delivery to Shaun and independent Vault acceptance remain mandatory.
Do not use this coordinator to claim that a remote operation was stopped.
