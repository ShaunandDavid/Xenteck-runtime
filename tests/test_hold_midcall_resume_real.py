"""A hold that lands mid-call, then signed review of that call's lease, with real processes.

`tests/test_governance.py` proves this in-process: a hold committed while a tool runs stops the
task, resuming while held is refused, a person reviews that call's own lease, the hold is cleared
and the same task completes with the call recorded as `unknown`, run once. Here the task runs in a
runner process (the real engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`) whose one tool
asks a real stdio MCP peer process that receives `tools/call` and never answers. The hold, every
review and the clearance go through the separate control CLI; nothing is patched. Each resume runs
in a fresh runner process.

The peer is a few lines of standard-library JSON-RPC that logs every message with its PID the moment
it arrives, and exits when its input closes.

Pass line: a hold committed by the control CLI stopped a runner process mid-call to a real peer;
resuming while held, and after clearance under a generation from before it, was refused and started
no peer; after a signed human review of the call's own lease and signed clearance a fresh runner
completed the task, the model was told the outcome is unknown, and the call never ran again.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

try:
    import mcp  # noqa: F401  (LocalPeer needs the optional MCP SDK)
except ImportError:
    mcp = None

from xenteck.context_window import turns as saved_turns
from xenteck.engine import LEASE_EVENT, UNKNOWN_OUTCOME
from xenteck.governance import ControlCommand, HoldCoordinator, WorkLease
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"
BOUND = 120  # the tool's and the engine's own limits, in seconds
PEER_BOUND = 30  # the peer client's own timeout: LocalPeer's maximum
STOPPED = 15  # seconds from the committed hold to the runner's exit; only the hold can stop it this soon

# A real stdio MCP peer. Argument: log. Every message is logged with the PID before any answer. It
# never answers tools/call; it waits for its input to close and exits.
PEER = r'''
import json, os, sys

log = sys.argv[1]


def note(*row):
    with open(log, "a", encoding="utf-8") as stream:
        stream.write(json.dumps([*row, os.getpid()]) + "\n")


def reply(msg, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}) + "\n")
    sys.stdout.flush()


SCHEMA = {"type": "object", "properties": {"term": {"type": "string", "maxLength": 64}},
          "required": ["term"], "additionalProperties": False}
note("start")
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    note(method)
    if "id" not in msg:
        continue
    if method == "initialize":
        reply(msg, {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                    "serverInfo": {"name": "hold-midcall-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        sys.stdin.read()
        note("eof")
        break
    else:
        reply(msg, {})
'''

# A governed engine run of one task in its own process, enrolled only through
# XENTECK_GOVERNANCE_CONFIG, under the generation given ("-" for none). Its one tool asks the peer.
# The model asks for the tool on turn 0 and says "done" on turn 1, so a resume after the call goes
# straight to turn 1. It prints the task's state, or the hold's refusal.
RUNNER = r'''
import asyncio, json, os, sys
from xenteck.engine import Engine
from xenteck.governance import GovernanceHeld, load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, task, peer, log, generation, bound, peer_bound = sys.argv[1:8]
bound, peer_bound = int(bound), int(peer_bound)


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log), frozenset({"lookup"}), timeout=peer_bound)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=bound)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"]), wall_seconds=bound)
try:
    row = asyncio.run(engine.run(task, generation=None if generation == "-" else int(generation)))
except GovernanceHeld as exc:
    print(json.dumps({"held": str(exc)}))
else:
    print(json.dumps({"state": row["state"]}))
'''

HELD = "execution is held or its grant predates a governance decision"


def alive(pid):
    """Process table observation. A zombie has exited and only awaits its parent."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3] != b"Z"


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class HoldMidCallResumeReal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        store = self.root / "control"
        store.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        self.gate = HoldCoordinator.initialize(store / "hold.sqlite", self.system, *public)
        self.config = store / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.gate.path),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        self.peer = self.root / "peer.py"
        self.peer.write_text(PEER)
        self.env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        self.runners = []
        self.addCleanup(self.stop_runners)

    def stop_runners(self):
        for runner in self.runners:
            if runner.poll() is None:
                runner.kill()
            runner.communicate()

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def statuses(self):
        return [(lease["id"], lease["lane"], lease["status"]) for lease in self.status()["blocking"]]

    def submit(self, action, detail, key):
        """Signed control through the separate control process, never in-process. Key 0 is the
        governance signer and key 1 the human signer."""
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def review(self, lease, key):
        return self.submit("reconcile", lease + ":" + "e" * 64, key)

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, generation="-"):
        return [sys.executable, "-c", RUNNER, str(self.state), self.task, str(self.peer), str(self.peer_log),
                str(generation), str(BOUND), str(PEER_BOUND)]

    def resume(self, generation="-"):
        """A fresh runner process; returns what it printed."""
        done = subprocess.run(self.runner(generation), env=self.env, cwd=self.root, capture_output=True,
                              timeout=BOUND, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def assert_refused_and_nothing_started(self, generation, rows):
        self.assertEqual(self.resume(generation), {"held": HELD})
        self.assertEqual(Ledger(self.state).get(self.task)["state"], "RUNNING")
        self.assertEqual(self.log(self.peer_log), rows)  # no peer process started, nothing reached one

    def test_hold_mid_call_then_signed_review_of_its_lease_resumes_the_task(self):
        self.state, self.peer_log = self.root / "task.sqlite", self.root / "peer.jsonl"
        self.task = Ledger(self.state).create("ask the peer once", scopes=("fixture:peer",))
        self.assertEqual(self.status()["generation"], 0)
        first = subprocess.Popen(self.runner(), env=self.env, cwd=self.root, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        self.runners.append(first)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(self.peer_log)):
            self.assertIsNone(first.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        peer_pid = self.log(self.peer_log)[0][-1]
        self.assertTrue(alive(peer_pid))
        self.assertEqual(sorted((lane, status) for _, lane, status in self.statuses()),
                         [("tool", "active"), ("worker", "active")])

        # The hold, committed by the separate control CLI while the call is in flight.
        trigger = self.submit("trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        committed = monotonic()
        out, err = first.communicate(timeout=BOUND)
        stopped = monotonic() - committed
        self.assertEqual(first.returncode, 0, err)
        self.assertEqual(json.loads(out.splitlines()[-1]), {"held": HELD})
        self.assertLess(stopped, STOPPED, "the runner was not stopped by the hold")
        deadline = monotonic() + 10
        while alive(peer_pid):
            self.assertLess(monotonic(), deadline, "the peer outlived the held call")
            sleep(0.05)

        # The ledger names the call's lease; it is the only lease left blocking, and it is unverified.
        events = Ledger(self.state).events(self.task)
        [named] = [event["payload"] for event in events if event["kind"] == LEASE_EVENT]
        self.assertEqual(named["generation"], 0)
        self.assertEqual([e["kind"] for e in events].count("tool_started"), 1)
        self.assertFalse(any(e["kind"] in {"tool_result", "failure"} for e in events))
        self.assertEqual(Ledger(self.state).get(self.task)["state"], "RUNNING")
        held = self.status()
        self.assertEqual((held["cause"], held["generation"]), ("threshold_reached", 1))
        self.assertEqual(self.statuses(), [(named["lease"], "tool", "unverified")])
        rows = self.log(self.peer_log)
        self.assertEqual([row[0] for row in rows].count("start"), 1)
        self.assertEqual([row[0] for row in rows].count("tools/call"), 1)

        # Held and unreviewed: resuming is refused before it reaches the call, and starts nothing.
        self.assert_refused_and_nothing_started("-", rows)
        # Clearance waits for the review; only the human key may review, and only a lease the
        # store issued.
        self.assertEqual(self.submit("clear", "human_clearance", 1).returncode, 2)
        self.assertEqual(self.review(named["lease"], 0).returncode, 2)
        self.assertEqual(self.review(uuid4().hex, 1).returncode, 2)
        self.assertEqual(self.statuses(), [(named["lease"], "tool", "unverified")])
        accepted = self.review(named["lease"], 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(self.statuses(), [])
        # Reviewed but still held: still refused, still nothing started.
        self.assert_refused_and_nothing_started("-", rows)
        self.assertEqual(self.submit("clear", "human_clearance", 0).returncode, 2)
        cleared = self.submit("clear", "human_clearance", 1)
        self.assertEqual(cleared.returncode, 0, cleared.stderr)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 2, []))
        # A grant from before the clearance is still refused, and starts nothing.
        for stale in (0, 1):
            self.assert_refused_and_nothing_started(stale, rows)

        # Under the current generation a fresh runner completes the same task.
        self.assertEqual(self.resume(2), {"state": "COMPLETE"})
        events = Ledger(self.state).events(self.task)
        self.assertFalse(any(e["kind"] == "failure" for e in events))
        [result] = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual(result, {"name": "fixture.peer", "operation": named["operation"], "status": "unknown",
                                  "reason": UNKNOWN_OUTCOME})
        told = [json.loads(message["content"]) for turn in saved_turns(events) for message in turn
                if message["role"] == "tool"]
        self.assertEqual(told, [{"name": "fixture.peer", "status": "unknown", "reason": UNKNOWN_OUTCOME}])
        self.assertEqual([e["kind"] for e in events].count("tool_started"), 1)
        # The call never ran again: one peer process, one call, and no later message at all.
        self.assertEqual(self.log(self.peer_log), rows)
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "human_reconciled")
        self.assertEqual(self.statuses(), [])
        print("A hold committed by the control CLI stopped a runner process mid-call to a real peer; resuming "
              "while held, and after clearance under a generation from before it, was refused and started no "
              "peer; after a signed human review of the call's own lease and signed clearance a fresh runner "
              "completed the task, the model was told the outcome is unknown, and the call never ran again")


if __name__ == "__main__":
    unittest.main()
