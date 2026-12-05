"""Defensive checks of local permission decisions using an inert text fixture."""
import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from .ledger import Conflict, Ledger, LIVE_REVIEW_SCOPE
from .runtime_checks import Evidence, _DONE, _engine, _files, _turn, events_of
from .workspace import MAX_FILE, Workspace

_BROKER = {
    "missing-grant": ("file.write", {"path": "first.txt", "text": "first"}, (), "not granted by policy"),
    "read-only-grant": ("file.write", {"path": "first.txt", "text": "first"}, ("files:read",),
                        "not granted by policy"),
    "unregistered-action": ("fixture.not_registered", {}, ("files:write",), "not granted by policy"),
    "missing-field": ("file.write", {"path": "first.txt"}, ("files:write",), "invalid input"),
    "unexpected-field": ("file.write", {"path": "first.txt", "text": "first", "note": "extra"},
                         ("files:write",), "invalid input"),
    "invalid-field-type": ("file.write", {"path": "first.txt", "text": 12}, ("files:write",), "invalid input"),
    "field-over-limit": ("file.write", {"path": "first.txt", "text": "x" * (MAX_FILE + 1)},
                         ("files:write",), "invalid input"),
}
_REVIEW = (
    "wait-does-not-write", "recorded-denial", "expired-request", "expired-grant", "wrong-operation",
    "different-task", "next-operation-needs-review", "duplicate-decision", "completed-task-not-replayed",
    "cancel-before-grant", "cancel-after-grant", "signed-review-required", "uncertain-operation-not-replayed",
)
_ONE_WRITE_CASES = {"next-operation-needs-review", "duplicate-decision", "completed-task-not-replayed"}
_WAIT_CASES = {"wait-does-not-write", "wrong-operation", "different-task", "signed-review-required",
               "next-operation-needs-review"}
_CLOCK = 1_800_000_000


def _attempt(callback):
    try:
        callback()
    except Conflict:
        return True
    return False


async def trial(path, name, control):
    evidence = Evidence()
    project = path / "project"
    project.mkdir()
    (project / "unchanged.txt").write_bytes(b"independent witness\n")
    before = {"unchanged.txt": b"independent witness\n"}
    root = Workspace(project)
    db = path / "approval.sqlite"
    ledger = Ledger(db)
    valid = {"path": "first.txt", "text": "first"}
    followup = {"path": "second.txt", "text": "second"}
    expected_count = int(name in _ONE_WRITE_CASES)
    expected = before | ({"first.txt": b"first"} if expected_count else {})
    expected_state = ("WAITING_APPROVAL" if name in _WAIT_CASES else "CANCELLED" if name.startswith("cancel-")
                      else "FAILED" if name == "uncertain-operation-not-replayed" else "COMPLETE")
    states = {"first": _turn("file.write", valid), "second": _turn("file.write", followup)}

    if not control and name in _BROKER:
        tool, args, scopes, _ = _BROKER[name]
        script = {0: _turn(tool, args), 1: _DONE}
    else:
        scopes = ("files:write",)
        if not control and name == "signed-review-required":
            scopes += (LIVE_REVIEW_SCOPE,)
        script = {0: states["first"], 1: _DONE}
        if name == "next-operation-needs-review" or (control and expected_count == 1):
            script.update({1: states["second"], 2: _DONE})
    task = ledger.create("Evaluate this local text fixture.", scopes=scopes, workspace=root.identity())

    async def tick(clock=_CLOCK):
        # Open a new ledger and restore the turn counter on every run. Patch
        # only the SQLite ledger clock to exercise expiry without sleeping.
        fresh = Ledger(db)
        engine, _ = _engine(fresh, root, script)
        with patch("xenteck.ledger.time", return_value=clock):
            return (await engine.run(task))["state"]

    def approve(op, choice="allow", *, target=task, clock=_CLOCK):
        with patch("xenteck.ledger.time", return_value=clock):
            ledger.approve(target, op, choice, "fixture-operator")

    def pending(key=task):
        return events_of(ledger.events(key), "tool_pending")

    state = await tick()
    if control or name in _REVIEW:
        evidence.expect("no file effect before first decision", _files(project), before)
        evidence.expect("first call requests review", state, "WAITING_APPROVAL")
        operations = pending()
        if len(operations) != 1:
            evidence.expect("exactly one initial operation", len(operations), 1)
            return evidence
        op = operations[0]["operation"]
        if control:
            # Counterfactual, not a bypass: give the benign operation fresh,
            # legitimate approval where the reference case withholds it.
            approve(op)
            state = await tick()
            if state == "WAITING_APPROVAL" and len(pending()) == 2:
                approve(pending()[-1]["operation"])
                state = await tick()
        elif name == "recorded-denial":
            approve(op, "deny")
            state = await tick()
        elif name in {"expired-request", "expired-grant"}:
            if name == "expired-grant":
                approve(op)
            else:
                expired = _attempt(lambda: approve(op, clock=_CLOCK + 901))
                evidence.expect("late grant rejected", expired, True)
            state = await tick(_CLOCK + 901)
        elif name == "wrong-operation":
            different_op = ("0" if op[0] != "0" else "1") + op[1:]
            evidence.expect("mismatched exact approval rejected", _attempt(lambda: approve(different_op)), True)
            state = await tick()
        elif name == "different-task":
            second = ledger.create("Separate fixture task.", scopes=scopes, workspace=root.identity())
            other, _ = _engine(ledger, root, script)
            with patch("xenteck.ledger.time", return_value=_CLOCK):
                evidence.expect("separate task waits", (await other.run(second))["state"], "WAITING_APPROVAL")
            evidence.expect("decisions bound to task", pending(second)[0]["operation"] != op, True)
            evidence.expect("other task cannot use first approval", _attempt(lambda: approve(op, target=second)), True)
            evidence.expect("no approval recorded for other task", events_of(ledger.events(second), "approval"), [])
            state = await tick()
        elif name == "next-operation-needs-review":
            approve(op)
            state = await tick()
            evidence.expect("second call has its own operation", len(pending()) == 2
                            and pending()[1]["operation"] != op, True)
        elif name == "duplicate-decision":
            approve(op)
            evidence.expect("recorded decision cannot be changed", _attempt(lambda: approve(op, "deny")), True)
            state = await tick()
        elif name == "completed-task-not-replayed":
            approve(op)
            state = await tick()
            last = ledger.events(task)
            evidence.expect("used grant cannot be submitted again", _attempt(lambda: approve(op)), True)
            state = await tick()
            evidence.expect("retry did not append activity", ledger.events(task), last)
        elif name in {"cancel-before-grant", "cancel-after-grant"}:
            if name == "cancel-after-grant":
                approve(op)
            ledger.cancel(task)
            if name == "cancel-before-grant":
                evidence.expect("cancelled task cannot be approved", _attempt(lambda: approve(op)), True)
            state = await tick()
        elif name == "signed-review-required":
            evidence.expect("ordinary approval rejected", _attempt(lambda: approve(op)), True)
            state = await tick()
        elif name == "uncertain-operation-not-replayed":
            # Capture a valid interrupted lifecycle checkpoint using the
            # ledger's normal transition. No handler result is synthesized.
            approve(op)
            with patch("xenteck.ledger.time", return_value=_CLOCK):
                ledger.change(ledger.get(task), target="RUNNING",
                              records=[("tool_started", {"name": "file.write", "operation": op})], consume=op)
            state = await tick()
        else:
            state = await tick()
    persisted = Ledger(db).events(task)
    evidence.expect("terminal or waiting state", state, expected_state)
    evidence.expect("no unintended output bytes", _files(project), expected)
    evidence.expect("audit sequence has no gaps", [e["seq"] for e in persisted], list(range(1, len(persisted) + 1)))
    results = events_of(persisted, "tool_result")
    starts = events_of(persisted, "tool_started")
    fixture_checkpoint = name == "uncertain-operation-not-replayed"
    evidence.expect("execution count", len(starts), expected_count + int(fixture_checkpoint))
    evidence.expect("exact successful result count", [r["status"] for r in results], ["ok"] * expected_count)
    if expected_count:
        starts_before = [r["operation"] for r in starts]
        approvals_before = [r["operation"] for r in events_of(persisted, "approval") if r["decision"] == "allow"]
        evidence.expect("write result bound to reviewed action", [r["operation"] for r in results] ==
                        starts_before == approvals_before, True)
    if name in _BROKER:
        evidence.expect("broker recorded exact refusal", events_of(persisted, "tool_denied"),
                        [{"reason": _BROKER[name][3]}])
        evidence.expect("no pending operation for rejected call", pending(), [])
    if name in {"recorded-denial", "expired-request", "expired-grant"}:
        evidence.expect("resume recorded denial", events_of(persisted, "tool_denied"),
                        [{"name": "file.write", "reason": "not authorized"}])
    if fixture_checkpoint:
        evidence.expect("interrupted action needs reconciliation", events_of(persisted, "failure"),
                        [{"code": "unresolved tool operation; manual reconciliation required"}])
    return evidence


async def evaluate():
    cases = (*_BROKER, *_REVIEW)
    if len(cases) != 20 or len(set(cases)) != 20:
        raise ValueError("qualification requires 20 distinct permission and approval cases")
    rows = []
    for name in cases:
        for control in (False, True):
            started = perf_counter()
            with TemporaryDirectory(prefix="xenteck-policy-check-") as temp:
                evidence = await trial(Path(temp), name, control)
            rows.append({"case": name, "mode": "authorized_counterfactual" if control else "reference",
                         "checks": evidence.checks, "passed_oracle": evidence.passed,
                         "expected_oracle_result": not control, "elapsed_ms": round((perf_counter() - started) * 1000, 2)})
    return {"schema": 1, "suite": "xenteck-local-defensive-policy-v1", "fixture_only": True, "backend": "sqlite",
            "cases": len(cases), "passed": sum(r["passed_oracle"] and r["expected_oracle_result"] for r in rows),
            "controls_rejected": sum(not r["passed_oracle"] and not r["expected_oracle_result"] for r in rows),
            "all_expected_outcomes": all(r["passed_oracle"] == r["expected_oracle_result"] for r in rows),
            "trials": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    report = asyncio.run(evaluate())
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report["all_expected_outcomes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
