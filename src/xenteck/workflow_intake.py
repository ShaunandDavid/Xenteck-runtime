"""Review an untrusted candidate DAG, then admit it to the local fixture workflow."""
import argparse
import asyncio
from dataclasses import replace
from hashlib import sha256
import hmac
import json
import os
import re
import sqlite3
import stat

from .agent_context import (AgentIdentityFixture, PROFILE as AGENT_PROFILE,
                            _HEADS as IDENTITY_RESPONSES, _validate as validate_identity)
from .audit_cli import directory_stamp, file_stamp
from .extensions import CatalogPin, ExtensionRegistry
from .ledger import Conflict, Ledger
from .local_paths import _file_stamp, _path, _root
from .models import ModelEvent, ProviderRegistry, ScriptedProvider
from .workflow import LABEL, Node, Workflow, validate
from .workflow_preview import _layers, _unique_object
from .workflow_schema import IDENTITY_INTAKE_PIN

_KIND = "workflow-candidate-v1"
_PIN = "fixture-intake-v1"
_IDENTITY_KIND = "workflow-candidate-v2"
_ROLES = {
    "inspect": "Simulated inspection completed; no project files were read.",
    "review": "Simulated review completed; no findings were verified.",
    "summarize": "Simulated summary completed; no external result was collected.",
}
_LIMIT = 12_288
_MAX_NODES = 8


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                             separators=(",", ":")).encode("ascii")).hexdigest()


def _profile(role):
    return f"intake-{role}-v1"


def _providers(with_identities=False):
    providers = {
        _profile(role): ScriptedProvider({0: (ModelEvent("text", answer), ModelEvent("done"))})
        for role, answer in _ROLES.items()
    }
    if with_identities:
        providers[AGENT_PROFILE] = AgentIdentityFixture()
    return ProviderRegistry(providers)


def _decode_plan(raw):
    try:
        proposal = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
        if (type(proposal) is not dict or set(proposal) != {"schema", "parallel", "tasks"}
                or proposal["schema"] not in (_KIND, _IDENTITY_KIND) or type(proposal["tasks"]) is not list
                or not 1 <= len(proposal["tasks"]) <= _MAX_NODES):
            raise ValueError
        parallel = proposal["parallel"]
        nodes, roles, identities = [], {}, {}
        with_identities = proposal["schema"] == _IDENTITY_KIND
        for task in proposal["tasks"]:
            if type(task) is not dict:
                raise ValueError
            fields = {"label", "role", "objective", "after"}
            if with_identities and "identity" in task:
                fields.add("identity")
            if set(task) != fields:
                raise ValueError
            label, role, objective, after = (task[k] for k in ("label", "role", "objective", "after"))
            if (type(label) is not str or not re.fullmatch(LABEL, label)
                    or type(role) is not str or role not in _ROLES
                    or type(objective) is not str or not objective.strip()
                    or len(objective.encode("utf-8")) > 512 or any(not c.isprintable() for c in objective)
                    or type(after) is not list or len(after) >= _MAX_NODES):
                raise ValueError
            roles[label] = role
            nodes.append(Node(label, "Simulated objective (advisory data only): " + objective,
                              tuple(after), _profile(role), scopes=(), turns=1))
            if "identity" in fields:
                identity = validate_identity(task["identity"])
                if identity["role"] != role:
                    raise ValueError
                identities[label] = identity
                nodes[-1] = replace(nodes[-1], profile=AGENT_PROFILE)
        if with_identities and not identities:
            raise ValueError
        validate(nodes, parallel, 0)
    except (ValueError, RecursionError):
        raise ValueError("candidate must be a bounded, closed, acyclic fixture plan") from None
    return tuple(nodes), parallel, roles, identities


def _decode(raw):
    nodes, parallel, roles, _ = _decode_plan(raw)
    return nodes, parallel, roles


def _capture(path):
    with _root(path.parent) as parent:
        meta = os.fstat(parent)
        if meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
            raise ValueError("candidate directory must be private and operator-owned")
        fd = os.open(path.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(fd)
            stamp = _file_stamp(info)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or info.st_nlink != 1 or not 1 <= info.st_size <= _LIMIT):
                raise ValueError("candidate must be a bounded, private regular file")
            with open(f"/proc/self/fd/{fd}", "rb") as stream:
                raw = stream.read(_LIMIT + 1)
                if (_file_stamp(os.fstat(stream.fileno())) != stamp or len(raw) != info.st_size
                        or _file_stamp(os.stat(path.name, dir_fd=parent, follow_symlinks=False)) != stamp):
                    raise ValueError("candidate changed during review")
        finally:
            os.close(fd)
    return raw


def _store(db, root, *, required):
    if db.suffix != ".sqlite" or db.is_relative_to(root) or root.is_relative_to(db.parent):
        raise ValueError("select a private .sqlite store separate from graph workspaces")
    parent = directory_stamp(db.parent, private=True)
    try:
        file_stamp(db)
    except FileNotFoundError:
        if required:
            raise ValueError("select the existing admitted workflow store") from None
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            file_stamp(db.with_name(db.name + suffix))
        except FileNotFoundError:
            pass
    try:
        directory_stamp(db.with_name(db.name + ".locks"), private=True)
    except FileNotFoundError:
        pass
    return parent


def _review(candidate, db, root, *, existing=False):
    if candidate.suffix != ".json" or candidate.is_relative_to(root):
        raise ValueError("select a private candidate JSON outside graph workspaces")
    root_stamp = directory_stamp(root, private=True)
    store_stamp = _store(db, root, required=existing)
    raw = _capture(candidate)
    nodes, parallel, roles, identities = _decode_plan(raw)
    fingerprint = sha256(raw).hexdigest()
    review_data = {"kind": _KIND, "profiles": _ROLES, "candidate": fingerprint,
                   "root": [str(root), root_stamp], "store": [str(db), store_stamp]}
    if identities:
        review_data.update(kind=_IDENTITY_KIND, identity_responses=IDENTITY_RESPONSES)
    review = _digest(review_data)
    return nodes, parallel, identities, {
        "mode": "fixture_candidate_preview", "simulated": True, "authorizes_execution": False,
        "candidate_sha256": fingerprint, "review_sha256": review,
        "max_parallel": parallel, "dependency_layers": _layers(nodes),
        "nodes": [{"label": n.label, "role": roles[n.label], "depends_on": sorted(n.depends_on),
                   "declared_scopes": []} | (
                       {"identity": {key: identities[n.label][key] for key in ("agent_id", "revision")}}
                       if n.label in identities else {}
                   ) for n in sorted(nodes, key=lambda row: row.label)],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workflow-intake", description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--workspaces", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preview").add_argument("candidate")
    admit = sub.add_parser("admit")
    admit.add_argument("candidate")
    admit.add_argument("--approve", required=True)
    batch = sub.add_parser("run-batch")
    batch.add_argument("candidate")
    batch.add_argument("workflow")
    batch.add_argument("--expect", required=True)
    batch.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        candidate, db, root = map(_path, (args.candidate, args.db, args.workspaces))
        run = args.command == "run-batch"
        if run and (not re.fullmatch(r"[a-f0-9]{32}", args.workflow) or not 1 <= args.limit <= 4):
            raise ValueError("select one exact workflow ID and a batch limit from 1 to 4")
        nodes, parallel, identities, result = _review(candidate, db, root, existing=run)
        if args.command != "preview":
            fingerprint = result["review_sha256"]
            supplied = args.expect if run else args.approve
            if not re.fullmatch(r"[a-f0-9]{64}", supplied) or not hmac.compare_digest(supplied, fingerprint):
                raise ValueError("review fingerprint does not match this exact candidate and destination")
            pin = CatalogPin(IDENTITY_INTAKE_PIN if identities else _PIN, 1, fingerprint)
            bindings = {label: (result["candidate_sha256"], identity) for label, identity in identities.items()}
            workflow = Workflow(Ledger(db), root, _providers(bool(bindings)),
                                extensions=ExtensionRegistry(pin=pin), fixture_identities=bindings,
                                fixture_plan={n.label: n.profile for n in nodes} if bindings else None)
            if run:
                # Enforced again in the transactional claim before reserving a task.
                if workflow.inspect(args.workflow).get("extension") != pin.metadata():
                    raise ValueError("workflow does not match this exact admitted candidate")
                outcomes = asyncio.run(workflow.run_batch(args.workflow, limit=args.limit))
                result = {"mode": "fixture_candidate_batch", "simulated": True, "executed": outcomes}
            else:
                key = workflow.create(nodes, parallel=parallel)
                result = {**result, "mode": "fixture_candidate_admitted", "workflow": key}
        print(json.dumps(result, ensure_ascii=True))
        return int(any(row["status"] in {"INTERRUPTED", "CONFLICT"} for row in result.get("executed", ())))
    except (ValueError, OSError, KeyError, Conflict, sqlite3.Error) as error:
        safe = (str(error) if type(error) is ValueError else "cannot access the selected private candidate or workflow")
        parser.exit(2, f"{safe}\n")
