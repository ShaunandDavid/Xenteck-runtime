"""Inspect one existing workflow input handoff without activating its worker."""
import argparse
from contextlib import closing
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
SELECT t.workspace,n.seeded,e.prerequisite,s.status,s.output,
       CASE WHEN s.status='COMPLETE' AND length(s.artifact)<=? THEN s.artifact END AS artifact,
       s.artifact IS NOT NULL AS has_artifact,
       s.artifact_digest
FROM workflow w JOIN workflow_node n ON n.workflow_id=w.id
JOIN task t ON t.id=n.task_id
LEFT JOIN workflow_edge e ON e.workflow_id=w.id AND e.node=n.label
LEFT JOIN workflow_node s ON s.workflow_id=w.id AND s.label=e.prerequisite
WHERE w.id=? AND w.root=? AND n.label=? AND t.workspace=?
ORDER BY e.prerequisite LIMIT 21
"""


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
            raise ValueError("the selected workflow store changed")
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
            rows = db.execute(_SQL, (MAX_ARTIFACT, key, graph_identity, label, node_identity)).fetchall()
        check()
        return [dict(row) for row in rows]

    return read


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
        if state == "COMPLETE" and row["output"] is not None:
            artifacts.append({"label": label, **row})
        elif row["has_artifact"] or row["artifact_digest"] is not None:
            raise ValueError("invalid stored handoff metadata")
    if seeded and any(state != "COMPLETE" for state in parents.values()):
        raise ValueError("invalid stored handoff metadata")
    return bool(seeded), parents, expected_inputs(artifacts)


def inspect(key, label, workspaces, db_path):
    if not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(label, str) or not re.fullmatch(LABEL, label):
        raise ValueError("select one exact workflow ID and node label")
    root = _path(workspaces)
    read = _reader(db_path, root)
    graph_path, node_path = root / key, root / key / label
    with (_root(root) as base, _folder_at(base, key) as graph,
          _folder_at(graph, label) as node, _folder_at(node, "inputs") as inputs):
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



def bound_inspector(workspaces, db_path):
    """Bind the operator's original root and private SQLite store for repeated use."""
    root, path = _path(workspaces), _path(db_path)
    if path.is_relative_to(root):
        raise ValueError("workflow store must be outside the workspace root")
    original = directory_stamp(root), directory_stamp(path.parent, private=True), file_stamp(path)

    def check():
        current = directory_stamp(root), directory_stamp(path.parent, private=True), file_stamp(path)
        if current != original:
            raise ValueError("the configured workflow root or store changed")

    def observe(key, label):
        check()
        result = inspect(key, label, root, path)
        check()
        return result

    return observe

def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workflow-handoff", description=__doc__)
    parser.add_argument("workflow")
    parser.add_argument("node")
    parser.add_argument("--workspaces", required=True, help="Original absolute workflow root")
    parser.add_argument("--db", required=True, help="Existing private absolute SQLite workflow store")
    args = parser.parse_args(argv)
    try:
        result = inspect(args.workflow, args.node, args.workspaces, args.db)
    except (OSError, sqlite3.Error, ValueError):
        parser.exit(2, "Handoff unavailable: scope, private store, or staged bytes could not be verified.\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0
