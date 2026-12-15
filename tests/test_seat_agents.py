"""Seat subagents: an open seat hands work to a fresh copy of itself and gets the answer back."""
import asyncio
import json
import os
from pathlib import Path
from time import time
from uuid import uuid4
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker, ToolSpec
from xenteck.state import State

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None
from xenteck.seat_agents import (
    CALLER, INBOX, MAX_CHILDREN, MAX_MESSAGE, MESSAGE, MESSAGE_SCOPE, NAME, SCOPE, START, WAIT, SeatAgents,
)
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)


def call(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class ByPrompt:
    """One model profile whose scripts are chosen by the task prompt, as a real model would read it."""

    def __init__(self, scripts):
        self.providers = {prompt: ScriptedProvider(script) for prompt, script in scripts.items()}

    async def generate(self, messages, tools, settings):
        provider = self.providers[messages[1]["content"].split("\n")[0]]
        async for item in provider.generate(messages, tools, settings):
            yield item


class SeatAgentsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, scripts, wall=30, extra=(), governance=None):
        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": ByPrompt(scripts)}),
                        Broker([*self.ws.specs(), *extra]), workspace=self.ws.identity(), wall_seconds=wall,
                        governance=governance)
        spec = SeatAgents(engine).spec()
        engine.broker.specs[spec.name] = spec
        return engine

    def start(self, engine, scopes=OPEN, prompt="lead"):
        return engine.ledger.create(prompt, scopes=scopes, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=20)

    def test_parent_delegates_and_reads_the_childs_answer(self):
        engine = self.engine({
            "lead": {0: (call(NAME, prompt="helper: write notes.txt", turns=5), ModelEvent("done")),
                     1: say("child said it is done")},
            "helper: write notes.txt": {0: (call("file.write", path="notes.txt", text="from the child"),
                                            ModelEvent("done")),
                                        1: say("wrote notes.txt")},
        })
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        [result] = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        answer = json.loads(result["content"])
        self.assertEqual((answer["state"], answer["turns"], answer["output"]), ("COMPLETE", 2, "wrote notes.txt"))
        child = engine.ledger.get(answer["task"])
        self.assertEqual((child["max_turns"], child["profile"], child["workspace"]), (5, "fixture", self.ws.identity()))
        self.assertEqual(json.loads(child["scopes"]), sorted(["files:read", "files:write", OPEN_SEAT]))
        self.assertEqual((self.work / "notes.txt").read_text(), "from the child")
        self.assertIsNone(CALLER.get())
        print("An open seat handed work to a subagent, which wrote the workspace and returned its answer")

    def test_children_cannot_start_children(self):
        engine = self.engine({
            "lead": {0: (call(NAME, prompt="helper: go deeper"), ModelEvent("done")), 1: say("ok")},
            "helper: go deeper": {0: (call(NAME, prompt="grandchild"), ModelEvent("done")), 1: say("refused")},
        })
        task = self.start(engine)
        asyncio.run(engine.run(task))
        [result] = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        child = json.loads(result["content"])["task"]
        self.assertIn("tool_denied", [e["kind"] for e in engine.ledger.events(child)])
        import sqlite3
        with sqlite3.connect(self.root / "ledger.sqlite") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM task WHERE prompt='grandchild'").fetchone()[0], 0)

    def test_cancelling_the_parent_cancels_the_running_child(self):
        engine = self.engine({
            "lead": {0: (call(NAME, prompt="helper: slow"), ModelEvent("done"))},
            "helper: slow": {},
        })
        slow = engine.providers.resolve("fixture").providers["helper: slow"]

        async def stall(messages, tools, settings):
            await asyncio.sleep(30)
            yield ModelEvent("done")

        slow.generate = stall
        task = self.start(engine)

        async def scenario():
            running = asyncio.create_task(engine.run(task))
            for _ in range(100):
                await asyncio.sleep(0.05)
                children = [e for e in engine.ledger.events(task) if e["kind"] == "tool_started"]
                if children:
                    break
            await asyncio.sleep(0.3)
            engine.ledger.cancel(task)
            return await asyncio.wait_for(running, 10)

        self.assertEqual(asyncio.run(scenario())["state"], "CANCELLED")
        import sqlite3
        with sqlite3.connect(self.root / "ledger.sqlite") as db:
            states = dict(db.execute("SELECT prompt, state FROM task").fetchall())
        self.assertEqual(states["helper: slow"], "CANCELLED")

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_a_hold_raised_inside_a_child_stops_child_and_parent(self):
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
        engine = self.engine({
            "lead": {0: (call(NAME, prompt="helper: trip"), call("file.write", path="parent.txt", text="x"),
                         ModelEvent("done"))},
            "helper: trip": {0: (call("fixture.trip"), call("file.write", path="child.txt", text="x"),
                                 ModelEvent("done"))},
        }, extra=extra, governance=gate)
        task = self.start(engine)
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        self.assertFalse((self.work / "child.txt").exists())
        self.assertFalse((self.work / "parent.txt").exists())
        import sqlite3
        with sqlite3.connect(self.root / "ledger.sqlite") as db:
            self.assertEqual(db.execute("SELECT state FROM task WHERE prompt='helper: trip'").fetchone()[0], "CANCELLED")
        print("A governance hold raised inside a subagent stopped the subagent and its parent")

    def test_worker_can_lease_an_open_seat_run(self):
        state = State(Ledger(self.root / "lease.sqlite"))
        for seconds in (3_630, 86_460):
            self.assertIsNone(state.claim(seconds))
        with self.assertRaises(ValueError):
            state.claim(86_461)

    def test_only_open_seats_and_running_tasks_get_subagents(self):
        engine = self.engine({"lead": {0: (call(NAME, prompt="helper: x"), ModelEvent("done")), 1: say("ok")}})
        task = self.start(engine, scopes=("files:read",))
        asyncio.run(engine.run(task))
        self.assertNotIn("tool_result", [e["kind"] for e in engine.ledger.events(task)])
        with self.assertRaises(ValueError):
            asyncio.run(engine.broker.specs[NAME].handler(prompt="no caller"))
        _, runtime = build_runtime(self.root / "b.sqlite", self.ws, None)
        self.assertIn(NAME, runtime.broker.specs)
        self.assertIn(SCOPE, open_seat_scopes(runtime))


TEAM = (*OPEN, MESSAGE_SCOPE)


class Desk:
    """Scripts chosen by the task prompt's first line. A step is a tuple of events or a
    function of the newest tool result (the tool's own JSON), sync or async."""

    def __init__(self, scripts):
        self.scripts, self.started = scripts, {}

    async def generate(self, messages, tools, settings):
        prompt = messages[1]["content"].split("\n")[0]
        self.started.setdefault(prompt, asyncio.Event()).set()
        step = self.scripts[prompt].get(settings.prior_turns, (ModelEvent("done"),))
        if callable(step):
            step = step(newest(messages))
            if asyncio.iscoroutine(step):
                step = await step
        for item in step:
            yield item


def newest(messages):
    for message in reversed(messages):
        if message.get("role") == "tool":
            record = json.loads(message["content"])
            return json.loads(record["content"]) if "content" in record else record
    return None


class SeatTeamTests(unittest.TestCase):
    """Row 13: children that work at the same time, and messages between working seats."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, scripts, wall=30, extra=(), governance=None):
        desk = Desk(scripts)
        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": desk}),
                        Broker([*self.ws.specs(), *extra]), workspace=self.ws.identity(), wall_seconds=wall,
                        governance=governance)
        agents = SeatAgents(engine)
        for spec in agents.specs():
            engine.broker.specs[spec.name] = spec
        engine.releases.append(agents.release)
        return engine, desk, agents

    def start(self, engine, scopes=TEAM, prompt="lead"):
        return engine.ledger.create(prompt, scopes=scopes, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=20)

    def results(self, engine, task, name):
        return [json.loads(e["payload"]["content"]) if e["payload"].get("status") == "ok" else e["payload"]
                for e in engine.ledger.events(task) if e["kind"] == "tool_result" and e["payload"]["name"] == name]

    def children(self, engine, task):
        return [r["task"] for r in self.results(engine, task, START) if "task" in r]

    def test_two_children_started_in_one_turn_work_at_the_same_time(self):
        # child-a cannot finish until child-b has begun: run one after another, this deadlocks.
        holder = {}

        async def after_b(_):
            await asyncio.wait_for(holder["desk"].started.setdefault("child-b", asyncio.Event()).wait(), 10)
            return say("a done")

        engine, desk, _ = self.engine({
            "lead": {0: (call(START, prompt="child-a"), call(START, prompt="child-b", turns=4), ModelEvent("done")),
                     1: lambda _: (call(WAIT, task=holder["kids"]()[0], wait=20), ModelEvent("done")),
                     2: lambda _: (call(WAIT, task=holder["kids"]()[1], wait=20), ModelEvent("done")),
                     3: say("both back")},
            "child-a": {0: (call("file.write", path="a.txt", text="a"), ModelEvent("done")), 1: after_b},
            "child-b": {0: (call("file.write", path="b.txt", text="b"), ModelEvent("done")), 1: say("b done")},
        })
        holder["desk"] = desk
        task = self.start(engine)
        holder["kids"] = lambda: self.children(engine, task)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        started = self.results(engine, task, START)
        self.assertEqual([r["running"] for r in started], [True, True])
        waited = self.results(engine, task, WAIT)
        self.assertEqual([(w["state"], w["running"], w["output"]) for w in waited],
                         [("COMPLETE", False, "a done"), ("COMPLETE", False, "b done")])
        a, b = (engine.ledger.get(kid) for kid in holder["kids"]())
        self.assertEqual((a["max_turns"], b["max_turns"]), (100, 4))
        self.assertEqual(json.loads(a["scopes"]), sorted(["files:read", "files:write", OPEN_SEAT, MESSAGE_SCOPE]))
        self.assertEqual(((self.work / "a.txt").read_text(), (self.work / "b.txt").read_text()), ("a", "b"))
        print("Two subagents started in one turn worked at the same time and both answers came back")

    def test_working_seats_message_their_parent_and_siblings(self):
        holder = {}

        def kids():
            return self.children(engine, holder["task"])

        def heard(inbox):
            return say("heard " + "|".join(m["text"] for m in inbox["messages"]))

        engine, _, _ = self.engine({
            "lead": {0: (call(START, prompt="child-a"), call(START, prompt="child-b"), ModelEvent("done")),
                     1: lambda _: (call(MESSAGE, to=kids()[0], text="from lead"), ModelEvent("done")),
                     2: (call(INBOX, wait=20), ModelEvent("done")),
                     3: lambda _: (call(WAIT, task=kids()[0], wait=20), ModelEvent("done")),
                     4: lambda _: (call(WAIT, task=kids()[1], wait=20), ModelEvent("done")),
                     5: (call(INBOX), ModelEvent("done")),
                     6: say("all heard")},
            # child-a reads the parent's message, then tells its sibling and its parent.
            "child-a": {0: (call(INBOX, wait=20), ModelEvent("done")),
                        1: lambda _: (call(MESSAGE, to=kids()[1], text="from a"),
                                      call(MESSAGE, to=holder["task"], text="a to lead"), ModelEvent("done")),
                        2: say("a done")},
            "child-b": {0: (call(INBOX, wait=20), ModelEvent("done")), 1: heard},
        })
        task = holder["task"] = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        a, b = kids()
        [lead_heard, lead_again] = self.results(engine, task, INBOX)
        self.assertEqual(lead_heard["messages"], [{"from": a, "text": "a to lead"}])
        self.assertEqual(lead_again["messages"], [])  # each message is read once
        [a_heard] = self.results(engine, a, INBOX)
        self.assertEqual(a_heard["messages"], [{"from": task, "text": "from lead"}])
        self.assertEqual([w["output"] for w in self.results(engine, task, WAIT)], ["a done", "heard from a"])
        sent = self.results(engine, task, MESSAGE) + self.results(engine, a, MESSAGE)
        self.assertTrue(all(s["running"] for s in sent))
        print("Working seats exchanged messages with their parent and a sibling, each read once")

    def test_messages_stay_inside_the_family_and_reach_only_working_seats(self):
        holder = {}

        def kids():
            return self.children(engine, holder["task"])

        engine, _, agents = self.engine({
            "lead": {0: (call(START, prompt="child-a"), ModelEvent("done")),
                     1: lambda _: (call(WAIT, task=kids()[0], wait=20), ModelEvent("done")),
                     2: lambda _: (call(MESSAGE, to=kids()[0], text="too late"), ModelEvent("done")),
                     3: lambda _: (call(MESSAGE, to=holder["stranger"], text="hi"), ModelEvent("done")),
                     4: lambda _: (call(MESSAGE, to=holder["task"], text="me"), ModelEvent("done")),
                     5: lambda _: (call(MESSAGE, to="f" * 32, text="nobody"), ModelEvent("done")),
                     6: say("refused")},
            "child-a": {0: say("a done")},
            "stranger": {0: say("idle")},
        })
        holder["stranger"] = self.start(engine, prompt="stranger")
        task = holder["task"] = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        refusals = [r for r in self.results(engine, task, MESSAGE)]
        self.assertEqual([r["status"] for r in refusals], ["error"] * 4)
        self.assertEqual([e["kind"] for e in engine.ledger.events(holder["stranger"])], ["state"])
        token = CALLER.set((task, None))
        try:
            for text in ("", "nul\0byte", "x" * (MAX_MESSAGE + 1)):
                with self.assertRaisesRegex(ValueError, "bytes of text without NUL"):
                    asyncio.run(agents.message(to=kids()[0], text=text))
            with self.assertRaisesRegex(ValueError, "only your parent, your subagents or their siblings"):
                asyncio.run(agents.message(to=holder["stranger"], text="hi"))
            with self.assertRaisesRegex(ValueError, "has finished"):
                asyncio.run(agents.message(to=kids()[0], text="too late"))
            with self.assertRaisesRegex(ValueError, "32-character task id"):
                asyncio.run(agents.message(to="child-a", text="by name"))
        finally:
            CALLER.reset(token)
        with self.assertRaises(ValueError):
            asyncio.run(agents.inbox())  # no running task
        print("Messages to finished, unrelated, unknown or the sending seat itself were refused")

    def test_background_children_belong_to_their_parent_and_are_bounded(self):
        holder = {}
        gate = asyncio.Event()

        async def stall(_):
            await gate.wait()
            return say("released")

        script = {0: tuple(call(START, prompt="child") for _ in range(MAX_CHILDREN + 1)) + (ModelEvent("done"),),
                  1: lambda _: gate.set() or (ModelEvent("done"),)}
        engine, _, agents = self.engine({"lead": script, "child": {0: stall}, "other": {
            0: lambda _: (call(WAIT, task=holder["kids"][0]), ModelEvent("done")),
            1: (call(START, prompt="child"), ModelEvent("done")), 2: say("other done")}})
        task = self.start(engine)
        holder["kids"] = []
        asyncio.run(engine.run(task))
        outcomes = self.results(engine, task, START)
        self.assertEqual([("task" in r) for r in outcomes], [True] * MAX_CHILDREN + [False])
        holder["kids"] = self.children(engine, task)
        other = self.start(engine, prompt="other", scopes=(*TEAM,))
        asyncio.run(engine.run(other))
        [refused] = self.results(engine, other, WAIT)
        self.assertEqual(refused["status"], "error")  # not its child
        child_scopes = json.loads(engine.ledger.get(holder["kids"][0])["scopes"])
        self.assertNotIn(SCOPE, child_scopes)  # children start no children of their own
        self.assertIn(MESSAGE_SCOPE, child_scopes)
        self.assertEqual(agents.children, {})

    def test_the_parents_run_end_stops_its_background_children(self):
        async def forever(_):
            await asyncio.sleep(60)
            return say("never")

        engine, _, agents = self.engine({
            "lead": {0: (call(START, prompt="child-slow"), ModelEvent("done")), 1: say("leaving early")},
            "child-slow": {0: (call("file.write", path="slow.txt", text="s"), ModelEvent("done")), 1: forever},
        })
        task = self.start(engine)

        async def scenario():
            row = await asyncio.wait_for(engine.run(task), 20)
            return row, self.children(engine, task)

        row, [kid] = asyncio.run(scenario())
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(engine.ledger.get(kid)["state"], "CANCELLED")
        self.assertEqual(agents.children, {})
        print("A parent's run ended and its background subagent was stopped with it")

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_a_hold_stops_background_children_and_the_parent(self):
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
        holder = {}
        engine, _, agents = self.engine({
            "lead": {0: (call(START, prompt="child-trip"), ModelEvent("done")),
                     1: lambda _: (call(WAIT, task=holder["kids"]()[0], wait=20),
                                   call("file.write", path="parent.txt", text="x"), ModelEvent("done"))},
            "child-trip": {0: (call("fixture.trip"), call("file.write", path="child.txt", text="x"),
                               ModelEvent("done"))},
        }, extra=extra, governance=gate)
        task = self.start(engine, scopes=(*TEAM,))
        holder["kids"] = lambda: self.children(engine, task)
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        self.assertFalse((self.work / "child.txt").exists())
        self.assertFalse((self.work / "parent.txt").exists())
        [kid] = holder["kids"]()
        self.assertEqual(engine.ledger.get(kid)["state"], "CANCELLED")
        self.assertEqual(agents.children, {})
        print("A governance hold raised inside a background subagent stopped it and its parent")

    def test_runtime_offers_the_team_tools(self):
        _, runtime = build_runtime(self.root / "b.sqlite", self.ws, None)
        for name in (NAME, START, WAIT, MESSAGE, INBOX):
            self.assertIn(name, runtime.broker.specs)
        self.assertIn(MESSAGE_SCOPE, open_seat_scopes(runtime))
        self.assertTrue(any(getattr(release, "__self__", None).__class__ is SeatAgents
                            for release in runtime.releases))
        with self.assertRaises(ValueError):
            asyncio.run(runtime.broker.specs[START].handler(prompt="no caller"))


if __name__ == "__main__":
    unittest.main()
