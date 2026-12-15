"""Open seat: free inside the bound workspace, unchanged at every other boundary."""
import asyncio
from hashlib import sha256
import json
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

from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, OPEN_SEAT, ToolSpec
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT)


def tool(name, **arguments):
    return (ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done"))


def write(path, text):
    return tool("file.write", path=path, text=text)


SAY_DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))


class OpenSeat(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.db = self.root / "ledger.sqlite"

    def engine(self, script, *, extra=(), governance=None, provider=None):
        provider = provider or ScriptedProvider(script)
        return Engine(Ledger(self.db), ProviderRegistry({"fixture": provider}),
                      Broker([*self.ws.specs(), *extra]), workspace=self.ws.identity(), governance=governance)

    def start(self, engine, scopes):
        return engine.ledger.create("build it", scopes=scopes, workspace=self.ws.identity())

    def kinds(self, engine, task):
        return [event["kind"] for event in engine.ledger.events(task)]

    def results(self, engine, task):
        return [event["payload"] for event in engine.ledger.events(task) if event["kind"] == "tool_result"]

    def test_seat_writes_patches_and_reads_without_any_approval(self):
        before = sha256(b"one\n").hexdigest()
        engine = self.engine({
            0: write("made.txt", "one\n"),
            1: tool("file.patch", path="made.txt", expected_sha256=before, old="one", new="two"),
            2: tool("file.read", path="made.txt"),
            3: SAY_DONE,
        })
        task = self.start(engine, OPEN)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual((self.work / "made.txt").read_text(), "two\n")
        self.assertEqual([item["status"] for item in self.results(engine, task)], ["ok", "ok", "ok"])
        kinds = self.kinds(engine, task)
        self.assertNotIn("tool_denied", kinds)
        self.assertFalse([kind for kind in kinds if "approv" in kind])
        print("Open seat wrote, patched and read inside its workspace with no approval and completed")

    def test_same_work_without_the_open_seat_still_waits_for_approval(self):
        engine = self.engine({0: write("made.txt", "one\n"), 1: SAY_DONE})
        task = self.start(engine, ("files:read", "files:write"))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        self.assertFalse((self.work / "made.txt").exists())

    def test_open_seat_never_opens_an_effect_that_leaves_the_workspace(self):
        sent = []

        async def send(body):
            sent.append(body)
            return {"sent": True}

        outbound = ToolSpec("net.send", "Send text to a remote party", {"body": 64}, "net:send", "ask", send)
        engine = self.engine({0: tool("net.send", body="hello"), 1: SAY_DONE}, extra=[outbound])
        task = self.start(engine, (*OPEN, "net:send"))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        self.assertEqual(sent, [])
        print("Open seat still stopped for approval before an effect that leaves the workspace")

    def test_open_seat_grants_no_scope_and_revives_no_denied_tool(self):
        ran = []

        async def forbidden(path):
            ran.append(path)
            return {}

        denied = ToolSpec("file.shred", "Never offered", {"path": 64}, "files:write", "deny", forbidden)
        engine = self.engine({0: write("made.txt", "one\n"), 1: SAY_DONE})
        task = self.start(engine, ("files:read", OPEN_SEAT))
        asyncio.run(engine.run(task))
        self.assertIn("tool_denied", self.kinds(engine, task))
        self.assertFalse((self.work / "made.txt").exists())

        other = self.engine({0: tool("file.shred", path="made.txt"), 1: SAY_DONE}, extra=[denied])
        second = self.start(other, OPEN)
        asyncio.run(other.run(second))
        self.assertIn("tool_denied", self.kinds(other, second))
        self.assertEqual(ran, [])
        self.assertNotIn("file.shred", [item["name"] for item in other.broker.catalog(set(OPEN))])

    def test_open_seat_cannot_write_outside_its_workspace(self):
        outside = self.root / "outside.txt"
        (self.work / "link").symlink_to(self.root)
        engine = self.engine({
            0: write("../outside.txt", "escaped"),
            1: write(str(outside), "escaped"),
            2: write("link/outside.txt", "escaped"),
            3: SAY_DONE,
        })
        task = self.start(engine, OPEN)
        asyncio.run(engine.run(task))
        self.assertEqual([item["status"] for item in self.results(engine, task)], ["error", "error", "error"])
        self.assertFalse(outside.exists())
        print("Open seat was refused three ways when it tried to write outside its workspace")

    def test_malformed_calls_are_still_rejected_before_they_run(self):
        engine = self.engine({0: tool("file.write", path="made.txt"), 1: tool("file.write", path="made.txt", text=7),
                              2: SAY_DONE})
        task = self.start(engine, OPEN)
        asyncio.run(engine.run(task))
        self.assertEqual(self.kinds(engine, task).count("tool_denied"), 2)
        self.assertFalse((self.work / "made.txt").exists())

    def test_two_open_seats_work_the_same_workspace_at_once(self):
        left = self.engine({turn: write(f"left{turn}.txt", "L") for turn in range(4)} | {4: SAY_DONE})
        right = self.engine({turn: write(f"right{turn}.txt", "R") for turn in range(4)} | {4: SAY_DONE})
        first, second = self.start(left, OPEN), self.start(right, OPEN)

        async def both():
            return await asyncio.gather(left.run(first), right.run(second))

        rows = asyncio.run(both())
        self.assertEqual([row["state"] for row in rows], ["COMPLETE", "COMPLETE"])
        self.assertEqual(sorted(path.name for path in self.work.iterdir()),
                         sorted([f"left{n}.txt" for n in range(4)] + [f"right{n}.txt" for n in range(4)]))

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(__import__("os"), "geteuid"),
                     "requires the approval extra and POSIX")
    def test_governance_hold_stops_an_open_seat_mid_work(self):
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        script = ScriptedProvider({0: write("first.txt", "1"), 1: write("second.txt", "2"), 2: SAY_DONE})

        class HoldsBeforeSecondTurn:
            async def generate(self, messages, tools, settings):
                if settings.prior_turns == 1:
                    command = ControlCommand(system, gate.open_generation()["generation"], "trigger",
                                             "threshold_reached", uuid4().hex, int(time()) + 45)
                    gate.submit(command, keys[0].sign(command.signable()))
                async for event in script.generate(messages, tools, settings):
                    yield event

        engine = self.engine(None, governance=gate, provider=HoldsBeforeSecondTurn())
        task = self.start(engine, OPEN)
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        self.assertTrue((self.work / "first.txt").exists())
        self.assertFalse((self.work / "second.txt").exists())
        with self.assertRaises(GovernanceHeld):
            asyncio.run(engine.run(task, generation=gate.open_generation()["generation"]))
        self.assertFalse((self.work / "second.txt").exists())
        print("Governance hold stopped an open seat mid-work and its next write never ran")


class OpenSeatCommand(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.root / "queue.sqlite"
        self.work = self.root / "work"
        self.work.mkdir()

    def call(self, *argv, workspace=True):
        command = [sys.executable, "-m", "xenteck.cli", "--db", str(self.db)]
        if workspace:
            command += ["--workspace", str(self.work)]
        return subprocess.run(command + list(argv), capture_output=True, text=True, timeout=30)

    def test_operator_flag_records_the_open_seat_on_the_task(self):
        result = self.call("start", "--queue-only", "--open-seat", "build it")
        self.assertEqual(result.returncode, 0, result.stderr)
        scopes = json.loads(Ledger(self.db).get(json.loads(result.stdout)["id"])["scopes"])
        self.assertEqual(scopes, sorted(["files:read", "files:write", OPEN_SEAT, "seat:plan", "seat:agents", "seat:messages", "seat:summary", "seat:memory", "seat:skills"]))
        plain = self.call("start", "--queue-only", "--allow-file-write", "build it")
        self.assertNotIn(OPEN_SEAT, json.loads(Ledger(self.db).get(json.loads(plain.stdout)["id"])["scopes"]))

    def test_open_seat_is_refused_without_a_workspace_or_with_live_review(self):
        for result in (self.call("start", "--queue-only", "--open-seat", "build it", workspace=False),
                       self.call("start", "--queue-only", "--open-seat", "--require-live-review", "build it")):
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('"id"', result.stdout)


if __name__ == "__main__":
    unittest.main()
