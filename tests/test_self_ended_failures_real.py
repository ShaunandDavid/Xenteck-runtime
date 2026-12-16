"""Failures that end by themselves, shown with real processes.

`tests/test_hold_direct_paths.py` proves the rule of "Failures that end by themselves" in
docs/GOVERNANCE_HOLD.md in-process: an engine tool whose handler raises, connector operations that
raise after first contact, and failures that cross a hold committed by the test's own coordinator.
Here separate runner processes do the governed work, enrolled only through
XENTECK_GOVERNANCE_CONFIG; each call goes to a real stdio MCP peer process that answers `tools/call`
with an error; every hold and review goes through the separate control CLI.

A failure that crosses a hold needs the hold to commit after the peer answered and before the call
returns. If it commits while the peer process is still shutting down, the hold watcher cancels the
call first and the lease stays unverified for that reason instead. So the crossing cases commit the
hold with a blocking call (the event loop gets no turn): the connector case right after the real
peer's session has closed, inside `LocalPeer.call`; the engine case in the tool handler, right
after `LocalPeer.call` raised. Nothing in the runtime is patched; the connector case wraps the
`stdio_client` that `xenteck.mcp_local` uses so the hook runs at that point.

Pass lines:
- 70 real engine tool calls whose real peers answered with an error left no blocking lease with no
  hold in effect: generation 0, no notification, and the next call was answered
- 70 direct governed peer calls whose real peers answered with an error left no blocking lease with
  no hold in effect: generation 0, no notification, and the next call was answered
- A real peer's error with a hold committed through the control CLI after its session closed and
  before the call returned kept the connector lease unverified until a signed human review
- A real engine tool call whose peer answered with an error, with a hold committed through the
  control CLI before the handler returned, kept its tool lease unverified until a signed human review
"""
from dataclasses import asdict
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

try:
    import mcp  # noqa: F401  (LocalPeer needs the optional MCP SDK)
except ImportError:
    mcp = None

from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

# A real stdio MCP peer in standard-library JSON-RPC. Arguments: log, mode. Every message is logged
# with the PID before any answer. On tools/call: "error" answers with isError, "answer" answers.
PEER = r'''
import json, os, sys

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
                    "serverInfo": {"name": "self-ended-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        failed = mode == "error"
        reply(msg, {"content": [{"type": "text", "text": "fixture failure" if failed else "fixture answer"}],
                    "isError": failed})
    else:
        reply(msg, {})
'''

# Commit a signed hold through the separate control CLI and wait until it returns. The operator's
# control process does not inherit the launcher's enrollment variable.
TRIGGER = r'''
import os, subprocess, sys


def commit_hold(config, envelope):
    env = {key: value for key, value in os.environ.items() if key != "XENTECK_GOVERNANCE_CONFIG"}
    done = subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config", config,
                           "submit", envelope], env=env, capture_output=True, text=True, timeout=20)
    return done.returncode
'''

# Governed engine runs in their own process, enrolled only through XENTECK_GOVERNANCE_CONFIG.
# Arguments: state, peer, log, then one term per task. Each task's one tool call asks a fresh peer
# process in the mode its term names. Term "cross" asks an "error" peer and, after LocalPeer.call
# raised, commits the hold (envelope and config in the last two arguments) before raising.
ENGINE_RUNNER = TRIGGER + r'''
import asyncio, json
from xenteck.engine import Engine
from xenteck.governance import GovernanceHeld, load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, peer, log, terms = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(",")
gate = load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"])
trigger = []


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log, "error" if term == "cross" else term),
                       frozenset({"lookup"}), timeout=25)
    try:
        result = await client.call("lookup", {"term": term})
    except ValueError:
        if term == "cross":
            trigger.append(commit_hold(sys.argv[6], sys.argv[5]))
        raise
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=20)
ledger = Ledger(state)
done = []
try:
    for term in terms:
        calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": term})), ModelEvent("done")),
                 1: (ModelEvent("text", "done"), ModelEvent("done"))}
        task = ledger.create(f"ask the peer: {term}", scopes=("fixture:peer",))
        done.append(task)
        engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                        governance=gate)
        asyncio.run(engine.run(task))
except GovernanceHeld as exc:
    print(json.dumps({"tasks": done, "held": str(exc), "trigger": trigger}))
    sys.exit(3)
print(json.dumps({"tasks": done, "trigger": trigger}))
'''

# Direct governed peer calls in their own process. Arguments: peer, log, mode, count. "cross": one
# call to an "error" peer whose session close is followed, before the call returns, by a hold
# committed through the control CLI (envelope and config in the last two arguments).
PEER_RUNNER = TRIGGER + r'''
import asyncio, json
from contextlib import asynccontextmanager
from xenteck.governance import GovernanceHeld
from xenteck import mcp_local

peer, log, mode, count = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
trigger = []

if mode == "cross":
    original = mcp_local.stdio_client

    @asynccontextmanager
    async def closes_then_holds(*args, **kwargs):
        async with original(*args, **kwargs) as streams:
            yield streams
        # The peer has answered and its process is closed. From here to the call's return
        # nothing awaits, so the hold watcher cannot see this hold before the call ends.
        trigger.append(commit_hold(sys.argv[6], sys.argv[5]))

    mcp_local.stdio_client = closes_then_holds


async def main():
    outcomes = []
    for _ in range(count):
        client = mcp_local.LocalPeer(sys.executable, (peer, log, "error" if mode == "cross" else mode),
                                     frozenset({"lookup"}), timeout=25)
        try:
            result = await client.call("lookup", {"term": "x"})
            outcomes.append(result.content[0].text)
        except ValueError as exc:
            outcomes.append("ValueError: " + str(exc))
    return outcomes


try:
    print(json.dumps({"outcomes": asyncio.run(main()), "trigger": trigger}))
except GovernanceHeld as exc:
    print(json.dumps({"held": str(exc), "trigger": trigger}))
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
class SelfEndedFailuresReal(unittest.TestCase):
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

    def envelope(self, action, detail, key):
        """A signed command for the current generation, written where the control CLI reads it."""
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return str(path)

    def submit(self, action, detail, key):
        """Signed control through the separate control process, never in-process."""
        return self.control("submit", self.envelope(action, detail, key))

    def notifications(self):
        done = self.control("notifications")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["notifications"]

    def leases(self, state):
        return sorted((lease["lane"], lease["status"]) for lease in state["blocking"])

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, script, *args, timeout=240):
        return subprocess.run([sys.executable, "-c", script, *map(str, args)], env=self.env, cwd=self.root,
                              capture_output=True, timeout=timeout, text=True)

    def calls_reached_distinct_peers_now_gone(self, log, count):
        rows = self.log(log)
        callers = [row[-1] for row in rows if row[0] == "tools/call"]
        self.assertEqual(len(callers), count)
        self.assertEqual(len(set(callers)), count)  # one peer process per call
        self.assertEqual([pid for pid in {row[-1] for row in rows} if alive(pid)], [])
        return rows

    def settle_by_signed_review(self, lane):
        """One unverified lease of this lane blocks a hold: only the human key may review it and
        then clear, and clearance waits for the review."""
        held = self.status()
        self.assertIsNotNone(held["cause"])
        self.assertEqual(held["generation"], 1)
        self.assertEqual(self.leases(held), [(lane, "unverified")])
        [lease] = held["blocking"]
        refused = self.submit("clear", "human_clearance", 1)
        self.assertEqual(refused.returncode, 2)
        refused = self.submit("reconcile", lease["id"] + ":" + "c" * 64, 0)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("signature rejected", refused.stderr)
        self.assertEqual(self.leases(self.status()), [(lane, "unverified")])
        accepted = self.submit("reconcile", lease["id"] + ":" + "c" * 64, 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(self.submit("clear", "human_clearance", 0).returncode, 2)
        accepted = self.submit("clear", "human_clearance", 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        cleared = self.status()
        self.assertEqual((cleared["cause"], cleared["generation"], cleared["blocking"]), (None, 2, []))

    def test_70_engine_tool_failures_from_real_peers_leave_no_blocking_lease(self):
        log, state = self.root / "peer.jsonl", self.root / "state.sqlite"
        done = self.runner(ENGINE_RUNNER, state, self.peer, log, ",".join(["error"] * 70 + ["answer"]))
        self.assertEqual(done.returncode, 0, done.stderr)
        tasks = json.loads(done.stdout.splitlines()[-1])["tasks"]
        self.assertEqual(len(tasks), 71)
        self.calls_reached_distinct_peers_now_gone(log, 71)
        ledger = Ledger(state)
        for index, task in enumerate(tasks):
            self.assertEqual(ledger.get(task)["state"], "COMPLETE")
            [result] = [event["payload"] for event in ledger.events(task) if event["kind"] == "tool_result"]
            if index < 70:
                self.assertEqual((result["status"], result["code"]), ("error", "ValueError"))
            else:  # more than 64 failures in, the 71st call still took a lease and was answered
                self.assertEqual((result["status"], json.loads(result["content"])), ("ok", "fixture answer"))
        state_now = self.status()
        self.assertEqual((state_now["cause"], state_now["generation"], state_now["blocking"]), (None, 0, []))
        self.assertEqual(self.notifications(), [])
        print("70 real engine tool calls whose real peers answered with an error left no blocking lease "
              "with no hold in effect: generation 0, no notification, and the next call was answered")

    def test_70_direct_peer_failures_leave_no_blocking_lease(self):
        log = self.root / "peer.jsonl"
        done = self.runner(PEER_RUNNER, self.peer, log, "error", 70)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"outcomes": ["ValueError: MCP tool reported an error"] * 70,
                                                   "trigger": []})
        answered = self.runner(PEER_RUNNER, self.peer, log, "answer", 1)
        self.assertEqual(answered.returncode, 0, answered.stderr)
        self.assertEqual(json.loads(answered.stdout), {"outcomes": ["fixture answer"], "trigger": []})
        self.calls_reached_distinct_peers_now_gone(log, 71)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(self.notifications(), [])
        print("70 direct governed peer calls whose real peers answered with an error left no blocking lease "
              "with no hold in effect: generation 0, no notification, and the next call was answered")

    def test_peer_error_that_crosses_a_hold_keeps_the_connector_lease_unverified(self):
        log = self.root / "peer.jsonl"
        envelope = self.envelope("trigger", "threshold_reached", 0)
        done = self.runner(PEER_RUNNER, self.peer, log, "cross", 1, envelope, self.config, timeout=60)
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        outcome = json.loads(done.stdout)
        self.assertEqual(outcome["trigger"], [0])  # the hold committed after the session closed
        # The peer received the call and answered it; its process is gone.
        rows = self.calls_reached_distinct_peers_now_gone(log, 1)
        self.assertEqual([row[0] for row in rows],
                         ["start", "initialize", "notifications/initialized", "tools/list", "tools/call"])
        self.settle_by_signed_review("connector")
        self.assertEqual(self.log(log), rows)  # review and clearance started nothing
        answered = self.runner(PEER_RUNNER, self.peer, log, "answer", 1)
        self.assertEqual(answered.returncode, 0, answered.stderr)
        self.assertEqual(json.loads(answered.stdout), {"outcomes": ["fixture answer"], "trigger": []})
        self.assertEqual(self.status()["blocking"], [])
        print("A real peer's error with a hold committed through the control CLI after its session closed and "
              "before the call returned kept the connector lease unverified until a signed human review")

    def test_engine_tool_failure_that_crosses_a_hold_keeps_the_tool_lease_unverified(self):
        log, state = self.root / "peer.jsonl", self.root / "state.sqlite"
        envelope = self.envelope("trigger", "threshold_reached", 0)
        done = self.runner(ENGINE_RUNNER, state, self.peer, log, "cross", envelope, self.config, timeout=60)
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        outcome = json.loads(done.stdout)
        self.assertEqual(outcome["trigger"], [0])  # the hold committed before the handler returned
        [task] = outcome["tasks"]
        rows = self.calls_reached_distinct_peers_now_gone(log, 1)
        # The call started and has no result: nothing records it as a plain failure.
        kinds = [event["kind"] for event in Ledger(state).events(task)]
        self.assertIn("tool_started", kinds)
        self.assertNotIn("tool_result", kinds)
        self.assertNotEqual(Ledger(state).get(task)["state"], "COMPLETE")
        self.settle_by_signed_review("tool")
        self.assertEqual(self.log(log), rows)  # review and clearance started nothing
        done = self.runner(ENGINE_RUNNER, state, self.peer, log, "answer", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        [fresh] = json.loads(done.stdout)["tasks"]
        self.assertEqual(Ledger(state).get(fresh)["state"], "COMPLETE")
        self.assertEqual(self.status()["blocking"], [])
        print("A real engine tool call whose peer answered with an error, with a hold committed through the "
              "control CLI before the handler returned, kept its tool lease unverified until a signed human review")


if __name__ == "__main__":
    unittest.main()
