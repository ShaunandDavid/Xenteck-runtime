# Local operations

1. Keep the server or CLI under a dedicated OS account and put state in a private directory outside the workspace.
2. Use status/events to inspect pending approvals; allow only the exact displayed write if intended. Do not re-run a potentially started operation without inspecting workspace state.
3. Use `backup` to save a new SQLite backup to a private destination. Stop the operator process, then [inspect and stage the exact copy](DEPLOYMENT.md#inspect-and-stage-a-private-sqlite-checkpoint) separately before attempting restore. Restored tasks remain bound to their original workspace identity; do not try to force-remap an active approval.
4. Use `start --queue-only`, `schedule` with epoch seconds and `worker-once` to exercise the leased queue; no daemon is installed in this checkpoint.
