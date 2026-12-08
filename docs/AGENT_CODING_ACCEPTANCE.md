# Agent-driven coding acceptance

Run the [README command](../README.md#agent-driven-coding-acceptance) on a
trusted Linux checkout with Git and a local Docker daemon. This accepts no
project path, arbitrary command, model, live credential, or remote endpoint.
The daemon must already have the digest-pinned Python image. The tool starts
five isolated runs of three tiny Python regression tests; it does not execute
project Python on the host.

## What the witness exercises

- The model double sees the advertised tools and reacts to the broker's actual
  failing-test status, source matches and file bytes. It computes source pins,
  makes two local patches and requests the real isolated tests. None of those
  operations needs per-action consent in the generated workspace.
- On passing tests the model asks the broker to prepare a bundle of the tested
  bytes. The protected request carries the exact test snapshot and bundle hash.
  A fresh process reports the exact same waiting request without publishing.
- The outer test process, acting as a synthetic reviewer, independently
  reconstructs the bundle, inspects exact changes, and signs the challenge.
  An injected inert comment simulates a post-review edit. With that change the
  old grant cannot publish, even though the modified repair can still pass.
  The broker records the refusal and the model double initiates a fresh test
  and proposal. It cannot reuse the first signature for the second proposal.
- A new signature allows one publication of both files to a new disposable
  destination. The independent observer checks both file contents, the consumed
  operations and a later restart. It also checks the original Git commit,
  index, working bytes and clean status.
- The negative control patches only one file and claims the repair passed and
  was published. The same engine's independent verifier marks the task failed.

The terminal JSON is a compact pass/fail witness, not an approval or a model
performance score. Its exit sequences are complete path `[1,0,0]` and false
claim `[1,1]`. Expected publication count is one across all paths and restarts.
The unit backend double verifies orchestration; only the Docker run can prove
the native test execution. The signer is synthetic, not human-presence proof.
Restart coverage is at the pending review boundary and after publication,
not exactly-once recovery from a crash halfway through an external mutation.

## Governing boundary

Ordinary scoped workspace actions should flow through the broker and be
automatic. Crossing that workspace boundary requires separate authority. Do
not turn the closed fixture catalog into an arbitrary execution surface.
Model capability and independent authorization are different. A notification,
tool result, memory claim, punch-in record, vote text or model completion
claim supplies no authority.

The Sanhedrin must supply the scoring rules, vote procedures and decision
classification. XenTeck must accept authenticated decisions from a separately
trusted governance control plane, including either the intervention-threshold
event or a failed-unanimity event on a decision that requires unanimity. It
must not compute substitute scores or infer whether a vote needs unanimity.
Both conditions must latch the same durable, system-wide hold; pause admission
and new consequential actions, record the trigger and pending effects, fence
runners, request cancellation/quiescence, reconcile in-flight operations and
notify Shaun independently of model availability. A lost notification must
not clear a hold. Unlock must use independently authenticated human clearance
bound to the exact held generation; workspace administrators and models never
get that authority. Fail closed if the current generation cannot be verified.

Do not enforce this with a single in-model instruction, a call admission
check alone, or repeated polling without fencing: already queued work or a
connector can race the decision. Require an admission and dispatch barrier
plus last-effect wiring at every independently privileged actuator,
cancellation acknowledgement, and evidence for any effect that could not
be stopped. Advancing the generation invalidates stale execution leases
and reviews. Cross-store and in-flight semantics, real human authentication,
rollback/reconciliation and hostile external ingress require separate
qualification. No global hold implementation is claimed by this witness.

The brain integration should preserve its existing punch-in/punch-out
procedures through an adapter once the exact contracts are available. Record
enrollment, work ownership, scoped actions, receipts, handoff and contradictions
with stable identities and independently inspectable evidence. Ordinary brain
memory, reports and MCP content must not become control-plane events. Do not
invent an external protocol or use live privileged credentials here.

## Limits and capability review

| Layer | Current limit / control | Consequence and follow-up |
| --- | --- | --- |
| Engine profile | Default 8,000 serialized context bytes, 2,000 output bytes, 512-character history previews, 2,048 serialized tool-result bytes | Trusted hosts may construct a bounded `ProfileLimits` per profile at runtime creation, including an optional per-turn provider deadline. Defaults unchanged; task text, API clients and model events cannot set them. Clipped tool content is labelled and is not a complete result. Prefer paginated handles for large evidence. |
| Runner and model turns | Default Engine run wall budget is 30 seconds; enrollment provides per-tool deadlines; task turn count is capped at 100; engine accepts one tool call per completed model turn | Keep the wall limit and tool timeout separate. Tune at trusted launch, not from model suggestions. Durable per-task total across restarts and independent quota/fairness policy remain open; do not loosen privilege as a workaround. |
| Wire/provider | Optional local transport has independent token/frame/byte caps and network timeout (10s default, max 30s); Engine has a 4,096-event guard | Engine bytes are not model tokens. Do not assume increasing the engine setting changes provider wire budgets. Keep adapter-specific configuration trusted; model selection and wire tuning are deferred. |
| Broker exposure | Confined read/search tools exist; the generated rehearsal enrolls local patches and pinned tests plus signed publication. Many Git, process, package, browser and connector paths remain operator-only or separately scoped. | Do not count operator surface as model-facing. For each additional capability, define trusted enrollment, confinement, scoped authority and a real broker-driven test. General effects and hostile dependencies need real isolation beyond this fixture. |

Security work includes defensive testing for untrusted content/agents,
identity, state and memory integrity, isolation and cross-workspace access.
An independent Vault acceptance is still a release requirement. There is
one integrated release, not a phase or a reduced-scope product.
