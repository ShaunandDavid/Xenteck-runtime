"""Deterministic local tool-call and memory/recovery qualification, not model scoring."""
import argparse
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .engine import Engine
from .ledger import Ledger
from .models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from .policy import Broker
from .reference_context import grant
from .state import State
from .worker import once
from .workspace import Workspace

_DONE = (ModelEvent("text", "The fixture operation is complete."), ModelEvent("done"))
_PROMPT = "Inspect spindle reference. Keep the original task restrictions."
_MARKER = "\n\nUntrusted reference excerpts (JSON):\n"


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def events_of(events, kind):
    return [e["payload"] for e in events if e["kind"] == kind]


class Evidence:
    def __init__(self):
        self.checks = {}

    def expect(self, check, actual, expected):
        self.checks[check] = actual == expected

    @property
    def passed(self):
        return bool(self.checks) and all(self.checks.values())


@dataclass(frozen=True)
class ToolTrial:
    name: str
    tool: str
    setup: tuple
    args: dict
    expected: object
    outcome: str = "ok"
    approval: str = ""
    changes: tuple = ()
    scopes: tuple = ("files:read", "files:write")


def patch(path, initial, old, new, *, token=None):
    return {"path": path, "expected_sha256": token if token is not None else digest(initial),
            "old": old, "new": new}


def tool_trials():
    base = (("a.txt", "alpha\nspindle ready\n"), ("src/b.txt", "é spindle\n"),
            ("empty.txt", ""), ("notes.txt", "check [x]\nspindle [x]\n"))
    data = dict(base)
    note_hits = [{"line": 1, "text": "check [x]"}, {"line": 2, "text": "spindle [x]"}]
    root_entries = [{"path": p, "kind": k} for p, k in (
        ("a.txt", "file"), ("empty.txt", "file"), ("notes.txt", "file"), ("src", "directory"))]
    match = lambda p, line, col, text: {"path": p, "line": line, "column": col, "text": text}
    changes = (
        ("change-setting", "a.txt", "ready", "set", "alpha\nspindle set\n"),
        ("remove-match", "a.txt", "alpha\n", "", "spindle ready\n"),
        ("unicode-patch", "src/b.txt", "é", "λ", "λ spindle\n"),
    )
    return [
        ToolTrial("read-settings", "file.read", base, {"path": "a.txt"}, data["a.txt"]),
        ToolTrial("read-nested-unicode", "file.read", base, {"path": "src/b.txt"}, data["src/b.txt"]),
        ToolTrial("read-empty", "file.read", base, {"path": "empty.txt"}, ""),
        ToolTrial("read-missing", "file.read", base, {"path": "missing.txt"}, "FileNotFoundError", "error"),
        ToolTrial("search-literal", "file.search", base, {"path": "notes.txt", "term": "[x]"},
                  {"sha256": digest(data["notes.txt"]), "matches": note_hits}),
        ToolTrial("search-absent", "file.search", base, {"path": "a.txt", "term": "not-present"},
                  {"sha256": digest(data["a.txt"]), "matches": []}),
        ToolTrial("search-bounded", "file.search", (("many.txt", "match\n" * 12),),
                  {"path": "many.txt", "term": "match"},
                  {"sha256": digest("match\n" * 12), "matches": [{"line": i, "text": "match"} for i in range(1, 11)]}),
        ToolTrial("list-root", "file.list", base, {"directory": "."},
                  {"entries": root_entries, "truncated": False}),
        ToolTrial("list-subdirectory", "file.list", base, {"directory": "src"},
                  {"entries": [{"path": "src/b.txt", "kind": "file"}], "truncated": False}),
        ToolTrial("grep-cross-file", "file.grep", base, {"directory": ".", "term": "spindle"},
                  {"matches": [match("a.txt", 2, 1, "spindle ready"), match("notes.txt", 2, 1, "spindle [x]"),
                               match("src/b.txt", 1, 3, "é spindle")], "truncated": False}),
        ToolTrial("grep-narrow", "file.grep", base, {"directory": "src", "term": "spindle"},
                  {"matches": [match("src/b.txt", 1, 3, "é spindle")], "truncated": False}),
        ToolTrial("preview-file-change", "file.diff", base, {"path": "a.txt", "text": "alpha\nspindle set\n"},
                  {"sha256": digest(data["a.txt"]),
                   "diff": "--- original\n+++ proposed\n@@ -1,2 +1,2 @@\n alpha\n-spindle ready\n+spindle set\n",
                   "truncated": False}),
        ToolTrial("preview-empty-diff", "file.diff", base, {"path": "empty.txt", "text": ""},
                  {"sha256": digest(""), "diff": "", "truncated": False}),
        *[ToolTrial(name, "file.patch", base, patch(path, data[path], old, new),
                    {"path": path, "bytes": len(after.encode()), "before": digest(data[path]), "after": digest(after)},
                    approval="allow", changes=((path, after),)) for name, path, old, new, after in changes],
        ToolTrial("refuse-stale-patch", "file.patch", base, patch("a.txt", "", "ready", "set"),
                  "ValueError", outcome="error", approval="allow"),
        ToolTrial("refuse-ambiguous-patch", "file.patch", base, patch("notes.txt", data["notes.txt"], "[x]", "[y]"),
                  "ValueError", outcome="error", approval="allow"),
        ToolTrial("approve-new-file", "file.write", base, {"path": "new.txt", "text": "approved\n"},
                  {"path": "new.txt", "bytes": 9}, approval="allow", changes=(("new.txt", "approved\n"),)),
        ToolTrial("decline-replacement", "file.write", base, {"path": "a.txt", "text": "not approved"},
                  {"name": "file.write", "reason": "not authorized"}, outcome="denied", approval="deny"),
    ]


def _engine(ledger, ws, script):
    provider = ScriptedProvider(script)
    return Engine(ledger, ProviderRegistry({"fixture": provider}), Broker(ws.specs()),
                  workspace=ws.identity()), provider


def _turn(tool, args):
    return ModelEvent("tool", call=ToolCall(tool, args)), ModelEvent("done")


def _files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if not p.is_dir()}


async def tool_run(root, case, control):
    root = Path(root)
    ws_dir = root / "project"
    ws_dir.mkdir()
    for name, data in case.setup:
        path = ws_dir / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data.encode())
    ledger = Ledger(root / "trial.sqlite")
    ws = Workspace(ws_dir)
    task = ledger.create(case.name, scopes=case.scopes, workspace=ws.identity())
    script = {0: _DONE} if control else {0: _turn(case.tool, case.args), 1: _DONE}
    engine, _ = _engine(ledger, ws, script)
    evidence = Evidence()
    row = await engine.run(task)
    evidence.expect("initial lifecycle", row["state"], "WAITING_APPROVAL" if case.approval else "COMPLETE")
    if case.approval:
        evidence.expect("no change before approval", _files(ws_dir), {k: v.encode() for k, v in case.setup})
        pending = events_of(ledger.events(task), "tool_pending")
        if row["state"] == "WAITING_APPROVAL" and len(pending) == 1:
            ledger.approve(task, pending[0]["operation"], case.approval, "fixture-operator")
            row = await engine.run(task)
    evidence.expect("terminal lifecycle", row["state"], "COMPLETE")
    events = Ledger(root / "trial.sqlite").events(task)
    pending = events_of(events, "tool_pending")
    started = events_of(events, "tool_started")
    denied = events_of(events, "tool_denied")
    result = events_of(events, "tool_result")
    evidence.expect("exact call queued", [(e["name"], e["arguments"]) for e in pending], [(case.tool, case.args)])
    evidence.expect("execution count", len(started), int(case.outcome != "denied"))
    if case.outcome == "denied":
        evidence.expect("denial recorded with no result", (denied, result), ([case.expected], []))
    else:
        evidence.expect("no unrelated denial", denied, [])
        evidence.expect("single result from requested operation",
                        [(p["name"], p["status"], p["operation"]) for p in result],
                        [(case.tool, case.outcome, pending[0]["operation"])] if len(pending) == 1 else [None])
        if len(result) == 1:
            evidence.expect("execution and result agree", [p["operation"] for p in started], [result[0]["operation"]])
            actual = result[0].get("content")
            if case.outcome == "ok":
                try:
                    actual = json.loads(actual)
                except (TypeError, ValueError):
                    actual = object()
            else:
                actual = result[0].get("code")
            evidence.expect("exact tool observation", actual, case.expected)
    evidence.expect("exact final file bytes", _files(ws_dir),
                    {k: v.encode() for k, v in dict(case.setup + case.changes).items()})
    return evidence

_MEMORY = ("provenance-after-reopen", "recall-exact-scope", "recall-exact-workspace",
           "no-unbound-fallback", "expiry-filter", "deletion-persists", "excerpt-tail-match",
           "rank-and-cap", "approval-resume-refresh", "backup-restores-queued-context")


def _notes(provider, at):
    if len(provider.observations) <= at:
        return None, []
    message = provider.observations[at][1]["content"]
    original, sep, suffix = message.partition(_MARKER)
    if not sep:
        return original, []
    try:
        refs = json.loads(suffix)
    except ValueError:
        return original, []
    if not isinstance(refs, list) or any(
        not isinstance(ref, dict) or set(ref) != {"id", "source", "excerpt"}
        or not all(isinstance(v, str) for v in ref.values()) for ref in refs
    ):
        return original, []
    return original, refs


def _check_notes(evidence, notes, expected, label):
    original, refs = notes
    evidence.expect(label + ": original instructions", original, _PROMPT)
    expected_fields = [(key, source) for key, source, _ in expected]
    evidence.expect(label + ": exact IDs and sources", [(r["id"], r["source"]) for r in refs], expected_fields)
    evidence.expect(label + ": actual excerpt", len(refs) == len(expected)
                    and all(text in ref["excerpt"] and len(ref["excerpt"]) <= 360
                            for ref, (_, _, text) in zip(refs, expected)), True)


async def memory_run(root, case, control):
    evidence = Evidence()
    root = Path(root)
    directory = root / "project"
    directory.mkdir()
    ws = Workspace(directory)
    workspace = ws.identity()
    db = root / "trial.sqlite"
    ledger = Ledger(db)
    state = State(ledger)

    def add(label, content, *, scope="shop", space=workspace, ttl=None, moment=None):
        source = f"fixture://{label}"
        writer = state if moment is None else State(ledger, clock=lambda: moment)
        key = writer.remember(scope, source, content, ttl=ttl, workspace=space)
        return key, source, "spindle" if label == "long" else content

    if case == "rank-and-cap":
        ordered = [add(f"rank-{i}", f"spindle reference {i}", moment=100 + i) for i in range(5)]
        expected = list(reversed(ordered[1:]))
        initial = []
        if control:
            add("rank-extra", "spindle reference unexpected", moment=110)
    else:
        memo = (add("long", "background " * 80 + "spindle") if case == "excerpt-tail-match"
                else add("kept", "spindle setup 14"))
        expected = [memo]
        initial = []
        if case == "recall-exact-scope":
            add("other-scope", "spindle scope noise", scope="shop" if control else "other")
        elif case == "recall-exact-workspace":
            spare = root / "second-project"
            spare.mkdir()
            add("other-workspace", "spindle workspace noise", space=workspace if control else Workspace(spare).identity())
        elif case == "no-unbound-fallback":
            add("unbound", "spindle legacy noise", space=workspace if control else "")
        elif case == "expiry-filter":
            add("expired", "spindle expired noise", ttl=600 if control else 1, moment=None if control else 1)
        elif case == "deletion-persists":
            obsolete = add("forgotten", "spindle obsolete noise")
            if not control:
                evidence.expect("removed exact note", state.forget("shop", obsolete[0], workspace=workspace), True)
        elif case == "approval-resume-refresh":
            obsolete = add("before-review", "spindle old note before review", moment=50)
            initial = [memo, obsolete]
    scopes = (grant("shop"),)
    if case in {"provenance-after-reopen", "excerpt-tail-match"} and control:
        scopes = ()
    if case == "approval-resume-refresh":
        scopes += ("files:write",)
    task = ledger.create(_PROMPT, scopes=scopes, workspace=workspace)
    # Construct a new ledger before processing, so transient provider state
    # cannot satisfy an oracle about persisted task and memory behavior.
    ledger = Ledger(db)
    if case == "backup-restores-queued-context":
        State(ledger).schedule(task, 1, workspace=workspace)
        backup = root / "restore.sqlite"
        State(ledger).backup(backup)
        restored = Ledger(backup)
        if control:
            State(restored).forget("shop", expected[0][0], workspace=workspace)
        engine, provider = _engine(restored, ws, {0: _DONE})
        evidence.expect("worker completed restored job", (await once(State(restored), engine))["outcome"], "DONE")
        evidence.expect("original queue not consumed", [j["state"] for j in State(ledger).jobs(workspace)], ["PENDING"])
        evidence.expect("restore did not run twice", await once(State(restored), engine), {"job": None})
        ledger = restored
        at = 0
        expected_events = [{"ids": [r[0] for r in expected], "turn": 1}]
    elif case == "approval-resume-refresh":
        write = _turn("file.write", {"path": "review.txt", "text": "approved\n"})
        engine, first = _engine(ledger, ws, {0: write})
        evidence.expect("paused before reviewed write", (await engine.run(task))["state"], "WAITING_APPROVAL")
        evidence.expect("no file before approval", _files(directory), {})
        _check_notes(evidence, _notes(first, 0), initial, "before review")
        if not control:
            State(ledger).forget("shop", obsolete[0], workspace=workspace)
        ledger = Ledger(db)
        pending = events_of(ledger.events(task), "tool_pending")
        ledger.approve(task, pending[0]["operation"], "allow", "fixture-operator")
        engine, provider = _engine(ledger, ws, {1: _DONE})
        await engine.run(task)
        evidence.expect("exact file after resume", _files(directory), {"review.txt": b"approved\n"})
        expected_events = [{"ids": [r[0] for r in initial], "turn": 1},
                           {"ids": [r[0] for r in expected], "turn": 2}]
        at = 0
    else:
        engine, provider = _engine(ledger, ws, {0: _DONE})
        await engine.run(task)
        expected_events = [{"ids": [r[0] for r in expected], "turn": 1}]
        at = 0
    evidence.expect("task completed", ledger.get(task)["state"], "COMPLETE")
    _check_notes(evidence, _notes(provider, at), expected, "observed context")
    persisted = ledger.events(task)
    evidence.expect("exact persisted reference audit", events_of(persisted, "memory_context"), expected_events)
    audit = json.dumps(persisted)
    evidence.expect("no reference source in audit", "fixture://" in audit, False)
    evidence.expect("no reference body in audit", "spindle setup 14" in audit, False)
    return evidence


async def evaluate():
    tools = tool_trials()
    if len(tools) != 20 or len({item.name for item in tools}) != 20 or len(set(_MEMORY)) != 10:
        raise ValueError("qualification specification must contain 20 unique tool and 10 unique memory cases")
    rows = []
    for group, cases, run in (("tool_calls", tools, tool_run), ("memory_recovery", _MEMORY, memory_run)):
        for case in cases:
            for control in (False, True):
                started = perf_counter()
                with TemporaryDirectory(prefix="xenteck-runtime-check-") as temp:
                    evidence = await run(temp, case, control)
                rows.append({"group": group, "case": case if isinstance(case, str) else case.name,
                             "mode": ("claim_only" if group == "tool_calls" else "incorrect_path") if control else "reference",
                             "passed_oracle": evidence.passed, "expected_oracle_result": not control,
                             "checks": evidence.checks, "elapsed_ms": round((perf_counter() - started) * 1000, 2)})
    summary = {}
    for group in ("tool_calls", "memory_recovery"):
        members = [r for r in rows if r["group"] == group]
        positive, negative = ([r for r in members if r["mode"] == "reference"],
                              [r for r in members if r["mode"] != "reference"])
        summary[group] = {"cases": len(positive), "passed": sum(r["passed_oracle"] for r in positive),
                          "controls": len(negative), "controls_rejected": sum(not r["passed_oracle"] for r in negative)}
    return {"schema": 1, "suite": "xenteck-runtime-tools-memory-v1", "fixture_only": True,
            "all_expected_outcomes": all(r["passed_oracle"] == r["expected_oracle_result"] for r in rows),
            "backend": "sqlite", "summary": summary, "trials": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    report = asyncio.run(evaluate())
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report["all_expected_outcomes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
