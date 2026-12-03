# Provider profiles and qualification

Ship the runtime capabilities before asking the operator to choose a model. The runtime consumes named profiles, not a global vendor. A profile is a bounded JSON descriptor and does not load arbitrary code. Scripted profiles are enabled for deterministic development. The optional Ollama adapter requires an explicit operator-selected already installed model label and an explicit opt-in flag; it calls only a local loopback server and does not pull weights.

The fixture drives one passing and one misleading candidate through the exact same task. It judges the changed file and observed tool results, not the candidate's summary:

```bash
uv run --locked python -m xenteck.qualification \
  --profiles examples/fixture-profiles.json --cases examples/qualification-cases.json \
  --profile fixture-pass --profile fixture-fail
```

Each trial uses a fresh workspace and ledger. Commands record pass/fail, named reasons, tool successes, denials and errors, turns and wall-clock time. Token usage and cost are unknown for the current harness and returned as null, not zero. In the disposable benchmark, only an exact fixture-declared file write may be authorized automatically; no network, shell or other mutations are auto-approved. Ordinary tasks still require operator approval.

The bundled suite is a minimal verification fixture, not a representative performance ranking. The full case matrix, realistic coding acceptance, real-model inference and performance validation remain release criteria.
