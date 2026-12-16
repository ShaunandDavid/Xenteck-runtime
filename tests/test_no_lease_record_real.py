"""A started call with no lease record still fails closed once the hold is enrolled, with real processes.

Grandpa's ruling of 2026-12-16 ("Wait, don't fail": "A task resumed before you sign waits for
your review instead of failing for good.") lets a resumed task wait for the signed review of its
interrupted call's own tool lease. Its scope keeps one case failing: a started call with no lease
record can never be reviewed, so waiting for a review would wait forever.

tests/test_governance.py shows that case by writing the start record by hand. Here it arises the
way it can outside a test: a runner process with no hold enrolled (the ledger has never been
bound to one) is killed with SIGKILL while its one tool call is with a real stdio MCP peer, so the
ledger holds a `tool_started` and no `tool_lease`. Then the operator enrolls the hold: the first
enrolled process binds the ledger for good. A governed `xenteck resume` (startup recovery
included) must fail that task closed, record no wait and start no peer; an unenrolled resume, or
an unenrolled runner of new work, is refused by the sticky enrollment and starts nothing.

Control, in the same ledger: an enrolled runner killed the same way leaves a call whose start
names its tool lease, and the same governed resume leaves that task waiting for the review of
that lease. The difference between the two tasks is the lease record alone.

Pass line:
- A runner with no hold enrolled was killed mid-call to a real peer, leaving a started call with
  no lease record; after the hold was enrolled, a governed CLI resume failed that task closed,
  recorded no wait and started no peer, and an unenrolled resume and an unenrolled runner were
  then refused; an enrolled runner killed the same way in the same ledger left its task waiting
  for review of its own lease.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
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

from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT
from xenteck.governance import HoldCoordinator
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"
UNRESOLVED = "unresolved tool operation; manual reconciliation required"
UNENROLLED = "runtime must supply its enrolled hold coordinator"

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
                    "serverInfo": {"name": "no-lease-record-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        sys.stdin.read()
        note("eof")
        break
    else:
        reply(msg, {})
'''

# An engine run of one task in its own process. It is enrolled only when its environment names
# the hold through XENTECK_GOVERNANCE_CONFIG; otherwise it runs with no hold coordinator, as a
# runtime did before the operator enrolled one. Its one tool asks the peer.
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


config = os.environ.get("XENTECK_GOVERNANCE_CONFIG")
tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(config) if config else None, wall_seconds=60)
print(json.dumps({"state": asyncio.run(engine.run(task))["state"]}))
'''


def alive(pid):
    """Process table observation. A zombie has exited and only awaits its parent."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3] != b"Z"


def recovery_lines(stderr):
    """The startup recovery reports in a process's stderr, parsed."""
    return [json.loads(line)["governance_recovery"] for line in stderr.splitlines()
            if line.startswith('{"governance_recovery"')]


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class NoLeaseRecordReal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        store = self.root / "control"
        store.mkdir(mode=0o700)
        self.system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in keys]
        self.gate = HoldCoordinator.initialize(store / "hold.sqlite", self.system, *public)
        self.config = store / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.gate.path),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        self.peer = self.root / "peer.py"
        self.peer.write_text(PEER)
        self.state = self.root / "tasks.sqlite"
        # The runtime's own environment, with and without the launcher's hold configuration.
        self.bare = {name: value for name, value in os.environ.items() if name != "XENTECK_GOVERNANCE_CONFIG"}
        self.enrolled = dict(self.bare, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.communicate()

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], env=self.enrolled, cwd=self.root,
                              capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def raw_statuses(self):
        """Every lease the store issued, with its status, read without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return dict(db.execute("SELECT id, status FROM lease"))

    def binding(self):
        """The hold enrollment the ledger is bound to, read without the runtime, or None."""
        with closing(sqlite3.connect(f"file:{self.state}?mode=ro", uri=True)) as db:
            row = db.execute("SELECT enrollment FROM hold_binding WHERE singleton=1").fetchone()
        return row[0] if row else None

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def kinds(self, task):
        return [event["kind"] for event in Ledger(self.state).events(task)]

    def runner(self, task, log, env):
        """A runner process for the task, returned once its call has reached the peer."""
        process = subprocess.Popen([sys.executable, "-c", RUNNER, str(self.state), task, str(self.peer), str(log)],
                                   env=env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(process)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            self.assertIsNone(process.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        return process

    def kill(self, process, log):
        process.send_signal(signal.SIGKILL)
        process.communicate()
        self.assertEqual(process.returncode, -signal.SIGKILL)
        peer_pid = self.log(log)[0][-1]
        deadline = monotonic() + 10
        while alive(peer_pid):  # its input closed with the runner, so the peer exits
            self.assertLess(monotonic(), deadline, "the peer outlived its killed runner")
            sleep(0.05)

    def cli(self, *args, enrolled):
        options = ["--governance-config", str(self.config)] if enrolled else []
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(self.state), *options, *args],
                              env=self.enrolled if enrolled else self.bare, cwd=self.root,
                              capture_output=True, text=True, timeout=60)

    def test_a_started_call_with_no_lease_record_fails_closed_once_the_hold_is_enrolled(self):
        # 1. Before enrollment: a runner with no hold is killed mid-call.
        first = Ledger(self.state).create("ask the peer once", scopes=("fixture:peer",))
        self.assertIsNone(self.binding())
        first_log = self.root / "first.jsonl"
        self.kill(self.runner(first, first_log, self.bare), first_log)
        kinds = self.kinds(first)
        self.assertIn("tool_started", kinds)
        self.assertNotIn(LEASE_EVENT, kinds)  # the start names no lease: there was none to name
        self.assertNotIn("tool_result", kinds)
        self.assertEqual(Ledger(self.state).get(first)["state"], "RUNNING")
        self.assertEqual(self.raw_statuses(), {})  # the runner never touched the hold store
        self.assertIsNone(self.binding())

        # 2. The hold is enrolled. The governed resume binds the ledger, recovers nothing (no lease
        # is running), and fails the task closed: there is no lease a person could review.
        done = self.cli("resume", first, enrolled=True)
        self.assertEqual(done.returncode, 1, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual((result["state"], result["failure"]), ("FAILED", UNRESOLVED))
        self.assertNotIn("awaiting_review", result)
        self.assertEqual(recovery_lines(done.stderr), [])
        self.assertEqual(self.binding(), self.gate.enrollment())
        events = Ledger(self.state).events(first)
        self.assertEqual([e["payload"] for e in events if e["kind"] == "failure"], [{"code": UNRESOLVED}])
        self.assertNotIn(AWAITING_REVIEW, [e["kind"] for e in events])
        self.assertNotIn("tool_result", [e["kind"] for e in events])
        self.assertEqual([row[0] for row in self.log(first_log)].count("start"), 1)  # no second peer
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertNotIn(LEASE_EVENT, [e["kind"] for e in events])

        # 3. The enrollment sticks: an unenrolled resume, and an unenrolled runner of new work, are
        # refused before anything runs, so no new start without a lease can arise in this ledger.
        recorded = len(events)
        bare = self.cli("resume", first, enrolled=False)
        self.assertEqual((bare.returncode, bare.stdout), (2, ""))
        self.assertIn(UNENROLLED, bare.stderr)
        self.assertEqual((Ledger(self.state).get(first)["state"], len(Ledger(self.state).events(first))),
                         ("FAILED", recorded))
        late = Ledger(self.state).create("ask the peer once", scopes=("fixture:peer",))
        late_log = self.root / "late.jsonl"
        refused = subprocess.run([sys.executable, "-c", RUNNER, str(self.state), late, str(self.peer), str(late_log)],
                                 env=self.bare, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn(UNENROLLED, refused.stderr)
        self.assertEqual((Ledger(self.state).get(late)["state"], self.log(late_log)), ("NEW", []))
        self.assertEqual([row[0] for row in self.log(first_log)].count("start"), 1)

        # 4. Control in the same ledger: an enrolled runner killed the same way names its tool
        # lease in the start, and the same governed resume leaves its task waiting for that review.
        second = Ledger(self.state).create("ask the peer once", scopes=("fixture:peer",))
        second_log = self.root / "second.jsonl"
        self.kill(self.runner(second, second_log, self.enrolled), second_log)
        [named] = [e["payload"] for e in Ledger(self.state).events(second) if e["kind"] == LEASE_EVENT]
        self.assertEqual(self.raw_statuses()[named["lease"]], "active")
        waited = self.cli("resume", second, enrolled=True)
        self.assertEqual(waited.returncode, 0, waited.stderr)
        [report] = recovery_lines(waited.stderr)
        self.assertIn((named["lease"], "unverified"),
                      [(item["lease"], item["status"]) for item in report["leases"]])
        result = json.loads(waited.stdout)
        self.assertEqual((result["state"], result["awaiting_review"]["lease"], result["awaiting_review"]["status"]),
                         ("RUNNING", named["lease"], "unverified"))
        kinds = self.kinds(second)
        self.assertEqual((kinds.count(AWAITING_REVIEW), kinds.count("failure"), kinds.count("tool_result")), (1, 0, 0))
        self.assertEqual([row[0] for row in self.log(second_log)].count("start"), 1)
        self.assertEqual(Ledger(self.state).get(first)["state"], "FAILED")
        print("A runner with no hold enrolled was killed mid-call to a real peer, leaving a started call with no "
              "lease record; after the hold was enrolled, a governed CLI resume failed that task closed, recorded "
              "no wait and started no peer, and an unenrolled resume and an unenrolled runner were then refused; "
              "an enrolled runner killed the same way in the same ledger left its task waiting for review of its "
              "own lease")


if __name__ == "__main__":
    unittest.main()
