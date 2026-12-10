"""Seat freedom: large budgets, several tool calls per turn, and handing a task to another model."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.cli import build_runtime
from xenteck.engine import MAX_CALLS_PER_TURN, Engine, exclusively
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Conflict, Ledger, WorkerBusy
from xenteck.models import OPEN_SEAT_LIMITS, ModelEvent, ProfileLimits, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.ollama import OllamaProvider, wire_options
from xenteck.ollama import _wire_name
from xenteck.policy import Broker, OPEN_SEAT, ToolSpec, operation_hash
from xenteck.agent_context import PROFILE as AGENT_PROFILE
from xenteck.skill_context import PROFILE as SKILL_PROFILE
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT)
SAY_DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))


def call(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments))


def turn(*calls):
    return (*calls, ModelEvent("done"))


def write(path, text="x"):
    return call("file.write", path=path, text=text)


class Escape(BaseException):
    """Stands in for a worker killed mid-tool: nothing records a result."""


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.db = self.root / "ledger.sqlite"

    def engine(self, providers, *, extra=(), limits=None, governance=None):
        return Engine(Ledger(self.db), ProviderRegistry(providers, profile_limits=limits),
                      Broker([*self.ws.specs(), *extra]), workspace=self.ws.identity(), governance=governance)

    def start(self, engine, scopes=OPEN, profile="fixture"):
        return engine.ledger.create("build it", scopes=scopes, workspace=self.ws.identity(), profile=profile)

    def events(self, engine, task, kind):
        return [event["payload"] for event in engine.ledger.events(task) if event["kind"] == kind]


class Budgets(Base):
    def test_open_budget_reaches_the_local_model_and_standard_stays_put(self):
        _, standard = build_runtime(self.root / "a.sqlite", self.ws, "fixture-model")
        self.assertEqual(standard.wall_seconds, 30)
        self.assertEqual(standard.providers.limits_for("local"), ProfileLimits())
        self.assertEqual(standard.providers.resolve("local").timeout, 10)

        _, opened = build_runtime(self.root / "b.sqlite", self.ws, "fixture-model", seat_budget="open")
        self.assertEqual(opened.wall_seconds, 3600)
        self.assertEqual(opened.providers.limits_for("local"), OPEN_SEAT_LIMITS)
        self.assertEqual(opened.providers.resolve("local").timeout, 300)
        self.assertEqual(opened.providers.limits_for("fixture"), ProfileLimits())

        _, chosen = build_runtime(self.root / "c.sqlite", self.ws, None, wall_seconds=7200)
        self.assertEqual(chosen.wall_seconds, 7200)
        for bad in (0, 86_401, "60", True):
            with self.assertRaises(ValueError):
                build_runtime(self.root / "d.sqlite", self.ws, None, wall_seconds=bad)
        with self.assertRaises(ValueError):
            build_runtime(self.root / "e.sqlite", self.ws, None, seat_budget="unlimited")

    def test_wire_windows_grow_with_the_budget_and_never_shrink(self):
        registry = ProviderRegistry({"local": ScriptedProvider({})}, profile_limits={"local": OPEN_SEAT_LIMITS})
        self.assertEqual(wire_options(registry.settings_for("local", prior_turns=0)),
                         {"num_ctx": 109_227, "num_predict": 16_384})
        small = ProviderRegistry({"local": ScriptedProvider({})}, context_bytes={"local": 512})
        self.assertEqual(wire_options(small.settings_for("local", prior_turns=0)), {"num_ctx": 8000, "num_predict": 2000})

    def test_open_budget_asks_for_one_whole_reply_and_accepts_a_long_one(self):
        long_answer = "word " * 12_000
        requests = []

        def transport(body):
            requests.append(body)
            if not body["stream"]:
                return [json.dumps({"done": True, "message": {"content": long_answer}})]
            # A streamed reply this long would be one frame per token.
            return [json.dumps({"done": False, "message": {"content": "word "}})] * 12_000 + [
                json.dumps({"done": True, "message": {"content": ""}})]

        def run(limits):
            self.db = self.root / f"{uuid4().hex}.sqlite"
            engine = self.engine({"local": OllamaProvider("fixture-model", transport=transport)},
                                 limits={"local": limits})
            task = self.start(engine, profile="local")
            return engine, task, asyncio.run(engine.run(task))

        _, _, small = run(ProfileLimits())
        self.assertEqual(small["state"], "FAILED")
        self.assertTrue(requests[-1]["stream"])
        engine, task, row = run(OPEN_SEAT_LIMITS)
        self.assertEqual(row["state"], "COMPLETE")
        self.assertFalse(requests[-1]["stream"])
        self.assertEqual(self.events(engine, task, "assistant")[-1]["content"], long_answer)
        print("Open budget asked the local model for one whole reply and accepted 60,000 characters")

    def test_open_budget_shows_the_model_a_large_tool_result_whole(self):
        big = "".join(chr(97 + n % 26) for n in range(40_000))

        async def dump():
            return big

        spec = ToolSpec("fixture.dump", "Return a large text", {}, "files:read", "allow", dump)

        def run(limits):
            requests = []

            def transport(body):
                requests.append(body)
                if len(requests) == 1:
                    return [json.dumps({"done": True, "message": {
                        "content": "", "tool_calls": [{"function": {"name": _wire_name("fixture.dump"), "arguments": {}}}]}})]
                return [json.dumps({"done": True, "message": {"content": "read it"}})]

            self.db = self.root / f"{uuid4().hex}.sqlite"
            engine = self.engine({"local": OllamaProvider("fixture-model", transport=transport)}, extra=[spec],
                                 limits={"local": limits})
            task = self.start(engine, profile="local")
            self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
            tool_message = next(m for m in requests[1]["messages"] if m["role"] == "tool")
            return json.loads(tool_message["content"]), requests[1]["options"]

        clipped, small_options = run(ProfileLimits())
        self.assertTrue(clipped["content_truncated"])
        self.assertLess(len(clipped["content"]), 1_000)
        self.assertEqual(small_options, {"num_ctx": 8000, "num_predict": 2000})
        whole, options = run(OPEN_SEAT_LIMITS)
        self.assertEqual(json.loads(whole["content"]), big)
        self.assertNotIn("content_truncated", whole)
        self.assertGreater(options["num_ctx"], 8000)
        print("Open budget showed the local model a 40,000-character tool result whole")


class SeveralCallsPerTurn(Base):
    def test_three_calls_in_one_turn_run_in_order_and_pair_with_their_results(self):
        provider = ScriptedProvider({0: turn(write("a.txt", "A"), write("b.txt", "B"), call("file.read", path="a.txt")),
                                     1: SAY_DONE})
        engine = self.engine({"fixture": provider})
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(row["turns"], 2)
        self.assertEqual([p["name"] for p in self.events(engine, task, "tool_started")],
                         ["file.write", "file.write", "file.read"])
        results = self.events(engine, task, "tool_result")
        self.assertEqual([r["status"] for r in results], ["ok", "ok", "ok"])
        self.assertEqual(json.loads(results[2]["content"]), "A")
        seen = provider.observations[1]
        assistant = next(m for m in seen if m["role"] == "assistant")
        self.assertEqual([c["name"] for c in assistant["tool_calls"]], ["file.write", "file.write", "file.read"])
        self.assertNotIn("tool_call", assistant)
        self.assertEqual([m["name"] for m in seen if m["role"] == "tool"], ["file.write", "file.write", "file.read"])
        print("Three tool calls in one turn ran in order and each result paired with its call")

    def test_single_call_turns_keep_their_original_shape_and_hash(self):
        provider = ScriptedProvider({0: turn(write("a.txt")), 1: SAY_DONE})
        engine = self.engine({"fixture": provider})
        task = self.start(engine)
        asyncio.run(engine.run(task))
        pending = self.events(engine, task, "tool_pending")[0]
        self.assertNotIn("index", pending)
        self.assertEqual(pending["operation"],
                         operation_hash(task, 1, ToolCall("file.write", {"path": "a.txt", "text": "x"}), "1+open-seat"))
        assistant = next(m for m in provider.observations[1] if m["role"] == "assistant")
        self.assertIn("tool_call", assistant)
        self.assertNotIn("tool_calls", assistant)

    def test_identical_calls_in_one_turn_get_distinct_operations(self):
        engine = self.engine({"fixture": ScriptedProvider({0: turn(write("a.txt"), write("a.txt")), 1: SAY_DONE})})
        task = self.start(engine)
        asyncio.run(engine.run(task))
        operations = [p["operation"] for p in self.events(engine, task, "tool_pending")]
        self.assertEqual(len(set(operations)), 2)
        self.assertEqual([r["status"] for r in self.events(engine, task, "tool_result")], ["ok", "ok"])

    def test_approval_on_the_second_call_resumes_into_the_third(self):
        sent = []

        async def send(body):
            sent.append(body)
            return "sent"

        outbound = ToolSpec("net.send", "Send text to a remote party", {"body": 64}, "net:send", "ask", send)
        provider = ScriptedProvider({0: turn(write("a.txt", "A"), call("net.send", body="hi"),
                                             call("file.read", path="a.txt")), 1: SAY_DONE})
        engine = self.engine({"fixture": provider}, extra=[outbound])
        task = self.start(engine, scopes=(*OPEN, "net:send"))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        self.assertEqual(len(self.events(engine, task, "tool_result")), 1)
        self.assertEqual(sent, [])
        operation = self.events(engine, task, "tool_pending")[1]["operation"]
        engine.ledger.approve(task, operation, "allow", "tester")
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        results = self.events(engine, task, "tool_result")
        self.assertEqual([r["name"] for r in results], ["file.write", "net.send", "file.read"])
        self.assertEqual(json.loads(results[2]["content"]), "A")
        self.assertEqual(sent, ["hi"])
        self.assertEqual(len(self.events(engine, task, "tool_started")), 3)
        print("Approval on the second of three calls resumed into the third without rerunning the first")

    def test_without_an_open_seat_a_second_call_still_fails_the_turn(self):
        engine = self.engine({"fixture": ScriptedProvider({0: turn(call("file.read", path="a"),
                                                                    call("file.read", path="b"))})})
        task = self.start(engine, scopes=("files:read",))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(self.events(engine, task, "tool_pending"), [])

    def test_a_denied_call_mid_queue_lets_the_rest_run(self):
        engine = self.engine({"fixture": ScriptedProvider({
            0: turn(write("a.txt"), call("net.send", body="hi"), write("c.txt")), 1: SAY_DONE})})
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual([d["name"] for d in self.events(engine, task, "tool_denied")], ["net.send"])
        self.assertTrue((self.work / "a.txt").exists() and (self.work / "c.txt").exists())

    def test_a_worker_lost_mid_queue_neither_replays_nor_skips(self):
        runs = []

        async def fragile():
            runs.append("fragile")
            raise Escape()

        async def counted():
            runs.append("counted")
            return "ok"

        extra = [ToolSpec("fixture.fragile", "Dies mid-call", {}, "files:read", "allow", fragile),
                 ToolSpec("fixture.counted", "Counts runs", {}, "files:read", "allow", counted)]
        engine = self.engine({"fixture": ScriptedProvider({
            0: turn(call("fixture.counted"), call("fixture.fragile"), call("fixture.counted")), 1: SAY_DONE})}, extra=extra)
        task = self.start(engine)
        with self.assertRaises(Escape):
            asyncio.run(engine.run(task))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(self.events(engine, task, "failure")[-1]["code"],
                         "unresolved tool operation; manual reconciliation required")
        self.assertEqual(runs, ["counted", "fragile"])
        print("A worker lost mid-queue left the started call unresolved and replayed nothing")

    def test_more_than_the_cap_fails_the_turn_without_running_anything(self):
        calls = [write(f"f{n}.txt") for n in range(MAX_CALLS_PER_TURN + 1)]
        engine = self.engine({"fixture": ScriptedProvider({0: turn(*calls)})})
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(list(self.work.iterdir()), [])
        exact = self.engine({"fixture": ScriptedProvider({0: turn(*calls[:-1]), 1: SAY_DONE})})
        self.assertEqual(asyncio.run(exact.run(self.start(exact)))["state"], "COMPLETE")
        self.assertEqual(len(list(self.work.iterdir())), MAX_CALLS_PER_TURN)

    def test_local_model_wire_sends_every_call_back_in_one_message(self):
        requests = []

        def transport(body):
            requests.append(body)
            if len(requests) == 1:
                return [json.dumps({"done": True, "message": {"content": "", "tool_calls": [
                    {"function": {"name": _wire_name("file.write"), "arguments": {"path": "a.txt", "text": "A"}}},
                    {"function": {"name": _wire_name("file.write"), "arguments": {"path": "b.txt", "text": "B"}}}]}})]
            return [json.dumps({"done": True, "message": {"content": "both written"}})]

        engine = self.engine({"local": OllamaProvider("fixture-model", transport=transport)})
        task = self.start(engine, profile="local")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        assistant = next(m for m in requests[1]["messages"] if m["role"] == "assistant")
        self.assertEqual([c["function"]["arguments"]["path"] for c in assistant["tool_calls"]], ["a.txt", "b.txt"])
        self.assertEqual([m["tool_name"] for m in requests[1]["messages"] if m["role"] == "tool"],
                         [_wire_name("file.write")] * 2)
        self.assertEqual((self.work / "b.txt").read_text(), "B")

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_a_hold_raised_by_the_first_call_stops_the_rest(self):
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
        engine = self.engine({"fixture": ScriptedProvider({0: turn(call("fixture.trip"), write("after.txt")),
                                                           1: SAY_DONE})}, extra=extra, governance=gate)
        task = self.start(engine)
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        self.assertFalse((self.work / "after.txt").exists())
        print("A hold raised by the first call in a turn stopped the calls queued behind it")


class TurnCap(Base):
    def test_cap_is_ten_thousand_and_open_seats_default_to_a_thousand(self):
        from xenteck.ledger import MAX_TURNS, OPEN_SEAT_TURNS
        ledger = Ledger(self.db)
        self.assertEqual(ledger.get(ledger.create("long", max_turns=MAX_TURNS))["max_turns"], 10_000)
        for bad in (0, MAX_TURNS + 1, True, 5.0):
            with self.assertRaises(ValueError, msg=bad):
                ledger.create("long", max_turns=bad)
        base = [sys.executable, "-m", "xenteck.cli", "--db", str(self.db), "--workspace", str(self.work), "start",
                "--queue-only"]
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        opened = subprocess.run(base + ["--open-seat", "go"], capture_output=True, text=True, env=env, timeout=60)
        plain = subprocess.run(base + ["go"], capture_output=True, text=True, env=env, timeout=60)
        chosen = subprocess.run(base + ["--open-seat", "--max-turns", "2500", "go"], capture_output=True, text=True,
                                env=env, timeout=60)
        turns = [ledger.get(json.loads(r.stdout)["id"])["max_turns"] for r in (opened, plain, chosen)]
        self.assertEqual(turns, [OPEN_SEAT_TURNS, 8, 2_500])
        print("An open seat defaulted to 1,000 turns, a plain task kept 8, and the cap is 10,000")


class Reseat(Base):
    def test_a_second_model_takes_over_mid_task_with_the_whole_history(self):
        (self.work / "seed.txt").write_text("seed")
        alpha = ScriptedProvider({0: turn(write("alpha.txt", "from alpha"))})
        beta = ScriptedProvider({1: turn(call("file.read", path="alpha.txt")), 2: SAY_DONE})
        engine = self.engine({"alpha": alpha, "beta": beta})
        task = self.start(engine, scopes=("files:read", "files:write"), profile="alpha")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "WAITING_APPROVAL")
        engine.reseat(task, "beta")
        engine.ledger.approve(task, self.events(engine, task, "tool_pending")[0]["operation"], "allow", "tester")
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(row["profile"], "beta")
        self.assertEqual(len(alpha.observations), 1)
        first_seen = beta.observations[0]
        self.assertEqual([m["role"] for m in first_seen], ["system", "user", "assistant", "tool"])
        self.assertEqual(json.loads(self.events(engine, task, "tool_result")[-1]["content"]), "from alpha")
        self.assertEqual(self.events(engine, task, "seat_changed"), [{"from": "alpha", "to": "beta", "after_turn": 1}])
        print("A second model took over a task mid-way and continued from the first model's history")

    def test_reseat_refuses_what_it_cannot_honour(self):
        engine = self.engine({"alpha": ScriptedProvider({0: SAY_DONE}), "beta": ScriptedProvider({})})
        task = self.start(engine, profile="alpha")
        with self.assertRaises(ValueError):
            engine.reseat(task, "unregistered")
        with exclusively(engine.ledger.path, task):
            with self.assertRaises(WorkerBusy):
                engine.reseat(task, "beta")
        self.assertEqual(engine.ledger.get(task)["profile"], "alpha")
        self.assertEqual(engine.reseat(task, "alpha")["revision"], engine.ledger.get(task)["revision"])
        asyncio.run(engine.run(task))
        with self.assertRaises(Conflict):
            engine.reseat(task, "beta")
        for fixed in (SKILL_PROFILE, AGENT_PROFILE):
            with self.assertRaises(Conflict):
                engine.ledger.reseat(self.start(engine, profile="beta"), fixed)

    def test_operator_command_reseats_a_queued_task(self):
        def cli(*argv):
            command = [sys.executable, "-m", "xenteck.cli", "--db", str(self.db), "--workspace", str(self.work),
                       "--local-model", "fixture-model", *argv]
            return subprocess.run(command, capture_output=True, text=True, timeout=30)

        started = cli("start", "--queue-only", "build it")
        self.assertEqual(started.returncode, 0, started.stderr)
        task = json.loads(started.stdout)["id"]
        self.assertEqual(Ledger(self.db).get(task)["profile"], "local")
        moved = cli("reseat", task, "fixture")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        self.assertEqual(Ledger(self.db).get(task)["profile"], "fixture")
        changed = [e["payload"] for e in Ledger(self.db).events(task) if e["kind"] == "seat_changed"]
        self.assertEqual(changed, [{"from": "local", "to": "fixture", "after_turn": 0}])
        refused = cli("reseat", task, "unregistered")
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(Ledger(self.db).get(task)["profile"], "fixture")


if __name__ == "__main__":
    unittest.main()
