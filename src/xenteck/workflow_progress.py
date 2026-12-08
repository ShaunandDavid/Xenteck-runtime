"""Operator-only metadata snapshot of one existing workflow."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import time

from .workflow import LABEL, NODE_FINAL
from .workspace import Workspace


# A single statement sees graph, prerequisites and node state at one snapshot.
# Lease timestamps and the task's actual state are reduced to booleans in SQL.
SNAPSHOT = """
SELECT w.due,w.max_parallel,w.cancelled,
       n.label,n.status,
       CASE WHEN n.lease_until>? THEN 1 ELSE 0 END AS active,
       CASE WHEN n.lease_until<=? THEN 1 ELSE 0 END AS expired,
       CASE WHEN n.attempts>=3 THEN 1 ELSE 0 END AS exhausted,
       CASE WHEN t.state='WAITING_APPROVAL' THEN 1 ELSE 0 END AS approval_state,
       t.id IS NOT NULL AS has_task,
       e.prerequisite
FROM workflow w LEFT JOIN workflow_node n ON n.workflow_id=w.id
LEFT JOIN task t ON t.id=n.task_id
LEFT JOIN workflow_edge e ON e.workflow_id=w.id AND e.node=n.label
WHERE w.id=? AND w.root=?
ORDER BY n.label,e.prerequisite LIMIT 401
"""
STATES = NODE_FINAL | {"PENDING", "RUNNING", "WAITING"}


def _snapshot(db, key, binding, now):
    return db.execute(SNAPSHOT, (now, now, key, binding)).fetchall()


def _sqlite(path, root, key, binding, now):
    path = Path(path).absolute()
    meta = path.lstat()
    actual = path.resolve(strict=True)
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or actual.is_relative_to(root):
        raise ValueError("select an existing private SQLite file outside the graph root")
    with closing(sqlite3.connect(actual.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        return _snapshot(db, key, binding, now)


def _postgres(key, binding, now, dsn):
    if dsn is None:
        dsn = os.environ.get("XENTECK_POSTGRES_DSN")
    if not dsn:
        raise ValueError("configure an existing local PostgreSQL database")
    try:
        from .postgres import PostgresLedger
        import psycopg
    except ImportError:
        raise ValueError("PostgreSQL support is not installed") from None
    try:
        with closing(PostgresLedger(dsn).connect()) as db, db.connection.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            return _snapshot(db, key, binding, now)
    except (psycopg.Error, ValueError):
        raise ValueError("cannot read the existing local PostgreSQL workflow store") from None


def _reason(node, parents, *, cancelled, delayed, at_capacity):
    status = node["status"]
    if status in NODE_FINAL:
        return "recorded_" + status.lower()
    if cancelled:
        return "workflow_cancelled"
    if status == "WAITING":
        return "waiting_approval_state" if node["approval_state"] else "waiting_for_operator_resume"
    if status == "RUNNING":
        if node["active"]:
            return "active"
        if not node["expired"]:
            return "running_state_unknown"
        if node["exhausted"]:
            return "expired_attempts_exhausted"
    if any(parent["status"] in {"BLOCKED", "FAILED", "CANCELLED"} for parent in parents):
        return "prerequisite_unsuccessful"
    if any(parent["status"] != "COMPLETE" for parent in parents):
        return "waiting_for_prerequisite"
    if delayed:
        return "not_due"
    if at_capacity:
        return "at_capacity"
    return "eligible_on_next_valid_tick"


def progress(key, workspaces, *, db_path=None, postgres_dsn=None, clock=time):
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("provide one exact workflow ID (32 lowercase hexadecimal characters)")
    try:
        root = Path(workspaces).resolve(strict=True)
        binding = Workspace(root / key).identity()
    except (OSError, ValueError, RuntimeError):
        raise ValueError("workflow not found in the selected workspace and store") from None
    now = clock()
    rows = (_postgres(key, binding, now, postgres_dsn) if db_path is None
            else _sqlite(db_path, root, key, binding, now))
    try:
        if not rows or Workspace(root / key).identity() != binding:
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise ValueError("workflow not found in the selected workspace and store") from None
    first = rows[0]
    due, parallel, cancelled = first["due"], first["max_parallel"], first["cancelled"]
    if (len(rows) > 400 or type(due) not in (int, float) or not 0 <= due < 253402300800
            or type(parallel) is not int or not 1 <= parallel <= 4 or cancelled not in (0, 1)):
        raise ValueError("stored workflow metadata is invalid")
    nodes, dependencies = {}, {}
    for row in rows:
        label, parent = row["label"], row["prerequisite"]
        if (not isinstance(label, str) or not re.fullmatch(LABEL, label) or row["status"] not in STATES
                or not row["has_task"]):
            raise ValueError("stored workflow metadata is invalid")
        nodes[label] = row
        requirements = dependencies.setdefault(label, [])
        if parent is not None:
            if not isinstance(parent, str) or parent == label or parent in requirements:
                raise ValueError("stored workflow dependencies are invalid")
            requirements.append(parent)
    if not 1 <= len(nodes) <= 20 or any(set(p) - nodes.keys() for p in dependencies.values()):
        raise ValueError("stored workflow dependencies are invalid")
    remaining = set(nodes)
    while remaining:
        resolved = {label for label in remaining if remaining.isdisjoint(dependencies[label])}
        if not resolved:
            raise ValueError("stored workflow dependencies are invalid")
        remaining -= resolved

    active = sum(node["status"] == "RUNNING" and node["active"] == 1 for node in nodes.values())
    observed = []
    for label, node in nodes.items():
        parents = [{"label": p, "status": nodes[p]["status"]} for p in dependencies[label]]
        observed.append({"label": label, "status": node["status"], "prerequisites": parents,
                         "reason": _reason(node, parents, cancelled=bool(cancelled),
                                           delayed=now < due, at_capacity=active >= parallel)})
    return {"mode": "workflow_progress", "authorizes_execution": False, "observed_at": now,
            "due": due, "max_parallel": parallel, "active_nodes": active,
            "cancelled": bool(cancelled), "nodes": observed}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workflow-progress",
                                     description="Read progress for one bound local workflow without running it")
    parser.add_argument("workflow", metavar="WORKFLOW_ID")
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db", help="Existing private SQLite store")
    backend.add_argument("--postgres", action="store_true", help="Migrated local PostgreSQL store")
    parser.add_argument("--workspaces", required=True, help="Original graph workspace root")
    args = parser.parse_args(argv)
    try:
        result = progress(args.workflow, args.workspaces, db_path=args.db)
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    except (OSError, sqlite3.Error, RuntimeError):
        parser.exit(2, "cannot read the existing SQLite workflow store\n")
    print(json.dumps(result, ensure_ascii=True, allow_nan=False))
    return 0
