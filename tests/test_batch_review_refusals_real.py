"""Signed lists naming a settled lease, an already reviewed lease or one lease twice, with real processes.

Grandpa's ruling of 2026-12-16 ("Batch review": "One signature reviews a named list of stuck calls
at once, instead of one signature per call.") keeps a single review's rules: only an `unverified`
lease can be reviewed, a list is all or nothing, and a refused list uses up no command id.
tests/test_governance_batch_review.py shows every refusal in-process, with leases the test begins
and finishes itself. The real-process tests already cover a list naming a running lease
(tests/test_batch_review_running_real.py), a lease the store never issued, the governance key and
65 entries (tests/test_governance_batch_review.py's real-process class). This file covers the three
that were only in-process: a lease that settled with a known outcome, a lease already reviewed, and
the same lease named twice.

Each runner is the real engine in its own process, enrolled only through
XENTECK_GOVERNANCE_CONFIG, with one tool that asks a real stdio MCP peer process. One runner's peer
answers, so its call settles `finished` and its task completes. Two runners' peers receive
`tools/call` and never answer; both runners are killed with SIGKILL mid-call and the separate
control CLI's `recover` marks their leases `unverified`. One of those tool leases is reviewed alone.
Then three human envelopes, all under ONE command id, each name an unverified lease first and then
the settled lease, the already reviewed lease, or the first lease again. Through
`governance-control submit` each is refused whole: the unverified lease it names first stays
`unverified`, no lease changes and no command is recorded. A fourth envelope under the same command
id names only unverified leases and is accepted, which shows none of the three refusals used it up;
its replay, and the first refused file sent again, are refused as replayed.

No runner is alive while the control CLI writes, so no governed run can meet those writes (the
slow-disk lock wait in state/TASKS.md, "A control command can fence a live runner on a slow disk").

Pass line:
- Signed lists naming a lease that settled with a known outcome, a lease already reviewed, or the
  same lease twice were each refused through the control CLI and reviewed nothing; the command id
  they shared was not used up, and a list under that id naming only unverified leases was then
  accepted.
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

from test_auto_recover_real import PEER as SILENT, RUNNER, alive
from test_lost_result_not_released_real import PEER as ANSWERING
from xenteck.engine import LEASE_EVENT
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.ledger import Ledger

REPLAYED = "Governance control refused: stale, replayed, or expired control command"


def review(*leases):
    """The detail of one signed reconcile: lease_id:evidence_sha256 entries joined by commas."""
    return ",".join(lease + ":" + "f" * 64 for lease in leases)


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and sys.platform == "linux",
                     "requires the approval and MCP extras on Linux")
class BatchReviewRefusalsReal(unittest.TestCase):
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
        self.peers = {"silent": self.root / "silent.py", "answering": self.root / "answering.py"}
        self.peers["silent"].write_text(SILENT)
        self.peers["answering"].write_text(ANSWERING)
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

    def read_store(self, query, *args):
        """Read the hold store without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return db.execute(query, args).fetchall()

    def statuses(self):
        return dict(self.read_store("SELECT id, status FROM lease"))

    def commands(self):
        return [row[0] for row in self.read_store("SELECT id FROM command ORDER BY rowid")]

    def envelope(self, detail, command=None):
        """One human-signed reconcile under the given command id (a new one if none), written once."""
        command = ControlCommand(self.system, self.status()["generation"], "reconcile", detail,
                                 command or uuid4().hex, int(time()) + 110)
        path = self.root / "control" / (uuid4().hex + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[1].sign(command.signable()).hex()}))
        return str(path)

    @staticmethod
    def log(path):
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def runner(self, name, peer):
        """One task in its own ledger, run by a runner process. With the silent peer it is left
        mid-call; with the answering peer it runs to its end."""
        state, log = self.root / f"{name}.sqlite", self.root / f"{name}.jsonl"
        task = Ledger(state).create("ask the peer once", scopes=("fixture:peer",))
        process = subprocess.Popen([sys.executable, "-c", RUNNER, str(state), task, str(self.peers[peer]), str(log)],
                                   env=self.env, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.processes.append(process)
        if peer == "answering":
            out, err = process.communicate(timeout=60)
            self.assertEqual(process.returncode, 0, err)
            self.assertEqual(json.loads(out), {"state": "COMPLETE"})
        else:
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

    def test_lists_naming_a_settled_a_reviewed_or_a_repeated_lease_review_nothing_and_keep_their_command_id(self):
        settled = self.runner("settled", "answering")
        self.assertEqual({self.statuses()[lease] for lease in settled["leases"]}, {"finished"})
        first, second = self.runner("first", "silent"), self.runner("second", "silent")
        self.kill(first)
        self.kill(second)
        done = self.control("recover")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual({item["lease"]: item["status"] for item in json.loads(done.stdout)["leases"]},
                         dict.fromkeys(first["leases"] | second["leases"], "unverified"))

        # The second call's tool lease is reviewed alone first.
        alone = self.control("submit", self.envelope(review(second["tool"])))
        self.assertEqual(alone.returncode, 0, alone.stderr)
        self.assertEqual(json.loads(alone.stdout), {"accepted": True, "generation": 0})
        self.assertEqual(self.statuses()[second["tool"]], "human_reconciled")
        recorded = self.commands()
        self.assertEqual(len(recorded), 1)

        # Three lists under one command id. Each names the first call's unverified tool lease first,
        # so a list applied in part would review it.
        shared = uuid4().hex
        refused = {
            "a lease that settled with a known outcome": (
                review(first["tool"], settled["tool"]),
                f"Governance control refused: no matching unresolved lease: {settled['tool']}; "
                "nothing in the list was reviewed"),
            "a lease already reviewed": (
                review(first["tool"], second["tool"]),
                f"Governance control refused: no matching unresolved lease: {second['tool']}; "
                "nothing in the list was reviewed"),
            "the same lease twice": (
                review(first["tool"], first["worker"], first["tool"]),
                "Governance control refused: invalid control command: the review names a lease more than once"),
        }
        before = self.statuses()
        files = {}
        for case, (detail, message) in refused.items():
            with self.subTest(case):
                files[case] = self.envelope(detail, shared)
                done = self.control("submit", files[case])
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertEqual(done.stderr.strip(), message)
                self.assertEqual(self.statuses(), before)
                self.assertEqual(self.commands(), recorded)
        self.assertEqual((before[first["tool"]], before[first["worker"]], before[second["worker"]]),
                         ("unverified", "unverified", "unverified"))
        self.assertEqual({before[lease] for lease in settled["leases"]}, {"finished"})

        # The shared command id was not used up: a list under it naming only unverified leases lands.
        accepted = self.envelope(review(first["tool"], first["worker"], second["worker"]), shared)
        done = self.control("submit", accepted)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"accepted": True, "generation": 0})
        self.assertEqual(self.commands(), recorded + [shared])
        after = self.statuses()
        self.assertEqual({after[lease] for lease in first["leases"] | second["leases"]}, {"human_reconciled"})
        self.assertEqual({after[lease] for lease in settled["leases"]}, {"finished"})
        for path in (accepted, files["a lease that settled with a known outcome"]):
            again = self.control("submit", path)
            self.assertEqual((again.returncode, again.stderr.strip()), (2, REPLAYED))
        self.assertEqual(self.statuses(), after)

        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(json.loads(self.control("notifications").stdout), {"notifications": []})
        for runner in (settled, first, second):
            rows = [row[0] for row in self.log(runner["log"])]
            self.assertEqual((rows.count("start"), rows.count("tools/call")), (1, 1))
        print("Signed lists naming a lease that settled with a known outcome, a lease already reviewed, or the same "
              "lease twice were each refused through the control CLI and reviewed nothing; the command id they "
              "shared was not used up, and a list under that id naming only unverified leases was then accepted")


if __name__ == "__main__":
    unittest.main()
