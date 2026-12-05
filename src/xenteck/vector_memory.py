"""Operator-supplied PostgreSQL vectors; no embedding API or model pulls."""
from contextlib import closing
from math import isfinite
import re

from .state import State


def encode(vector):
    if (not isinstance(vector, (tuple, list)) or not 1 <= len(vector) <= 4096
        or any(type(value) not in (int, float) or not -1e10 <= value <= 1e10
               or not isfinite(value) or (0 < abs(value) < 1e-30) for value in vector)
        or not any(vector)):
        raise ValueError("expected a finite, nonzero vector with supported dimensions")
    return "[" + ",".join(repr(float(value)) for value in vector) + "]"


class VectorMemory:
    def __init__(self, ledger, *, install=False):
        if getattr(ledger, "dialect", None) != "postgres":
            raise ValueError("vector memory requires PostgreSQL")
        self.ledger = ledger
        if install:
            with ledger.transaction() as db:
                db.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA xenteck_runtime")
                placement = db.execute("""SELECT n.nspname FROM pg_extension e JOIN pg_namespace n
                                          ON n.oid=e.extnamespace WHERE e.extname='vector'""").fetchone()
                if placement is None or placement["nspname"] != "xenteck_runtime":
                    raise ValueError("use a dedicated database with pgvector installed in xenteck_runtime")
                db.execute("""CREATE TABLE IF NOT EXISTS memory_vector(
                    memory_id TEXT NOT NULL REFERENCES memory(id) ON DELETE CASCADE,
                    profile TEXT NOT NULL, dims INTEGER NOT NULL CHECK(dims BETWEEN 1 AND 4096),
                    embedding xenteck_runtime.vector NOT NULL,
                    PRIMARY KEY(memory_id, profile))""")

    @staticmethod
    def validate_profile(profile):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", profile):
            raise ValueError("invalid embedding profile")

    def attach(self, scope, memory_id, profile, vector, *, workspace=""):
        State.validate_scope(scope)
        self.validate_profile(profile)
        payload = encode(vector)
        with self.ledger.transaction() as db:
            result = db.execute("""INSERT INTO memory_vector(memory_id,profile,dims,embedding)
                    SELECT id,?,CAST(? AS INTEGER),CAST(? AS xenteck_runtime.vector)
                       FROM memory WHERE id=? AND scope=? AND workspace=?
                    ON CONFLICT(memory_id,profile) DO UPDATE SET dims=EXCLUDED.dims, embedding=EXCLUDED.embedding""",
                    (profile, len(vector), payload, memory_id, scope, State.workspace_key(workspace)))
            return result.rowcount == 1

    def nearest(self, scope, profile, vector, *, now, limit=5, workspace=""):
        State.validate_scope(scope)
        self.validate_profile(profile)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("invalid result limit")
        payload = encode(vector)
        with closing(self.ledger.connect()) as db:
            return [dict(row) for row in db.execute("""WITH candidates AS MATERIALIZED (
                SELECT m.id,m.source,m.content,v.embedding FROM memory m JOIN memory_vector v ON v.memory_id=m.id
                WHERE m.workspace=? AND m.scope=? AND v.profile=? AND v.dims=? AND (m.expires IS NULL OR m.expires>?)
              ) SELECT id,source,content, embedding <=> CAST(? AS xenteck_runtime.vector) AS distance
                FROM candidates ORDER BY distance,id LIMIT ?""",
                (State.workspace_key(workspace), scope, profile, len(vector), now, payload, limit)).fetchall()]
