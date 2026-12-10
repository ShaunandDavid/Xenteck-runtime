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
from xenteck.seat_agents import CALLER, NAME, SCOPE, SeatAgents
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


if __name__ == "__main__":
    unittest.main()
