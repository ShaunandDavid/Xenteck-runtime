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

The separate `xenteck.benchmark` covers the 20 coding-maintenance fixtures. PostgreSQL and pgvector have separate integration tests; this qualification command uses SQLite and does not test a live channel, real-device recovery, or third-party account. The separate 20-case defensive policy matrix and real-model evaluation remain release gates. Reported fixture coverage does not grant any scopes or modify project configuration.
