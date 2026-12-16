"""A queued task whose runner died mid-call waits for review in the queue, with real processes.

`tests/test_governance.py` shows the queue side of "Wait, don't fail" in-process (decision
runtime_hold_changes_ruling_20261216). Here the runner that started the call is its own process,
killed with SIGKILL while its real stdio MCP peer holds the call; every queue step is a separate
`xenteck worker-once` process enrolled through XENTECK_GOVERNANCE_CONFIG, which also runs the
startup recovery ("Auto-recover") before it claims; the review goes through the separate control
CLI; the operator's resume is a fresh runner process.

Pass line: a real worker process took a queued task whose runner had been killed mid-call: it
recovered the dead runner's leases at startup, left the task waiting for review and its job
waiting for the operator, and did not claim it again, also after the review; the operator's
resume completed it with an unknown outcome, the next worker settled the job, and the call never
ran again.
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

from test_auto_recover_real import PEER, RUNNER, alive, recovery_lines
from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT, UNKNOWN_OUTCOME
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.state import State


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class QueueWaitReal(unittest.TestCase):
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

    def review(self, lease):
        generation = json.loads(self.control("status").stdout)["generation"]
        command = ControlCommand(self.system, generation, "reconcile", lease + ":" + "e" * 64, uuid4().hex,
                                 int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[1].sign(command.signable()).hex()}))
        done = self.control("submit", str(path))
        self.assertEqual(done.returncode, 0, done.stderr)

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, state, task, log):
        return [sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)]

    def worker(self, state):
        done = subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(state), "worker-once"],
                              env=self.env, cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout), recovery_lines(done.stderr)

    def test_a_queued_task_whose_runner_died_waits_for_review_in_the_queue(self):
        state, log = self.root / "queue.sqlite", self.root / "peer.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        key = State(Ledger(state)).schedule(task, time())
        # The runner that starts the call is killed with the call in flight.
        runner = subprocess.Popen(self.runner(state, task, log), env=self.env, cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(runner)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            self.assertIsNone(runner.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        runner.send_signal(signal.SIGKILL)
        runner.communicate()
        peer_pid = self.log(log)[0][-1]
        while alive(peer_pid):
            self.assertLess(monotonic(), deadline + 10, "the peer outlived its killed runner")
            sleep(0.05)
        [named] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == LEASE_EVENT]

        # The first worker recovers the dead runner's leases, then the task waits for review.
        result, [report] = self.worker(state)
        self.assertEqual(result, {"job": key, "outcome": "WAITING_OPERATOR"})
        recovered = {item["lease"]: item["status"] for item in report["leases"]}
        self.assertEqual(recovered[named["lease"]], "unverified")
        self.assertEqual(sorted(recovered.values()), ["unverified", "unverified"])
        events = Ledger(state).events(task)
        self.assertEqual([(e["payload"]["lease"], e["payload"]["status"]) for e in events
                          if e["kind"] == AWAITING_REVIEW], [(named["lease"], "unverified")])
        self.assertFalse(any(e["kind"] in {"failure", "tool_result"} for e in events))
        self.assertEqual(Ledger(state).get(task)["state"], "RUNNING")
        self.assertEqual(State(Ledger(state)).jobs("")[0]["state"], "WAITING_OPERATOR")

        # Later workers leave it alone, before and after the review; they have nothing to recover.
        self.assertEqual(self.worker(state), ({"job": None}, []))
        self.review(named["lease"])
        self.assertEqual(self.worker(state), ({"job": None}, []))

        # The operator's resume, a fresh runner, completes it with an unknown outcome.
        resumed = subprocess.run(self.runner(state, task, log), env=self.env, cwd=self.root,
                                 capture_output=True, text=True, timeout=60)
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout.splitlines()[-1])["state"], "COMPLETE")
        [result_event] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == "tool_result"]
        self.assertEqual((result_event["status"], result_event["reason"]), ("unknown", UNKNOWN_OUTCOME))
        self.assertEqual(self.worker(state), ({"job": key, "outcome": "DONE"}, []))
        self.assertEqual(State(Ledger(state)).jobs("")[0]["state"], "DONE")
        rows = [row[0] for row in self.log(log)]
        self.assertEqual((rows.count("start"), rows.count("tools/call")), (1, 1))
        status = json.loads(self.control("status").stdout)
        self.assertEqual((status["cause"], status["generation"]), (None, 0))
        print("A real worker process took a queued task whose runner had been killed mid-call: it recovered the dead "
              "runner's leases at startup, left the task waiting for review and its job waiting for the operator, and "
              "did not claim it again, also after the review; the operator's resume completed it with an unknown "
              "outcome, the next worker settled the job, and the call never ran again")


if __name__ == "__main__":
    unittest.main()
