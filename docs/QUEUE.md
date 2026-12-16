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

After an abrupt crash, the lease may need to expire before another worker claims the job. If the audit shows a tool started but never recorded a result, the engine fails and requests manual reconciliation. With the hold enrolled, if that call's own tool lease can still be reviewed (still recorded as running, or `unverified`), the task waits instead (2026-12-16): the job is left waiting for the operator and is not claimed again; `status TASK_ID` shows `awaiting_review` with the lease to review. After the signed human review, `resume TASK_ID` continues it with the call's outcome recorded as unknown, and the queue then settles the job. Inspect `events TASK_ID` and the original workspace or authorized system to determine the actual effect. Do not edit the ledger to mark it complete or replay an uncertain effect. If independent inspection establishes a safe next action, create a new task with fresh authorization. Exhausted jobs are visible, not silently requeued.

## Inspect an interrupted job before deciding what to do

Use the exact job ID from `jobs`, the original workspace, and the
existing private ledger. This command never starts a worker:

```sh
xenteck queue-recovery --db /private/state.db \
  --workspace /absolute/workspace --job EXACT_JOB_ID
```

Use `--postgres` with the configured local Unix-socket DSN instead of
`--db` for PostgreSQL. The command reads the exact saved job, task state
and up to 64 recent relevant tool lifecycle events in one database
statement. It shows whether a lease was observed unexpired or expired
and whether a recorded start lacks a matching result. It does not print
a lease token, operation ID, event contents, arguments or output.

An expired lease does not mean a side effect failed, and a result row is
not independent proof of that effect. Missing or malformed evidence and
a bounded history are distinguished from a usable observation. A job
absent from this workspace has no visible result. The report never
authorizes a retry. Independently check the original workspace or
authorized system when a side effect could have occurred, then use
a fresh task and authorization if needed. Do not repair the ledger to
make work replay.

## Operator-ticked recurrence (fixture only)

To check that the local worker still processes a schedule across separate invocations, use a private SQLite directory (mode 0700), outside a disposable workspace. These are Unix epoch seconds; the stop is exclusive. For example, on Linux or WSL:

```bash
now=$(date +%s)
uv run --locked xenteck --db "$db" --workspace "$work" \
  recurring create "$now" "$((now + 900))" 60 --approve-fixture
# Copy the returned id into schedule_id.
uv run --locked xenteck --db "$db" --workspace "$work" recurring tick "$schedule_id"
uv run --locked xenteck --db "$db" --workspace "$work" recurring work-once
uv run --locked xenteck --db "$db" --workspace "$work" recurring inspect "$schedule_id"
```

For an explicitly configured local PostgreSQL ledger, first apply the current schema
migrations with `xenteck --postgres migrate` and use `--postgres` instead of the `--db` option in each command. The standard local `XENTECK_POSTGRES_DSN` is read from the
operator environment, never a CLI argument. PostgreSQL uses the existing short
transaction lock; ordinary workers still cannot claim the fixture.

Only the fixed synthetic heartbeat can be scheduled. It has a one-turn simulated provider,
no tools, and no task scopes. The dedicated worker only claims that profile for the same
workspace. Task, queue job, slot and audit event commit together. If several slots pass,
one explicit tick enqueues only the latest due slot. Simultaneous ticks cannot enqueue
the same slot twice. An outstanding job blocks another for that schedule. A lost claim
has one attempt: after its lease expires the dedicated worker marks it exhausted rather
than replaying it; a later tick may enqueue a new slot. Time is based on the local clock.
The schedule does not rewind. Intervals are 60 seconds to one day; a window is at most
30 days.

`pause`, `resume`, and `cancel` take the same schedule ID. Resuming coalesces missed slots
on the next tick. Cancelling a schedule stops future enqueues without retroactively
revoking an already queued task; use the returned task ID and the existing task
cancellation command if needed. Expiry also prevents new enqueues. Keep the database
and sidecars private; do not place them on an agent mount. A schedule never follows a
relocated workspace. This is not a daemon, a general timer service,
or an approval for a recurring tool, model or privileged operation.

## Use one task database with separate workspaces

Use the same private database with a distinct absolute `--workspace` for each
operator or worker invocation. That workspace's task queue, `list`, `status`,
`events`, `resume`, `approve`, and `cancel` stay bound to the original workspace.
A foreign or missing task fails without showing its history or moving it.
Without `--workspace`, these commands address unbound tasks only. To view the
previous database-wide metadata inventory deliberately, use
`xenteck --db "$db" list --all-workspaces` without `--workspace`. It lists IDs,
task state, turn counts and creation times, without prompts, approval details
or authority to act. This is a local operator safeguard, not tenant isolation
for someone who can open the database.

### Reopen an existing task from a named workspace

On Linux/WSL, put profiles in an operator-owned directory that is not inside
the tool workspace. Replace the sample absolute paths and the task ID:

```sh
install -d -m 700 /absolute/operator/profiles
xenteck workspace-profile create --file /absolute/operator/profiles/demo.json \
  --workspace /absolute/disposable/checkout
xenteck --db /absolute/operator/tasks.sqlite \
  --workspace-profile /absolute/operator/profiles/demo.json status TASK_ID
xenteck --db /absolute/operator/tasks.sqlite \
  --workspace-profile /absolute/operator/profiles/demo.json resume TASK_ID
```

The filename is the operator's name for this workspace. The command records its
absolute path and directory identity without copying source or task content; it
never overwrites a profile. Use shell completion for the file path. There is no
default profile, implicit lookup or automatic rebinding. A moved/replaced
directory or symlinked component is refused. Existing task scope and approval
checks still apply. This selector also supports `list`, `events`, `approve` and
`cancel`, but not database-wide inventory, new tasks, workers or Git. The database
is still selected explicitly, and a profile contains no model or credentials.

### Run one approved schedule for a bounded window

After explicitly creating a finite fixture schedule, the operator can let a
foreground process drive it without manual ticks:

```sh
uv run --locked xenteck --db "$db" --workspace "$work" \
  recurring poll "$schedule_id" --run-seconds 45 --poll-seconds 1
```

Use the original workspace and existing local SQLite or migrated PostgreSQL
state. Polling accepts only one existing schedule ID. It uses an explicit
1–300 second run window and a 0.2–30 second check interval. It reports which
slots it enqueued and any exact job outcomes observed; another process may
have enqueued a slot that this one finishes. It stops on pause, cancellation,
expiry, exhaustion of all slots, or the run window. An already claimed
scope-free fixture may settle before the loop exits. After an interruption,
restart the same command rather than creating a duplicate schedule: pending
slots can be picked up, but expired single-attempt leases are not replayed.
Missed intervals still coalesce to the most recent due slot.

Unlike the manual workspace-wide `recurring work-once` command, this poller
checks the selected schedule's persisted job, task and tick provenance
together before claiming. It does not consume another schedule's pending
job, ordinary work, or any tools. No OS service, always-on scheduler, custom
prompt, model configuration or credentials are installed.

A transient SQLite sidecar can disappear between concurrent fixture
clients. The guard rechecks only a private regular sidecar observed
with zero links. If a replacement is present it must pass the same
checks, and persistent instability is refused. The main database
is never treated as a disposable sidecar.

## Recheck a selected coding-session handoff

Use this when returning to the same workspace after a break. Copy full
task IDs from History or `list` and put them in the order you want to
review. This first version reads an existing private local SQLite store
only. It never searches for tasks.

```sh
xenteck task-handoff --workspace /absolute/workspace \
  --db /absolute/private/state.sqlite FIRST_TASK_ID SECOND_TASK_ID
```

The report shows the selected task states, turns, queue state and
timing category, and a suggested next **view**. For example,
`pending_review` points to the separate pending-review observer;
`queue_recovery_review` means a saved lease elapsed and warrants
inspection, not that a worker stopped or any operation failed. A
nonterminal task's active queue record takes precedence over historical
records; otherwise the view displays the most recent record by due time
and ID. No task prompts, output, approval details, job IDs, or paths
appear in the report.

Keep the ordered task IDs and `observation_sha256` privately if you
want to resume from the same observation. Repeat the command in a later
process with `--expect OBSERVATION_SHA256`. If the selection, scoped
workspace or SQLite file, or observed metadata changed, the command
returns no report. Run a fresh observation to review what is current.
An unchanged digest neither confirms private events nor approves
anything. Workers may change the task immediately after the read. The
command does not start workers, resume tasks, or mutate ledger rows.
SQLite can manage its usual WAL sidecars during a read-only connection.
