"""Inspect one existing workflow input handoff without activating its worker."""
import argparse
from contextlib import closing, contextmanager, nullcontext
from hashlib import sha256
import json
import os
import re
import sqlite3
import stat

from .audit_cli import directory_stamp, file_stamp
from .local_paths import _folder_at, _path, _root, _stamp
from .workflow import NODE_FINAL
from .workflow_inputs import LABEL, MAX_ARTIFACT, _observe, expected_inputs

_KEY = re.compile(r"[a-f0-9]{32}")
_STATES = NODE_FINAL | {"PENDING", "RUNNING", "WAITING"}
_SQL = """
SELECT n.seeded,e.prerequisite,s.status,s.output IS NOT NULL AS has_output,
       CASE WHEN s.status='COMPLETE' AND {measure}(s.artifact)<=? THEN s.artifact END AS artifact,
       s.artifact IS NOT NULL AS has_artifact,
       s.artifact_digest
FROM {schema}workflow w JOIN {schema}workflow_node n ON n.workflow_id=w.id
JOIN {schema}task t ON t.id=n.task_id
LEFT JOIN {schema}workflow_edge e ON e.workflow_id=w.id AND e.node=n.label
LEFT JOIN {schema}workflow_node s ON s.workflow_id=w.id AND s.label=e.prerequisite
WHERE w.id=? AND w.root=? AND n.label=? AND t.workspace=?
ORDER BY e.prerequisite LIMIT 21
"""
_SQLITE = _SQL.format(schema="", measure="length")
_POSTGRES = _SQL.format(schema="xenteck_runtime.", measure="pg_catalog.octet_length")


def _private_directory(descriptor):
    meta = os.fstat(descriptor)
    if meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) & 0o077:
        raise ValueError("workflow graph, node and inputs must be private operator directories")
    return _stamp(meta)


def _identity(path, descriptor, *, inputs=False):
    dev, inode = _private_directory(descriptor)
    return f"{path}:{dev}:{inode}" + (":readonly=inputs" if inputs else "")


def _reader(path, root):
    path = _path(path)
    if path.is_relative_to(root):
        raise ValueError("workflow store must be outside the workspace root")
    parent = directory_stamp(path.parent, private=True)
    database = file_stamp(path)

    def check():
        if directory_stamp(path.parent, private=True) != parent or file_stamp(path) != database:
            raise ValueError("the configured workflow root or store changed")
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                file_stamp(path.with_name(path.name + suffix))
            except FileNotFoundError:
                pass

    def read(key, graph_identity, label, node_identity):
        check()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            rows = db.execute(_SQLITE, (MAX_ARTIFACT, key, graph_identity, label, node_identity)).fetchall()
        check()
        return [dict(row) for row in rows]

    return read



def _postgres_endpoint(dsn, graph_root):
    """Bind an existing local Unix socket; never open a ledger or migrate."""
    try:
        import psycopg
        from psycopg.rows import dict_row
        from .postgres import PostgresConnection, SCHEMA_VERSION, validated_conninfo
    except ImportError:
        raise ValueError("PostgreSQL support is not installed") from None

    def check_environment():
        if any(os.environ.get(name) for name in ("PGHOSTADDR", "PGSERVICE")):
            raise ValueError("ambient PostgreSQL address or service is not accepted")

    check_environment()
    try:
        config = validated_conninfo(dsn)
    except (ValueError, psycopg.Error):
        raise ValueError("select the existing local PostgreSQL Unix socket") from None
    if not config["host"].startswith("/") or "hostaddr" in config:
        raise ValueError("select the existing local PostgreSQL Unix socket")
    root = _path(config["host"])
    if root.is_relative_to(graph_root):
        raise ValueError("workflow store must be outside the workspace root")
    port = config.get("port", "5432")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise ValueError("select the exact PostgreSQL socket port")
    config.update(host=str(root), port=port)
    name = ".s.PGSQL." + port

    def marker():
        check_environment()
        with _root(root) as directory:
            socket = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISSOCK(socket.st_mode) or socket.st_nlink != 1:
                raise ValueError("selected PostgreSQL path is not one Unix socket")
            return _stamp(os.fstat(directory)), _stamp(socket), socket.st_ctime_ns

    initial = marker()

    def check():
        if marker() != initial:
            raise ValueError("configured PostgreSQL socket changed")

    @contextmanager
    def reader():
        check()
        try:
            with closing(PostgresConnection(psycopg.connect(
                    **config, row_factory=dict_row, autocommit=True, connect_timeout=3,
                    sslmode="disable", gssencmode="disable",
                    options="-csearch_path=pg_catalog -cstatement_timeout=2000 "
                            "-clock_timeout=1500 -cdefault_transaction_read_only=on"))) as db:
                check()
                version = db.execute("SELECT version FROM xenteck_runtime.schema_version WHERE singleton=1").fetchone()
                if version is None or version["version"] != SCHEMA_VERSION:
                    raise ValueError("use an existing compatible PostgreSQL schema")

                def read(key, graph_identity, label, node_identity):
                    # Deliberately take a fresh committed snapshot per observation,
                    # while keeping both queries on the same authorized connection.
                    return db.execute(_POSTGRES, (MAX_ARTIFACT, key, graph_identity, label, node_identity)).fetchall()

                with db.connection.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
                    yield read
                check()
        except psycopg.Error:
            raise ValueError("cannot read the existing local PostgreSQL workflow store") from None

    return reader


def _expected(rows):
    if not rows:
        raise ValueError("workflow node not found in this workspace and store")
    seeded = rows[0]["seeded"]
    if len(rows) > 20 or type(seeded) is not int or seeded not in (0, 1):
        raise ValueError("invalid stored handoff metadata")
    parents, artifacts = {}, []
    for row in rows:
        label, state = row["prerequisite"], row["status"]
        if label is None and len(rows) == 1:
            break
        if (not isinstance(label, str) or not re.fullmatch(LABEL, label) or label in parents
                or state not in _STATES):
            raise ValueError("invalid stored handoff metadata")
        parents[label] = state
        if state == "COMPLETE" and row["has_output"]:
            artifacts.append({"label": label, **row})
        elif row["has_artifact"] or row["artifact_digest"] is not None:
            raise ValueError("invalid stored handoff metadata")
    if seeded and any(state != "COMPLETE" for state in parents.values()):
        raise ValueError("invalid stored handoff metadata")
    return bool(seeded), parents, expected_inputs(artifacts)


def _inspect(key, label, root, reader):
    if not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(label, str) or not re.fullmatch(LABEL, label):
        raise ValueError("select one exact workflow ID and node label")
    graph_path, node_path = root / key, root / key / label
    with (_root(root) as base, _folder_at(base, key) as graph,
          _folder_at(graph, label) as node, _folder_at(node, "inputs") as inputs, reader() as read):
        graph_id = _identity(graph_path, graph)
        node_id = _identity(node_path, node, inputs=True)
        input_id = _private_directory(inputs)
        rows = read(key, graph_id, label, node_id)
        seeded, parents, expected = _expected(rows)
        observed = _observe(inputs, expected, require_complete=seeded)
        if read(key, graph_id, label, node_id) != rows or _observe(inputs, expected, require_complete=seeded) != observed:
            raise ValueError("workflow handoff changed during inspection")
        with (_root(root) as base2, _folder_at(base2, key) as graph2,
              _folder_at(graph2, label) as node2, _folder_at(node2, "inputs") as inputs2):
            if (graph_id != _identity(graph_path, graph2) or node_id != _identity(node_path, node2, inputs=True)
                    or input_id != _private_directory(inputs2) or _stamp(os.fstat(base)) != _stamp(os.fstat(base2))):
                raise ValueError("workflow handoff directory changed during inspection")
    return {
        "mode": "workflow_handoff", "node": label, "seed_recorded": seeded,
        "prerequisites": [{"label": key, "status": state} for key, state in parents.items()],
        "inputs": [{"name": name, "bytes": len(data), "sha256": sha256(data).hexdigest(),
                    "observation": "matched" if name in observed else "absent"} for name, data in sorted(expected.items())],
        "workspace_modified": False, "authorizes_execution": False,
    }


def _select_reader(root, db_path, postgres_dsn):
    if (db_path is None) == (postgres_dsn is None):
        raise ValueError("select exactly one existing workflow store")
    if postgres_dsn is not None:
        return _postgres_endpoint(postgres_dsn, root)
    read = _reader(db_path, root)
    return lambda: nullcontext(read)


def inspect(key, label, workspaces, db_path=None, *, postgres_dsn=None):
    root = _path(workspaces)
    return _inspect(key, label, root, _select_reader(root, db_path, postgres_dsn))


def bound_inspector(workspaces, db_path=None, *, postgres_dsn=None):
    """Bind the original graph root and existing store for repeated reads."""
    root = _path(workspaces)
    reader = _select_reader(root, db_path, postgres_dsn)
    original = directory_stamp(root)

    def observe(key, label):
        if directory_stamp(root) != original:
            raise ValueError("the configured workflow root changed")
        result = _inspect(key, label, root, reader)
        if directory_stamp(root) != original:
            raise ValueError("the configured workflow root changed")
        return result

    return observe


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workflow-handoff", description=__doc__)
    parser.add_argument("workflow")
    parser.add_argument("node")
    parser.add_argument("--workspaces", required=True, help="Original absolute workflow root")
    stores = parser.add_mutually_exclusive_group(required=True)
    stores.add_argument("--db", help="Existing private absolute SQLite workflow store")
    stores.add_argument("--postgres", action="store_true", help="Existing PostgreSQL Unix-socket store")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.workflow, args.node, args.workspaces, args.db,
                         postgres_dsn=os.environ.get("XENTECK_POSTGRES_DSN", "") if args.postgres else None)
    except (OSError, sqlite3.Error, ValueError):
        parser.exit(2, "Handoff unavailable: scope, private store, or staged bytes could not be verified.\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0
