# Internal contracts

- `ModelProvider.generate(messages, tools, settings)` yields normalized events. Text may accompany a tool proposal as separate events. Each turn admits at most one tool proposal and requires one final empty `done`. Text and done events cannot carry a call; a tool event cannot carry extra text.
- The complete generation must validate before assistant text or a proposal is committed. The engine snapshots bounded plain JSON arguments when it receives them, independent of any object the provider later reuses. Invalid generations fail without dispatch. The broker still owns per-tool schema checks, scopes and approvals.
- Text and context budgets count UTF-8 bytes, not provider tokens. A tool call's argument snapshot limits strings to 1 MiB in total, JSON values and keys to 4,096, and nesting to eight; numbers must be finite and integers bounded to 64 bits.
- The optional local Ollama adapter rejects duplicate JSON keys, nonfinite numeric literals and malformed message envelopes. Provider thinking is not emitted as text or commands. Deterministic direct and wire fixtures exercise the same engine; no real model is involved.
- Every registered tool has a trusted scope, exact argument schema, risk disposition and timeout. Tool observations are bounded and are treated as data.
- Task state, operation state, policy decision and approval consumption persist before executing irreversible effects. Current storage is SQLite, and the only enabled effect is an explicitly approved local file replacement.
- Local MCP uses official SDK and operator-selected stdio command. Its narrow input schema is not advertised as support for every JSON Schema keyword.

The explicitly enabled local adapter uses one anonymous POST to literal
IPv4 loopback and a fixed route. Its request deadline covers connect through
complete response, not only idle reads. Cancellation or deadline shuts down
the socket even while the standard-library HTTP reader is busy. Fixed-length
and chunked bodies are consumed before provider events are offered to the
engine. This proves client closure, not that a server stopped generating.

## Configure provider context ceilings

SDK integrators can set a byte ceiling for each registered profile:

```python
registry = ProviderRegistry(
    {"short": short_provider, "usual": usual_provider},
    context_bytes={"short": 1300},
)
```

An omitted profile keeps the 8,000-byte default. Overrides must be
integers from 512 through 8,000 bytes for profiles the registry
actually contains. This is trusted runner configuration, not a
prompt parameter, a persistent task field, or a CLI/API toggle.
Supply the same configuration when reopening a worker to reproduce
the same context selection.

The ceiling covers the serialized message view, including optional
memory excerpts, not the tool schema, transport envelope, or a
provider's tokenizer. Compaction preserves the original prompt,
then fits complete recent exchanges as a suffix; an unfit prompt
fails before sending to the provider. Scopes, approvals and the
durable ledger stay outside this setting. The local wire adapter
keeps its separate fixed token options.
