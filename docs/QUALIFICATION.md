# Run the bundled qualification

```sh
uv run --locked python -m xenteck.runtime_checks > runtime-qualification.json
```

The command exercises the real workspace tools, task ledger, approval, SQLite backup, worker and reference context against temporary synthetic projects. It never needs a model download, paid service, account, or your project files. CI publishes the JSON as the `fixture-runtime-qualification` artifact. The command exits nonzero if any reference trial misses its oracle or if a wrong control passes.

| Matrix | Cases | What the oracle checks |
| --- | ---: | --- |
| Workspace tools | 20 | Exact outputs for listing, reads, search, grep and diff; actual final bytes; exact queued arguments and execution count; approval-gated changes and declined, stale or ambiguous edits. |
| Memory and recovery | 10 | Actual provider input and persisted audit provenance, exact scope and workspace, no legacy fallback, expiry, deletion, excerpt selection, ranked limit, approval resume and an independently restored queued job. |

Every case runs twice: a known-correct fixture and a deliberately incorrect one. For workspace tools the wrong script claims completion without invoking a tool; for memory it omits authorization, uses the wrong scope or workspace where relevant, inserts a conflicting active record, fails to remove a stale note, or deletes the restored reference. An extra regression test checks that an executed tool returning the wrong value is also rejected. Passing means the runtime produced the expected observable effects, not that a model solved the cases. Each machine's local timing includes fixture setup and scoring, so it is not an inference speed metric.

The separate `xenteck.benchmark` covers the 20 coding-maintenance fixtures. PostgreSQL and pgvector have separate integration tests; this qualification command uses SQLite and does not test a live channel, real-device recovery, or third-party account. Real-model evaluation remains a release gate. Reported fixture coverage does not grant any scopes or modify project configuration.

## Defensive permission and approval checks

```sh
uv run --locked python -m xenteck.policy_checks > policy-qualification.json
```

This separate 20-case SQLite matrix covers unavailable or ungranted operations, input validation, exact and expiring approvals, task isolation, duplicate decisions and replay, cancellation, refusal of ordinary approval for signed-review tasks, and recovery when an operation was recorded as started but its effect is uncertain. It uses a new workspace and ledger per trial. It compares audit events, decisions, result counts and actual file bytes, including a fixture file that must stay unchanged.

For each case, a counterfactual run gives a benign write a legitimate operator approval and checks that the original oracle catches the resulting difference. This does not bypass any check: it uses the normal approved path in a separate fixture. CI publishes the fixture-only report as `fixture-policy-qualification`; it contains structured check outcomes and timings, not workspace contents or secrets. It is not a production security assessment, an independent Vault verification, a live identity test, or a model evaluation.

## Review saved evidence without running checks

Keep `runtime-qualification.json`, `policy-qualification.json`, and
`host-preflight.json` in the same existing private directory. The host
report is the JSON output of `xenteck host-preflight`. Supply independent
SHA-256 pins for each exact report:

```sh
xenteck release-evidence --directory /absolute/private/evidence \
  --runtime-sha256 RUNTIME_PIN --policy-sha256 POLICY_PIN --host-sha256 HOST_PIN
```

The offline command checks fixed case coverage, positive and negative
oracles, summary arithmetic, and host-prerequisite consistency. Exit 0
means the supplied fixture outcomes and host checks pass; 4 means a
verified report records a blocker. Refused evidence exits 2, stale
evidence 3. Even exit 0 doesn't establish that the reports came from
one run or host, attest who produced them, or authorize a release.
Windows and physical-device acceptance, independent production Vault and
release verification remain outside this evidence.
