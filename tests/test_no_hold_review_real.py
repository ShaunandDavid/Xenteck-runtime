"""Settling interrupted work with no hold in effect, shown with real processes.

`tests/test_hold_direct_paths.py` proves both rules in-process: an engine tool whose handler
never returns, and 64 leases opened and finished by calling the coordinator directly. Here a
separate runner process does the governed work, each call goes to a real stdio MCP peer process
that receives `tools/call` and never answers, and every review goes through the separate control
CLI. No hold is ever in effect.

The peer is a few lines of standard-library JSON-RPC so that 64 of them can run at once on a small
CI runner. It writes every message it receives, with its own PID, to a log the moment it arrives.

Pass lines:
- A real runner's tool call to a real peer was interrupted by the engine's timeout with no hold in
  effect; its lease stayed unverified until a signed human review through the control CLI, which
  refused the governance key, an unknown lease and a clear with no hold.
- 64 real peer calls cancelled by their caller exhausted governed capacity with no hold in effect: a
  fresh call was refused before its peer started. One signed human review let the next call through;
  a review of that call while it ran was refused; signed reviews of the rest restored capacity with
  generation 0 and no notification.

Measured while writing this, not a change: a peer call that outlives the peer's OWN timeout is not
treated as interrupted. A direct `LocalPeer.call` settles its connector lease as finished (a scratch
run, not tested here), and in the seat the tool lease settles with no review (pinned, as measured,
in tests/test_seat_mcp.py). Both differ from the cancelled and engine-timed-out calls above.
"""
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, time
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

from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

# A real stdio MCP peer. Arguments: log, mode. Every message is logged with the PID before any
# answer. On tools/call: "hang" never answers, "slow" answers after 3 s, "answer" answers at once.
PEER = r'''
import json, os, sys, time

log, mode = sys.argv[1], sys.argv[2]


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
                    "serverInfo": {"name": "no-hold-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        if mode == "hang":
            time.sleep(600)
        if mode == "slow":
            time.sleep(3)
        reply(msg, {"content": [{"type": "text", "text": "fixture answer"}], "isError": False})
    else:
        reply(msg, {})
'''

# A governed engine run in its own process: one task, one tool call that asks the peer and waits
# longer than the tool's 1.5 s timeout. Enrolled only through XENTECK_GOVERNANCE_CONFIG.
ENGINE_RUNNER = r'''
import asyncio, json, os, sys
from xenteck.engine import Engine
from xenteck.governance import load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, peer, log = sys.argv[1:4]
gate = load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"])


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log, "hang"), frozenset({"lookup"}), timeout=25)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=1.5)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
ledger = Ledger(state)
task = ledger.create("ask the peer once", scopes=("fixture:peer",))
engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]), governance=gate)
print(json.dumps({"task": task, "state": asyncio.run(engine.run(task))["state"]}))
'''

# Direct governed peer calls in their own process. Arguments: peer, log, mode, count. "hang": start
# count calls at once, wait until the log shows count tools/call requests, then cancel them all
# (the caller interrupts its own calls). Otherwise one call, awaited.
PEER_RUNNER = r'''
import asyncio, json, sys
from time import monotonic
from xenteck.governance import GovernanceHeld
from xenteck.mcp_local import LocalPeer

peer, log, mode, count = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])


def arrived():
    try:
        rows = [json.loads(line) for line in open(log, encoding="utf-8")]
    except FileNotFoundError:
        return 0
    return sum(row[0] == "tools/call" for row in rows)


async def main():
    clients = [LocalPeer(sys.executable, (peer, log, mode), frozenset({"lookup"}), timeout=30)
               for _ in range(count)]
    if mode != "hang":
        result = await clients[0].call("lookup", {"term": "x"})
        return {"answer": result.content[0].text}
    calls = [asyncio.create_task(client.call("lookup", {"term": "x"})) for client in clients]
    deadline = monotonic() + 25
    while arrived() < count and monotonic() < deadline and not any(call.done() for call in calls):
        await asyncio.sleep(0.05)
    for call in calls:
        call.cancel()
    outcomes = await asyncio.gather(*calls, return_exceptions=True)
    return {"arrived": arrived(), "cancelled": sum(type(item) is asyncio.CancelledError for item in outcomes)}


try:
    print(json.dumps(asyncio.run(main())))
except GovernanceHeld as exc:
    print(json.dumps({"held": str(exc)}))
    sys.exit(3)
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
class NoHoldReviewReal(unittest.IsolatedAsyncioTestCase):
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

    def submit(self, action, detail, key):
        """Signed control through the separate control process, never in-process."""
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def review(self, lease, key=1):
        return self.submit("reconcile", lease + ":" + "c" * 64, key)

    def unchanged(self, state, blocking):
        """No hold, generation 0, exactly these blocking (lane, status) pairs."""
        self.assertEqual((state["cause"], state["generation"]), (None, 0))
        self.assertEqual(sorted((lease["lane"], lease["status"]) for lease in state["blocking"]), sorted(blocking))

    def notifications(self):
        done = self.control("notifications")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["notifications"]

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def run_peers(self, log, mode, count=1):
        return subprocess.run([sys.executable, "-c", PEER_RUNNER, str(self.peer), str(log), mode, str(count)],
                              env=self.env, cwd=self.root, capture_output=True, timeout=90, text=True)

    async def test_interrupted_tool_in_a_real_runner_is_settled_only_by_signed_human_review(self):
        log, state = self.root / "peer.jsonl", self.root / "state.sqlite"
        done = subprocess.run([sys.executable, "-c", ENGINE_RUNNER, str(state), str(self.peer), str(log)],
                              env=self.env, cwd=self.root, capture_output=True, timeout=60, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        task = json.loads(done.stdout.splitlines()[-1])["task"]
        # The call reached the peer, the engine's timeout interrupted it, and the peer is gone.
        rows = self.log(log)
        self.assertEqual([row[0] for row in rows],
                         ["start", "initialize", "notifications/initialized", "tools/list", "tools/call"])
        self.assertFalse(alive(rows[0][-1]))
        [result] = [event["payload"] for event in Ledger(state).events(task) if event["kind"] == "tool_result"]
        self.assertEqual(result["status"], "error")
        before = self.status()
        self.unchanged(before, [("tool", "unverified")])
        [lease] = before["blocking"]
        # With no hold in effect only the human key may settle it, only for a lease that exists,
        # and there is nothing to clear.
        refused = self.review(lease["id"], key=0)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("signature rejected", refused.stderr)
        refused = self.review(uuid4().hex)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no matching unresolved lease", refused.stderr)
        refused = self.submit("clear", "human_clearance", 1)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no hold to clear", refused.stderr)
        self.unchanged(self.status(), [("tool", "unverified")])
        accepted = self.review(lease["id"])
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(json.loads(accepted.stdout), {"accepted": True, "generation": 0})
        self.unchanged(self.status(), [])
        self.assertEqual(self.notifications(), [])
        # The review started nothing: the peer saw one call and no new process.
        self.assertEqual(self.log(log), rows)
        tool_results = [event for event in Ledger(state).events(task) if event["kind"] == "tool_result"]
        self.assertEqual(len(tool_results), 1)
        print("A real runner's tool call to a real peer was interrupted by the engine's timeout with no hold "
              "in effect; its lease stayed unverified until a signed human review through the control CLI, "
              "which refused the governance key, an unknown lease and a clear with no hold")

    async def test_64_cancelled_peer_calls_exhaust_capacity_until_signed_reviews_restore_it(self):
        log = self.root / "hang.jsonl"
        done = self.run_peers(log, "hang", 64)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"arrived": 64, "cancelled": 64})
        rows = self.log(log)
        callers = {row[-1] for row in rows if row[0] == "tools/call"}
        self.assertEqual(len(callers), 64)  # 64 peer processes, each received its call
        self.assertEqual([pid for pid in callers if alive(pid)], [])
        full = self.status()
        self.unchanged(full, [("connector", "unverified")] * 64)
        leases = [lease["id"] for lease in full["blocking"]]

        # A fresh call is refused before its peer process exists.
        refused_log = self.root / "refused.jsonl"
        done = self.run_peers(refused_log, "answer")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"held": "governed work capacity exhausted"})
        self.assertFalse(refused_log.exists())

        # Refused: the governance key, an unknown lease, and a clear with no hold.
        refused = self.review(leases[0], key=0)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("signature rejected", refused.stderr)
        refused = self.review(uuid4().hex)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no matching unresolved lease", refused.stderr)
        refused = self.submit("clear", "human_clearance", 1)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no hold to clear", refused.stderr)
        self.assertEqual(len(self.status()["blocking"]), 64)

        # One signed human review frees one place. The next call takes it; while that call runs,
        # a review of its lease is refused, and it finishes by itself.
        accepted = self.review(leases[0])
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.unchanged(self.status(), [("connector", "unverified")] * 63)
        slow_log = self.root / "slow.jsonl"
        runner = subprocess.Popen([sys.executable, "-c", PEER_RUNNER, str(self.peer), str(slow_log), "slow", "1"],
                                  env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True)
        try:
            deadline = monotonic() + 20
            while not any(row[0] == "tools/call" for row in self.log(slow_log)):
                self.assertLess(monotonic(), deadline, "the slow peer never received its call")
                await asyncio.sleep(0.05)
            running = self.status()
            self.unchanged(running, [("connector", "unverified")] * 63 + [("connector", "active")])
            [active] = [lease["id"] for lease in running["blocking"] if lease["status"] == "active"]
            refused = self.review(active)
            self.assertEqual(refused.returncode, 2)
            self.assertIn("no matching unresolved lease", refused.stderr)
            out, err = runner.communicate(timeout=30)
        finally:
            if runner.poll() is None:
                runner.kill()
                runner.communicate()
        self.assertEqual(runner.returncode, 0, err)
        self.assertEqual(json.loads(out), {"answer": "fixture answer"})
        self.unchanged(self.status(), [("connector", "unverified")] * 63)

        for lease in leases[1:]:
            accepted = self.review(lease)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.unchanged(self.status(), [])
        self.assertEqual(self.notifications(), [])
        print("64 real peer calls cancelled by their caller exhausted governed capacity with no hold in effect: "
              "a fresh call was refused before its peer started. One signed human review let the next call "
              "through; a review of that call while it ran was refused; signed reviews of the rest restored "
              "capacity with generation 0 and no notification")


if __name__ == "__main__":
    unittest.main()
