"""Startup recovery meets a busy hold store, with real processes only.

`tests/test_auto_recover_real.py` shows the busy-store case ("Auto-recover", decision
runtime_hold_changes_ruling_20261216) with an in-process call of `recover_at_start` while a
thread holds an exclusive lock. Here every party is its own process: a runner (the real engine,
enrolled only through XENTECK_GOVERNANCE_CONFIG, asking a real stdio MCP peer) is killed with
SIGKILL mid-call, so its two leases stay recorded as running with a dead owner; a separate
process holds a lock on the hold store; and a governed `xenteck worker-once` process starts.

- Another process holds the store's write lock (`BEGIN IMMEDIATE`): readers are still served,
  so the worker opens the store, and its startup recovery, which must write, waits. Released
  once the test has seen the recovery retrying against it (the store open in the worker's
  descriptor table across 0.6 s), the recovery then marks the dead runner's leases `unverified`.
  Held past the 5 s window, the worker stops before it takes work: nothing recovered, its queued
  job unclaimed.
- Control: another process holds the store exclusively (`BEGIN EXCLUSIVE`) when the worker
  starts. Opening the store does not wait, so the worker stops at once, before recovery.

Pass lines:
- A governed worker process started while another process held the hold store's write lock
  opened the store, waited out the lock in its startup recovery, and then marked a killed
  runner's leases unverified.
- A governed worker process whose startup recovery met a write lock held past its 5 s window
  stopped before taking work: it recovered nothing and its queued job stayed unclaimed.
- A governed worker process started while another process held the hold store exclusively
  stopped at once when opening it, before recovery: nothing recovered, nothing claimed.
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
from xenteck.governance import HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.state import State

# Another program on the same account locks the hold store: argument 2 is the SQL that takes the
# lock. It announces the lock, keeps it until a release file appears or `seconds` pass, writes the
# wall-clock time just before it lets go, and commits.
LOCKER = r'''
import os, sqlite3, sys, time
store, begin, seconds, taken, release, released = sys.argv[1:7]
db = sqlite3.connect(store, isolation_level=None)
db.execute(begin)
open(taken, "w").close()
deadline = time.monotonic() + float(seconds)
while not os.path.exists(release) and time.monotonic() < deadline:
    time.sleep(0.02)
with open(released, "w", encoding="utf-8") as stream:
    stream.write(repr(time.time()))
db.execute("COMMIT")
db.close()
'''


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class StartupRecoveryBusyReal(unittest.TestCase):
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

    def leases(self):
        """Every lease the store issued, with its status, read without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return dict(db.execute("SELECT id, status FROM lease"))

    def recoveries(self):
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return [row[0] for row in db.execute("SELECT lease FROM recovery")]

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def killed_runner(self):
        """A runner process killed with SIGKILL while its real peer holds the call: two dead leases."""
        state, log = self.root / "dead.sqlite", self.root / "peer.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        runner = subprocess.Popen([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)],
                                  env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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
        dead = self.leases()
        self.assertEqual(sorted(dead.values()), ["active", "active"])
        return set(dead)

    def lock(self, begin, seconds):
        """A locker process holding the store with `begin`; returns it and its marker paths."""
        name = uuid4().hex
        taken, release, released = (self.root / f"{name}.{part}" for part in ("taken", "release", "released"))
        locker = subprocess.Popen([sys.executable, "-c", LOCKER, str(self.gate.path), begin, str(seconds),
                                   str(taken), str(release), str(released)],
                                  cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(locker)
        deadline = monotonic() + 10
        while not taken.exists():
            self.assertIsNone(locker.poll(), "the locker ended before it held the store")
            self.assertLess(monotonic(), deadline, "the locker never held the store")
            sleep(0.02)
        return locker, release, released

    def worker(self, state):
        """A governed `xenteck worker-once` in its own process, with its wall-clock start and end."""
        started = time()
        done = subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(state), "worker-once"],
                              env=self.env, cwd=self.root, capture_output=True, text=True, timeout=60)
        return done, started, time()

    def queued(self):
        """A ledger holding one queued job for a fresh task, for a worker that must not claim it."""
        state = self.root / f"{uuid4().hex}.sqlite"
        task = Ledger(state).create("a queued task")
        State(Ledger(state)).schedule(task, time())
        [job] = State(Ledger(state)).jobs("")
        return state, task, job

    def store_open_by(self, pid):
        """Whether the process has the hold store open right now (its file descriptor table)."""
        try:
            names = os.listdir(f"/proc/{pid}/fd")
        except FileNotFoundError:
            return False
        for name in names:
            try:
                if os.readlink(f"/proc/{pid}/fd/{name}") == str(self.gate.path):
                    return True
            except FileNotFoundError:
                continue
        return False

    def test_startup_recovery_waits_out_a_write_lock_held_by_another_process(self):
        dead = self.killed_runner()
        locker, release, released = self.lock("BEGIN IMMEDIATE", 30)
        started = time()
        worker = subprocess.Popen([sys.executable, "-m", "xenteck.cli", "--db", str(self.root / "worker.sqlite"),
                                   "worker-once"], env=self.env, cwd=self.root, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.processes.append(worker)
        # Opening the store only reads, which the write lock allows. Recovery must write: each of its
        # attempts opens the store and waits 0.25 s for the lock. Seeing the store open in the
        # worker's descriptor table across 0.6 s means recovery is retrying against the lock.
        seen, deadline = [], monotonic() + 15
        while not seen or seen[-1] - seen[0] < 0.6:
            self.assertIsNone(worker.poll(), "the worker ended while the lock was held")
            self.assertLess(monotonic(), deadline, "the worker's recovery never met the lock")
            if self.store_open_by(worker.pid):
                seen.append(monotonic())
            sleep(0.02)
        self.assertEqual(self.leases(), dict.fromkeys(dead, "active"))  # nothing recovered while it waits
        release.touch()
        self.assertEqual(locker.wait(timeout=20), 0)
        let_go = float(released.read_text(encoding="utf-8"))
        stdout, stderr = worker.communicate(timeout=30)
        ended = time()
        self.assertEqual(worker.returncode, 0, stderr)
        self.assertEqual(json.loads(stdout), {"job": None})
        self.assertLess(started, let_go)
        self.assertGreater(ended, let_go)
        [report] = recovery_lines(stderr)
        self.assertEqual({item["lease"]: (item["status"], item.get("owner")) for item in report["leases"]},
                         dict.fromkeys(dead, ("unverified", "absent")))
        self.assertEqual(self.leases(), dict.fromkeys(dead, "unverified"))
        self.assertEqual(sorted(self.recoveries()), sorted(dead))
        status = self.gate.open_generation()
        self.assertEqual((status["cause"], status["generation"], self.gate.notifications()), (None, 0, []))
        print("A governed worker process started while another process held the hold store's write lock opened the "
              "store, waited out the lock in its startup recovery, and then marked a killed runner's leases unverified")

    def test_a_write_lock_held_past_the_window_stops_the_worker_before_it_takes_work(self):
        dead = self.killed_runner()
        state, task, job = self.queued()
        locker, release, _ = self.lock("BEGIN IMMEDIATE", 30)
        done, started, ended = self.worker(state)
        still_locked = locker.poll() is None
        release.touch()
        self.assertEqual(locker.wait(timeout=20), 0)
        self.assertTrue(still_locked, "the lock ended before the worker did")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual(done.stderr.strip().splitlines()[-1], "governance store is unavailable; execution fenced")
        self.assertEqual(recovery_lines(done.stderr), [])
        self.assertGreaterEqual(ended - started, 5)  # it waited the whole window before it stopped
        self.assertEqual(self.leases(), dict.fromkeys(dead, "active"))
        self.assertEqual(self.recoveries(), [])
        [after] = State(Ledger(state)).jobs("")
        self.assertEqual(after, job)
        self.assertEqual(Ledger(state).get(task)["state"], "NEW")
        print("A governed worker process whose startup recovery met a write lock held past its 5 s window stopped "
              "before taking work: it recovered nothing and its queued job stayed unclaimed")

    def test_an_exclusive_lock_at_startup_stops_the_worker_before_recovery(self):
        dead = self.killed_runner()
        state, task, job = self.queued()
        locker, release, _ = self.lock("BEGIN EXCLUSIVE", 30)
        done, started, ended = self.worker(state)
        still_locked = locker.poll() is None
        release.touch()
        self.assertEqual(locker.wait(timeout=20), 0)
        self.assertTrue(still_locked, "the lock ended before the worker did")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertEqual(done.stderr.strip().splitlines()[-1], "governance store is unavailable; execution fenced")
        self.assertEqual(recovery_lines(done.stderr), [])
        self.assertLess(ended - started, 5)  # opening does not wait out the window
        self.assertEqual(self.leases(), dict.fromkeys(dead, "active"))
        self.assertEqual(self.recoveries(), [])
        self.assertEqual(State(Ledger(state)).jobs(""), [job])
        self.assertEqual(Ledger(state).get(task)["state"], "NEW")
        print("A governed worker process started while another process held the hold store exclusively stopped at "
              "once when opening it, before recovery: nothing recovered, nothing claimed")


if __name__ == "__main__":
    unittest.main()
