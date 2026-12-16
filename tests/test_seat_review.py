"""Seat review: a fresh, read-only reviewer must pass an open seat's finished work."""
import asyncio
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import time
import unittest
from uuid import uuid4

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker, ToolSpec
from xenteck.seat_agents import SeatAgents
from xenteck.seat_review import (
    DUE, INTERRUPTED, MARKER, MAX_BRIEF, MAX_REJECTIONS, NUDGE, RESULT, SCOPE, STARTED, brief, due, nudge,
    scopes_for, started, verdict,
)
from unittest.mock import patch
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

OPEN = ("files:read", "files:write", OPEN_SEAT, "seat:summary", SCOPE)
REVIEWER = "You are reviewing another model's finished work"


def call(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class Desk:
    """One model profile playing both seat and reviewer, told apart by the task prompt.

    seat: {turn: events}; reviews: one {turn: events} script per review, in order."""

    def __init__(self, seat, reviews):
        self.seat, self.reviews, self.review = seat, list(reviews), -1
        self.seen = []  # (is reviewer, messages, tool names)

    async def generate(self, messages, tools, settings):
        reviewer = messages[1]["content"].startswith(REVIEWER)
        self.seen.append((reviewer, list(messages), [tool["name"] for tool in tools]))
        if reviewer:
            if settings.prior_turns == 0:
                self.review += 1
            script = self.reviews[min(self.review, len(self.reviews) - 1)]
        else:
            script = self.seat
        item = script.get(settings.prior_turns, script.get("*", (ModelEvent("done"),)))
        for event in item:
            if isinstance(event, float):
                await asyncio.sleep(event)
                continue
            yield event

    def messages(self, reviewer):
        return [messages for flag, messages, _ in self.seen if flag is reviewer]


class SeatReview(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.verified = []

    def engine(self, desk, extra=(), governance=None, review=True):
        async def verifier(row, events):
            self.verified.append(row["id"])
            return True

        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": desk}),
                        Broker([*self.ws.specs(), *extra]), workspace=self.ws.identity(), verifier=verifier,
                        governance=governance)
        engine.review = review
        return engine

    def start(self, engine, scopes=OPEN):
        return engine.ledger.create("fix the greeting", scopes=scopes, workspace=self.ws.identity(),
                                    profile="fixture", max_turns=30)

    def kinds(self, engine, task, kind):
        return [e["payload"] for e in engine.ledger.events(task) if e["kind"] == kind]

    def tasks(self):
        with sqlite3.connect(self.root / "ledger.sqlite") as db:
            return {row[0]: row[1:] for row in db.execute("SELECT id, state, scopes, prompt FROM task")}

    def test_reviewer_passes_finished_work_before_it_is_verified(self):
        desk = Desk({0: (call("file.write", path="hello.txt", text="hello"), ModelEvent("done")),
                     1: say("Done: hello.txt says hello.")},
                    [{0: (call("file.read", path="hello.txt"), ModelEvent("done")),
                      1: say("VERDICT: PASS\nhello.txt says hello.")}])
        engine = self.engine(desk)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(row["turns"], 2)  # the review is not a seat turn
        self.assertEqual(len(self.kinds(engine, task, DUE)), 1)
        result, = self.kinds(engine, task, RESULT)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(self.verified[-1], task)  # the ordinary verifier still runs, after the review
        state, scopes, prompt = self.tasks()[result["task"]]
        self.assertEqual(state, "COMPLETE")
        self.assertEqual(set(json.loads(scopes)), {"files:read", OPEN_SEAT, "seat:summary"})
        self.assertIn('"hello.txt"', prompt)
        self.assertIn("Done: hello.txt says hello.", prompt)
        # The reviewer was offered no write, shell, plan, subagent or review tools.
        for _, _, tools in [item for item in desk.seen if item[0]]:
            self.assertNotIn("file.write", tools)
            self.assertNotIn("file.patch", tools)
        print("A fresh read-only reviewer passed the seat's finished work before it was accepted")

    def test_rejection_findings_reach_the_seat_which_fixes_and_passes(self):
        desk = Desk({0: (call("file.write", path="hello.txt", text="helo"), ModelEvent("done")),
                     1: say("Done."),
                     2: (call("file.write", path="hello.txt", text="hello"), ModelEvent("done")),
                     3: say("Fixed the typo.")},
                    [{0: say("VERDICT: FAIL\nhello.txt says helo, not hello.")},
                     {0: say("VERDICT: PASS")}])
        engine = self.engine(desk)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual((self.work / "hello.txt").read_text(), "hello")
        self.assertEqual([r["verdict"] for r in self.kinds(engine, task, RESULT)], ["fail", "pass"])
        after = desk.messages(False)[2]  # the seat's turn right after the rejection
        self.assertIn(MARKER.strip(), after[1]["content"])
        self.assertIn("hello.txt says helo, not hello.", after[1]["content"])
        self.assertEqual(after[-1], {"role": "user", "content": NUDGE})
        later = desk.messages(False)[3]
        self.assertNotEqual(later[-1], {"role": "user", "content": NUDGE})
        self.assertIn("hello.txt says helo, not hello.", later[1]["content"])  # findings stay in view
        print("A rejected review sent its findings back to the seat, which fixed the work and passed")

    def test_repeated_rejections_fail_the_task_instead_of_trusting_the_seat(self):
        desk = Desk({"*": say("It is done, trust me.")}, [{0: say("VERDICT: FAIL\nnothing was changed")}])
        engine = self.engine(desk)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(self.kinds(engine, task, "failure")[-1]["code"], "review rejected")
        self.assertEqual(len(self.kinds(engine, task, RESULT)), MAX_REJECTIONS)
        self.assertNotIn(task, self.verified)

    def test_no_verdict_line_and_attempted_writes_count_as_rejections(self):
        desk = Desk({0: (call("file.write", path="a.txt", text="a"), ModelEvent("done")), "*": say("Done.")},
                    [{0: say("Looks fine to me.\nVERDICT: PASS")},
                     {0: (call("file.write", path="a.txt", text="reviewer was here"), ModelEvent("done")),
                      1: say("I fixed it myself.")},
                     {0: say("VERDICT: PASS")}])
        engine = self.engine(desk)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual([r["verdict"] for r in self.kinds(engine, task, RESULT)], ["unreadable", "unreadable", "pass"])
        self.assertEqual((self.work / "a.txt").read_text(), "a")
        second = self.kinds(engine, task, RESULT)[1]["task"]
        denied = [e for e in engine.ledger.events(second) if e["kind"] == "tool_denied"]
        self.assertEqual(len(denied), 1)

    def test_a_reviewer_that_does_not_finish_is_a_rejection(self):
        desk = Desk({0: (call("file.write", path="a.txt", text="a"), ModelEvent("done")), "*": say("Done.")},
                    [{"*": (call("file.read", path="a.txt"), ModelEvent("done"))}, {0: say("VERDICT: PASS")}])
        engine = self.engine(desk)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        first = self.kinds(engine, task, RESULT)[0]
        self.assertEqual((first["verdict"], first["state"]), ("unfinished", "FAILED"))  # turn budget ran out

    def test_cancel_during_review_cancels_seat_and_reviewer(self):
        desk = Desk({0: say("Done.")}, [{0: (30.0, ModelEvent("done"))}])
        engine = self.engine(desk)
        task = self.start(engine)

        async def scenario():
            running = asyncio.create_task(engine.run(task))
            for _ in range(100):
                await asyncio.sleep(0.05)
                if self.kinds(engine, task, STARTED):
                    break
            await asyncio.sleep(0.3)
            engine.ledger.cancel(task)
            return await asyncio.wait_for(running, 10)

        self.assertEqual(asyncio.run(scenario())["state"], "CANCELLED")
        child = self.kinds(engine, task, STARTED)[0]["task"]
        self.assertEqual(self.tasks()[child][0], "CANCELLED")
        self.assertEqual(self.kinds(engine, task, RESULT), [])

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_a_hold_raised_during_review_stops_reviewer_and_seat(self):
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])

        async def trip():
            command = ControlCommand(system, gate.open_generation()["generation"], "trigger", "threshold_reached",
                                     uuid4().hex, int(time()) + 45)
            gate.submit(command, keys[0].sign(command.signable()))
            return "tripped"

        extra = [ToolSpec("fixture.trip", "Raises the hold", {}, "files:read", "allow", trip)]
        desk = Desk({0: say("Done."), 1: (call("file.write", path="after.txt", text="x"), ModelEvent("done"))},
                    [{0: (call("fixture.trip"), ModelEvent("done")), 1: say("VERDICT: PASS")}])
        engine = self.engine(desk, extra=extra, governance=gate)
        task = self.start(engine)
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        child = self.kinds(engine, task, STARTED)[0]["task"]
        self.assertEqual(self.tasks()[child][0], "CANCELLED")
        self.assertEqual(self.kinds(engine, task, RESULT), [])
        self.assertEqual(self.kinds(engine, task, INTERRUPTED), [{"task": child}])
        self.assertIsNone(started(engine.ledger.events(task)))  # a resumed run starts a fresh reviewer
        self.assertTrue(due(engine.ledger.events(task)))
        self.assertNotIn(task, self.verified)
        self.assertFalse((self.work / "after.txt").exists())
        print("A governance hold raised during a review stopped the reviewer and the seat")

    def test_a_review_that_cannot_start_is_recorded_not_raised(self):
        desk = Desk({"*": say("Done.")}, [{0: say("VERDICT: PASS")}])
        engine = self.engine(desk)
        task = self.start(engine)
        with patch("xenteck.seat_review.brief", return_value=""):  # the ledger refuses an empty prompt
            row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        results = self.kinds(engine, task, RESULT)
        self.assertEqual(len(results), MAX_REJECTIONS)
        self.assertEqual({(r["verdict"], r["state"]) for r in results}, {("unfinished", "NOT_STARTED")})
        self.assertIn("(the review could not start)", desk.messages(False)[1][1]["content"])

    def test_without_the_scope_nothing_changes(self):
        # Turn 1 answers the working brief's one nudge (seat_brief.py) after a text-only first answer.
        desk = Desk({0: say("Done."), 1: say("Done.")}, [{0: say("VERDICT: FAIL")}])
        engine = self.engine(desk)
        task = self.start(engine, scopes=tuple(s for s in OPEN if s != SCOPE))
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual(self.kinds(engine, task, DUE), [])
        self.assertFalse(any(flag for flag, _, _ in desk.seen))

    def test_a_seat_with_the_scope_on_a_runtime_without_review_fails_closed(self):
        engine = self.engine(Desk({0: say("Done.")}, [{}]), review=False)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(self.kinds(engine, task, "failure")[-1]["code"], "seat review is not configured in this runtime")

    def test_subagents_are_not_reviewed_on_their_own(self):
        desk = Desk({0: (call("agent.run", prompt="helper"), ModelEvent("done")), 1: say("Done.")},
                    [{0: say("VERDICT: PASS")}])
        engine = self.engine(desk)
        spec = SeatAgents(engine).spec()
        engine.broker.specs[spec.name] = spec
        task = self.start(engine, scopes=OPEN + ("seat:agents",))
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        helper = next(fields for fields in self.tasks().values() if fields[2] == "helper")
        self.assertNotIn(SCOPE, json.loads(helper[1]))
        self.assertNotIn("seat:agents", scopes_for(OPEN + ("seat:agents", "shell:run", "files:write")))

    def test_operator_flag_decides_the_scope(self):
        for flag in (False, True):
            _, engine = build_runtime(self.root / f"state-{flag}" / "ledger.sqlite", self.ws, seat_review=flag)
            self.assertEqual(SCOPE in open_seat_scopes(engine), flag)
        with self.assertRaises(ValueError):
            build_runtime(self.root / "none" / "ledger.sqlite", None, seat_review=True)

    def test_helpers(self):
        self.assertEqual(verdict("VERDICT: PASS\nfine"), "pass")
        self.assertEqual(verdict("  VERDICT: FAIL  \nbad"), "fail")
        self.assertEqual(verdict("verdict: pass"), "unreadable")
        self.assertEqual(verdict("PASS"), "unreadable")
        events = [{"kind": "assistant", "payload": {"content": "done"}}, {"kind": DUE, "payload": {}}]
        self.assertTrue(due(events))
        self.assertIsNone(started(events))
        events.append({"kind": STARTED, "payload": {"task": "child"}})
        self.assertEqual(started(events), "child")
        events.append({"kind": RESULT, "payload": {"verdict": "fail", "text": "no"}})
        self.assertFalse(due(events))
        self.assertEqual(nudge(events), {"role": "user", "content": NUDGE})
        events.append({"kind": "assistant", "payload": {"content": "again"}})
        self.assertIsNone(nudge(events))
        shell = [{"kind": "assistant", "payload": {"content": "running"}},
                 {"kind": "tool_pending", "payload": {"name": "shell.run", "arguments": {"command": "pytest"},
                                                      "operation": "op1"}},
                 {"kind": "tool_result", "payload": {"name": "shell.run", "status": "ok", "operation": "op1",
                                                     "content": json.dumps({"exit_code": 1, "output": "x"})}},
                 {"kind": "tool_pending", "payload": {"name": "shell.start", "arguments": {"command": "make"},
                                                      "operation": "op2"}},
                 {"kind": "tool_result", "payload": {"name": "shell.start", "status": "ok", "operation": "op2",
                                                     "content": json.dumps({"job": "job-1", "running": True})}},
                 {"kind": "assistant", "payload": {"content": "all green"}}]
        text = brief({"prompt": "make tests pass"}, shell)
        self.assertIn('{"command": "pytest", "exit_code": 1}, {"command": "make", "exit_code": "background job"}', text)
        self.assertIn('"all green"', text)
        self.assertTrue(text.startswith(REVIEWER))
        events = [{"kind": DUE, "payload": {}}, {"kind": STARTED, "payload": {"task": "c"}},
                  {"kind": INTERRUPTED, "payload": {"task": "c"}}]
        self.assertIsNone(started(events))
        self.assertTrue(due(events))

    def test_brief_fits_its_budget_however_much_the_seat_did(self):
        events = []
        for index in range(300):
            events += [{"kind": "tool_pending", "payload": {"name": "file.write", "operation": f"w{index}",
                                                            "arguments": {"path": f"d/{index:04}/" + "p" * 900}}},
                       {"kind": "tool_result", "payload": {"name": "file.write", "status": "ok", "operation": f"w{index}"}}]
        for index in range(60):
            events += [{"kind": "tool_pending", "payload": {"name": "shell.run", "operation": f"s{index}",
                                                            "arguments": {"command": "c" * 400}}},
                       {"kind": "tool_result", "payload": {"name": "shell.run", "status": "ok", "operation": f"s{index}",
                                                           "content": json.dumps({"exit_code": 0})}}]
        events.append({"kind": "assistant", "payload": {"content": "a" * 20_000}})
        row = {"prompt": "p" * 32_000}
        for limit in (4_000, 30_000, 10 ** 6):
            text = brief(row, events, limit)
            self.assertLessEqual(len(text.encode()), min(limit, MAX_BRIEF))
            self.assertTrue(text.startswith(REVIEWER))
        self.assertIn("more files left out", brief(row, events, 4_000))


if __name__ == "__main__":
    unittest.main()
