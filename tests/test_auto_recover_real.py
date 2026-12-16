"""A governed worker, API or CLI process recovers dead runners' leases once at startup, with real processes.

Grandpa's ruling of 2026-12-16 ("Auto-recover": "On startup with the hold on, the runtime marks
crashed runners' work for your review by itself. It releases nothing; you still sign.") Before
it, only the operator's `governance-control recover` did this.

Each runner is the real engine in its own process, enrolled only through
XENTECK_GOVERNANCE_CONFIG, with one tool that asks a real stdio MCP peer process; the peer
receives `tools/call` and never answers. One runner is killed with SIGKILL mid-call, so its
worker and tool leases stay recorded as running with a dead owner; another stays alive mid-call.
Then a separate governed process starts: `xenteck resume`, `xenteck worker-once`, or the API
server. Each must, before taking work, mark only the dead runner's leases `unverified`, leave
the live runner's alone, release and clear nothing, keep the generation, and say so on stderr.

Pass lines:
- A governed CLI resume of a killed runner's task first recovered only the dead runner's
  leases, reported them on stderr, left a live runner's leases running and released nothing;
  the task then waited for review of its now unverified lease and no peer started.
- A governed worker and the API server each recovered a killed runner's leases once at
  startup and reported them, with nothing released, nothing cleared and the generation
  unchanged.
- During a hold, a governed CLI process recovered a killed runner's stop-requested leases at
  startup and was then refused; the hold, its generation and clearance stayed as they were.
- A governed CLI process on a store that predates owner identity reported that recovery is
  unavailable and went on.
- Startup recovery that met a busy store waited until it was free and then marked the killed
  runner's leases.
"""
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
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

from test_live_runner_busy_real import holds_lock, pause_outside
from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT
from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.governance_control import recover_at_start
from xenteck.ledger import Ledger

LINUX = sys.platform == "linux"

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
                    "serverInfo": {"name": "auto-recover-fixture", "version": "0"}})
    elif method == "tools/list":
        reply(msg, {"tools": [{"name": "lookup", "inputSchema": SCHEMA}]})
    elif method == "tools/call":
        sys.stdin.read()
        note("eof")
        break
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

state, task, peer, log = sys.argv[1:5]


async def ask(term):
    client = LocalPeer(sys.executable, (peer, log), frozenset({"lookup"}), timeout=30)
    result = await client.call("lookup", {"term": term})
    return result.content[0].text


tool = ToolSpec("fixture.peer", "Ask the fixture peer", {"term": 64}, "fixture:peer", "allow", ask, timeout=30)
calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"term": "x"})), ModelEvent("done")),
         1: (ModelEvent("text", "done"), ModelEvent("done"))}
engine = Engine(Ledger(state), ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                governance=load_governance(os.environ["XENTECK_GOVERNANCE_CONFIG"]), wall_seconds=60)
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
    found = []
    for line in stderr.splitlines():
        if line.startswith('{"governance_recovery"'):
            found.append(json.loads(line)["governance_recovery"])
    return found


@unittest.skipUnless(Ed25519PrivateKey is not None and mcp is not None and LINUX,
                     "requires the approval and MCP extras on Linux")
class AutoRecoverReal(unittest.TestCase):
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

    def statuses(self):
        return {lease["id"]: (lease["lane"], lease["status"]) for lease in self.status()["blocking"]}

    def signed(self, action, detail, key):
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def raw_statuses(self):
        """Every lease the store issued, with its status, read without the coordinator."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return dict(db.execute("SELECT id, status FROM lease"))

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
        events = Ledger(state).events(task)
        [named] = [e["payload"] for e in events if e["kind"] == LEASE_EVENT]
        leases = set(self.raw_statuses()) - self.known
        self.known |= leases
        return {"state": state, "task": task, "log": log, "process": process, "tool": named["lease"],
                "leases": leases}

    def kill(self, runner):
        runner["process"].send_signal(signal.SIGKILL)
        runner["process"].communicate()
        peer_pid = self.log(runner["log"])[0][-1]
        deadline = monotonic() + 10
        while alive(peer_pid):  # its input closed with the runner, so the peer exits
            self.assertLess(monotonic(), deadline, "the peer outlived its killed runner")
            sleep(0.05)

    def cli(self, *args, db):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(db), "--governance-config",
                               str(self.config), *args], env=self.env, cwd=self.root, capture_output=True,
                              text=True, timeout=60)

    def outcomes(self, report):
        return {item["lease"]: (item["status"], item.get("owner"), item.get("refused")) for item in report["leases"]}

    def known_leases(self):
        self.known = set(self.raw_statuses())

    def test_cli_resume_recovers_only_dead_owners_then_waits_for_review(self):
        self.known_leases()
        dead, live = self.runner("dead"), self.runner("live")
        self.kill(dead)
        self.assertEqual({lease: self.raw_statuses()[lease] for lease in dead["leases"] | live["leases"]},
                         dict.fromkeys(dead["leases"] | live["leases"], "active"))
        # Paused, not ended, while the resumes below commit to the hold store: alive, its owner identity
        # unchanged, and its own hold checks cannot meet those commits on a slow disk (the store waits
        # only 0.25 s for a lock; it was fenced that way in hosted CI, pull_request run 49853778289).
        # Never paused inside one of those checks (see pause_outside).
        pause_outside(live["process"], self.gate.path)
        self.assertFalse(holds_lock(live["process"].pid, self.gate.path))

        done = self.cli("resume", dead["task"], db=dead["state"])
        self.assertEqual(done.returncode, 0, done.stderr)
        [report] = recovery_lines(done.stderr)
        self.assertEqual(report["generation"], 0)
        outcomes = self.outcomes(report)
        self.assertEqual({lease: outcomes[lease][:2] for lease in dead["leases"]},
                         dict.fromkeys(dead["leases"], ("unverified", "absent")))
        self.assertEqual({lease: outcomes[lease] for lease in live["leases"]},
                         dict.fromkeys(live["leases"], ("active", None, "owner process is still running")))
        # The resume itself then found its call's lease unverified and waited for the review.
        result = json.loads(done.stdout)
        self.assertEqual((result["state"], result["awaiting_review"]["lease"], result["awaiting_review"]["status"]),
                         ("RUNNING", dead["tool"], "unverified"))
        statuses = self.raw_statuses()
        self.assertEqual({lease: statuses[lease] for lease in dead["leases"]},
                         dict.fromkeys(dead["leases"], "unverified"))
        self.assertEqual({lease: statuses[lease] for lease in live["leases"]},
                         dict.fromkeys(live["leases"], "active"))
        self.assertNotIn("human_reconciled", statuses.values())
        state = self.status()
        self.assertEqual((state["cause"], state["generation"]), (None, 0))
        self.assertEqual(sorted(entry["lease"] for entry in json.loads(self.control("recoveries").stdout)["recoveries"]),
                         sorted(dead["leases"]))

        # A second start records nothing new: the dead leases are no longer running.
        again = self.cli("resume", dead["task"], db=dead["state"])
        self.assertEqual(again.returncode, 0, again.stderr)
        [report] = recovery_lines(again.stderr)
        self.assertEqual(set(self.outcomes(report)), live["leases"])
        self.assertEqual(sum(e["kind"] == AWAITING_REVIEW for e in Ledger(dead["state"]).events(dead["task"])), 1)
        self.assertEqual([row[0] for row in self.log(dead["log"])].count("start"), 1)
        self.assertIsNone(live["process"].poll())
        print("A governed CLI resume of a killed runner's task first recovered only the dead runner's leases, "
              "reported them on stderr, left a live runner's leases running and released nothing; the task then "
              "waited for review of its now unverified lease and no peer started")

    def test_worker_and_api_recover_once_at_startup(self):
        self.known_leases()
        first = self.runner("first")
        self.kill(first)
        worker_db = self.root / "worker.sqlite"
        done = self.cli("worker-once", db=worker_db)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"job": None})
        [report] = recovery_lines(done.stderr)
        self.assertEqual({lease: outcome[:2] for lease, outcome in self.outcomes(report).items()},
                         dict.fromkeys(first["leases"], ("unverified", "absent")))
        quiet = self.cli("worker-once", db=worker_db)
        self.assertEqual((quiet.returncode, recovery_lines(quiet.stderr)), (0, []))

        second = self.runner("second")
        self.kill(second)
        workspace = self.root / "api-workspace"
        workspace.mkdir()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        api = subprocess.Popen([sys.executable, "-m", "xenteck.api", "--db", str(self.root / "api.sqlite"),
                                "--workspace", str(workspace), "--governance-config", str(self.config),
                                "--port", str(port)],
                               env=dict(self.env, XENTECK_OPERATOR_TOKEN="t" * 40), cwd=self.root,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(api)
        # Recovery runs before the server listens, so once it accepts a connection the report is out.
        deadline = monotonic() + 30
        while True:
            self.assertIsNone(api.poll(), "the API server ended before it listened")
            self.assertLess(monotonic(), deadline, "the API server never listened")
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                sleep(0.1)
        api.terminate()
        _, stderr = api.communicate(timeout=20)
        [report] = recovery_lines(stderr)
        self.assertEqual({lease: outcome[:2] for lease, outcome in self.outcomes(report).items()},
                         dict.fromkeys(second["leases"], ("unverified", "absent")))
        statuses = self.raw_statuses()
        self.assertEqual({lease: statuses[lease] for lease in first["leases"] | second["leases"]},
                         dict.fromkeys(first["leases"] | second["leases"], "unverified"))
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], self.gate.notifications()), (None, 0, []))
        self.assertNotIn("human_reconciled", statuses.values())
        print("A governed worker and the API server each recovered a killed runner's leases once at startup and "
              "reported them, with nothing released, nothing cleared and the generation unchanged")

    def test_during_a_hold_startup_recovery_marks_and_the_work_is_still_refused(self):
        self.known_leases()
        dead = self.runner("held")
        self.kill(dead)
        trigger = self.signed("trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        self.assertEqual({lease: self.raw_statuses()[lease] for lease in dead["leases"]},
                         dict.fromkeys(dead["leases"], "stop_requested"))
        refused = self.cli("resume", dead["task"], db=dead["state"])
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))
        [report] = recovery_lines(refused.stderr)
        self.assertEqual(report["generation"], 1)
        self.assertEqual({lease: outcome[:2] for lease, outcome in self.outcomes(report).items()},
                         dict.fromkeys(dead["leases"], ("unverified", "absent")))
        state = self.status()
        self.assertEqual((state["cause"], state["generation"]), ("threshold_reached", 1))
        # Clearance still needs every blocking lease settled by a signed human review.
        self.assertEqual(self.signed("clear", "human_clearance", 1).returncode, 2)
        self.assertFalse(any(e["kind"] == AWAITING_REVIEW for e in Ledger(dead["state"]).events(dead["task"])))
        print("During a hold, a governed CLI process recovered a killed runner's stop-requested leases at startup "
              "and was then refused; the hold, its generation and clearance stayed as they were")

    def test_a_store_that_predates_owner_identity_is_reported_not_fatal(self):
        with closing(sqlite3.connect(self.gate.path)) as db, db:
            db.executescript("DROP TABLE recovery; DROP TABLE lease_owner;")
        done = self.cli("start", "Run one task", db=self.root / "legacy.sqlite")
        self.assertEqual(done.returncode, 1, done.stderr)  # the scope-free demo verifier fails normally
        self.assertEqual(json.loads(done.stdout)["state"], "FAILED")
        self.assertEqual(recovery_lines(done.stderr),
                         [{"recovery": "unavailable", "reason": "this enrolled store predates owner identity"}])
        print("A governed CLI process on a store that predates owner identity reported that recovery is "
              "unavailable and went on")

    def test_startup_recovery_waits_out_a_busy_store(self):
        self.known_leases()
        dead = self.runner("busy")
        self.kill(dead)
        locked, freed = threading.Event(), []

        def hold_lock():
            with closing(sqlite3.connect(self.gate.path, isolation_level=None)) as db:
                db.execute("BEGIN EXCLUSIVE")
                locked.set()
                sleep(1.5)
                freed.append(monotonic())
                db.execute("COMMIT")

        busy = threading.Thread(target=hold_lock)
        busy.start()
        self.assertTrue(locked.wait(5))
        report = recover_at_start(self.gate)
        done = monotonic()
        busy.join()
        self.assertGreaterEqual(done, freed[0])
        self.assertEqual({lease: outcome[:2] for lease, outcome in self.outcomes(report).items()},
                         dict.fromkeys(dead["leases"], ("unverified", "absent")))
        print("Startup recovery that met a busy store waited until it was free and then marked the killed "
              "runner's leases")


if __name__ == "__main__":
    unittest.main()
