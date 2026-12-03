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

The CLI has an optional agent read scope. Pass `--git-read` before `start` to load the three read-only Git views for a new explicitly bound task. The launch flag is also required when resuming that task or running a queued job. Adding the flag at resume does not grant a previously unscoped task new rights. The API/Compose deployment does not enable Git. An already configured local model is optional and not necessary for the standalone Git viewer.

The read scope does not expose Git credentials, commit, switch branches, modify the index, push, or apply a patch. Use the separate workspace approval path for reversible edits. Repository data and output may include sensitive source, including staged or previously committed content; grant read scope only in a trusted project and do not publish a diff without review.

## Work on a separate task copy

Use an exact commit ID from the source checkout's current HEAD and list the selected files:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example prepare --commit COMMIT_ID src/example.py
```

The destination must not exist, must be outside the source, and must have an existing trusted parent. This copies only selected regular UTF-8 blobs, not the current working copy, Git metadata, executable bits, hooks, or filters. Run the existing task CLI with the returned `workspace` subdirectory and a database **outside** it. A task bound to the copy cannot resume against the source through the task engine. The manifest is outside the model's workspace.

After editing and testing, review the changes without changing the source:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example propose
```

The proposal reports the base commit, before/after hashes, bounded diffs, and a reproducible proposal hash. It refuses changed source HEAD, staged or unstaged content changes to selected source files, altered manifest identities, new or missing task files, and symlinks. Do not run simultaneous external writers during prepare or review. The fingerprint is review evidence, not a credential or permission to act without the operator. This is a content snapshot, not a registered Git worktree.

For a proposal that changes exactly one file, the operator can inspect the complete candidate (the printed preview may be truncated) and explicitly approve its fingerprint:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example apply --approve PROPOSAL_SHA256 src/example.py
```

This writes only the source working copy, with an atomic old-content check. It does not stage, commit, merge, or push. Multiple-file apply, native Git worktrees, and Git mutation remain unavailable through this path. Do not run parallel Git or OS writers during reconciliation.
