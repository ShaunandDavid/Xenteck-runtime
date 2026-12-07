"""Read one exact queue job and bounded tool recovery evidence without replay."""
import argparse
from contextlib import closing
import json
import os
import re
import sqlite3
from time import monotonic, time

from .audit_cli import directory_stamp, file_stamp
from .ledger import TERMINAL, TRANSITIONS
from .local_paths import _path
from .postgres_readonly import bound_local_postgres
from .recurring import _check_state_file

_JOB = re.compile(r"[a-f0-9]{32}", re.ASCII)
_OPERATION = re.compile(r"[a-f0-9]{64}", re.ASCII)
_TASK_STATES = TERMINAL | TRANSITIONS.keys() | {"RETRY_WAIT"}
_QUEUE_STATES = {"PENDING", "RUNNING", "WAITING_OPERATOR", "DONE", "FAILED", "EXHAUSTED"}
_EVENTS = ("tool_started", "tool_result")
_EVENT_LIMIT = 64
_TIME_LIMIT = 253402300800

_SQL = """
WITH selected AS (
    SELECT j.id,j.task_id,j.state AS queue_state,j.attempts,j.max_attempts,
           j.lease_until,j.due,t.state AS task_state
    FROM {schema}job j JOIN {schema}task t ON t.id=j.task_id
    WHERE j.id=? AND t.workspace=?
), tail AS (
    SELECT e.seq,e.kind,e.payload
    FROM selected p JOIN {schema}event e ON e.task_id=p.task_id
    WHERE e.kind IN ('tool_started','tool_result') ORDER BY e.seq DESC LIMIT ?
)
SELECT p.*, e.seq, e.kind, {extract} AS operation
FROM selected p LEFT JOIN tail e ON 1=1
ORDER BY e.seq DESC
"""
_SQLITE = _SQL.format(schema="", extract="CASE WHEN json_valid(e.payload) THEN json_extract(e.payload,'$.operation') END")
_POSTGRES = _SQL.format(schema="xenteck_runtime.",
                        extract="CASE WHEN e.payload IS NOT NULL THEN CAST(e.payload AS jsonb)->>'operation' END")


def _workspace(scope, pin):
    return f"{scope}:{pin[0]}:{pin[1]}"


def _sqlite(path, root, scope, job):
    db_path = _path(path)
    if db_path.is_relative_to(root):
        raise ValueError("queue store must be outside the workspace")
    base = directory_stamp(db_path.parent, private=True)
    file = file_stamp(db_path)

    def check():
        if directory_stamp(db_path.parent, private=True) != base or file_stamp(db_path) != file:
            raise ValueError("selected SQLite queue store changed")
        for suffix in ("-wal", "-shm", "-journal"):
            _check_state_file(db_path.with_name(db_path.name + suffix), sidecar=True)

    check()
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        deadline = monotonic() + 2
        db.set_progress_handler(lambda: int(monotonic() >= deadline), 2_000)
        rows = db.execute(_SQLITE, (job, scope, _EVENT_LIMIT + 1)).fetchall()
    check()
    return rows


def _time_value(value):
    return type(value) in (int, float) and 0 <= value < _TIME_LIMIT


def _queue_metadata(row, now):
    job, task = row["id"], row["task_id"]
    queue_state, task_state = row["queue_state"], row["task_state"]
    attempts, maximum, until, due = row["attempts"], row["max_attempts"], row["lease_until"], row["due"]
    if (not all(isinstance(key, str) and _JOB.fullmatch(key) for key in (job, task))
            or queue_state not in _QUEUE_STATES or task_state not in _TASK_STATES
            or type(attempts) is not int or type(maximum) is not int
            or not 0 <= attempts <= maximum or not 1 <= maximum <= 10 or not _time_value(due)):
        raise ValueError("invalid queue recovery metadata")
    if queue_state == "RUNNING":
        if not _time_value(until):
            lease = "invalid_deadline"
        elif until > now:
            lease = "unexpired"
        else:
            lease = "expired"
    else:
        lease = "not_running" if until is None else "unexpected_deadline"
    return {"job_id": job, "task_id": task, "queue_state": queue_state, "task_state": task_state,
            "lease_observation": lease, "due_observed": due <= now, "attempts": attempts,
            "max_attempts": maximum}


def _tool_evidence(rows):
    wanted = [row for row in rows if row["seq"] is not None]
    truncated = len(wanted) > _EVENT_LIMIT
    considered = wanted[:_EVENT_LIMIT]
    active = set()
    bad = False
    previous = 0
    for row in reversed(considered):
        seq, event, operation = row["seq"], row["kind"], row["operation"]
        if (type(seq) is not int or seq <= previous or event not in _EVENTS
                or not isinstance(operation, str) or not _OPERATION.fullmatch(operation)):
            bad = True
            continue
        previous = seq
        if event == "tool_started":
            if operation in active:
                bad = True
            active.add(operation)
        elif operation in active:
            active.remove(operation)
        elif not truncated:
            bad = True
    if bad:
        status = "inconclusive_event_history"
    elif active:
        status = "unresolved_tool_start_observed"
    elif truncated:
        status = "inconclusive_bounded_history"
    else:
        status = "no_unresolved_tool_start_observed"
    return {"status": status, "examined_events": len(considered), "history_truncated": truncated}


def observe(job, workspace, *, db_path=None, postgres_dsn=None, clock=time):
    if not isinstance(job, str) or not _JOB.fullmatch(job) or (db_path is None) == (postgres_dsn is None):
        raise ValueError("select one exact job ID and existing local review store")
    root = _path(workspace)
    before = directory_stamp(root)
    scope = _workspace(root, before)
    now = clock()
    if not _time_value(now):
        raise ValueError("invalid observation time")
    if db_path is None:
        with bound_local_postgres(postgres_dsn, root)() as db:
            rows = db.execute(_POSTGRES, (job, scope, _EVENT_LIMIT + 1)).fetchall()
    else:
        rows = _sqlite(db_path, root, scope, job)
    if directory_stamp(root) != before:
        raise ValueError("selected workspace changed during recovery observation")
    report = {"mode": "queue_recovery_observation", "authorizes_retry": False, "observed_at": now}
    if not rows:
        return report | {"job": None, "tool_evidence": None}
    if len(rows) > _EVENT_LIMIT + 1:
        raise ValueError("queue recovery observation exceeds its result bounds")
    return report | {"job": _queue_metadata(rows[0], now), "tool_evidence": _tool_evidence(rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck queue-recovery", description=__doc__)
    stores = parser.add_mutually_exclusive_group(required=True)
    stores.add_argument("--db", help="Existing private absolute SQLite path outside the workspace")
    stores.add_argument("--postgres", action="store_true", help="Existing configured PostgreSQL Unix socket")
    parser.add_argument("--workspace", required=True, help="Exact original workspace")
    parser.add_argument("--job", required=True, help="One exact saved queue job ID")
    args = parser.parse_args(argv)
    try:
        result = observe(args.job, args.workspace, db_path=args.db,
                         postgres_dsn=os.environ.get("XENTECK_POSTGRES_DSN", "") if args.postgres else None)
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        parser.exit(2, "Queue recovery unavailable: verify the original workspace, private store and job ID. No work was resumed.\n")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 0
