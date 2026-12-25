"""A resume while the task's runner is still alive mid-call, with real processes.

Grandpa's ruling of 2026-12-16 ("Wait, don't fail": "A task resumed before you sign waits for
your review instead of failing for good.") makes a resumed task wait when its started call's own
tool lease is still recorded as running, because its owner may still be alive.
tests/test_governance.py shows that wait with the test's own process as the live owner, a state
reached in-process (the owner's run ended without settling the lease while the process lived on).

Here the owner is a real runner process, alive and mid-call to a real stdio MCP peer, and the
resume is a separate governed `xenteck resume`. The live runner (paused with SIGSTOP while other
processes write the hold store, so a slow disk cannot fence it, and only at a moment it holds no lock
on the store, so it cannot keep their commits out) still holds the task's worker lock,
so the resume is refused as busy before it reads the call: its startup recovery leaves the live
runner's leases `active` and says why, nothing is recorded, no peer starts, and a signed human
review of the running call's lease is refused. Once the peer answers, the live runner finishes the
task itself with the call's real result, run once, and nothing waits for review.

Pass line:
- A governed CLI resume of a task whose runner was alive mid-call to a real peer was refused as busy
  before it read the call: startup recovery left the live runner's leases active, nothing was
  recorded and no peer started, and a signed review of the running call's lease was refused; once
  the peer answered, the live runner completed the task with the call's real result, run once.
"""
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
import signal
import sqlite3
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

from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

# A real stdio MCP peer. Arguments: log, gate. Every message is logged with the PID before any
# answer. It answers tools/call only once the gate file exists, and exits if its runner dies first.
PEER = r'''
import json, os, sys, time

log, gate = sys.argv[1:3]
parent = os.getppid()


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
                    "serverInfo": {"name": "live-owner-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        while not os.path.exists(gate):
            if os.getppid() != parent:
                note("orphaned")
                sys.exit(0)
            time.sleep(0.02)
        note("answered")
        reply(msg, {"content": [{"type": "text", "text": "found by the live runner's call"}]})
    else:
        reply(msg, {})
'''

# A governed engine run of one task in its own process, enrolled only through
# XENTECK_GOVERNANCE_CONFIG. Its one tool asks the peer.
RUNNER = r'''
import asyncio, json, os, sys
from xenteck.engine import Engine
from xenteck.governance import load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, task, peer, log, gate = sys.argv[1:6]


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log, gate), frozenset({"lookup"}), timeout=30)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"]), wall_seconds=60)
print(json.dumps({"state": asyncio.run(engine.run(task))["state"]}))
'''


def recovery_lines(stderr):
    """The startup recovery reports in a process's stderr, parsed."""
    return [json.loads(line)["governance_recovery"] for line in stderr.splitlines()
            if line.startswith('{"governance_recovery"')]


def holds_lock(pid, path):
    """True while process `pid` holds a POSIX lock on the file at `path` (SQLite's file locks), per /proc/locks."""
    inode = os.stat(path).st_ino
    for line in Path("/proc/locks").read_text().splitlines():
        fields = line.split()
        if "->" in fields or len(fields) < 6 or fields[1] != "POSIX":
            continue  # a waiter, or a lock of another kind
        if int(fields[4]) == pid and int(fields[5].rsplit(":", 1)[1]) == inode:
            return True
    return False


def pause_outside(process, *stores, seconds=10):
    """Stop `process` with SIGSTOP at a moment it holds no lock on any of the SQLite files `stores`:
    the hold store, and the task ledger, which it also reads all the time (hosted CI, 2026-12-25: a stop
    inside a ledger read made the next process's open fail as "local SQLite state is unavailable").

    A live runner checks the hold store every 50 ms in a short read transaction. Stopped inside one,
    it would keep a shared lock on the store for as long as it stays stopped, and no other process
    could commit a write transaction there, not even one that changes nothing (startup recovery
    meeting only a live owner): that process would be refused as "governance store is unavailable"
    after its busy-store window. Measured with a real runner mid-call (2026-12-16): 1,522 of 20,000
    rapid plain stops landed holding a lock on the store, and a commit attempted then was refused;
    with this function 0 of 20,000, and 200 of 200 commits went through. So a stop that lands inside
    a transaction is continued and taken again until it lands outside.
    """
    deadline = monotonic() + seconds
    while True:
        process.send_signal(signal.SIGSTOP)
        while Path(f"/proc/{process.pid}/stat").read_bytes().rsplit(b")", 1)[1][1:2] != b"T":
            if monotonic() > deadline:
                raise AssertionError("the runner never stopped")
            sleep(0.001)
        if not any(holds_lock(process.pid, path) for store in stores
                   for path in (Path(store), Path(f"{store}-shm")) if path.exists()):
            return
        process.send_signal(signal.SIGCONT)
        if monotonic() > deadline:
            raise AssertionError("the runner never stopped outside a transaction")
        sleep(0.001)


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class LiveRunnerBusyReal(unittest.TestCase):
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
        self.state = self.root / "tasks.sqlite"
        self.env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        self.gate_file = self.root / "answer.now"
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        self.gate_file.touch()  # a peer still waiting answers and ends with its runner
        for process in self.processes:
            if process.poll() is None:
                process.send_signal(signal.SIGCONT)
                process.kill()
            process.communicate(timeout=30)

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], env=self.env, cwd=self.root,
                              capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def raw_statuses(self):
        """Every lease the store issued, with its status, read without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return dict(db.execute("SELECT id, status FROM lease"))

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def signed_review(self, lease):
        command = ControlCommand(self.system, self.status()["generation"], "reconcile", lease + ":" + "d" * 64,
                                 uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[1].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def resume(self, task):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(self.state), "--governance-config",
                               str(self.config), "resume", task], env=self.env, cwd=self.root,
                              capture_output=True, text=True, timeout=60)

    def test_a_resume_while_the_runner_is_alive_mid_call_is_refused_as_busy(self):
        task = Ledger(self.state).create("ask the peer once", scopes=("fixture:peer",))
        log, gate = self.root / "peer.jsonl", self.gate_file
        runner = subprocess.Popen([sys.executable, "-c", RUNNER, str(self.state), task, str(self.peer), str(log),
                                   str(gate)], env=self.env, cwd=self.root, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.processes.append(runner)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            self.assertIsNone(runner.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        [named] = [e["payload"] for e in Ledger(self.state).events(task) if e["kind"] == LEASE_EVENT]
        running = {lease for lease, status in self.raw_statuses().items() if status == "active"}
        self.assertIn(named["lease"], running)
        self.assertEqual(len(running), 2)  # the runner's worker lease and its call's tool lease
        recorded = len(Ledger(self.state).events(task))
        # Paused while other processes write the hold store: still alive and still holding the task,
        # but its own hold checks cannot meet those writes on a slow disk (the store waits only
        # 0.25 s for a lock; see "A control command can fence a live runner on a slow disk" in
        # state/TASKS.md), and it is never stopped inside one of them (see pause_outside).
        pause_outside(runner, self.gate.path, self.state)
        self.assertFalse(holds_lock(runner.pid, self.gate.path))

        for _ in range(2):
            busy = self.resume(task)
            self.assertEqual((busy.returncode, busy.stdout), (2, ""))
            self.assertIn("task has a running worker", busy.stderr)
            [report] = recovery_lines(busy.stderr)
            self.assertEqual({item["lease"]: (item["status"], item.get("refused")) for item in report["leases"]},
                             dict.fromkeys(running, ("active", "owner process is still running")))
            self.assertEqual(len(Ledger(self.state).events(task)), recorded)
            self.assertIsNone(runner.poll())
        statuses = self.raw_statuses()
        self.assertEqual({lease: statuses[lease] for lease in running}, dict.fromkeys(running, "active"))
        self.assertEqual(len(statuses), 2)  # the refused resumes took no lease
        refused = self.signed_review(named["lease"])
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no matching unresolved lease", refused.stderr)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"]), (None, 0))
        self.assertEqual([row[0] for row in self.log(log)].count("start"), 1)

        runner.send_signal(signal.SIGCONT)
        gate.touch()
        out, err = runner.communicate(timeout=60)
        self.assertEqual((runner.returncode, json.loads(out)), (0, {"state": "COMPLETE"}), err)
        events = Ledger(self.state).events(task)
        results = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual([(r["status"], json.loads(r["content"])) for r in results],
                         [("ok", "found by the live runner's call")])
        self.assertNotIn(AWAITING_REVIEW, [e["kind"] for e in events])
        self.assertNotIn("failure", [e["kind"] for e in events])
        self.assertEqual({self.raw_statuses()[lease] for lease in running}, {"finished"})
        self.assertEqual(self.status()["blocking"], [])
        rows = [row[0] for row in self.log(log)]
        self.assertEqual((rows.count("start"), rows.count("tools/call"), rows.count("answered")), (1, 1, 1))
        after = self.resume(task)
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertEqual((json.loads(after.stdout)["state"], recovery_lines(after.stderr)), ("COMPLETE", []))
        print("A governed CLI resume of a task whose runner was alive mid-call to a real peer was refused as busy "
              "before it read the call: startup recovery left the live runner's leases active, nothing was "
              "recorded and no peer started, and a signed review of the running call's lease was refused; once "
              "the peer answered, the live runner completed the task with the call's real result, run once")


if __name__ == "__main__":
    unittest.main()
