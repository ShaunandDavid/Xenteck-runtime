"""Batch review: one signed human reconcile names an explicit list of unverified leases.

Ruling of 2026-12-16 (decision runtime_hold_changes_ruling_20261216): "One signature reviews a
named list of stuck calls at once, instead of one signature per call."
"""
import asyncio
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
from time import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import REVIEW_LIMIT, ControlCommand, GovernanceHeld, HoldCoordinator, WorkLease, load_governance


def review(*leases, digest="a"):
    """The detail of one signed reconcile: lease_id:evidence_sha256 entries joined by commas."""
    return ",".join(lease + ":" + digest * 64 for lease in leases)


class Signing:
    def enroll(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        control = self.root / "control"
        control.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        public = tuple(key.public_key().public_bytes_raw() for key in self.keys)
        self.gate = HoldCoordinator.initialize(control / "hold.sqlite", self.system, *public)
        self.config = control / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.gate.path),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))

    def signed(self, action, detail, signer, *, expires=45):
        current = self.gate.open_generation()["generation"]
        command = ControlCommand(self.system, current, action, detail, uuid4().hex, int(time()) + expires)
        return command, self.keys[signer].sign(command.signable())

    def submit(self, action, detail, signer, **options):
        return self.gate.submit(*self.signed(action, detail, signer, **options))

    def statuses(self):
        with closing(sqlite3.connect(self.gate.path.as_uri() + "?mode=ro", uri=True)) as db:
            return dict(db.execute("SELECT id,status FROM lease"))

    def commands(self):
        with closing(sqlite3.connect(self.gate.path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT count(*) FROM command").fetchone()[0]

    def unverified(self, count, lane="tool"):
        """Leases whose work ended with an unknown outcome, the state a review settles."""
        leases = [self.gate.begin(lane) for _ in range(count)]
        for lease in leases:
            self.assertEqual(self.gate.finish(lease, outcome_known=False), "unverified")
        return [lease.lease for lease in leases]


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra")
class BatchReview(Signing, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enroll()

    def test_one_signature_reviews_a_named_list_all_or_nothing(self):
        a, b, c, d, e = self.unverified(5)
        running = self.gate.begin("tool")
        settled = self.gate.begin("tool")
        self.assertEqual(self.gate.finish(settled), "finished")
        before = self.statuses()
        unknown = uuid4().hex
        # Every list below names at least one lease that is not unverified, or is not signed by
        # the human key: each is refused whole, nothing changes and no command is recorded.
        refusals = {
            "governance key": (review(a, b, c), 0, "control signature rejected"),
            "a lease still running": (review(a, b, running.lease), 1, "no matching unresolved lease"),
            "a lease that settled known": (review(a, b, settled.lease), 1, "no matching unresolved lease"),
            "a lease the store never issued": (review(a, b, unknown), 1, "no matching unresolved lease"),
            "a lease named twice": (review(a, b, a), 1, "names a lease more than once"),
        }
        for case, (detail, signer, message) in refusals.items():
            with self.subTest(case), self.assertRaisesRegex(GovernanceHeld, message):
                self.submit("reconcile", detail, signer)
            self.assertEqual(self.statuses(), before)
            self.assertEqual(self.commands(), 0)
        accepted = self.signed("reconcile", review(a, b, c), 1)
        self.assertEqual(self.gate.submit(*accepted), 0)  # No hold: the generation does not move.
        after = self.statuses()
        self.assertEqual({lease: after[lease] for lease in (a, b, c)}, dict.fromkeys((a, b, c), "human_reconciled"))
        self.assertEqual({lease: after[lease] for lease in (d, e)}, dict.fromkeys((d, e), "unverified"))
        self.assertEqual(after[running.lease], "active")
        with self.assertRaisesRegex(GovernanceHeld, "stale, replayed, or expired"):
            self.gate.submit(*accepted)  # One use, as for a single review.
        # A list that names an already reviewed lease changes nothing, not even the other entries.
        with self.assertRaisesRegex(GovernanceHeld, "no matching unresolved lease"):
            self.submit("reconcile", review(e, c), 1)
        self.assertEqual(self.statuses()[e], "unverified")
        # A single-lease review is a list of one and still works.
        self.assertEqual(self.submit("reconcile", review(d), 1), 0)
        self.assertEqual(self.submit("reconcile", review(e), 1), 0)
        self.assertEqual(self.gate.finish(running), "finished")
        state = self.gate.open_generation()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(self.gate.notifications(), [])
        for lease in (a, b, c, d, e):
            self.assertEqual(self.gate.settlement(WorkLease(0, lease)), "human_reconciled")
        print("One signed human review settled a named list of unverified leases at once; a list naming any "
              "lease that was running, settled, unknown, already reviewed or named twice, or signed by the "
              "governance key, changed nothing")

    def test_the_list_is_bounded_by_the_capacity_and_strictly_formed(self):
        self.assertEqual(REVIEW_LIMIT, 64)
        leases = self.unverified(REVIEW_LIMIT)
        with self.assertRaisesRegex(GovernanceHeld, "capacity exhausted"):
            self.gate.begin("tool")
        malformed = {
            "empty": "",
            "65 entries": review(*leases, uuid4().hex),
            "trailing comma": review(*leases[:2]) + ",",
            "leading comma": "," + review(*leases[:2]),
            "space after comma": review(leases[0]) + ", " + review(leases[1]),
            "semicolon": review(leases[0]) + ";" + review(leases[1]),
            "upper case": review(leases[0]).upper(),
            "no evidence": leases[0] + "," + review(leases[1]),
            "short evidence": leases[0] + ":" + "a" * 63,
            "newline": review(leases[0]) + "\n",
        }
        for case, detail in malformed.items():
            with self.subTest(case), self.assertRaisesRegex(GovernanceHeld, "invalid control command"):
                self.submit("reconcile", detail, 1)
        for case, expires in {"expired": -1, "beyond 120 s": 125}.items():
            with self.subTest(case), self.assertRaisesRegex(GovernanceHeld, "stale, replayed, or expired"):
                self.submit("reconcile", review(*leases), 1, expires=expires)
        self.assertEqual(set(self.statuses().values()), {"unverified"})
        self.assertEqual(self.submit("reconcile", review(*leases), 1), 0)
        self.assertEqual(set(self.statuses().values()), {"human_reconciled"})
        self.assertEqual(self.gate.finish(self.gate.begin("tool")), "finished")  # Capacity is back.
        print("One signature reviewed 64 unverified leases, the whole capacity; 65 entries and malformed, "
              "expired or over-long lists were refused")

    def test_under_a_hold_a_batch_review_settles_the_list_and_only_clearance_moves_the_generation(self):
        leases = [self.gate.begin("tool") for _ in range(3)]
        self.submit("trigger", "threshold_reached", 0)
        for lease in leases:
            self.assertEqual(self.gate.finish(lease, outcome_known=False), "unverified")
        with self.assertRaisesRegex(GovernanceHeld, "work has not quiesced"):
            self.submit("clear", "human_clearance", 1)
        self.assertEqual(self.submit("reconcile", review(*(lease.lease for lease in leases[:2])), 1), 1)
        with self.assertRaisesRegex(GovernanceHeld, "work has not quiesced"):
            self.submit("clear", "human_clearance", 1)
        self.assertEqual(self.submit("reconcile", review(leases[2].lease), 1), 1)
        self.assertEqual(self.submit("clear", "human_clearance", 1), 2)
        self.assertEqual([item["generation"] for item in self.gate.notifications()], [1])

    async def test_one_signed_review_releases_two_tasks_stopped_mid_call_by_a_hold(self):
        from xenteck.engine import LEASE_EVENT, UNKNOWN_OUTCOME, Engine
        from xenteck.ledger import Ledger
        from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
        from xenteck.policy import Broker, ToolSpec

        ledger = Ledger(self.root / "tasks.sqlite")
        calls, entered = [], asyncio.Event()

        async def handler():
            calls.append("ran")
            if len(calls) == 2:
                entered.set()
            await asyncio.sleep(60)

        def engine():
            script = {0: (ModelEvent("tool", call=ToolCall("fixture.work", {})), ModelEvent("done")),
                      1: (ModelEvent("text", "The call was reviewed."), ModelEvent("done"))}
            spec = ToolSpec("fixture.work", "Fixture effect", {}, "fixture:work", "allow", handler)
            return Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(script)}), Broker([spec]),
                          governance=self.gate)

        tasks = [ledger.create(f"Run long call {n}", scopes=("fixture:work",)) for n in (1, 2)]
        running = [asyncio.create_task(engine().run(task)) for task in tasks]
        await asyncio.wait_for(entered.wait(), 3)
        self.submit("trigger", "threshold_reached", 0)
        for run in running:
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(run, 4)
        named = [next(e["payload"]["lease"] for e in ledger.events(task) if e["kind"] == LEASE_EVENT)
                 for task in tasks]
        blocking = self.gate.open_generation()["blocking"]
        self.assertEqual(sorted((item["id"], item["lane"], item["status"]) for item in blocking),
                         sorted((lease, "tool", "unverified") for lease in named))
        self.assertEqual(self.submit("reconcile", review(*named, digest="d"), 1), 1)
        self.assertEqual(self.submit("clear", "human_clearance", 1), 2)
        for task in tasks:
            row = await engine().run(task)
            self.assertEqual(row["state"], "COMPLETE")
            self.assertEqual([e["payload"]["status"] for e in ledger.events(task) if e["kind"] == "tool_result"],
                             ["unknown"])
            self.assertEqual([e["payload"]["reason"] for e in ledger.events(task) if e["kind"] == "tool_result"],
                             [UNKNOWN_OUTCOME])
        self.assertEqual(calls, ["ran", "ran"])
        print("A hold stopped two tasks mid-call; one signed review of both calls' leases and clearance let "
              "both finish with an unknown outcome, and neither call ran again")


# A trusted runner that takes the whole capacity of terminal leases, reports them and blocks.
_RUNNER = """
import json, sys
from xenteck.governance import load_governance
gate = load_governance(sys.argv[1])
leases = [gate.begin("terminal", generation=int(sys.argv[2])).lease for _ in range(int(sys.argv[3]))]
print(json.dumps(leases), flush=True)
sys.stdin.readline()
"""

# A fresh runner that tries to take one lease and settle it.
_FRESH = """
import json, sys
from xenteck.governance import GovernanceHeld, load_governance
gate = load_governance(sys.argv[1])
try:
    lease = gate.begin("terminal", generation=int(sys.argv[2]))
except GovernanceHeld as exc:
    print(json.dumps({"refused": str(exc)}), flush=True)
else:
    print(json.dumps({"status": gate.finish(lease)}), flush=True)
"""


@unittest.skipUnless(Ed25519PrivateKey is not None and hasattr(os, "geteuid") and Path("/proc/self/stat").exists(),
                     "requires the approval extra and a Linux /proc")
class BatchReviewWithRealProcesses(Signing, unittest.TestCase):
    def setUp(self):
        self.enroll()
        self.runners = []

    def tearDown(self):
        for runner in self.runners:
            if runner.poll() is None:
                runner.kill()
            runner.communicate(timeout=5)

    def envelope(self, action, detail, signer, *, pad=0):
        command, signature = self.signed(action, detail, signer)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command), "signature": signature.hex()}) + " " * pad)
        return str(path)

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, text=True, timeout=30)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def fresh(self, generation):
        done = subprocess.run([sys.executable, "-c", _FRESH, str(self.config), str(generation)],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def killed_runner(self, count, generation=0):
        process = subprocess.Popen([sys.executable, "-c", _RUNNER, str(self.config), str(generation), str(count)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.runners.append(process)
        leases = json.loads(process.stdout.readline())
        self.assertEqual(len(leases), count)
        return process, leases

    def kill(self, process):
        process.send_signal(signal.SIGKILL)
        process.communicate(timeout=5)  # Reaped: a zombie keeps its /proc entry and stays "running".

    def recover(self, expected):
        done = self.control("recover")
        self.assertEqual(done.returncode, 0, done.stderr)
        recovered = json.loads(done.stdout)["leases"]
        self.assertEqual(sorted((item["lease"], item["status"]) for item in recovered),
                         sorted((lease, "unverified") for lease in expected))

    def test_one_signed_envelope_reviews_64_leases_of_a_killed_runner_through_the_control_cli(self):
        runner, leases = self.killed_runner(REVIEW_LIMIT)
        self.kill(runner)
        self.recover(leases)
        self.assertEqual(self.fresh(0), {"refused": "governed work capacity exhausted"})
        everything = review(*leases, digest="c")
        refused = {
            "governance key": self.envelope("reconcile", everything, 0),
            "63 leases and one the store never issued": self.envelope(
                "reconcile", review(*leases[:63], uuid4().hex, digest="c"), 1),
            "65 entries": self.envelope("reconcile", review(*leases, uuid4().hex, digest="c"), 1),
            "an envelope over the size limit": self.envelope("reconcile", everything, 1, pad=8192),
            "a clear with no hold": self.envelope("clear", "human_clearance", 1),
        }
        for case, path in refused.items():
            with self.subTest(case):
                done = self.control("submit", path)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("Governance control refused", done.stderr)
                self.assertEqual({item["status"] for item in self.status()["blocking"]}, {"unverified"})
                self.assertEqual(len(self.status()["blocking"]), REVIEW_LIMIT)
        self.assertGreater(Path(self.envelope("reconcile", everything, 1)).stat().st_size, 2048)
        approved = self.envelope("reconcile", everything, 1)
        done = self.control("submit", approved)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"accepted": True, "generation": 0})
        self.assertEqual(self.control("submit", approved).returncode, 2)  # One use.
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(set(self.statuses().values()), {"human_reconciled"})
        self.assertEqual(json.loads(self.control("notifications").stdout), {"notifications": []})
        self.assertEqual(self.fresh(0), {"status": "finished"})
        print("A killed runner's 64 leases, recovered as unverified, were reviewed by one signed envelope "
              "through the control CLI; the governance key, an unknown lease in the list, 65 entries and an "
              "over-long envelope were refused and changed nothing")

    def test_under_a_hold_one_signed_list_lets_clearance_through(self):
        runner, leases = self.killed_runner(3)
        self.assertEqual(self.control("submit", self.envelope("trigger", "threshold_reached", 0)).returncode, 0)
        self.kill(runner)
        self.recover(leases)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        done = self.control("submit", self.envelope("reconcile", review(*leases, digest="e"), 1))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"accepted": True, "generation": 1})
        self.assertEqual(self.fresh(1), {"refused": "execution is held or its grant predates a governance decision"})
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
        self.assertEqual(self.fresh(1), {"refused": "execution is held or its grant predates a governance decision"})
        self.assertEqual(self.fresh(2), {"status": "finished"})
        self.assertEqual([item["generation"] for item in
                          json.loads(self.control("notifications").stdout)["notifications"]], [1])
        print("Under a hold, a killed runner's leases were reviewed by one signed list through the control CLI; "
              "clearance was refused before it and accepted after it")


if __name__ == "__main__":
    unittest.main()
