"""Local recurrence for one deterministic, scope-free task."""
import asyncio
from contextlib import closing, nullcontext
import json
import math
import os
from pathlib import Path
import re
import stat
from time import monotonic
from uuid import uuid4

from .engine import Engine
from .governance import GovernanceHeld, bind_ledger
from .ledger import Conflict, Ledger
from .models import ModelEvent, ProviderRegistry, ScriptedProvider
from .policy import Broker
from .recurrence_schema import RECURRENCE_SCHEMA
from .state import State
from .worker import once, run_claimed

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


def _engine(state, workspace, governance=None):
    return Engine(state.ledger, ProviderRegistry({PROFILE: provider()}), Broker([]),
                  verifier=verify, workspace=workspace, governance=governance)


async def work_once(state, workspace, governance=None):
    return await once(state, _engine(state, workspace, governance))


def _check_state_file(path, *, sidecar=False):
    # SQLite may unlink a WAL/SHM file while another process observes its
    # metadata. A private regular inode with zero links is not a usable
    # path: discard that observation and check the current path again.
    error = "recurrence state requires private, non-linked regular files"
    for _ in range(3 if sidecar else 1):
        try:
            meta = path.lstat()
        except FileNotFoundError:
            return
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or stat.S_IMODE(meta.st_mode) & 0o077):
            raise ValueError(error)
        if meta.st_nlink == 1:
            return
        if not sidecar or meta.st_nlink != 0:
            raise ValueError(error)
    raise ValueError(error)


def open_private_state(path, workspace_root):
    db = Path(path).absolute()
    if db.resolve() != db or db.is_relative_to(workspace_root.resolve()):
        raise ValueError("recurrence requires a real database path outside the tool workspace")
    parent = db.parent.stat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
            or stat.S_IMODE(parent.st_mode) & 0o077):
        raise ValueError("recurrence database directory must be private and operator-owned")
    _check_state_file(db)
    for suffix in ("-wal", "-shm", "-journal"):
        _check_state_file(db.with_name(db.name + suffix), sidecar=True)
    return State(Ledger(db))


def open_postgres_state(dsn):
    from .postgres import PostgresLedger
    if os.environ.get("PGSERVICE") or os.environ.get("PGHOSTADDR"):
        raise ValueError("unset inherited PostgreSQL service and host address settings")
    return State(PostgresLedger(dsn))


class Recurrence:
    def __init__(self, state, workspace, *, governance=None):
        if not isinstance(state.ledger, Ledger) or getattr(state.ledger, "dialect", "") not in {"", "postgres"}:
            raise ValueError("recurrence requires a local SQLite or PostgreSQL ledger")
        if not workspace:
            raise ValueError("recurrence requires an explicit workspace")
        self.state, self.workspace, self.governance = state, workspace, governance
        bind_ledger(state.ledger, governance)
        self.scope = state.workspace_key(workspace)
        if getattr(state.ledger, "dialect", "") != "postgres":
            with state.ledger.transaction() as db:
                db.execute(RECURRENCE_SCHEMA)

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
            db.execute("""INSERT INTO recurring_fixture_v1(id,scope,starts,stops,"interval",next_due)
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

    def _admission(self):
        bind_ledger(self.state.ledger, self.governance)
        return self.governance.admission() if self.governance is not None else nullcontext()

    def tick(self, key):
        with self._admission(), self.state.ledger.transaction() as db:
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

    def claim_selected(self, key, lease_seconds):
        """Claim only the current exact slot while its own schedule is active."""
        if type(lease_seconds) is not int or not 1 <= lease_seconds <= 3600:
            raise ValueError("invalid recurrence job lease")
        with self._admission() as generation, self.state.ledger.transaction() as db:
            now = self._now()
            schedule = self._row(db, key)
            if self._view(schedule, now)["status"] != "active" or not schedule["job_id"]:
                return None
            record = db.execute("""SELECT j.*,t.profile,t.prompt,t.scopes,t.workspace,t.max_turns
                         FROM job j JOIN task t ON t.id=j.task_id WHERE j.id=? AND t.id=?""",
                                (schedule["job_id"], schedule["task_id"])).fetchone()
            if (record is None or record["profile"] != PROFILE or record["prompt"] != PROMPT
                    or record["scopes"] != "[]" or record["workspace"] != self.workspace
                    or record["max_turns"] != 1 or record["max_attempts"] != 1):
                raise Conflict("selected slot no longer matches its fixed recurrence job")
            events = db.execute("""SELECT payload FROM event WHERE task_id=? AND kind='recurring_fixture_tick'
                                   ORDER BY seq LIMIT 2""", (schedule["task_id"],)).fetchall()
            witness = {"schedule": key, "slot": schedule["slot"], "job": schedule["job_id"]}
            if len(events) != 1 or json.loads(events[0]["payload"]) != witness:
                raise Conflict("selected slot no longer matches its recorded recurrence provenance")
            if (record["state"] == "RUNNING" and record["lease_until"] is not None
                    and record["lease_until"] <= now and record["attempts"] == 1):
                db.execute("UPDATE job SET state='EXHAUSTED',lease=NULL,lease_until=NULL WHERE id=?",
                           (record["id"],))
                return None
            if record["state"] != "PENDING" or record["due"] > now or record["attempts"] != 0:
                return None
            row = db.execute("""UPDATE job SET state='RUNNING',lease=?,lease_until=?,attempts=1
                                      WHERE id=? RETURNING *""",
                                   (uuid4().hex, now + lease_seconds, record["id"])).fetchone()
            binding = {"governance_generation": generation} if generation is not None else {}
            return dict(row) | {"slot": schedule["slot"]} | binding

    def settled(self, key):
        """Distinguish no more slots from an unfinished last slot."""
        with closing(self.state.ledger.connect()) as db:
            row = self._row(db, key)
            if row["next_due"] < row["stops"]:
                return False
            if not row["job_id"]:
                return True
            job = db.execute("SELECT state FROM job WHERE id=? AND task_id=?",
                             (row["job_id"], row["task_id"])).fetchone()
            if job is None:
                raise Conflict("selected recurrence job is missing")
            return job["state"] in {"DONE", "FAILED", "EXHAUSTED"}


async def poll_selected(repeat, key, *, run_seconds, interval, checked_workspace=lambda: None):
    if not 1 <= run_seconds <= 300 or not 0.2 <= interval <= 30:
        raise ValueError("polling requires 1–300 run seconds and a 0.2–30 second interval")
    engine = _engine(repeat.state, repeat.workspace, repeat.governance)
    deadline = monotonic() + run_seconds
    worked, enqueued = [], []
    while True:
        checked_workspace()
        try:
            selected = repeat.tick(key)
        except GovernanceHeld:
            reason = 'governance_held'
            break
        if selected["outcome"] == "enqueued":
            enqueued.append(selected["slot"])
        if selected["status"] != "active":
            reason = selected["status"]
            break
        try:
            job = repeat.claim_selected(key, math.ceil(engine.wall_seconds) + 30)
        except GovernanceHeld:
            reason = "governance_held"
            break
        if job:
            result = await run_claimed(repeat.state, engine, job)
            worked.append({"slot": job["slot"], "outcome": result["outcome"]})
            if result["outcome"] == "GOVERNANCE_HELD":
                reason = "governance_held"
                break
        if repeat.settled(key):
            reason = "slots_exhausted"
            break
        remaining = deadline - monotonic()
        if remaining <= 0:
            reason = "run_window"
            break
        await asyncio.sleep(min(interval, remaining))
        if monotonic() >= deadline:
            reason = "run_window"
            break
    return {"fixture": PROFILE, "schedule": key, "enqueued_slots": enqueued,
            "work_results": worked, "stopped": reason}
