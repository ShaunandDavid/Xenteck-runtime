"""Optional PostgreSQL implementation of the transactional ledger contract."""
from contextlib import closing, contextmanager
from hashlib import sha256

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from .ledger import Conflict, HISTORY_INDEX, Ledger, WorkerBusy
from .inbox import INBOX_SCHEMA
from .workflow_schema import WORKFLOW_EXTENSION_SCHEMA, WORKFLOW_SCHEMA
from .state import JOB_HISTORY_INDEX, MEMORY_NAMESPACE_SQL
from .recurrence_schema import RECURRENCE_SCHEMA
from .review_notice_schema import FIXTURE_REVIEW_NOTICE_SCHEMA

SCHEMA_VERSION = 10
MIGRATIONS = {
    1: """
    CREATE TABLE task(
      id TEXT PRIMARY KEY, state TEXT NOT NULL, profile TEXT NOT NULL,
      max_turns INTEGER NOT NULL CHECK(max_turns BETWEEN 1 AND 100),
      turns INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
      prompt TEXT NOT NULL, workspace TEXT NOT NULL, scopes TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
    CREATE TABLE event(
      id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id),
      seq INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
      UNIQUE(task_id, seq));
    CREATE TABLE approval(
      task_id TEXT NOT NULL REFERENCES task(id), operation TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL,
      actor TEXT, decision TEXT, consumed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(task_id, operation));
    CREATE TABLE memory(
      id TEXT PRIMARY KEY, scope TEXT NOT NULL, source TEXT NOT NULL,
      content TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION);
    CREATE INDEX memory_scope ON memory(scope, created);
    CREATE TABLE job(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id), due DOUBLE PRECISION NOT NULL,
      lease TEXT, lease_until DOUBLE PRECISION, attempts INTEGER NOT NULL DEFAULT 0,
      max_attempts INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'PENDING');
    CREATE INDEX due_job ON job(state, due);
    """,
    2: WORKFLOW_SCHEMA,
    3: INBOX_SCHEMA,
    4: "ALTER TABLE memory ADD COLUMN workspace TEXT NOT NULL DEFAULT '';"
       "DROP INDEX memory_scope;" + MEMORY_NAMESPACE_SQL,
    5: WORKFLOW_EXTENSION_SCHEMA,
    6: RECURRENCE_SCHEMA,
    7: HISTORY_INDEX + ";" + JOB_HISTORY_INDEX,
    8: FIXTURE_REVIEW_NOTICE_SCHEMA,
    # Lift the 100-turn cap so an open seat can work a long task; MAX_TURNS in ledger.py.
    9: "ALTER TABLE task DROP CONSTRAINT task_max_turns_check;"
       "ALTER TABLE task ADD CONSTRAINT task_max_turns_check CHECK(max_turns BETWEEN 1 AND 10000);",
    # The tamper-evident record (ledger_chain.py): each event's link to the one before. Events
    # written before this migration keep no link and are reported as from before the change.
    10: "ALTER TABLE event ADD COLUMN IF NOT EXISTS chain TEXT;",
}


def key(name):
    return int.from_bytes(sha256(("xenteck-runtime:" + name).encode()).digest()[:8], "big", signed=True)


def validated_conninfo(dsn):
    # Only explicitly local, operator-supplied connections. Reject DSN pass-through options.
    config = conninfo_to_dict(dsn)
    allowed = {"host", "hostaddr", "port", "dbname", "user", "password"}
    host = config.get("host", "")
    if (not config.keys() <= allowed or not config.get("dbname")
        or not (host in {"127.0.0.1", "::1"} or (host.startswith("/") and "," not in host))
        or ("hostaddr" in config and config["hostaddr"] != host)):
        raise ValueError("configure a local PostgreSQL socket or literal loopback database")
    return config


class PostgresConnection:
    """Internal adapter for static queries using the ledger's placeholder convention."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, params=()):
        statement = statement.replace("?", "%s").replace(
            "instr(lower(content), lower(%s))", "strpos(lower(content), lower(%s))")
        return self.connection.execute(statement, params if params else None)

    def close(self):
        self.connection.close()


class PostgresLedger(Ledger):
    dialect = "postgres"

    def __init__(self, dsn, *, migrate=False):
        self._config = validated_conninfo(dsn)
        if migrate:
            self.migrate()
        with closing(self.connect()) as db:
            row = db.execute("SELECT version FROM schema_version WHERE singleton=1").fetchone()
            if row is None or row["version"] != SCHEMA_VERSION:
                raise ValueError("run the required PostgreSQL schema migration")

    def connect(self):
        return PostgresConnection(psycopg.connect(**self._config, row_factory=dict_row, autocommit=True,
                        connect_timeout=4, sslmode="disable",
                        options="-csearch_path=xenteck_runtime,pg_catalog -cstatement_timeout=5000 -clock_timeout=4000"))

    def migrate(self):
        with self.transaction() as db:
            db.execute("CREATE SCHEMA IF NOT EXISTS xenteck_runtime")
            db.execute("""CREATE TABLE IF NOT EXISTS schema_version(
                       singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL)""")
            db.execute("INSERT INTO schema_version VALUES(1,0) ON CONFLICT DO NOTHING")
            version = db.execute("SELECT version FROM schema_version WHERE singleton=1").fetchone()["version"]
            if version > SCHEMA_VERSION:
                raise ValueError("database schema is newer than this application")
            for revision in range(version + 1, SCHEMA_VERSION + 1):
                db.execute(MIGRATIONS[revision])
                db.execute("UPDATE schema_version SET version=? WHERE singleton=1", (revision,))

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db, db.connection.transaction():
            # Serialize short state mutations; no model or tool work is done while this is held.
            db.execute("SELECT pg_advisory_xact_lock(?)", (key("ledger-tx"),))
            yield db

    @contextmanager
    def _operator_snapshot_connection(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield db

    @contextmanager
    def worker_lock(self, task_id):
        lock = key("worker:" + task_id)
        with closing(self.connect()) as db:
            claimed = db.execute("SELECT pg_try_advisory_lock(?) AS held", (lock,)).fetchone()
            if not claimed["held"]:
                raise WorkerBusy("task has a running worker")
            # PostgreSQL releases a session lock on close, including an exceptional exit.
            yield
