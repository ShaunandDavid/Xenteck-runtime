# Scoped reference memory

Reference notes are private operator data. Use the existing CLI to add, inspect, and delete notes by scope:

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite remember machining manual "spindle fixture note"
uv run --locked xenteck --db /path/to/private/state.sqlite recall machining spindle
uv run --locked xenteck --db /path/to/private/state.sqlite forget machining NOTE_ID
```

A task receives **no** memory by default. When you want a new CLI task to use one scope, choose it explicitly:

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite \
  --workspace /path/to/workspace start --memory-scope machining "Inspect relevant spindle references"
```

PostgreSQL uses `--postgres` in place of `--db` and the existing local connection environment. The selected scope is persisted on this task, is not inferred from a prompt, and does not transfer to other tasks. The API does not currently let callers grant a memory scope. A model has no memory-write or scope-changing tool.

A lexical match from up to six task terms can select up to four source-linked excerpts from that scope only. Notes are labelled untrusted data and cannot authorize actions. The original prompt and recent tool exchanges take priority; the excerpts are omitted if they do not fit. The context budget uses serialized UTF-8 bytes, not claimed model token counts. Notes are looked up again for later turns and resume: deleting or expiring a note prevents it from being fetched again. The recall event records note IDs and turn, not excerpts; previously generated answers or tool arguments may still include content the model repeated. Do not grant a scope containing secrets to a model, and protect the task database and backups.
