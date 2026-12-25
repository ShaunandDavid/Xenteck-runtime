"""A started call whose worker died waits for its own lease's signed review, with real processes.

`tests/test_governance.py` proves this in-process: two engine tasks are cancelled mid-call, a person
reviews the second call's lease only, the first waits for its own review and the second completes
with an unknown outcome. Here each task runs in its own runner process, its one tool asks a real
stdio MCP peer process that receives `tools/call` and never answers, and each runner is killed with
SIGKILL while the call is in flight. No hold is ever in effect. Recovery and review go through the
separate control CLI, and each resume runs in a fresh runner process.

Until 2026-12-16 the unreviewed task failed closed here ("unresolved tool operation; manual
reconciliation required"). Grandpa's ruling of 2026-12-16 ("Wait, don't fail": "A task resumed
before you sign waits for your review instead of failing for good.") changed that: it stays
unchanged and resumable, records once per lease that it waits, and runs neither the model nor the
call until its own lease is signed.

The peer is a few lines of standard-library JSON-RPC that logs every message with its PID the moment
it arrives, and exits when its input closes.

Pass line: two runner processes killed mid-call with no hold left their tool leases blocking;
resumed before recovery and before review, the first task waited for review, recorded once, and
started no peer; after recovery, a signed review of the second call's lease released only that
call: the second completed with an unknown outcome while the first still waited with its lease
unverified, and after its own signed review the first completed with an unknown outcome too;
neither call ran again.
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

from xenteck.context_window import turns as saved_turns
from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT, UNKNOWN_OUTCOME
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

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
                    "serverInfo": {"name": "lost-worker-fixture", "version": "0"}})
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
# XENTECK_GOVERNANCE_CONFIG. Its one tool asks the peer. The model asks for the tool on turn 0 and
# says "done" on turn 1, so a resume after the call goes straight to turn 1.
RUNNER = r'''
import asyncio, json, os, sys
from xenteck.engine import Engine
from xenteck.governance import load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, task, peer, log = sys.argv[1:5]


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log), frozenset({"lookup"}), timeout=30)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"]))
print(json.dumps({"state": asyncio.run(engine.run(task))["state"]}))
'''

def alive(pid):
    """Process table observation. A zombie has exited and only awaits its parent."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3] != b"Z"


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class LostWorkerFailClosedReal(unittest.TestCase):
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

    def start(self, name):
        """One task in its own ledger, run by a runner process until its peer has the call."""
        state, log = self.root / f"{name}.sqlite", self.root / f"{name}.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        runner = subprocess.Popen([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)],
                                  env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.runners.append(runner)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            if runner.poll() is not None:
                self.fail("the runner ended before its call reached the peer: " + runner.communicate()[1].decode()[-600:])
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        return state, task, log, runner

    def resume(self, state, task, log):
        done = subprocess.run([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)],
                              env=self.env, cwd=self.root, capture_output=True, timeout=60, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])["state"]

    def waiting(self, state, task):
        """The task's waiting records, after checking it neither failed nor got a result."""
        events = Ledger(state).events(task)
        self.assertFalse(any(e["kind"] in {"failure", "tool_result"} for e in events))
        return [(e["payload"]["lease"], e["payload"]["status"]) for e in events if e["kind"] == AWAITING_REVIEW]

    def completed_unknown(self, state, task):
        events = Ledger(state).events(task)
        [result] = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual((result["status"], result["reason"]), ("unknown", UNKNOWN_OUTCOME))
        self.assertFalse(any(e["kind"] == "failure" for e in events))
        told = [message["content"] for turn in saved_turns(events) for message in turn if message["role"] == "tool"]
        self.assertEqual([json.loads(content)["status"] for content in told], ["unknown"])

    def test_only_the_reviewed_call_of_a_killed_runner_is_released(self):
        # One after the other: a live runner's own hold checks can meet the next one's first writes, and
        # on a slow disk that one is then fenced at its start (the store waits only 0.25 s for a lock;
        # it happened in hosted CI, push run 51729595553).
        started = []
        for name in ("first", "second"):
            started.append(self.start(name))
            _, _, log, runner = started[-1]
            runner.send_signal(signal.SIGKILL)
            runner.communicate()
            peer_pid = self.log(log)[0][-1]
            deadline = monotonic() + 10
            while alive(peer_pid):  # its input closed with the runner, so the peer exits
                self.assertLess(monotonic(), deadline, "the peer outlived its killed runner")
                sleep(0.05)
        first, second = started
        # Both runners died mid-call with no hold: every lease they held is still recorded as running.
        named = {}
        for name, (state, task, _, _) in zip(("first", "second"), (first, second)):
            [event] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == LEASE_EVENT]
            named[name] = event["lease"]
        before = self.statuses()
        self.assertEqual(sorted(before.values()), [("tool", "active")] * 2 + [("worker", "active")] * 2)
        self.assertEqual({before[named["first"]][0], before[named["second"]][0]}, {"tool"})
        self.assertEqual(self.status()["generation"], 0)

        # Resumed before recovery: its lease is still recorded as running, so the task waits for
        # review, unchanged; the fresh runner's own worker lease settles and blocks nothing.
        state, task, log, _ = first
        self.assertEqual(self.resume(state, task, log), "RUNNING")
        self.assertEqual(self.waiting(state, task), [(named["first"], "active")])
        self.assertEqual(self.statuses(), before)

        recovered = self.control("recover")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertEqual(sorted(self.statuses().values()), [("tool", "unverified")] * 2 + [("worker", "unverified")] * 2)
        # A person reviews the second call's own lease only; the governance key cannot.
        self.assertEqual(self.review(named["second"], key=0).returncode, 2)
        accepted = self.review(named["second"])
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertNotIn(named["second"], self.statuses())

        # The first task, unreviewed, still waits in a fresh runner: no second record, no failure.
        self.assertEqual(self.resume(state, task, log), "RUNNING")
        self.assertEqual(self.waiting(state, task), [(named["first"], "active")])
        self.assertEqual(self.statuses()[named["first"]], ("tool", "unverified"))

        # The second task, reviewed, completes in a fresh runner with an unknown outcome.
        state, task, log, _ = second
        self.assertEqual(self.resume(state, task, log), "COMPLETE")
        self.completed_unknown(state, task)
        self.assertFalse(any(e["kind"] == AWAITING_REVIEW for e in Ledger(state).events(task)))

        # After its own signed review the first task completes with an unknown outcome too.
        accepted = self.review(named["first"])
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        state, task, log, _ = first
        self.assertEqual(self.resume(state, task, log), "COMPLETE")
        self.completed_unknown(state, task)

        # Neither call ran again: each peer log still shows one process and one call.
        for _, _, log, _ in (first, second):
            rows = self.log(log)
            self.assertEqual([row[0] for row in rows].count("start"), 1)
            self.assertEqual([row[0] for row in rows].count("tools/call"), 1)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"]), (None, 0))
        self.assertEqual(sorted(self.statuses().values()), [("worker", "unverified")] * 2)
        print("Two runner processes killed mid-call with no hold left their tool leases blocking; resumed before "
              "recovery and before review, the first task waited for review, recorded once, and started no peer; "
              "after recovery, a signed review of the second call's lease released only that call: the second "
              "completed with an unknown outcome while the first still waited with its lease unverified, and "
              "after its own signed review the first completed with an unknown outcome too; neither call ran again")


if __name__ == "__main__":
    unittest.main()
