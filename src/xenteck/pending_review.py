"""Inspect a private existing workspace's pending approval rows without granting authority."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import time

from .execution_receipt import _private_dir
from .postgres_readonly import bound_local_postgres
from .workspace import Workspace

_TASK = re.compile(r"[a-f0-9]{32}", re.ASCII)
_EPOCH_END = 253402300800  # Year 10000 (exclusive).
_MAX = 50
_SQL = """
WITH picked AS (
    SELECT id,created FROM {schema}task
    WHERE workspace=? AND state='WAITING_APPROVAL' AND (?='' OR id=?)
    ORDER BY created,id LIMIT ?
)
SELECT p.id,p.created,
       COUNT(a.task_id) AS rows_seen,
       COUNT(CASE WHEN a.decision IS NULL AND a.consumed=0
                  AND a.expires>? AND a.expires<? THEN 1 END) AS live,
       COUNT(CASE WHEN a.decision IS NULL AND a.consumed=0
                  AND a.expires>=0 AND a.expires<=? THEN 1 END) AS expired,
       COUNT(CASE WHEN a.decision IN ('allow','deny') AND a.consumed=0
                  AND a.expires>=0 AND a.expires<? THEN 1 END) AS decided,
       COUNT(CASE WHEN a.decision='allow' AND a.consumed=1
                  AND a.expires>=0 AND a.expires<? THEN 1 END) AS consumed,
       CASE WHEN EXISTS (SELECT 1 FROM {schema}job j WHERE j.task_id=p.id
                         AND j.state='RUNNING' AND j.lease_until>? AND j.lease_until<?)
            THEN 1 ELSE 0 END AS active_worker
FROM picked p LEFT JOIN {schema}approval a ON a.task_id=p.id
GROUP BY p.id,p.created
ORDER BY p.created,p.id
"""


_QUERY = _SQL.format(schema="")
_POSTGRES = _SQL.format(schema="xenteck_runtime.")


def _snapshot(db, workspace, task, limit, now, *, query=_QUERY):
    return db.execute(query, (workspace, task, task, limit + 1, now, _EPOCH_END, now,
                               _EPOCH_END, _EPOCH_END, now, _EPOCH_END)).fetchall()


def _private_file(path):
    meta = path.lstat()
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.geteuid()
            or meta.st_mode & 0o077 or path.resolve(strict=True) != path):
        raise ValueError("select an existing private operator-owned SQLite store")
    return (meta.st_dev, meta.st_ino)


def _sqlite(path, root, workspace, task, limit, now):
    path = Path(path).absolute()
    _private_dir(path.parent)
    if path.is_relative_to(root):
        raise ValueError("select a private SQLite store outside the workspace")
    identity = _private_file(path)
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            _private_file(path.with_name(path.name + suffix))
        except FileNotFoundError:
            pass
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            rows = _snapshot(db, workspace, task, limit, now)
        if _private_file(path) != identity:
            raise ValueError("selected SQLite store changed during observation")
        return rows
    except (OSError, sqlite3.Error):
        raise ValueError("cannot read the existing private SQLite review store") from None


def _pending_postgres(open_bound, workspace, task, limit, now):
    with open_bound() as db:
        return _snapshot(db, workspace, task, limit, now, query=_POSTGRES)


def _entry(row):
    key, created = row["id"], row["created"]
    if (not isinstance(key, str) or not _TASK.fullmatch(key)
            or type(created) not in (int, float) or not 0 <= created < _EPOCH_END):
        raise ValueError("stored review metadata is invalid")
    counts = {key: row[key] for key in ("live", "expired", "decided", "consumed")}
    invalid = row["rows_seen"] - sum(counts.values())
    worker = row["active_worker"] == 1
    if invalid:
        state = "invalid_approval_metadata"
    elif counts["live"] > 1:
        state = "ambiguous_live_rows"
    elif counts["live"] == 1:
        state = "worker_active" if worker else "one_live_pending_row"
    elif counts["expired"]:
        state = "no_live_row_expired"
    elif counts["decided"] or counts["consumed"]:
        state = "no_live_row_previous_decision"
    else:
        state = "no_approval_row"
    return {"task_id": key, "state": state, "rows": counts | {"unclassified": invalid},
            "worker_claim_observed": worker}


def _workspace_identity(workspace):
    try:
        root = Path(workspace).absolute()
        if root.resolve(strict=True) != root:
            raise ValueError()
        current = Workspace(root)
        return root, current.identity()
    except (OSError, ValueError, RuntimeError):
        raise ValueError("select an existing real workspace without links") from None


def _report(root, binding, read, task, limit, clock):
    if (type(limit) is not int or not 1 <= limit <= _MAX or not isinstance(task, str)
            or (task and not _TASK.fullmatch(task))):
        raise ValueError("select a valid task ID and observation limit")
    now = clock()
    if type(now) not in (int, float) or not 0 <= now < _EPOCH_END:
        raise ValueError("invalid review observation time")
    try:
        if _workspace_identity(root)[1] != binding:
            raise ValueError("selected workspace changed")
        rows = read(binding, task, limit, now)
        if _workspace_identity(root)[1] != binding:
            raise ValueError("selected workspace changed during observation")
    except (OSError, RuntimeError):
        raise ValueError("cannot verify the existing private review store and workspace") from None
    return {"mode": "pending_review_observation", "authorizes": False, "observed_at": now,
            "more_waiting_tasks": len(rows) > limit, "items": [_entry(row) for row in rows[:limit]]}


def bound_postgres_observer(workspace, dsn):
    """Pin an existing workspace and local socket; never connect until asked."""
    root, binding = _workspace_identity(workspace)
    open_bound = bound_local_postgres(dsn, root)

    def read(scope, task, limit, now):
        return _pending_postgres(open_bound, scope, task, limit, now)

    return lambda task, limit=20, clock=time: _report(root, binding, read, task, limit, clock)


def observe(workspace, *, db_path=None, postgres_dsn=None, task="", limit=20, clock=time):
    if db_path is not None and postgres_dsn is not None:
        raise ValueError("select exactly one existing review store")
    if db_path is None:
        dsn = postgres_dsn or os.environ.get("XENTECK_POSTGRES_DSN")
        if not dsn:
            raise ValueError("configure an existing local PostgreSQL Unix-socket store")
        try:
            return bound_postgres_observer(workspace, dsn)(task, limit, clock)
        except OSError:
            raise ValueError("cannot read the existing local PostgreSQL Unix-socket review store") from None
    root, binding = _workspace_identity(workspace)

    def read(scope, selected, maximum, now):
        return _sqlite(db_path, root, scope, selected, maximum, now)

    return _report(root, binding, read, task, limit, clock)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck pending-review", description=__doc__, allow_abbrev=False)
    store = parser.add_mutually_exclusive_group(required=True)
    store.add_argument("--db", help="Existing private SQLite store outside the workspace")
    store.add_argument("--postgres", action="store_true", help="Existing local Unix-socket PostgreSQL store")
    parser.add_argument("--workspace", required=True, help="Exact original local workspace")
    parser.add_argument("--task", default="", help="Optional exact task ID")
    parser.add_argument("--limit", type=int, default=20, help="Maximum tasks to inspect (1 to 50)")
    args = parser.parse_args(argv)
    try:
        report = observe(args.workspace, db_path=args.db, task=args.task, limit=args.limit)
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(report, ensure_ascii=True, allow_nan=False))
    return 0
