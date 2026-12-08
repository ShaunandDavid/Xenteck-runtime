"""Recheck one small, explicitly selected coding-session task list offline."""

import argparse
from contextlib import closing
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import sqlite3
from time import time

from .audit_cli import directory_stamp, file_stamp
from .ledger import TERMINAL, TRANSITIONS
from .local_paths import _path, _root
from .workspace import Workspace

MAX_TASKS = 12
_TASK = re.compile(r"[0-9a-f]{32}", re.ASCII)
_PIN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_STATES = TERMINAL | TRANSITIONS.keys()
_QUEUE = {"PENDING", "RUNNING", "WAITING_OPERATOR", "DONE", "FAILED", "EXHAUSTED"}
_EPOCH_END = 253402300800
_ALLOWED = {
    "task": {"id", "state", "turns", "workspace", "revision"},
    "job": {"id", "task_id", "state", "due", "lease_until", "attempts", "max_attempts"},
}


def _authorize(action, table, column, database, source):
    # No tasks/events views, functions, attachments, writes or implicit
    # dereference of additional columns, even with a malformed local schema.
    if source is None and (action == sqlite3.SQLITE_SELECT or (
            action == sqlite3.SQLITE_READ and database == "main"
            and column in _ALLOWED.get(table, ()))):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _epoch(n):
    return type(n) in (int, float) and 0 <= n < _EPOCH_END


def _bounded_int(n):
    return type(n) is int and 0 <= n <= 2**53 - 1


def _queue(row, now):
    state = row["queue"]
    if state is None:
        if any(row[key] is not None for key in ("job_id", "due", "lease_until", "attempts", "max_attempts")):
            raise ValueError("Invalid stored queue metadata.")
        return None
    attempts, maximum, due, lease = (row[key] for key in ("attempts", "max_attempts", "due", "lease_until"))
    if (not isinstance(row["job_id"], str) or not _TASK.fullmatch(row["job_id"])
            or not isinstance(state, str) or state not in _QUEUE or not _epoch(due)
            or type(attempts) is not int or type(maximum) is not int or not 0 <= attempts <= maximum <= 10
            or maximum == 0 or (not _epoch(lease) if state == "RUNNING" else lease is not None)):
        raise ValueError("Invalid stored queue metadata.")
    timing = None
    if state == "PENDING":
        timing = "due" if due <= now else "scheduled"
    elif state == "RUNNING":
        timing = "within_lease" if lease > now else "lease_elapsed"
    return {"state": state, "timing": timing, "attempts": attempts, "max_attempts": maximum}


def _entry(row, now):
    state = row["state"]
    if (not isinstance(state, str) or state not in _STATES
            or not _bounded_int(row["turns"]) or not _bounded_int(row["revision"])):
        raise ValueError("Invalid stored task metadata.")
    queue = _queue(row, now)
    if state in TERMINAL:
        next_view = "task_result"
    elif queue and queue["state"] == "RUNNING" and queue["timing"] == "within_lease":
        next_view = "worker_status"
    elif state == "WAITING_APPROVAL":
        next_view = "pending_review"
    elif state == "WAITING_CHILD":
        next_view = "workflow_dependencies"
    elif queue and queue["timing"] == "lease_elapsed":
        next_view = "queue_recovery_review"
    elif queue and queue["state"] == "PENDING":
        next_view = "queue_status"
    else:
        next_view = "task_status"
    return {"task_id": row["id"], "state": state, "turns": row["turns"], "queue": queue,
            "next_view": next_view}


def _read(path, scope, selected):
    marks = ",".join("?" for _ in selected)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(_authorize)
        # Legitimate lookups use task PK and job_task_history. Bound VM work
        # independently if a damaged/incompatible store lacks those indexes.
        budget = iter(range(200))
        db.set_progress_handler(lambda: 0 if next(budget, None) is not None else 1, 1000)
        return db.execute(f"""
            SELECT t.id,t.state,t.turns,t.revision,
                   j.id AS job_id,j.state AS queue,j.due,j.lease_until,j.attempts,j.max_attempts
            FROM main.task t LEFT JOIN main.job j ON j.id=(
                SELECT q.id FROM main.job q WHERE q.task_id=t.id
                ORDER BY CASE WHEN q.state IN ('PENDING','RUNNING','WAITING_OPERATOR') THEN 0 ELSE 1 END,
                         q.due DESC,q.id DESC LIMIT 1
            )
            WHERE t.workspace=? AND t.id IN ({marks})
        """, (scope, *selected)).fetchall()


def observe(workspace, db_path, tasks, *, expect=None, clock=time):
    selected = tuple(tasks)
    if (not 1 <= len(selected) <= MAX_TASKS
            or any(not isinstance(key, str) or not _TASK.fullmatch(key) for key in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError("Select one to twelve distinct full task IDs in handoff order.")
    if expect is not None and (not isinstance(expect, str) or not _PIN.fullmatch(expect)):
        raise ValueError("Use the full observation SHA-256 to recheck a handoff.")
    root, path = _path(workspace), _path(db_path)
    if path.is_relative_to(root):
        raise ValueError("Select an existing private SQLite store outside the workspace.")
    now = clock()
    if not _epoch(now):
        raise ValueError("Invalid observation time.")

    def mark():
        parent = directory_stamp(path.parent, private=True)
        store = file_stamp(path)
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                file_stamp(path.with_name(path.name + suffix))
            except FileNotFoundError:
                pass
        return parent, store

    project = Workspace(root)

    def identity():
        with _root(root) as directory:
            return project.identity_for_stat(os.fstat(directory))

    scope = identity()
    binding = mark()
    rows = _read(path, scope, selected)
    if identity() != scope or mark() != binding:
        raise ValueError("Workspace or SQLite store changed during observation.")
    by_id = {row["id"]: row for row in rows}
    if len(rows) != len(selected) or set(by_id) != set(selected):
        raise ValueError("A selected task is unavailable in this workspace and store.")
    observed = [_entry(by_id[key], now) for key in selected]
    # Include private revision and queue timing anchors, not prompts or events.
    # The observation is advisory, and intentionally does not attest to any
    # data outside the selected task projection.
    anchors = [[by_id[key][name] for name in ("revision", "job_id", "due", "lease_until")] for key in selected]
    pin = sha256(json.dumps(["task-handoff/v1", scope, str(path), binding, observed, anchors],
                            separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if expect is not None and not compare_digest(pin, expect):
        raise ValueError("Handoff changed or selection does not match; take a fresh observation.")
    return {"mode": "task_handoff", "observation_sha256": pin, "rechecked": expect is not None,
            "authorizes": False, "items": observed}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck task-handoff", description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--db", required=True, type=Path, help="Existing private SQLite store")
    parser.add_argument("--expect", help="Exact digest from an earlier observation")
    parser.add_argument("tasks", nargs="+", help="One to twelve distinct full task IDs")
    args = parser.parse_args(argv)
    try:
        result = observe(args.workspace, args.db, args.tasks, expect=args.expect)
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "Cannot read the existing private handoff store and workspace.\n")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 0
