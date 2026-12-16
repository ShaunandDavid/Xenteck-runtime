"""A started call whose lease owner is still alive waits for review, with real processes.

`tests/test_governance.py` shows this in-process ("Wait, don't fail", decision
runtime_hold_changes_ruling_20261216): a tool lease left `active` whose recorded owner is the
test's own live process. Here it arises the way it can outside a test. The runner is the real
engine in its own process, enrolled only through XENTECK_GOVERNANCE_CONFIG, with one tool that
asks a real stdio MCP peer process; the peer receives `tools/call` and never answers. While the
call is in flight, a separate process takes an exclusive SQLite lock on the hold store and keeps
it until the runner's run has ended. The engine's in-call check finds the store unavailable and
fences the call, and neither the tool lease nor the worker lease can be settled, so both stay
`active` under the runner's own identity. The runner process then stays alive, as the API server
or a long-running worker would after one task's error.

While it lives, separate governed `xenteck resume` processes run their startup recovery
("Auto-recover"), which must refuse the live owner, and then find the call's lease still
running: the task waits for review, recorded once, and no peer starts. The control CLI's
`recover` and the human key's review are refused. Once the runner exits, the next resume's
startup recovery marks both leases `unverified`; one signed human envelope names both ("Batch
review"); a fresh runner (the operator's resume) completes the task with an unknown outcome.

Pass line: a runner process whose hold store stayed busy from the middle of its call to a real
peer until its run ended left its worker and tool leases running under its own live identity;
while it lived, governed CLI resumes recovered nothing, left the task waiting for review with one
record and started no peer, and the control CLI's recovery and the human review were refused;
once it exited, the next resume's startup recovery marked both leases unverified, one signed
review of both released the task, a fresh runner completed it with an unknown outcome, and the
call never ran again.
"""
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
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

from test_auto_recover_real import PEER, RUNNER, alive, recovery_lines
from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT, UNKNOWN_OUTCOME
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

# The same governed run as RUNNER, in a process that outlives its run: it writes how the run
# ended to a file and then waits until the test lets it exit, as a long-lived governed process
# (the API server, a running worker) goes on after one task's error.
OWNER = r'''
import asyncio, json, os, sys, time
from xenteck.engine import Engine
from xenteck.governance import load_governance
from xenteck.ledger import Ledger
from xenteck.mcp_local import LocalPeer
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

state, task, peer, log, outcome, leave = sys.argv[1:7]


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log), frozenset({"lookup"}), timeout=30)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"]), wall_seconds=60)
try:
    ended = {"state": asyncio.run(engine.run(task))["state"]}
except Exception as exc:
    ended = {"error": type(exc).__name__, "message": str(exc)}
with open(outcome + ".part", "w", encoding="utf-8") as stream:
    json.dump(ended, stream)
os.replace(outcome + ".part", outcome)
deadline = time.monotonic() + 120
while not os.path.exists(leave) and time.monotonic() < deadline:
    time.sleep(0.05)
'''

# Another program on the same account holds the hold store busy: an exclusive SQLite lock, taken
# and announced, kept until the test says to let go.
LOCKER = r'''
import os, sqlite3, sys, time
store, taken, release = sys.argv[1:4]
db = sqlite3.connect(store, isolation_level=None)
db.execute("BEGIN EXCLUSIVE")
open(taken, "w").close()
deadline = time.monotonic() + 60
while not os.path.exists(release) and time.monotonic() < deadline:
    time.sleep(0.02)
db.execute("COMMIT")
db.close()
'''


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class LiveOwnerWaitReal(unittest.TestCase):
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
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.communicate()

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def review(self, leases, key):
        """One signed reconcile naming every lease in `leases`, submitted through the control CLI."""
        detail = ",".join(lease + ":" + "f" * 64 for lease in leases)
        command = ControlCommand(self.system, self.status()["generation"], "reconcile", detail, uuid4().hex,
                                 int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def leases(self):
        """Every lease the store issued: status and recorded owner PID, read without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return {lease: (status, pid) for lease, status, pid in db.execute(
                "SELECT l.id, l.status, o.pid FROM lease l LEFT JOIN lease_owner o ON o.lease = l.id")}

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def wait_for(self, path, process, what, seconds=30):
        deadline = monotonic() + seconds
        while not path.exists():
            self.assertIsNone(process.poll(), f"{what}: the process ended first")
            self.assertLess(monotonic(), deadline, f"{what}: not within {seconds} s")
            sleep(0.02)

    def resume(self, state, task):
        """A governed `xenteck resume` in its own process: its startup recovery report and its result."""
        done = subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(state), "--governance-config",
                               str(self.config), "resume", task], env=self.env, cwd=self.root,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        [report] = recovery_lines(done.stderr)
        return {item["lease"]: (item["status"], item.get("owner"), item.get("refused"))
                for item in report["leases"]}, json.loads(done.stdout)

    def test_a_call_whose_owner_is_still_alive_waits_for_review_until_it_is_gone(self):
        state, log = self.root / "live.sqlite", self.root / "peer.jsonl"
        outcome, leave = self.root / "outcome.json", self.root / "leave"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        owner = subprocess.Popen([sys.executable, "-c", OWNER, str(state), task, str(self.peer), str(log),
                                  str(outcome), str(leave)],
                                 env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(owner)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            self.assertIsNone(owner.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)

        # Another process holds the store busy from mid-call until the runner's run has ended.
        taken, release = self.root / "taken", self.root / "release"
        locker = subprocess.Popen([sys.executable, "-c", LOCKER, str(self.gate.path), str(taken), str(release)],
                                  cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(locker)
        self.wait_for(taken, locker, "the store lock")
        self.wait_for(outcome, owner, "the runner's run")
        release.touch()
        self.assertEqual(locker.wait(timeout=20), 0)
        ended = json.loads(outcome.read_text(encoding="utf-8"))
        self.assertEqual(ended, {"error": "GovernanceHeld",
                                 "message": "governance store is unavailable; execution fenced"})
        peer_pid = self.log(log)[0][-1]
        deadline = monotonic() + 10
        while alive(peer_pid):  # the fenced call closed the peer's input, so it exits
            self.assertLess(monotonic(), deadline, "the peer outlived its fenced call")
            sleep(0.05)
        self.assertIn("eof", [row[0] for row in self.log(log)])

        # The call started and named its lease; no result. Both leases are still running under the
        # runner's own identity, and the runner is alive.
        events = Ledger(state).events(task)
        [named] = [e["payload"] for e in events if e["kind"] == LEASE_EVENT]
        self.assertFalse(any(e["kind"] in {"tool_result", "failure"} for e in events))
        self.assertEqual(Ledger(state).get(task)["state"], "RUNNING")
        mine = self.leases()
        self.assertEqual(set(mine.values()), {("active", owner.pid)})
        self.assertEqual(len(mine), 2)
        self.assertIn(named["lease"], mine)
        other = (set(mine) - {named["lease"]}).pop()
        self.assertIsNone(owner.poll())
        state_row = self.status()
        self.assertEqual((state_row["cause"], state_row["generation"]), (None, 0))

        # While it lives: each resume's startup recovery refuses the live owner, the task waits for
        # review of its call's own lease (recorded once), and no peer starts.
        for _ in range(2):
            report, result = self.resume(state, task)
            self.assertEqual(report, dict.fromkeys(mine, ("active", None, "owner process is still running")))
            self.assertEqual((result["state"], result["awaiting_review"]["lease"], result["awaiting_review"]["status"]),
                             ("RUNNING", named["lease"], "active"))
        waits = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == AWAITING_REVIEW]
        self.assertEqual([(w["lease"], w["status"]) for w in waits], [(named["lease"], "active")])
        recovered = self.control("recover")
        self.assertEqual(recovered.returncode, 0, recovered.stderr)
        self.assertEqual({item["lease"]: (item["status"], item["refused"])
                          for item in json.loads(recovered.stdout)["leases"]},
                         dict.fromkeys(mine, ("active", "owner process is still running")))
        refused = self.review([named["lease"]], 1)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no matching unresolved lease", refused.stderr)
        self.assertEqual({lease: self.leases()[lease] for lease in mine}, mine)
        rows = [row[0] for row in self.log(log)]
        self.assertEqual((rows.count("start"), rows.count("tools/call")), (1, 1))
        self.assertIsNone(owner.poll())

        # The owner exits; that settles nothing. The next resume's startup recovery marks both
        # leases unverified, and the task still waits, with no second record.
        leave.touch()
        owner.communicate(timeout=30)
        self.assertEqual(owner.returncode, 0)
        self.assertFalse(alive(owner.pid))
        self.assertEqual({lease: self.leases()[lease][0] for lease in mine}, dict.fromkeys(mine, "active"))
        report, result = self.resume(state, task)
        self.assertEqual(report, dict.fromkeys(mine, ("unverified", "absent", None)))
        self.assertEqual((result["state"], result["awaiting_review"]["lease"]), ("RUNNING", named["lease"]))
        self.assertEqual(sum(e["kind"] == AWAITING_REVIEW for e in Ledger(state).events(task)), 1)
        self.assertEqual({lease: self.leases()[lease][0] for lease in mine}, dict.fromkeys(mine, "unverified"))

        # One human envelope names both (the governance key's is refused); then a fresh runner, the
        # operator's resume, completes the task with an unknown outcome and the call never runs again.
        self.assertEqual(self.review([named["lease"], other], 0).returncode, 2)
        accepted = self.review([named["lease"], other], 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual({lease: self.leases()[lease][0] for lease in mine}, dict.fromkeys(mine, "human_reconciled"))
        resumed = subprocess.run([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)],
                                 env=self.env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout.splitlines()[-1])["state"], "COMPLETE")
        events = Ledger(state).events(task)
        [result_event] = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual((result_event["status"], result_event["reason"]), ("unknown", UNKNOWN_OUTCOME))
        self.assertFalse(any(e["kind"] == "failure" for e in events))
        rows = [row[0] for row in self.log(log)]
        self.assertEqual((rows.count("start"), rows.count("tools/call")), (1, 1))
        state_row = self.status()
        self.assertEqual((state_row["cause"], state_row["generation"], state_row["blocking"]), (None, 0, []))
        self.assertEqual(self.gate.notifications(), [])
        print("A runner process whose hold store stayed busy from the middle of its call to a real peer until its run "
              "ended left its worker and tool leases running under its own live identity; while it lived, governed "
              "CLI resumes recovered nothing, left the task waiting for review with one record and started no peer, "
              "and the control CLI's recovery and the human review were refused; once it exited, the next resume's "
              "startup recovery marked both leases unverified, one signed review of both released the task, a fresh "
              "runner completed it with an unknown outcome, and the call never ran again")


if __name__ == "__main__":
    unittest.main()
