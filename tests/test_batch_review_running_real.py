"""A signed list that names a running lease reviews nothing and uses up nothing, with real processes.

Grandpa's ruling of 2026-12-16 ("Batch review": "One signature reviews a named list of stuck calls
at once, instead of one signature per call.") keeps a single review's rules: only an `unverified`
lease can be reviewed, and a list is all or nothing. tests/test_governance_batch_review.py shows a
list naming a running lease refused in-process, with the lease begun by the test itself.

Here the running lease belongs to a real runner process that is alive mid-call to a real stdio MCP
peer, and a second runner was killed with SIGKILL mid-call and recovered, so its lease is
`unverified`. One human envelope names both calls' tool leases. Through the separate control CLI it
is refused and reviews nothing, not even the recovered lease, and no command is recorded. Then the
second runner dies too and is recovered, and the very same signed bytes are accepted: the refusal
used up nothing. Their replay is refused.

The live runner is paused with SIGSTOP while the control CLI writes, and stays alive. Left running,
its own hold checks can meet those writes: every hold-store transaction waits only 0.25 s for a
locked SQLite file, so on a slow disk the live runner is fenced ("governance store is unavailable;
execution fenced"), its call ends unverified, and the list is then accepted. That happened in
hosted CI (push run 49840439005) and reproduces locally with the control CLI's fsync delayed
300 ms. It is a property of the store's lock wait, recorded in state/TASKS.md, not of the review.
It is stopped only at a moment it holds no lock on the store (pause_outside, from
tests/test_live_runner_busy_real.py): stopped inside its own read of the store, it would keep the
control CLI's recover from committing.

Pass line:
- A signed list naming a dead runner's recovered lease and a live runner's running lease was refused
  through the control CLI and reviewed nothing; once the second runner had died and been recovered,
  the very same signed bytes were accepted and reviewed both, and their replay was refused.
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

from test_auto_recover_real import PEER, RUNNER, alive
from test_live_runner_busy_real import holds_lock, pause_outside
from xenteck.engine import LEASE_EVENT
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger


def review(*leases):
    """The detail of one signed reconcile: lease_id:evidence_sha256 entries joined by commas."""
    return ",".join(lease + ":" + "e" * 64 for lease in leases)


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class BatchReviewRunningReal(unittest.TestCase):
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
        self.known = set()
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.communicate()

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], env=self.env, cwd=self.root,
                              capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def read_store(self, query):
        """Read the hold store without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return db.execute(query).fetchall()

    def statuses(self):
        return dict(self.read_store("SELECT id, status FROM lease"))

    def commands(self):
        return self.read_store("SELECT count(*) FROM command")[0][0]

    def envelope(self, detail):
        """One human-signed reconcile, written once; returns its path."""
        command = ControlCommand(self.system, self.status()["generation"], "reconcile", detail, uuid4().hex,
                                 int(time()) + 110)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[1].sign(command.signable()).hex()}))
        return str(path)

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, name):
        """One task in its own ledger, run by a runner process until its peer has the call."""
        state, log = self.root / f"{name}.sqlite", self.root / f"{name}.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        process = subprocess.Popen([sys.executable, "-c", RUNNER, str(state), task, str(self.peer), str(log)],
                                   env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(process)
        deadline = monotonic() + 30
        while not any(row[0] == "tools/call" for row in self.log(log)):
            self.assertIsNone(process.poll(), "the runner ended before its call reached the peer")
            self.assertLess(monotonic(), deadline, "the call never reached the peer")
            sleep(0.05)
        [named] = [e["payload"] for e in Ledger(state).events(task) if e["kind"] == LEASE_EVENT]
        leases = set(self.statuses()) - self.known
        self.known |= leases
        self.assertEqual(len(leases), 2)  # its worker lease and its call's tool lease
        return {"process": process, "log": log, "tool": named["lease"], "worker": (leases - {named["lease"]}).pop(),
                "leases": leases}

    def kill(self, runner):
        runner["process"].send_signal(signal.SIGKILL)
        runner["process"].communicate()
        self.assertEqual(runner["process"].returncode, -signal.SIGKILL)
        peer_pid = self.log(runner["log"])[0][-1]
        deadline = monotonic() + 10
        while alive(peer_pid):  # its input closed with the runner, so the peer exits
            self.assertLess(monotonic(), deadline, "the peer outlived its killed runner")
            sleep(0.05)

    @staticmethod
    def state_of(pid):
        """The process state letter from /proc (b"T" while stopped)."""
        raw = Path(f"/proc/{pid}/stat").read_bytes()
        return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3]

    def recover(self):
        done = self.control("recover")
        self.assertEqual(done.returncode, 0, done.stderr)
        return {item["lease"]: (item["status"], item.get("refused")) for item in json.loads(done.stdout)["leases"]}

    def test_a_list_naming_a_running_lease_reviews_nothing_and_its_bytes_land_later(self):
        dead, live = self.runner("dead"), self.runner("live")
        self.kill(dead)
        # Paused, not ended: its owner identity stays alive, and its hold checks cannot meet the
        # control CLI's writes below. Never paused inside one of those checks: it would keep a lock
        # on the store and the control CLI's recover could not commit (see pause_outside).
        pause_outside(live["process"], self.gate.path)
        self.assertFalse(holds_lock(live["process"].pid, self.gate.path))
        outcomes = self.recover()
        self.assertEqual({lease: outcomes[lease][0] for lease in dead["leases"]},
                         dict.fromkeys(dead["leases"], "unverified"))
        self.assertEqual({lease: outcomes[lease] for lease in live["leases"]},
                         dict.fromkeys(live["leases"], ("active", "owner process is still running")))

        # One human envelope names both calls' leases: the recovered one and the one still running.
        both = self.envelope(review(dead["tool"], live["tool"]))
        before = self.statuses()
        refused = self.control("submit", both)
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))
        self.assertEqual(refused.stderr.strip(), "Governance control refused: no matching unresolved lease: "
                         f"{live['tool']}; nothing in the list was reviewed")
        self.assertEqual(self.statuses(), before)
        self.assertEqual((before[dead["tool"]], before[live["tool"]]), ("unverified", "active"))
        self.assertEqual(self.commands(), 0)
        self.assertIsNone(live["process"].poll())
        self.assertEqual(self.state_of(live["process"].pid), b"T")

        # The second runner dies too and is recovered; the very same signed bytes now land.
        self.kill(live)
        outcomes = self.recover()
        self.assertEqual({lease: outcomes[lease][0] for lease in live["leases"]},
                         dict.fromkeys(live["leases"], "unverified"))
        accepted = self.control("submit", both)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(json.loads(accepted.stdout), {"accepted": True, "generation": 0})
        statuses = self.statuses()
        self.assertEqual((statuses[dead["tool"]], statuses[live["tool"]]), ("human_reconciled", "human_reconciled"))
        self.assertEqual((statuses[dead["worker"]], statuses[live["worker"]]), ("unverified", "unverified"))
        self.assertEqual(self.commands(), 1)
        replay = self.control("submit", both)
        self.assertEqual(replay.returncode, 2)
        self.assertEqual(replay.stderr.strip(), "Governance control refused: stale, replayed, or expired control command")
        self.assertEqual(self.statuses(), statuses)

        # The two worker leases in one more envelope: nothing blocks, no hold, no notification.
        workers = self.control("submit", self.envelope(review(dead["worker"], live["worker"])))
        self.assertEqual(workers.returncode, 0, workers.stderr)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(json.loads(self.control("notifications").stdout), {"notifications": []})
        for runner in (dead, live):
            rows = [row[0] for row in self.log(runner["log"])]
            self.assertEqual((rows.count("start"), rows.count("tools/call")), (1, 1))
        print("A signed list naming a dead runner's recovered lease and a live runner's running lease was refused "
              "through the control CLI and reviewed nothing; once the second runner had died and been recovered, "
              "the very same signed bytes were accepted and reviewed both, and their replay was refused")


if __name__ == "__main__":
    unittest.main()
