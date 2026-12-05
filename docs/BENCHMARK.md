# Coding maintenance qualification

Run the bundled controls without a model or network service:

```bash
uv run --locked python -m xenteck.benchmark > coding-benchmark.json
```

The versioned suite has 20 small maintenance cases: Python logic and call interfaces, JSON/YAML/TOML/CSV settings, a SQL sorting change, and tests/docs maintenance. It measures exact requested edits, not project-scale reasoning. The scoring oracle checks actual output bytes, preservation of unrelated files, the required source read, and absence of rejected or failed tools. Explicitly scoped, exact matching writes or stale-safe patches are authorized only in a fresh disposable workspace. Candidate code, tests and SQL are not executed. Equivalent rewrites with different bytes can fail this format; use separate behavioral/sandbox evaluations for changes with more than one acceptable solution.

Every run includes three deliberately simulated controls:

- **Oracle-seeded** reads and applies the known answer. Its score checks the harness, **not** a model's ability to solve the task.
- **Claim-only** reads the source and says it finished without editing.
- **Wrong edit** proposes a changed file that does not match the oracle and must be denied.

The report includes immutable suite/case identifiers, pass counts by category, failure reasons, and measured wall-clock trial p50/p95. Timings include setup, scoring, and the local tool loop; they are not tokens per second or pure inference time. Unmeasured model metrics are null. CI uploads the fixture JSON as `fixture-coding-benchmark`.

When the operator is ready, add both `--allow-local-model` and `--local-model YOUR_ALREADY_INSTALLED_LABEL` to compare one model running on literal loopback under exactly the same workload. That opt-in is never used by CI; it does not select or download a model. The bundled controls are not the complete release evaluation or a comparison to commercial coding agents. The standalone behavioral, policy, memory/recovery and integrated live-model gates remain separate.
