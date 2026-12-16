"""One signed review of two calls stopped mid-call by a hold, with real processes.

`tests/test_governance_batch_review.py` proves this in-process: a hold stops two tasks mid-call,
one signed review names both calls' leases, and after clearance both tasks complete with the call
recorded as `unknown`, run once. Here each task runs in its own runner process (the real engine,
enrolled only through `XENTECK_GOVERNANCE_CONFIG`), and each call asks its own real stdio peer
process that receives `tools/call` and never answers (the peer and runner of
`tests/test_hold_midcall_resume_real.py`). The hold, every review and the clearance go through the
separate control CLI; nothing is patched. Each resume runs in a fresh runner process.

Both runners are paused while the control CLI commits the hold, then continued, and the hold stops
them at their next check, as in tests/test_hold_midcall_resume_real.py (see its docstring): left
running, a runner's own hold check can meet that commit and, on a slow disk, be fenced
("governance store is unavailable; execution fenced") instead of reading the hold. That happened in
hosted CI (push run 49833985457) and reproduces with the control CLI's fsync delayed 300 ms. Each
pause lands only outside the runner's own store reads (pause_outside).

Pass line: a hold committed by the control CLI stopped two runner processes mid-call to real peers;
one signed envelope naming both calls' leases was accepted after a list naming one of them and a
lease the store never issued was refused and changed nothing; after signed clearance fresh runners
completed both tasks, the model was told each outcome is unknown, and neither call ran again.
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

from test_hold_midcall_resume_real import BOUND, HELD, LATE, PEER, PEER_BOUND, RUNNER, STOPPED, alive
from test_live_runner_busy_real import holds_lock, pause_outside
from xenteck.context_window import turns as saved_turns
from xenteck.engine import LEASE_EVENT, UNKNOWN_OUTCOME
from xenteck.governance import ControlCommand, HoldCoordinator, WorkLease
from xenteck.ledger import Ledger


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class BatchReviewResumeReal(unittest.TestCase):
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
        self.env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        self.script = self.root / "peer.py"
        self.script.write_text(PEER)
        self.state = self.root / "task.sqlite"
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
        return sorted((lease["id"], lease["lane"], lease["status"]) for lease in self.status()["blocking"])

    def submit(self, action, detail, key):
        """Signed control through the separate control process. Key 0 is the governance signer and
        key 1 the human signer."""
        command = ControlCommand(self.system, self.status()["generation"], action, detail, uuid4().hex,
                                 int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def review(self, leases, key):
        return self.submit("reconcile", ",".join(lease + ":" + "b" * 64 for lease in leases), key)

    @staticmethod
    def log(trace):
        if not trace.exists():
            return []
        return [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]

    def runner(self, task, trace, generation="-"):
        return [sys.executable, "-c", RUNNER, str(self.state), task, "peer", str(self.script), str(trace),
                str(generation), str(BOUND), str(PEER_BOUND), str(LATE)]

    def resume(self, task, trace, generation="-"):
        done = subprocess.run(self.runner(task, trace, generation), env=self.env, cwd=self.root,
                              capture_output=True, timeout=BOUND, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[-1])

    def test_one_signed_review_of_two_calls_stopped_mid_call_resumes_both_tasks(self):
        calls = []
        for n in (1, 2):
            task = Ledger(self.state).create(f"run the fixture once ({n})", scopes=("fixture:work",))
            trace = self.root / f"peer{n}.jsonl"
            process = subprocess.Popen(self.runner(task, trace), env=self.env, cwd=self.root,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.runners.append(process)
            calls.append((task, trace, process))
        deadline = monotonic() + 30
        while not all(any(row[0] == "tools/call" for row in self.log(trace)) for _, trace, _ in calls):
            for _, _, process in calls:
                self.assertIsNone(process.poll(), "a runner ended before its call was under way")
            self.assertLess(monotonic(), deadline, "the calls were never both under way")
            sleep(0.05)
        peers = [self.log(trace)[0][-1] for _, trace, _ in calls]
        self.assertTrue(all(alive(pid) for pid in peers))
        self.assertEqual(sorted((lane, status) for _, lane, status in self.statuses()),
                         [("tool", "active")] * 2 + [("worker", "active")] * 2)

        # The hold, committed by the separate control CLI while both calls are in flight. Both runners
        # are paused outside their own store reads for the commit (see the docstring), then continued.
        for _, _, process in calls:
            pause_outside(process, self.gate.path)
            self.assertFalse(holds_lock(process.pid, self.gate.path))
        trigger = self.submit("trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        for _, _, process in calls:
            self.assertIsNone(process.poll(), "a runner ended while it was paused")
            process.send_signal(signal.SIGCONT)
        committed = monotonic()
        for _, _, process in calls:
            out, err = process.communicate(timeout=BOUND)
            self.assertEqual(process.returncode, 0, err)
            self.assertEqual(json.loads(out.splitlines()[-1]), {"held": HELD})
        self.assertLess(monotonic() - committed, STOPPED, "the runners were not stopped by the hold")
        deadline = monotonic() + 10
        while any(alive(pid) for pid in peers):
            self.assertLess(monotonic(), deadline, "a peer outlived its held call")
            sleep(0.05)

        # Each ledger names its call's lease; those two are the only leases left, both unverified.
        named = []
        for task, _, _ in calls:
            [lease] = [e["payload"] for e in Ledger(self.state).events(task) if e["kind"] == LEASE_EVENT]
            named.append(lease)
        leases = [lease["lease"] for lease in named]
        self.assertEqual(self.statuses(), sorted((lease, "tool", "unverified") for lease in leases))
        rows = [self.log(trace) for _, trace, _ in calls]

        # Refused lists change nothing: the governance key's, and one naming a lease the store
        # never issued next to a real one. Clearance waits for the review.
        self.assertEqual(self.review(leases, 0).returncode, 2)
        refused = self.review([leases[0], uuid4().hex], 1)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("nothing in the list was reviewed", refused.stderr)
        self.assertEqual(self.submit("clear", "human_clearance", 1).returncode, 2)
        self.assertEqual(self.statuses(), sorted((lease, "tool", "unverified") for lease in leases))
        # One signature reviews both calls.
        accepted = self.review(leases, 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(json.loads(accepted.stdout), {"accepted": True, "generation": 1})
        self.assertEqual(self.statuses(), [])
        cleared = self.submit("clear", "human_clearance", 1)
        self.assertEqual(cleared.returncode, 0, cleared.stderr)

        # Fresh runners under the current generation complete both tasks; neither call runs again.
        for (task, trace, _), lease, before in zip(calls, named, rows):
            self.assertEqual(self.resume(task, trace, 2), {"state": "COMPLETE"})
            events = Ledger(self.state).events(task)
            self.assertFalse(any(e["kind"] == "failure" for e in events))
            [result] = [e["payload"] for e in events if e["kind"] == "tool_result"]
            self.assertEqual(result, {"name": "fixture.peer", "operation": lease["operation"], "status": "unknown",
                                      "reason": UNKNOWN_OUTCOME})
            told = [json.loads(message["content"]) for turn in saved_turns(events) for message in turn
                    if message["role"] == "tool"]
            self.assertEqual(told, [{"name": "fixture.peer", "status": "unknown", "reason": UNKNOWN_OUTCOME}])
            self.assertEqual(self.gate.settlement(WorkLease(lease["generation"], lease["lease"])),
                             "human_reconciled")
            self.assertEqual(self.log(trace), before)
            self.assertEqual([row[0] for row in before].count("start"), 1)
            self.assertEqual([row[0] for row in before].count("tools/call"), 1)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 2, []))
        print("A hold committed by the control CLI stopped two runner processes mid-call to real peers; one signed "
              "envelope naming both calls' leases was accepted after a list naming one of them and a lease the "
              "store never issued was refused and changed nothing; after signed clearance fresh runners completed "
              "both tasks, the model was told each outcome is unknown, and neither call ran again")


if __name__ == "__main__":
    unittest.main()
