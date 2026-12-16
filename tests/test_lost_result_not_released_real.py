"""A call whose lease settled with a known outcome but whose result was lost is not released, with
real processes.

`tests/test_governance.py` proves this in-process: an engine whose ledger write of the result raises
leaves the call started with no result while its tool lease reads `finished`; a signed review of that
lease is refused and a resume fails the task closed. Here the task runs in a runner process (the real
engine, enrolled only through `XENTECK_GOVERNANCE_CONFIG`) whose one tool asks a real stdio MCP peer
process that answers. The runner's own hook kills it with SIGKILL at the moment the engine goes to
write the call's `ok` result to the ledger: after the call returned and its tool lease settled
`finished`, before the result is recorded. No hold is ever in effect. Review and recovery go through
the separate control CLI, and the resume runs in a fresh runner process with no hook.

The peer is a few lines of standard-library JSON-RPC that logs every message with its PID the moment
it arrives, answers the call, and exits when its input closes.

Pass line: a runner process killed after its call's lease settled with a known outcome and before the
result reached the ledger left that call unreleasable: a signed human review of the settled lease was
refused, a fresh runner failed the task closed, and the call never ran again.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
import signal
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

from xenteck.engine import LEASE_EVENT
from xenteck.governance import ControlCommand, HoldCoordinator, WorkLease
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

# A real stdio MCP peer. Argument: log. Every message is logged with the PID before any answer. It
# answers the call and exits when its input closes.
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
                    "serverInfo": {"name": "lost-result-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        reply(msg, {"content": [{"type": "text", "text": "fixture answer"}], "isError": False})
    else:
        reply(msg, {})
note("eof")
'''

# A governed engine run of one task in its own process, enrolled only through
# XENTECK_GOVERNANCE_CONFIG. Its one tool asks the peer. The model asks for the tool on turn 0 and
# says "done" on turn 1. With "kill", the runner's own hook sends itself SIGKILL when the engine goes
# to record the call's ok result: the call has returned and its lease has settled, the result is not
# yet in the ledger. The hook first notes the lease's recorded status, read from the hold store.
RUNNER = r'''
import asyncio, json, os, signal, sys
from xenteck.engine import LEASE_EVENT, Engine
from xenteck.governance import WorkLease, load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, task, peer, log, mode, witness = sys.argv[1:7]
gate = load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"])


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log), frozenset({"lookup"}), timeout=30)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


class Killed(Engine):
    def _change(self, row, **kwargs):
        if any(kind == "tool_result" and payload.get("status") == "ok"
               for kind, payload in kwargs.get("records", ())):
            [named] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == LEASE_EVENT]
            with open(witness, "w", encoding="utf-8") as out:
                json.dump({"lease": named["lease"],
                           "status": gate.settlement(WorkLease(named["generation"], named["lease"]))}, out)
                out.flush()
                os.fsync(out.fileno())
            os.kill(os.getpid(), signal.SIGKILL)
        return super()._change(row, **kwargs)


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
kind = Killed if mode == "kill" else Engine
engine = kind(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
              governance=gate)
print(json.dumps({"state": asyncio.run(engine.run(task))["state"]}))
'''

FAILED_CLOSED = "unresolved tool operation; manual reconciliation required"


def alive(pid):
    """Process table observation. A zombie has exited and only awaits its parent."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3] != b"Z"


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class LostResultNotReleasedReal(unittest.TestCase):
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

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def statuses(self):
        return {lease["id"]: (lease["lane"], lease["status"]) for lease in self.status()["blocking"]}

    def review(self, lease, key=1):
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, "reconcile", lease + ":" + "e" * 64, uuid4().hex,
                                 int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, state, task, log, mode, witness):
        return subprocess.run([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log), mode,
                               str(witness)], env=self.env, cwd=self.root, capture_output=True, timeout=90,
                              text=True)

    def test_a_call_that_settled_but_lost_its_result_stays_unreleased(self):
        # Control: the same runner, tool and peer, no hook, complete a task with the peer's answer.
        state, log = self.root / "control.sqlite", self.root / "control.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        done = self.runner(state, task, log, "plain", self.root / "unused.json")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.splitlines()[-1])["state"], "COMPLETE")
        [result] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == "tool_result"]
        self.assertEqual((result["status"], json.loads(result["content"])), ("ok", "fixture answer"))
        self.assertEqual(self.status()["blocking"], [])

        state, log, witness = self.root / "task.sqlite", self.root / "peer.jsonl", self.root / "witness.json"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        killed = self.runner(state, task, log, "kill", witness)
        self.assertEqual(killed.returncode, -signal.SIGKILL, killed.stderr)
        # The peer answered once and is gone.
        rows = self.log(log)
        self.assertEqual([row[0] for row in rows].count("start"), 1)
        self.assertEqual([row[0] for row in rows].count("tools/call"), 1)
        deadline = monotonic() + 10
        while alive(rows[0][-1]):
            self.assertLess(monotonic(), deadline, "the peer outlived its runner")
            sleep(0.05)
        # The runner died after the call's lease settled, before the result reached the ledger.
        [named] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == LEASE_EVENT]
        seen = json.loads(witness.read_text())
        self.assertEqual(seen, {"lease": named["lease"], "status": "finished"})
        events = Ledger(state).events(task)
        self.assertEqual([e["kind"] for e in events].count("tool_started"), 1)
        self.assertFalse(any(e["kind"] in {"tool_result", "failure"} for e in events))
        self.assertEqual(Ledger(state).get(task)["state"], "RUNNING")
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "finished")
        # Only the killed runner's worker lease is still recorded as running; the call's lease is not
        # blocking, so there is nothing for a person to review about the call.
        self.assertEqual(sorted(self.statuses().values()), [("worker", "active")])
        self.assertNotIn(named["lease"], self.statuses())
        refused = self.review(named["lease"])
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no matching unresolved lease", refused.stderr)
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "finished")

        # A fresh runner, no hook, fails the task closed and does not call the peer again.
        done = self.runner(state, task, log, "plain", self.root / "unused.json")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.splitlines()[-1])["state"], "FAILED")
        events = Ledger(state).events(task)
        self.assertIn({"code": FAILED_CLOSED}, [e["payload"] for e in events if e["kind"] == "failure"])
        self.assertFalse(any(e["kind"] == "tool_result" for e in events))
        self.assertEqual(self.log(log), rows)

        # The killed runner's worker lease: recovery, then the human key's review. Generation 0 throughout.
        recovered = self.control("recover")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        [(worker, lane)] = self.statuses().items()
        self.assertEqual(lane, ("worker", "unverified"))
        self.assertEqual(self.review(worker, key=0).returncode, 2)
        accepted = self.review(worker)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(json.loads(self.control("notifications").stdout)["notifications"], [])
        print("A runner process killed after its call's lease settled with a known outcome and before the "
              "result reached the ledger left that call unreleasable: a signed human review of the settled "
              "lease was refused, a fresh runner failed the task closed, and the call never ran again")


if __name__ == "__main__":
    unittest.main()
