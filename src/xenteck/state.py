"""Durable scoped memory, a leased queue and an offline SQLite backup."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from time import time
from uuid import uuid4

from .ledger import Conflict

MAX_MEMORY = 16_384


class State:
    def __init__(self, ledger, clock=time):
        self.ledger, self.clock = ledger, clock
        if getattr(ledger, "dialect", "") == "postgres":
            return  # PostgreSQL schema is installed by versioned migrations.
        with closing(ledger.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS memory(
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, source TEXT NOT NULL,
                content TEXT NOT NULL, created REAL NOT NULL, expires REAL);
            CREATE INDEX IF NOT EXISTS memory_scope ON memory(scope, created);
            CREATE TABLE IF NOT EXISTS job(
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id), due REAL NOT NULL,
                lease TEXT, lease_until REAL, attempts INT NOT NULL DEFAULT 0,
                max_attempts INT NOT NULL, state TEXT NOT NULL DEFAULT 'PENDING');
            CREATE INDEX IF NOT EXISTS due_job ON job(state, due);
            """)

    @staticmethod
    def validate_scope(scope):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", scope):
            raise ValueError("invalid scope")

    def remember(self, scope, source, content, ttl=None):
        self.validate_scope(scope)
        if not 0 < len(content.encode()) <= MAX_MEMORY or not 0 < len(source) <= 500:
            raise ValueError("invalid memory content or source")
        if ttl is not None and not 0 < ttl <= 365 * 86400:
            raise ValueError("invalid memory TTL")
        now, key = self.clock(), uuid4().hex
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO memory VALUES(?,?,?,?,?,?)",
                       (key, scope, source, content, now, now + ttl if ttl else None))
        return key

    def search(self, scope, term="", limit=50):
        self.validate_scope(scope)
        if len(term) > 256 or not 1 <= limit <= 200:
            raise ValueError("invalid search bounds")
        with closing(self.ledger.connect()) as db:
            return [dict(row) for row in db.execute(
                """SELECT * FROM memory WHERE scope=? AND (expires IS NULL OR expires>?)
                     AND instr(lower(content), lower(?))>0 ORDER BY created DESC, id LIMIT ?""",
                (scope, self.clock(), term, limit))]

    def forget(self, scope, key):
        self.validate_scope(scope)
        with self.ledger.transaction() as db:
            return db.execute("DELETE FROM memory WHERE scope=? AND id=?", (scope, key)).rowcount == 1

    def schedule(self, task_id, due, max_attempts=3):
        if not isinstance(due, (int, float)) or not 0 <= due < 253402300800 or not 1 <= max_attempts <= 10:
            raise ValueError("invalid scheduling limits")
        key = uuid4().hex
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO job(id,task_id,due,max_attempts) VALUES(?,?,?,?)", (key, task_id, due, max_attempts))
        return key

    def claim(self, lease_seconds=60):
        if not 1 <= lease_seconds <= 3600:
            raise ValueError("invalid lease duration")
        now, token = self.clock(), uuid4().hex
        with self.ledger.transaction() as db:
            db.execute("""UPDATE job SET state='EXHAUSTED', lease=NULL, lease_until=NULL
                           WHERE state='RUNNING' AND lease_until<=? AND attempts>=max_attempts""", (now,))
            row = db.execute("""UPDATE job SET state='RUNNING', lease=?, lease_until=?, attempts=attempts+1
                 WHERE id=(SELECT id FROM job WHERE due<=? AND attempts<max_attempts
                 AND (state='PENDING' OR (state='RUNNING' AND lease_until<=?)) ORDER BY due,id LIMIT 1)
                 RETURNING *""", (token, now + lease_seconds, now, now)).fetchone()
            return dict(row) if row else None

    def finish(self, key, lease, outcome="DONE"):
        if outcome not in {"DONE", "FAILED", "WAITING_OPERATOR"}:
            raise ValueError("invalid job outcome")
        with self.ledger.transaction() as db:
            if db.execute("""UPDATE job SET state=?, lease=NULL, lease_until=NULL
                         WHERE id=? AND state='RUNNING' AND lease=? AND lease_until>?""",
                          (outcome, key, lease, self.clock())).rowcount != 1:
                raise Conflict("job lease no longer belongs to worker")

    def backup(self, destination):
        if getattr(self.ledger, "dialect", "") == "postgres":
            raise ValueError("use your PostgreSQL-native backup procedure")
        target = Path(destination)
        if target.exists() or target.is_symlink():
            raise ValueError("backup destination must be new")
        target.touch(mode=0o600, exist_ok=False)
        try:
            with closing(self.ledger.connect()) as source, closing(sqlite3.connect(target)) as out:
                source.backup(out)
                if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("backup did not pass integrity check")
        except BaseException:
            target.unlink()
            raise
        return str(target)
