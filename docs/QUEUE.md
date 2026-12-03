# Local task queue

Start the worker explicitly in its trusted local operator session. The runtime does not create an operating-system startup service or enable a runner in Compose by default.

```bash
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace \
  start --queue-only --allow-file-write "Prepare an approved local change"
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace \
  schedule TASK_ID DUE_UNIX_SECONDS
uv run --locked xenteck --db /path/to/private/state.sqlite --workspace /path/to/workspace \
  worker-run --poll-seconds 1
```

Use the same database, workspace, and any explicit model or Git configuration you used for the task. Use `--postgres` with the configured local connection instead of `--db` for PostgreSQL. `jobs` lists up to 100 queue records for that workspace without exposing claimant tokens. `worker-once` performs one eligible claim with the same rules. The worker prints a ready record after setup and job outcomes as JSON lines. It claims one at a time, at its configured poll interval, for only its own workspace and compatible task profile/tools. Duplicate active jobs for a single task are rejected.

A parked job does not repeatedly call the provider while approval is pending. The exact stored decision (or expiry) makes the job eligible on a later poll. The engine still checks the operation identity and consumes a grant only once. Stop the loop with SIGINT or SIGTERM; it stops taking new jobs and lets the current bounded run settle. Multiple local operators or workers still share the same lease and task lock.

After an abrupt crash, the lease may need to expire before another worker claims the job. If the audit shows a tool started but never recorded a result, the engine fails and requests manual reconciliation. Inspect `events TASK_ID` and the original workspace or authorized system to determine the actual effect. Do not edit the ledger to mark it complete or replay an uncertain effect. If independent inspection establishes a safe next action, create a new task with fresh authorization. Exhausted jobs are visible, not silently requeued.
