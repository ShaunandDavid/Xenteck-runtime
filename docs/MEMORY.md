# Scoped reference memory

Reference notes are private operator data. Every note is selected by **both** workspace identity and exact scope. Use the same `--workspace` on all commands for one project. Workspaces that happen to use the same scope name remain separate.

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace remember machining manual "spindle fixture note"
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace memory-list machining
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace recall machining spindle
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace forget machining NOTE_ID
```

- `remember --ttl-seconds SECONDS` sets an optional expiry. Expired notes are hidden from inventory, recall and export. `forget` deletes exactly one note by ID and is safe to retry; it cannot delete a note from a different scope or workspace. Deleting a note also removes its optional stored vector.
- `memory-list` shows the source label, ID and timestamps without the note body. Use `--limit` (1–100) and the returned `next` value as `--after` for the next page. Finish without a cursor when `next` is null. This is a live view, not a snapshot across pages.
- Notes written without a workspace, including legacy rows retained by migrations, are in a separate unbound namespace. To inventory or export only those notes, use `--unbound` on the command instead of `--workspace`. A workspace-bound task never falls back to this namespace. Old notes are not guessed or moved into workspaces; review and re-add individual legacy notes explicitly if needed.

## Private export

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace memory-export machining /path/to/private-exports/machining.json
```

This writes a versioned JSON snapshot of the active notes' exact text and source labels for one workspace and scope. It omits internal workspace identifiers and embeddings. The command returns only a count and SHA-256 checksum; no note bodies go to standard output. It refuses a scope above 100 active notes or a file above 4 MiB rather than silently truncating the export. Use a **new** path outside all tool workspaces in an existing directory you own and others cannot write. The file is mode 0600, not encrypted. No API, MCP, browser export or import is enabled.

## Grant context to a task

A task receives **no** memory by default. When you want a new CLI task to use one scope from the same workspace, choose it explicitly:

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite \
  --workspace /path/to/workspace start --memory-scope machining "Inspect relevant spindle references"
```

PostgreSQL uses `--postgres` instead of `--db` and the existing local connection environment. Run `xenteck --postgres migrate` before starting workers on a database from the previous version. The task's explicit scope is persisted, is not inferred from a prompt, and does not transfer to other tasks. The API does not currently let callers grant a memory scope. A model has no memory-write or scope-changing tool.

A lexical match from up to six task terms can select up to four source-linked excerpts from the granted namespace. Notes are untrusted data and cannot authorize actions. The original prompt and recent tool exchanges take priority. The context budget uses serialized UTF-8 bytes, not claimed model token counts. Notes are looked up again for later turns and resume. Deleting or expiring a note prevents future retrieval; existing exports, backups, generated answers, logs and tool arguments are not retroactively redacted. The recall event records note IDs and turn, not excerpts. Do not expose sensitive notes to unauthorized providers or commit a database, export or backup.

## Bounded conversation history on resume

The runtime preserves the original task and any pinned guidance, then keeps the
most recent complete exchanges that fit the model-view byte budget. It reports
the number of older turns left out. Long tool output is shown as a labeled
preview inside a valid JSON result object. Detached or mismatched tool results
are rejected rather than pasted into another exchange. Tool operation IDs are
not supplied as context. Memory excerpts use leftover space only.

On restart this view is rebuilt deterministically from the same durable events.
It never rewrites those events, summarizes their semantics with another model,
or decides whether a tool is approved. An exact review and its consumption
remain part of the separate durable execution path.

An SDK runner may [tighten a single profile's message byte ceiling](CONTRACTS.md#configure-provider-context-ceilings)
without changing memory scopes. Memory excerpts still use only spare
space after the task prompt and retained exchanges. The configured
ceiling is not serialized into memory or the task ledger.
