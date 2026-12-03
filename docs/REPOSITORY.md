# Inspect a trusted Git checkout

From the installed Linux/WSL operator environment, explicitly select a local checkout:

```bash
uv run --locked python -m xenteck.repository --workspace /path/to/checkout tracked
uv run --locked python -m xenteck.repository --workspace /path/to/checkout history
uv run --locked python -m xenteck.repository --workspace /path/to/checkout inspect src/example.py
```

- `tracked` lists indexed paths, excluding protected names such as `.env`, with a 64-path display limit.
- `history` shows the last eight commit IDs and timestamps without reading messages or identities into results.
- `inspect` compares one tracked UTF-8 file across HEAD, index, and the live working copy. It distinguishes staged changes and unstaged content changes. Diffs are bounded previews; an executable-bit-only change is not an unstaged content change. No whole-worktree status or untracked file scan.

Use a dedicated ordinary checkout you control, with a committed HEAD, regular local Git metadata, and no concurrent checkout writers. Do not point it at an untrusted repository, a bare/shared/linked worktree, or a partial clone. Git uses a fixed, inspected read-only command set, a minimal environment, no optional locks, no pager, no credential helpers, and no Git transports. Repository-local config outside a small allowlist is refused. Unexpected objects, non-UTF-8 content and oversized results fail closed.

Neither Git nor its credentials are exposed to models through this interface. It does not commit, switch branches, modify the index, push, or apply a patch. Use the separate workspace approval path for reversible edits. Repository data and output may still include sensitive source: do not publish a diff or expose this path to other principals.
