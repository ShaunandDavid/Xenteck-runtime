"""Operator-ticked SQLite recurrence for one deterministic, scope-free task."""
from contextlib import closing
import math
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from .engine import Engine
from .ledger import Conflict, Ledger
from .models import ModelEvent, ProviderRegistry, ScriptedProvider
from .policy import Broker
from .state import State
from .worker import once

PROFILE = "recurrence-fixture-v1"
PROMPT = "Record the synthetic recurring worker heartbeat."
ANSWER = "Synthetic recurring worker heartbeat recorded."
MIN_INTERVAL = 60
MAX_INTERVAL = 86400
MAX_DURATION = 30 * MAX_INTERVAL
MAX_TIME = 253402300800


def provider():
    return ScriptedProvider({0: (ModelEvent("text", ANSWER), ModelEvent("done"))})


async def verify(row, events):
    return (row["prompt"] == PROMPT and row["scopes"] == "[]"
            and [e["payload"].get("content") for e in events if e["kind"] == "assistant"] == [ANSWER]
            and not any(e["kind"].startswith("tool_") for e in events))


async def work_once(state, workspace):
    engine = Engine(state.ledger, ProviderRegistry({PROFILE: provider()}), Broker([]),
                    verifier=verify, workspace=workspace)
    return await once(state, engine)


def open_private_state(path, workspace_root):
    db = Path(path).absolute()
    if db.resolve() != db or db.is_relative_to(workspace_root.resolve()):
        raise ValueError("recurrence requires a real database path outside the tool workspace")
    parent = db.parent.stat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
            or stat.S_IMODE(parent.st_mode) & 0o077):
        raise ValueError("recurrence database directory must be private and operator-owned")
    for file in (db, *(db.with_name(db.name + suffix) for suffix in ("-wal", "-shm", "-journal"))):
        try:
            meta = file.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.geteuid()
                or stat.S_IMODE(meta.st_mode) & 0o077):
            raise ValueError("recurrence state requires private, non-linked regular files")
    return State(Ledger(db))


class Recurrence:
    def __init__(self, state, workspace):
        if not isinstance(state.ledger, Ledger) or getattr(state.ledger, "dialect", "") == "postgres":
            raise ValueError("recurrence is supported by the local SQLite ledger only")
        if not workspace:
            raise ValueError("recurrence requires an explicit workspace")
        self.state, self.workspace = state, workspace
        self.scope = state.workspace_key(workspace)
        with state.ledger.transaction() as db:
            db.execute("""
            CREATE TABLE IF NOT EXISTS recurring_fixture_v1(
                id TEXT PRIMARY KEY, scope TEXT NOT NULL,
                starts INTEGER NOT NULL, stops INTEGER NOT NULL, interval INTEGER NOT NULL,
                next_due INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'active',
                task_id TEXT REFERENCES task(id), job_id TEXT REFERENCES job(id),
                slot INTEGER
            )
            """)

    def _now(self):
        now = self.state.clock()
        if not 0 <= now < MAX_TIME:
            raise ValueError("invalid scheduler clock")
        return math.floor(now)

    def _row(self, db, key):
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("invalid recurrence ID")
        row = db.execute("SELECT * FROM recurring_fixture_v1 WHERE id=? AND scope=?",
                         (key, self.scope)).fetchone()
        if row is None:
            raise Conflict("recurrence not found in this workspace")
        return row

    @staticmethod
    def _view(row, now):
        record = {key: row[key] for key in ("id", "starts", "stops", "interval", "next_due",
                                           "status", "task_id", "job_id", "slot")}
        if record["status"] != "cancelled" and now >= row["stops"]:
            record["status"] = "expired"
        if record["status"] in ("expired", "cancelled") or row["next_due"] >= row["stops"]:
            record["next_due"] = None
        return {"fixture": PROFILE, **record}

    def add(self, starts, stops, interval, *, approve_fixture=False):
        if approve_fixture is not True:
            raise ValueError("explicit approval of this fixed fixture is required")
        if not all(type(value) is int for value in (starts, stops, interval)):
            raise ValueError("recurrence bounds require integer seconds")
        with self.state.ledger.transaction() as db:
            now = self._now()
            if not (0 <= starts < stops < MAX_TIME and now < stops
                    and stops - starts <= MAX_DURATION and MIN_INTERVAL <= interval <= MAX_INTERVAL):
                raise ValueError("invalid recurrence window or interval")
            key = uuid4().hex
            db.execute("""INSERT INTO recurring_fixture_v1(id,scope,starts,stops,interval,next_due)
                       VALUES(?,?,?,?,?,?)""", (key, self.scope, starts, stops, interval, starts))
            return self._view(self._row(db, key), now)

    def inspect(self, key):
        with closing(self.state.ledger.connect()) as db:
            return self._view(self._row(db, key), self._now())

    def change(self, key, action):
        with self.state.ledger.transaction() as db:
            now = self._now()
            row = self._row(db, key)
            status = self._view(row, now)["status"]
            if (action, status) not in {("pause", "active"), ("resume", "paused"),
                                        ("cancel", "active"), ("cancel", "paused")}:
                raise Conflict("recurrence cannot make that transition")
            target = {"pause": "paused", "resume": "active", "cancel": "cancelled"}[action]
            db.execute("UPDATE recurring_fixture_v1 SET status=? WHERE id=?", (target, key))
            return self._view(self._row(db, key), now)

    def tick(self, key):
        with self.state.ledger.transaction() as db:
            now = self._now()
            row = self._row(db, key)
            view = self._view(row, now)
            if view["status"] != "active":
                return {**view, "outcome": view["status"]}
            if now < row["next_due"]:
                return {**view, "outcome": "not_due"}
            if row["job_id"]:
                previous = db.execute("SELECT state FROM job WHERE id=?", (row["job_id"],)).fetchone()
                if previous is None:
                    raise Conflict("prior recurrence job is missing")
                if previous["state"] not in {"DONE", "FAILED", "EXHAUSTED"}:
                    return {**view, "outcome": "previous_open"}
            # Ignore missed slots; enqueue only the most recent due slot. Never rewind.
            slot = row["starts"] + (now - row["starts"]) // row["interval"] * row["interval"]
            ledger = self.state.ledger
            task = ledger.create_in(db, PROMPT, profile=PROFILE, max_turns=1, scopes=(),
                                    workspace=self.workspace)
            job = self.state.schedule_in(db, task, now, max_attempts=1, workspace=self.workspace)
            ledger._append(db, task, "recurring_fixture_tick", {"schedule": key, "slot": slot, "job": job})
            db.execute("""UPDATE recurring_fixture_v1 SET task_id=?, job_id=?, slot=?, next_due=?
                       WHERE id=?""", (task, job, slot, slot + row["interval"], key))
            return {**self._view(self._row(db, key), now), "outcome": "enqueued"}
