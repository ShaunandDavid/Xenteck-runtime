"""Try the installed runtime with generated files and a disposable local ledger."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .engine import Engine
from .ledger import Conflict, Ledger
from .local_paths import _path, _root, _stamp
from .models import ProviderRegistry, ScriptedProvider
from .policy import Broker
from .rehearsal import CASES, _script
from .state import State
from .workspace import Workspace

_CASE = CASES["pricing"]
_PREFIX = "xenteck-first-run-"


def _require(condition):
    if not condition:
        raise ValueError("unexpected fixture outcome")


async def _exercise(root, *, approve):
    original = _CASE.project()
    repairs = dict(zip(_CASE.changed, _CASE.fixed, strict=True))
    workspace = root / "workspace"
    workspace.mkdir(parents=True, mode=0o700)
    for name, text in original.items():
        target = workspace / name
        target.parent.mkdir(exist_ok=True, mode=0o700)
        target.write_bytes(text.encode())

    def disk(expected):
        # The oracle reads host fixture bytes instead of trusting model text,
        # the tool result or the engine completion flag.
        entries = {p.relative_to(workspace).as_posix(): p.read_bytes()
                   for p in workspace.rglob("*") if p.is_file()}
        _require(entries == {name: text.encode() for name, text in expected.items()})

    db = root / "start.sqlite"
    restored = root / "restored.sqlite"
    expected = original.copy()
    edit_count = 2 if approve else 1
    fixture = Workspace(workspace)
    identity = fixture.identity()
    initial = Ledger(db)
    task = initial.create(_CASE.prompt, workspace=identity, scopes=("files:read", "files:write"))

    async def reopen(database):
        ledger = Ledger(database)
        work = Workspace(workspace)
        _require(work.identity() == identity)
        engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(_script(_CASE, edit_count))}),
                        Broker(work.specs()), workspace=identity)
        row = await engine.run(task)
        events = ledger.events(task)
        return ledger, row["state"], events

    def exact_pending(state, events, name):
        _require(state == "WAITING_APPROVAL")
        proposal = [event["payload"] for event in events if event["kind"] == "tool_pending"][-1]
        old = original[name]
        _require(proposal["name"] == "file.patch" and proposal["arguments"] == {
            "path": name, "old": old, "new": repairs[name], "expected_sha256": sha256(old.encode()).hexdigest(),
        })
        return proposal

    ledger, status, events = await reopen(db)
    first = exact_pending(status, events, _CASE.changed[0])
    disk(expected)
    State(ledger).backup(restored)
    ledger, status, events = await reopen(restored)
    _require(exact_pending(status, events, _CASE.changed[0]) == first)
    disk(expected)
    approvals = []
    for i, name in enumerate(_CASE.changed[:edit_count]):
        pending = exact_pending(status, events, name)
        operation = pending["operation"]
        _require(operation not in approvals)
        decision = "allow" if approve else "deny"
        ledger.approve(task, operation, decision, "first-run synthetic control")
        approvals.append(operation)
        disk(expected)  # An approval decision alone must never change a file.
        if approve:
            expected[name] = repairs[name]
        ledger, status, events = await reopen(restored)
        disk(expected)
        if i + 1 < edit_count:
            _require(status == "WAITING_APPROVAL")

    terminal, terminal_events = status, events
    _, status, events = await reopen(restored)
    _require(terminal == status == "COMPLETE" and terminal_events == events)
    original_ledger = Ledger(db)
    _require(exact_pending(original_ledger.get(task)["state"], original_ledger.events(task),
                           _CASE.changed[0]) == first)
    _require(original_ledger.decision(task, first["operation"]) == "pending")
    results = [e["payload"] for e in events if e["kind"] == "tool_result"]
    tool_names = ["file.list", "file.grep", "file.read"] + ["file.patch"] * (edit_count if approve else 0)
    _require([r["name"] for r in results] == tool_names and all(r["status"] == "ok" for r in results))
    writes = [e["payload"]["operation"] for e in events if e["kind"] == "tool_started"
              and e["payload"]["name"] == "file.patch"]
    _require(writes == (approvals if approve else []))
    denials = [e["payload"]["name"] for e in events if e["kind"] == "tool_denied"]
    _require(denials == ([] if approve else ["file.patch"]))
    _require(sum(e["kind"] == "state" and e["payload"]["to"] == "COMPLETE" for e in events) == 1)
    return len(writes)


def run(parent):
    path = _path(parent)
    with _root(path) as fd:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("scratch parent must be private and owned by the operator")

        def check_parent():
            with _root(path) as fresh:
                current = os.fstat(fresh)
                if (_stamp(current) != _stamp(info) or current.st_uid != info.st_uid
                        or current.st_mode != info.st_mode):
                    raise ValueError("scratch parent changed")

        async def exercise(root):
            return (await _exercise(root / "approved", approve=True),
                    await _exercise(root / "denied", approve=False))

        # This uses a fresh unpredictable child in the operator-selected,
        # trusted local parent. Nothing in the parent is adopted or removed.
        with TemporaryDirectory(dir=path, prefix=_PREFIX) as child:
            check_parent()
            applied, denied_applied = asyncio.run(exercise(Path(child)))
            check_parent()
        check_parent()
    return {"version": 1, "outcome": "fixture_passed", "fixture_only": True,
            "approved_edits": applied, "denied_edits_applied": denied_applied,
            "same_review_after_restore": True, "original_ledger_pending": True,
            "completed_resume_did_not_replay": True, "model_tested": False,
            "project_tests_ran": False, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck first-run", description=__doc__)
    parser.add_argument("--scratch-parent", required=True, help="Absolute private local directory for temporary files")
    args = parser.parse_args(argv)
    # Match the ordinary CLI's private database and workspace defaults.
    os.umask(0o077)
    try:
        result = run(args.scratch_parent)
    except (Conflict, OSError, ValueError, sqlite3.Error, KeyError):
        parser.exit(2, "First-run rehearsal refused or failed. Use a trusted private local scratch directory.\n")
    print(json.dumps(result, sort_keys=True))
    return 0
