# Human review for connected channels

Telegram and the MCP brain are intended review surfaces, not approvers. A bot message, note, reaction, agent decision, or link click cannot authorize a tool. The review broker has no enrollments or live connections by default. It is not callable by the task engine or the model.

The optional `approval` extra supplies the local proof-verification module. In the fixture flow:

1. An operator-controlled adapter authenticates a human and supplies a trusted channel and subject. The enrollment authorizes only one workspace and provides a **public** Ed25519 verification key.
2. The broker obtains the currently pending operation from the runtime ledger. It returns the exact proposal and a random challenge bound to task, actor, channel, operation and proposal digest. Only the trusted review surface should show exact arguments; notifications should carry no sensitive argument or password.
3. A separate human-side signer proves an explicit allow or deny. The broker checks the signature, operation, digest, actor and expiry. The proof is short-lived (90 seconds by default), and does not extend the original pending approval's deadline. The runtime holds no private signing key.
4. The single durable ledger accepts only the first valid decision. An allow must be consumed once for that exact tool operation before expiry. The held queue can then resume; a deny or expiry does not execute the operation. Unused challenges are discarded on broker restart, and humans request a new review if needed.

The Telegram and MCP brain tests use synthetic actor adapters and ephemeral signing keys. **No live Telegram or MCP brain adapter, user-presence attestation, trusted review UI, enrollment ceremony, or account recovery flow is installed by this checkpoint.** A real ingress must independently authenticate the transport and enrolled human rather than accepting identity fields from messages. Prefer hardware-backed user verification through a trusted review surface; do not paste passwords, private keys, or reusable approval secrets into chat. Keep connector credentials out of model reach. Do not enable a live integration until its enrollment, revocation, and delivery checks pass.

For a CLI task created with `start --require-live-review`, routine local approval cannot grant approval-gated actions even if the caller copies a channel actor label. Only the signature-verified bridge can grant them. A local operator may still deny or cancel the task. Before enabling that flag for real work, provide a configured trusted human review surface; this repository currently verifies that path only with fixtures. This flag does not grant any new tool permission or turn previously permitted read operations into write authority.

## Private fixture reminders

`FixtureReviewNotices` can prepare a reminder for one exact pending
operation and deliver it to a `FixtureReviewInbox` for the synthetic
Telegram or MCP-brain recipient. This is an explicitly invoked Python
fixture, not a bot, an agent tool or a network adapter. Preparation reads
only the matched task revision and approval deadline; delivery reads
them again and rejects expired, changed or crossed preparations.

The inbox shows a fixed plain-text prompt to open the trusted review
surface independently. No task ID, operation digest, command, proposal,
nonce, proof, route, or action link is included. Delivery creates no
challenge and does not change the task or approval. The task still
requires the existing independent signed allow where live review is
required. Use the [local human-review tests](../tests/test_human_review.py)
to run the full synthetic flow.

The in-memory implementation suppresses duplicates within the instance
only. For restart and race tests, the opt-in
`DurableFixtureReviewNotices` uses one private SQLite or PostgreSQL ledger for both an
outbox pin and a synthetic receipt. Trusted fixture code explicitly
calls `enqueue(task, operation)`, then `deliver(task, operation)` for
the same enrolled workspace and channel. There is no polling, fan-out,
or auto-delivery. A new process can reopen the original fixture and
deliver the same pin. The SQLite write lock or PostgreSQL ledger transaction lock serializes
the final revision/deadline check and receipt update against both competing
deliveries and task/approval changes. Stale or ambiguous selections are
refused, and retry after a failed transaction keeps the original pin.

The fixture retains at most 32 records per enrolled workspace/channel
with no automatic deletion or re-pinning. The private ledger holds
correlation metadata. `messages()` returns only fixed-text synthetic
history, not current pending state or proof that a person was notified.
The PostgreSQL path uses the same closed enrollment and exact pending
operation checks. Its additive v8 migration creates only the fixture
outbox and does not rewrite tasks, approvals or decisions. Neither path
is wired to CLI, MCP, task dispatch, or Telegram. A synthetic receipt
does not imply exactly-once network delivery or live identity. Production storage, retention, enrollment, retry and
delivery remain separate work.

### Find pending tasks without opening their proposal

The local `pending-review` command checks one workspace and an existing
private SQLite or Unix-socket PostgreSQL store. It reports at most 50
oldest-first recorded waiting tasks, and marks truncation. The exact
task filter does not reveal whether a missing task exists elsewhere.
The result exposes only task ID, row-count categories and an observed
worker lease flag. A live row is not a fresh proposal or signed grant:
select and review the exact operation again through the trusted path.

For an existing private SQLite or local Unix-socket PostgreSQL store,
the cockpit's `--show-pending-review` option adds a read-only
**Pending review** tab. Inspect is deliberate and workspace-bound,
with an optional exact task ID. Opening the tab or pressing F5 does
not query pending approvals, and selecting another task, leaving the
tab or refreshing clears the prior result. This does not change the
separate existing Review flow.

For PostgreSQL, use `--postgres --show-pending-review` and the
existing local `XENTECK_POSTGRES_DSN` configuration. The panel pins
the socket and workspace at initialization; the query starts only
when requested. It uses the same server-enforced read-only transaction
policy as workflow input review, schema-qualifies its narrow query,
and refuses a different or missing socket. It does not show the DSN,
load an approval proof, send a reminder, connect over TCP or create
a new store. This is not live Telegram or MCP brain delivery.

## Rehearse one Telegram-style reminder on loopback

This is a separate transport fixture, not an extension of the approval
ledger or a live bot. It takes the idea of a fixed text message sent to a
chat from the [Telegram Bot API sendMessage reference](https://core.telegram.org/bots/api#sendmessage).
The local path, synthetic recipient, instance header, and reply are
deliberately not compatible with a production bot account.

Start the fixture in a trusted checkout. It binds IPv4 loopback and
prints its ephemeral origin and synthetic instance ID:

```sh
PYTHONPATH=src uv run --locked --extra search python -m scripts.telegram_fixture_service --port 0
```

From a second terminal, paste the printed origin and instance ID into
the corresponding variables. Preview without sending, then use exactly
the printed `request_sha256` if you want to exercise the local request:

```sh
uv run --locked --extra search xenteck telegram-fixture preview --origin "$origin" --instance "$instance"
uv run --locked --extra search xenteck telegram-fixture send --origin "$origin" --instance "$instance" --expect "$reviewed_sha"
```

The service accepts one exact anonymous POST per process; concurrent
or repeated requests have no second effect. The client reports only a
correlated synthetic acknowledgement, never a live delivery receipt.
Start the fixture with `--drop-reply` to rehearse the case where a send
was recorded but the acknowledgement was lost. The client reports it
as unconfirmed and does not retry or assume nothing happened.

There are no bot tokens, custom text or recipients, channel credentials,
task references, approval links, callbacks, redirects, or ledger
connections. A synthetic acknowledgement never authorizes an action.

## Rehearse the reminder and a separate signed decision

From the trusted checkout, run the composition fixture with the optional
approval and search extras:

```sh
PYTHONPATH=src uv run --locked --extra approval --extra search \
  python -m scripts.telegram_review_rehearsal --scenario allow
```

Use **deny** to verify there is no file effect, or **lost-ack** to
exercise an accepted reminder whose reply is missing. The fixture
starts a loopback-only recipient and creates its own disposable workspace
and SQLite ledger. The reminder remains fixed text and changes no
approval, task, or file. In all three cases an independent process
generates an ephemeral Ed25519 key and signs one exact synthetic
proposal challenge; its private key never leaves that process.
The broker rejects a bad signature and replay. A fresh engine over
the same SQLite ledger observes exactly one allowed file effect or
none for a deny. A lost acknowledgement remains unconfirmed and is
never retried or required to make a separate review decision.

This is a synthetic end-to-end exercise, not a live Telegram bot, external
human authentication, a reusable signing service, or production Vault.
Only closed outcome fields are printed; no identities, keys, proposals,
task IDs, or operator-selected workspaces are accepted or exposed.
