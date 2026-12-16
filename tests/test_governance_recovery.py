"""Restart recovery for hold leases whose owning runner died before settling."""
from concurrent.futures import ThreadPoolExecutor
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

from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator, ProcessIdentity, load_governance

# A trusted runner that takes one lease, reports it and then blocks without settling.
_RUNNER = """
import json, sys
from xenteck.governance import load_governance
gate = load_governance(sys.argv[1])
lease = gate.begin("terminal", generation=int(sys.argv[2]))
print(json.dumps({"lease": lease.lease, "generation": lease.generation}), flush=True)
if sys.stdin.readline().strip() == "settle":
    print(json.dumps({"status": gate.finish(lease)}), flush=True)
"""


# A real broker worker: its own worker lease plus a nested tool lease that blocks in the handler.
_BROKER = """
import asyncio, json, sys
from xenteck.engine import Engine
from xenteck.governance import load_governance
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec

async def work():
    print(json.dumps({"tool": "entered"}), flush=True)
    await asyncio.sleep(60)

spec = ToolSpec("fixture.work", "Blocking fixture effect", {}, "fixture:work", "allow", work, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall("fixture.work", {})), ModelEvent("done")),
         1: (ModelEvent("text", "unexpected"), ModelEvent("done"))}
engine = Engine(Ledger(sys.argv[2]), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([spec]),
                governance=load_governance(sys.argv[1]))
asyncio.run(engine.run(sys.argv[3]))
"""


# A trusted runner stopped at one point inside begin()'s own transaction, then killed by the test.
# It wraps the store's real SQLite connection only to pause; every statement still runs unchanged.
_INSIDE_BEGIN = """
import json, sqlite3, sys, time
point = sys.argv[3]
connect = sqlite3.connect

class Pausing:
    def __init__(self, db):
        object.__setattr__(self, "_db", db)
        object.__setattr__(self, "_lease", None)

    def __getattr__(self, name):
        return getattr(self._db, name)

    def __setattr__(self, name, value):
        setattr(self._db, name, value)

    def _pause(self, where):
        print(json.dumps({"lease": self._lease, "at": where}), flush=True)
        time.sleep(60)

    def execute(self, sql, *args):
        if sql.startswith("INSERT INTO lease VALUES"):
            object.__setattr__(self, "_lease", args[0][0])
        if sql.startswith("INSERT INTO lease_owner") and point == "between_inserts":
            self._pause(point)
        result = self._db.execute(sql, *args)
        if sql.startswith("INSERT INTO lease_owner") and point == "before_commit":
            self._pause(point)
        return result

    def commit(self):
        self._db.commit()
        if self._lease is not None and point == "after_commit":
            self._pause(point)

sqlite3.connect = lambda *args, **kwargs: Pausing(connect(*args, **kwargs))
from xenteck.governance import load_governance
load_governance(sys.argv[1]).begin("terminal", generation=int(sys.argv[2]))
print(json.dumps({"lease": None, "at": "returned"}), flush=True)
"""


@unittest.skipUnless(Ed25519PrivateKey is not None and hasattr(os, "geteuid") and Path("/proc/self/stat").exists(),
                     "requires the approval extra and a Linux /proc")
class OrphanedLeaseRecovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        control = self.root / "control"
        control.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        self.gate = HoldCoordinator.initialize(control / "hold.sqlite", self.system, *public)
        self.config = control / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.gate.path),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        self.runners = []

    def tearDown(self):
        for runner in self.runners:
            if runner.poll() is None:
                runner.kill()
            runner.communicate(timeout=5)

    def signed(self, action, detail, key):
        current = self.gate.open_generation()["generation"]
        command = ControlCommand(self.system, current, action, detail, uuid4().hex, int(time()) + 45)
        return command, self.keys[key].sign(command.signable())

    def envelope(self, action, detail, key):
        command, signature = self.signed(action, detail, key)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command), "signature": signature.hex()}))
        return str(path)

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, text=True, timeout=15)

    def runner(self, generation=0):
        process = subprocess.Popen([sys.executable, "-c", _RUNNER, str(self.config), str(generation)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.runners.append(process)
        return process, json.loads(process.stdout.readline())["lease"]

    def kill(self, process):
        process.send_signal(signal.SIGKILL)
        process.communicate(timeout=5)  # Reaped: a zombie keeps its /proc entry and stays "running".

    def recover(self):
        done = self.control("recover")
        self.assertEqual(done.returncode, 0, done.stderr)
        return {item["lease"]: item for item in json.loads(done.stdout)["leases"]}

    def statuses(self):
        return {item["id"]: item["status"] for item in load_governance(self.config).open_generation()["blocking"]}

    def killed_inside_begin(self, point):
        process = subprocess.Popen([sys.executable, "-c", _INSIDE_BEGIN, str(self.config), "0", point],
                                   stdout=subprocess.PIPE, text=True)
        self.runners.append(process)
        stopped = json.loads(process.stdout.readline())
        self.assertEqual(stopped["at"], point)
        self.assertRegex(stopped["lease"], r"^[0-9a-f]{32}$")  # Its lease insert ran in that transaction.
        self.kill(process)
        return stopped["lease"]

    def rows(self):
        """Every lease row with whether its owner row exists, and the owner row count, read raw."""
        with closing(sqlite3.connect(self.gate.path)) as db:
            leases = {row[0]: (row[1], bool(row[2])) for row in db.execute(
                "SELECT l.id, l.status, o.lease IS NOT NULL FROM lease l LEFT JOIN lease_owner o ON o.lease=l.id")}
            return leases, db.execute("SELECT count(*) FROM lease_owner").fetchone()[0]

    def test_killed_runner_stays_blocking_until_recovered_reconciled_and_cleared(self):
        runner, lease = self.runner()
        self.gate.submit(*self.signed("trigger", "threshold_reached", 0))
        alive = self.recover()
        self.assertEqual((alive[lease]["status"], alive[lease]["refused"]),
                         ("stop_requested", "owner process is still running"))
        self.kill(runner)
        self.assertEqual(self.statuses(), {lease: "stop_requested"})  # Fresh process, same durable state.
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        recovered = self.recover()[lease]
        self.assertEqual((recovered["status"], recovered["owner"], recovered["effects_confirmed"]),
                         ("unverified", "absent", False))
        self.assertEqual(self.recover(), {})
        self.assertEqual(self.statuses(), {lease: "unverified"})
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        forged = self.control("submit", self.envelope("reconcile", lease + ":" + "c" * 64, 0))
        self.assertEqual(forged.returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("reconcile", lease + ":" + "c" * 64, 1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
        reopened = load_governance(self.config)
        self.assertEqual((reopened.admit(), reopened.open_generation()["blocking"]), (2, []))
        with self.assertRaises(GovernanceHeld):
            reopened.begin("terminal", generation=0)
        log = json.loads(self.control("recoveries").stdout)["recoveries"]
        self.assertEqual([(entry["lease"], entry["reason"], entry["generation"]) for entry in log],
                         [(lease, "absent", 1)])
        print("Killed governed runner stayed blocking across restart; recovery marked it unverified "
              "and only signed reconcile and clearance released the hold")

    def test_killed_broker_mid_tool_recovers_worker_and_tool_leases_separately(self):
        from xenteck.engine import Engine
        from xenteck.ledger import Ledger
        from xenteck.models import ProviderRegistry, ScriptedProvider
        from xenteck.policy import Broker

        ledger = Ledger(self.root / "tasks.sqlite")
        task = ledger.create("Run one blocking governed tool", scopes=("fixture:work",))
        broker = subprocess.Popen([sys.executable, "-c", _BROKER, str(self.config), str(ledger.path), task],
                                  stdout=subprocess.PIPE, text=True)
        self.runners.append(broker)
        self.assertEqual(json.loads(broker.stdout.readline()), {"tool": "entered"})
        leases = {item["lane"]: item["id"] for item in self.gate.open_generation()["blocking"]}
        self.assertEqual(set(leases), {"worker", "tool"})
        self.gate.submit(*self.signed("trigger", "threshold_reached", 0))
        self.kill(broker)
        self.assertEqual(self.statuses(), {leases["worker"]: "stop_requested", leases["tool"]: "stop_requested"})
        recovered = self.recover()
        self.assertEqual({lease: item["status"] for lease, item in recovered.items()},
                         {leases["worker"]: "unverified", leases["tool"]: "unverified"})
        self.assertEqual(self.control("submit", self.envelope("reconcile", leases["tool"] + ":" + "e" * 64,
                                                               1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("reconcile", leases["worker"] + ":" + "f" * 64,
                                                               1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
        # The ledger names the tool lease the person reviewed; with no tool spec here at all,
        # resuming cannot run the call again (ruling of 2026-12-15).
        from xenteck.engine import LEASE_EVENT
        from xenteck.models import ModelEvent
        self.assertEqual([event["payload"]["lease"] for event in ledger.events(task) if event["kind"] == LEASE_EVENT],
                         [leases["tool"]])
        engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider({
            1: (ModelEvent("text", "Resumed after review."), ModelEvent("done"))})}), Broker([]),
                        governance=load_governance(self.config))
        import asyncio
        after = asyncio.run(engine.run(task, generation=2))
        self.assertEqual(after["state"], "COMPLETE")
        self.assertEqual([(event["kind"], event["payload"].get("status")) for event in ledger.events(task)
                          if event["kind"] in {"tool_started", "tool_result", "failure"}],
                         [("tool_started", None), ("tool_result", "unknown")])
        self.assertEqual(load_governance(self.config).open_generation()["blocking"], [])
        print("Killed broker worker mid-tool left worker and tool leases blocking; each needed its own "
              "signed reconcile and the interrupted tool was never replayed")

    def test_only_the_dead_owner_is_recovered_and_concurrent_recovery_records_once(self):
        live, kept = self.runner()
        dead, lost = self.runner()
        self.gate.submit(*self.signed("trigger", "required_unanimity_failed", 0))
        self.kill(dead)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.control("recover"), range(4)))
        self.assertTrue(all(result.returncode in (0, 2) for result in results))
        self.assertTrue(any(result.returncode == 0 for result in results))
        self.assertEqual(self.statuses(), {kept: "stop_requested", lost: "unverified"})
        self.assertEqual([entry["lease"] for entry in self.gate.recoveries()], [lost])
        self.assertEqual(self.control("submit", self.envelope("reconcile", lost + ":" + "d" * 64, 1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        live.stdin.write("settle\n")
        live.stdin.flush()
        self.assertEqual(json.loads(live.stdout.readline())["status"], "local_worker_stopped")
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)

    def test_killed_runner_with_no_hold_is_recovered_and_reviewed_without_a_hold(self):
        runner, lease = self.runner()
        self.kill(runner)
        self.assertEqual(self.statuses(), {lease: "active"})  # Dead owner, still counted as running.
        recovered = self.recover()[lease]
        self.assertEqual((recovered["status"], recovered["owner"], recovered["effects_confirmed"]),
                         ("unverified", "absent", False))
        self.assertEqual(self.statuses(), {lease: "unverified"})
        review = lease + ":" + "c" * 64
        self.assertEqual(self.control("submit", self.envelope("reconcile", review, 0)).returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        approved = self.envelope("reconcile", review, 1)
        self.assertEqual(self.control("submit", approved).returncode, 0)
        self.assertEqual(self.control("submit", approved).returncode, 2)  # One use.
        reopened = load_governance(self.config)
        state = reopened.open_generation()
        # No hold was triggered and none was cleared: same generation, old grants still valid.
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(reopened.finish(reopened.begin("terminal", generation=0)), "finished")
        self.assertEqual(reopened.notifications(), [])
        log = json.loads(self.control("recoveries").stdout)["recoveries"]
        self.assertEqual([(entry["lease"], entry["reason"], entry["generation"]) for entry in log],
                         [(lease, "absent", 0)])
        print("Killed governed runner with no hold in effect was recovered and released by signed review alone")

    def test_recovery_never_touches_a_live_owner_and_needs_a_store_with_owner_identity(self):
        live, lease = self.runner()
        outside = self.recover()[lease]  # No hold in effect.
        self.assertEqual((outside["status"], outside["refused"]), ("active", "owner process is still running"))
        self.assertEqual(self.statuses(), {lease: "active"})
        refused = self.control("submit", self.envelope("reconcile", lease + ":" + "c" * 64, 1))
        self.assertEqual(refused.returncode, 2)  # Signed review cannot settle work still recorded as running.
        live.stdin.write("settle\n")
        live.stdin.flush()
        self.assertEqual(json.loads(live.stdout.readline())["status"], "finished")
        self.assertEqual(self.statuses(), {})
        self.assertEqual(self.gate.recoveries(), [])
        legacy_dir = self.root / "legacy"
        legacy_dir.mkdir(mode=0o700)
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        legacy = HoldCoordinator.initialize(legacy_dir / "hold.sqlite", uuid4().hex, *public)
        with sqlite3.connect(legacy.path) as db:
            db.executescript("DROP TABLE recovery; DROP TABLE lease_owner;")
        legacy = HoldCoordinator(legacy.path, legacy.system, *public)
        legacy.begin("worker")
        with self.assertRaises(GovernanceHeld):
            legacy.recover()
        self.assertEqual(legacy.recoveries(), [])
        with sqlite3.connect(legacy.path) as db:
            self.assertEqual({row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")},
                             {"state", "command", "lease", "notification"})

    def test_runner_killed_inside_its_lease_transaction_never_leaves_a_lease_without_its_owner(self):
        """Pass line: a runner SIGKILLed inside begin()'s transaction, after its lease insert
        and before its owner insert, or after both inserts and before commit, leaves neither
        row in the store; a fresh process sees nothing blocking, recover finds nothing, and
        the store takes the next lease with its owner at once. Control: a runner killed just
        after that commit leaves its lease active with its owner row, and recover marks it
        unverified because the owner is absent."""
        for point in ("between_inserts", "before_commit"):
            with self.subTest(point=point):
                lost = self.killed_inside_begin(point)
                self.assertEqual(self.statuses(), {})  # A fresh process reads the store first.
                self.assertEqual(self.recover(), {})
                leases, owners = self.rows()
                self.assertNotIn(lost, leases)
                self.assertEqual((leases, owners), ({}, 0))
        reopened = load_governance(self.config)
        taken = reopened.begin("terminal", generation=0)
        self.assertEqual(self.rows(), ({taken.lease: ("active", True)}, 1))
        self.assertEqual(reopened.finish(taken), "finished")
        durable = self.killed_inside_begin("after_commit")
        self.assertEqual(self.statuses(), {durable: "active"})
        leases, owners = self.rows()
        self.assertEqual((leases[durable], owners), (("active", True), 2))
        self.assertTrue(all(owned for _, owned in leases.values()))
        recovered = self.recover()[durable]
        self.assertEqual((recovered["status"], recovered["owner"], recovered["effects_confirmed"]),
                         ("unverified", "absent", False))
        print("Runner killed inside its lease transaction left no lease and no owner row; "
              "killed after commit, its lease kept its owner and was recovered as unverified")


class _Host(ProcessIdentity):
    """Injected observer: identity for begin(), absence verdict for recover()."""
    def __init__(self, identity, verdict):
        super().__init__()
        self.identity, self.verdict = identity, verdict

    def current(self):
        return self.identity

    def absence(self, *identity):
        return self.verdict


@unittest.skipUnless(hasattr(os, "geteuid") and hasattr(os, "symlink"), "POSIX-only coordinator")
class OwnerIdentityFailsClosed(unittest.TestCase):
    BOOT = "0f0e0d0c-0b0a-4908-8706-050403020100"

    def setUp(self):
        self.proc = Path(self.enterContext(TemporaryDirectory()))
        (self.proc / "sys/kernel/random").mkdir(parents=True)
        (self.proc / "sys/kernel/random/boot_id").write_text(self.BOOT + "\n")
        # Like procfs, "self" resolves to this process's own PID directory.
        (self.proc / str(os.getpid()) / "ns").mkdir(parents=True)
        os.symlink("pid:[4026531836]", self.proc / str(os.getpid()) / "ns/pid")
        os.symlink(str(os.getpid()), self.proc / "self")
        self.host = ProcessIdentity(self.proc)

    def stat(self, pid, comm, start):
        (self.proc / str(pid)).mkdir(exist_ok=True)
        rest = ["S"] + ["0"] * 18 + [str(start), "0", "0"]
        (self.proc / str(pid) / "stat").write_bytes(f"{pid} ({comm}) ".encode() + " ".join(rest).encode() + b"\n")

    def verdict(self, pid=41, start=900, boot=BOOT, namespace="pid:[4026531836]"):
        return self.host.absence(boot, namespace, pid, start)

    def test_adversarial_comm_and_each_doubt_is_a_refusal(self):
        self.stat(41, "a) (b ) 7 R", 900)
        self.assertEqual(self.host.start(41), 900)
        self.assertEqual(self.verdict(), (None, "owner process is still running"))
        self.assertEqual(self.verdict(start=899), ("starttime_changed", None))
        self.assertEqual(self.verdict(pid=42), ("absent", None))
        self.assertEqual(self.verdict(boot="1" * 8 + self.BOOT[8:]), ("rebooted", None))
        self.assertEqual(self.verdict(namespace="pid:[1]")[0], None)
        self.assertEqual(self.host.absence(None, None, None, None)[0], None)
        (self.proc / "self").unlink()
        os.symlink(str(os.getpid() + 1), self.proc / "self")  # Another namespace's procfs.
        self.assertEqual(self.verdict(pid=42), (None, "host process identity is unavailable"))
        self.assertIsNone(self.host.current())
        (self.proc / "self").unlink()
        os.symlink(str(os.getpid()), self.proc / "self")
        (self.proc / "41" / "stat").write_bytes(b"41 (truncated")
        self.assertEqual(self.verdict()[0], None)
        if os.geteuid() != 0:
            self.stat(41, "x", 900)
            (self.proc / "41" / "stat").chmod(0)
            self.assertEqual(self.verdict(), (None, "owner process state is unavailable"))
        (self.proc / "sys/kernel/random/boot_id").write_text("not-a-boot-id\n")
        self.assertEqual(self.verdict()[0], None)
        (self.proc / "sys/kernel/random/boot_id").unlink()
        self.assertEqual(self.verdict(), (None, "host process identity is unavailable"))

    def test_late_owner_cannot_settle_a_recovered_lease_and_unknown_owner_stays_blocking(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as Key
        except ImportError:
            self.skipTest("approval extra required")
        control = Path(self.enterContext(TemporaryDirectory())) / "control"
        control.mkdir(mode=0o700)
        keys = [Key.generate(), Key.generate()]
        public = [key.public_key().public_bytes_raw() for key in keys]
        system = uuid4().hex
        HoldCoordinator.initialize(control / "hold.sqlite", system, *public)
        identity = (self.BOOT, "pid:[4026531836]", 41, 900)
        gate = HoldCoordinator(control / "hold.sqlite", system, *public, host=_Host(identity, ("absent", None)))
        recovered = gate.begin("connector")
        unknown = HoldCoordinator(control / "hold.sqlite", system, *public, host=_Host(None, (None, "unknown")))
        orphan = unknown.begin("connector")
        command = ControlCommand(system, 0, "trigger", "threshold_reached", uuid4().hex, int(time()) + 30)
        gate.submit(command, keys[0].sign(command.signable()))
        outcome = {item["lease"]: item["status"] for item in gate.recover()["leases"]}
        self.assertEqual(outcome, {recovered.lease: "unverified", orphan.lease: "stop_requested"})
        with self.assertRaises(GovernanceHeld):
            gate.finish(recovered, effect=False)
        unknown_reader = HoldCoordinator(control / "hold.sqlite", system, *public)
        self.assertEqual(unknown_reader.recover()["leases"][0]["refused"], "owner identity was not recorded")
        self.assertEqual({row["id"]: row["status"] for row in gate.open_generation()["blocking"]},
                         {recovered.lease: "unverified", orphan.lease: "stop_requested"})


if __name__ == "__main__":
    unittest.main()
