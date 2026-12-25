"""Durable scoped memory, a leased queue and an offline SQLite backup."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
from time import time
from uuid import uuid4

from .ledger import Conflict

MAX_MEMORY = 16_384
MAX_EXPORT_NOTES = 100
JOB_HISTORY_INDEX = """CREATE INDEX IF NOT EXISTS job_task_history
                       ON job(task_id, due DESC, id DESC)"""
MEMORY_NAMESPACE_SQL = '''CREATE INDEX IF NOT EXISTS memory_workspace_scope
                         ON memory(workspace,scope,created DESC,id)'''


class State:
    def __init__(self, ledger, clock=time):
        self.ledger, self.clock = ledger, clock
        if getattr(ledger, "dialect", "") == "postgres":
            return  # PostgreSQL schema is installed by versioned migrations.
        with closing(ledger.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS memory(
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, source TEXT NOT NULL,
                content TEXT NOT NULL, created REAL NOT NULL, expires REAL,
                workspace TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS job(
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id), due REAL NOT NULL,
                lease TEXT, lease_until REAL, attempts INT NOT NULL DEFAULT 0,
                max_attempts INT NOT NULL, state TEXT NOT NULL DEFAULT 'PENDING');
            CREATE INDEX IF NOT EXISTS due_job ON job(state, due);
            """)
            db.execute(JOB_HISTORY_INDEX)
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='memory_workspace_scope'").fetchone():
                return

        with ledger.transaction() as db:
            if "workspace" not in {row["name"] for row in db.execute("PRAGMA table_info(memory)")}:
                db.execute("ALTER TABLE memory ADD COLUMN workspace TEXT NOT NULL DEFAULT ''")
            db.execute(MEMORY_NAMESPACE_SQL)
            db.execute("DROP INDEX IF EXISTS memory_scope")

    @staticmethod
    def workspace_key(workspace):
        return sha256(workspace.encode("utf-8")).hexdigest() if workspace else ""

    @staticmethod
    def validate_scope(scope):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", scope):
            raise ValueError("invalid scope")

    def remember(self, scope, source, content, ttl=None, *, workspace=""):
        self.validate_scope(scope)
        if (not 0 < len(content.encode()) <= MAX_MEMORY or not 0 < len(source) <= 500
                or "\x00" in content or "\x00" in source):
            raise ValueError("invalid memory content or source")
        if ttl is not None and not 0 < ttl <= 365 * 86400:
            raise ValueError("invalid memory TTL")
        now, key = self.clock(), uuid4().hex
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO memory(id,scope,source,content,created,expires,workspace) VALUES(?,?,?,?,?,?,?)",
                       (key, scope, source, content, now, now + ttl if ttl else None, self.workspace_key(workspace)))
        return key

    def search(self, scope, term="", limit=50, *, workspace=""):
        self.validate_scope(scope)
        if len(term) > 256 or not 1 <= limit <= 200:
            raise ValueError("invalid search bounds")
        with closing(self.ledger.connect()) as db:
            return [dict(row) for row in db.execute(
                """SELECT id,scope,source,content,created,expires FROM memory
                     WHERE workspace=? AND scope=? AND (expires IS NULL OR expires>?)
                     AND instr(lower(content), lower(?))>0 ORDER BY created DESC, id LIMIT ?""",
                (self.workspace_key(workspace), scope, self.clock(), term, limit))]

    def count(self, scope, *, workspace=""):
        self.validate_scope(scope)
        with closing(self.ledger.connect()) as db:
            return db.execute("""SELECT count(*) AS n FROM memory WHERE workspace=? AND scope=?
                                 AND (expires IS NULL OR expires>?)""",
                              (self.workspace_key(workspace), scope, self.clock())).fetchone()["n"]

    def inventory(self, scope, *, workspace="", after="", limit=50):
        self.validate_scope(scope)
        if not 1 <= limit <= 100 or (after and not re.fullmatch(r"[0-9a-f]{32}", after)):
            raise ValueError("invalid memory inventory cursor or limit")
        with closing(self.ledger.connect()) as db:
            rows = [dict(row) for row in db.execute("""SELECT id,source,created,expires
                     FROM memory WHERE workspace=? AND scope=? AND (expires IS NULL OR expires>?)
                     AND id>? ORDER BY id LIMIT ?""",
                (self.workspace_key(workspace), scope, self.clock(), after, limit + 1))]
        return {"scope": scope, "notes": rows[:limit], "next": rows[limit - 1]["id"] if len(rows) > limit else None}

    def export_notes(self, scope, *, workspace=""):
        self.validate_scope(scope)
        with closing(self.ledger.connect()) as db:
            rows = [dict(row) for row in db.execute("""SELECT id,source,content,created,expires
                     FROM memory WHERE workspace=? AND scope=? AND (expires IS NULL OR expires>?)
                     ORDER BY id LIMIT ?""", (self.workspace_key(workspace), scope, self.clock(), MAX_EXPORT_NOTES + 1))]
        if len(rows) > MAX_EXPORT_NOTES:
            raise ValueError(f"export exceeds {MAX_EXPORT_NOTES} active notes; no file was created")
        return rows

    def forget(self, scope, key, *, workspace=""):
        self.validate_scope(scope)
        with self.ledger.transaction() as db:
            return db.execute("DELETE FROM memory WHERE workspace=? AND scope=? AND id=?",
                              (self.workspace_key(workspace), scope, key)).rowcount == 1

    def schedule(self, task_id, due, max_attempts=3, *, workspace=None):
        with self.ledger.transaction() as db:
            return self.schedule_in(db, task_id, due, max_attempts, workspace=workspace)

    def schedule_in(self, db, task_id, due, max_attempts=3, *, workspace=None):
        if not isinstance(due, (int, float)) or not 0 <= due < 253402300800 or not 1 <= max_attempts <= 10:
            raise ValueError("invalid scheduling limits")
        key = uuid4().hex
        task = db.execute("SELECT workspace,state FROM task WHERE id=?", (task_id,)).fetchone()
        if task is None or (workspace is not None and task["workspace"] != workspace):
            raise Conflict("task is not bound to this worker workspace")
        if task["state"] in {"COMPLETE", "FAILED", "CANCELLED"}:
            raise Conflict("a finished task cannot be queued")
        existing = db.execute("""SELECT id FROM job WHERE task_id=? AND
                               state IN ('PENDING','RUNNING','WAITING_OPERATOR')""", (task_id,)).fetchone()
        if existing:
            raise Conflict("task already has an active queue record")
        db.execute("INSERT INTO job(id,task_id,due,max_attempts) VALUES(?,?,?,?)", (key, task_id, due, max_attempts))

        return key

    def claim(self, lease_seconds=60, *, workspace=None, profiles=None, git_enabled=True):
        # A worker leases a job for its whole run plus a margin; runs may last up to a day.
        if not 1 <= lease_seconds <= 86_400 + 60:
            raise ValueError("invalid lease duration")
        if profiles is not None and not 1 <= len(profiles) <= 8:
            raise ValueError("invalid worker profiles")
        now, token = self.clock(), uuid4().hex
        filters, params = [], []
        if workspace is not None:
            filters.append(" AND t.workspace=?")
            params.append(workspace)
        if profiles is not None:
            filters.append(" AND t.profile IN (" + ",".join("?" for _ in profiles) + ")")
            params.extend(profiles)
        if not git_enabled:
            filters.append(" AND t.scopes NOT LIKE ?")
            params.append('%"git:read"%')
        postgres = getattr(self.ledger, "dialect", None) == "postgres"
        operation = "CAST(e.payload AS jsonb)->>'operation'" if postgres else "json_extract(e.payload,'$.operation')"
        # A job whose task waits for the signed review of a started call's lease (ruling of
        # 2026-12-16, engine.AWAITING_REVIEW), or of an interrupted acceptance check's lease, is
        # not claimed again: the queue cannot see the review, and the operator's resume
        # continues the task.
        with self.ledger.transaction() as db:
            db.execute(f"""UPDATE job SET state='EXHAUSTED', lease=NULL, lease_until=NULL
                           WHERE state='RUNNING' AND lease_until<=? AND attempts>=max_attempts
                           AND EXISTS (SELECT 1 FROM task t WHERE t.id=job.task_id {''.join(filters)})""",
                       (now, *params))
            candidate = db.execute(f"""SELECT j.id FROM job j JOIN task t ON t.id=j.task_id
                WHERE j.due<=? AND j.attempts<j.max_attempts AND (
                    j.state='PENDING' OR (j.state='RUNNING' AND j.lease_until<=?) OR (
                        j.state='WAITING_OPERATOR' AND NOT (t.state IN ('RUNNING','VERIFYING') AND EXISTS (
                            SELECT 1 FROM event w WHERE w.task_id=t.id AND w.kind='tool_awaiting_review'
                            AND NOT EXISTS (SELECT 1 FROM event r WHERE r.task_id=t.id
                                            AND r.kind IN ('tool_result','acceptance_started','acceptance')
                                            AND r.seq>w.seq)
                        )) AND (
                            t.state NOT IN ('WAITING_APPROVAL','WAITING_CHILD','RETRY_WAIT','CAP_REACHED','PROVIDER_STOPPED',
                                            'WAITING_USER') OR (
                                t.state='WAITING_APPROVAL' AND EXISTS (
                                    SELECT 1 FROM approval a WHERE a.task_id=t.id AND
                                    a.operation=(SELECT {operation} FROM event e WHERE e.task_id=t.id
                                       AND e.kind='tool_pending' ORDER BY e.seq DESC LIMIT 1) AND
                                    (a.decision IS NOT NULL OR a.expires<=?)
                                )
                            )
                        )
                    )
                ) {''.join(filters)} ORDER BY j.due,j.id LIMIT 1""", (now, now, now, *params)).fetchone()
            if not candidate:
                return None
            row = db.execute("""UPDATE job SET state='RUNNING', lease=?, lease_until=?, attempts=attempts+1
                              WHERE id=? RETURNING *""", (token, now + lease_seconds, candidate["id"])).fetchone()
            return dict(row)

    def jobs(self, workspace, limit=100):
        if not 1 <= limit <= 100:
            raise ValueError("invalid queue inspection limit")
        with closing(self.ledger.connect()) as db:
            return [dict(row) for row in db.execute("""SELECT j.id,j.task_id,j.state,j.due,j.attempts,
                j.max_attempts,j.lease_until FROM job j JOIN task t ON t.id=j.task_id
                WHERE t.workspace=? ORDER BY j.due DESC,j.id LIMIT ?""", (workspace, limit))]

    def defer_busy(self, key, lease):
        now = self.clock()
        with self.ledger.transaction() as db:
            if db.execute("""UPDATE job SET state='PENDING', lease=NULL, lease_until=NULL,
                   attempts=attempts-1, due=? WHERE id=? AND state='RUNNING' AND lease=? AND lease_until>?""",
                          (now + 5, key, lease, now)).rowcount != 1:
                raise Conflict("job lease no longer belongs to worker")

    def finish(self, key, lease, outcome="DONE"):
        if outcome not in {"DONE", "FAILED", "WAITING_OPERATOR"}:
            raise ValueError("invalid job outcome")
        with self.ledger.transaction() as db:
            if db.execute("""UPDATE job SET state=?, lease=NULL, lease_until=NULL,
                         attempts=CASE WHEN ?='WAITING_OPERATOR' THEN 0 ELSE attempts END
                         WHERE id=? AND state='RUNNING' AND lease=? AND lease_until>?""",
                          (outcome, outcome, key, lease, self.clock())).rowcount != 1:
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
