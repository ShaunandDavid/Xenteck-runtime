"""Private read-only task history, with workspace-bound keyset cursors."""
from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from contextlib import closing
import hmac
import json
import re
from time import time

from .ledger import TERMINAL, TRANSITIONS
from .model_usage import totals_by_task

STATES = set(TRANSITIONS) | TERMINAL
PAGE_MAX = 50


def _json(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def _epoch(value):
    if type(value) not in (int, float) or not 0 <= value < 253402300800:
        raise ValueError("invalid history timestamp")
    return value


def _seal(data, secret, binding):
    signature = hmac.digest(secret, b"task-history/v1:" + binding + b":" + data, "sha256")
    return urlsafe_b64encode(signature + data).rstrip(b"=").decode()


def _open(cursor, secret, binding):
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", cursor):
            raise ValueError()
        decoded = b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        data = decoded[32:]
        if not hmac.compare_digest(_seal(data, secret, binding), cursor):
            raise ValueError()
        cutoff, last, last_id = json.loads(data)
        if not _epoch(last) <= _epoch(cutoff) or not re.fullmatch("[0-9a-f]{32}", last_id):
            raise ValueError()
        return cutoff, last, last_id
    except (Base64Error, ValueError, TypeError):
        raise ValueError("invalid history cursor for this workspace or filter") from None


def page(ledger, *, workspace, secret, task_prefix="", profile="", state="",
         created_since="", cursor="", limit="20", clock=time):
    # An empty binding is never a fallback to other workspaces.
    if not workspace or not secret:
        raise ValueError("history requires a workspace and operator key")
    if task_prefix and not re.fullmatch(r"[0-9a-f]{4,32}", task_prefix):
        raise ValueError("task ID filter must be 4 to 32 lowercase hexadecimal characters")
    if profile and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", profile):
        raise ValueError("invalid profile filter")
    if state and state not in STATES:
        raise ValueError("invalid task state filter")
    if not re.fullmatch(r"[0-9]{1,2}", limit) or not 1 <= int(limit) <= PAGE_MAX:
        raise ValueError("history page size must be 1 to 50")
    limit = int(limit)
    since = None
    if created_since:
        if not re.fullmatch(r"[0-9]{1,12}", created_since):
            raise ValueError("created_since must be a Unix timestamp in whole seconds")
        since = _epoch(int(created_since))
    binding = _json([workspace, task_prefix, profile, state, since, limit])
    cutoff = _epoch(clock())
    clauses, parameters = ["workspace=?"], [workspace]
    for present, expression, value in (
        (task_prefix, "id LIKE ?", task_prefix + "%"),
        (profile, "profile=?", profile),
        (state, "state=?", state),
        (since is not None, "created>=?", since),
    ):
        if present:
            clauses.append(expression)
            parameters.append(value)
    if cursor:
        cutoff, last, last_id = _open(cursor, secret, binding)
        clauses.append("(created<? OR (created=? AND id<?))")
        parameters.extend((last, last, last_id))
    clauses.append("created<=?")
    parameters.extend((cutoff, limit + 1))
    where = " AND ".join(clauses)
    with closing(ledger.connect()) as db:
        rows = db.execute(f"""
            WITH picked AS (
                SELECT id,state,profile,created,turns FROM task WHERE {where}
                ORDER BY created DESC,id DESC LIMIT ?
            )
            SELECT t.id,t.state,t.profile,t.created,t.turns,
                   j.state AS queue_state, j.attempts AS queue_attempts
            FROM picked t LEFT JOIN job j ON j.id=(
                SELECT id FROM job WHERE task_id=t.id ORDER BY due DESC,id DESC LIMIT 1
            )
            ORDER BY t.created DESC,t.id DESC
            """, parameters).fetchall()
        entries = [dict(row) for row in rows[:limit]]
        # Time and token totals of each task's model calls, or null for a task that made none.
        usage = totals_by_task(db, [entry["id"] for entry in entries])
    for entry in entries:
        entry["usage"] = usage[entry["id"]]
    next_cursor = None
    if len(rows) > limit:
        anchor = entries[-1]
        next_cursor = _seal(_json([cutoff, anchor["created"], anchor["id"]]), secret, binding)
    return {"items": entries, "next": next_cursor}
