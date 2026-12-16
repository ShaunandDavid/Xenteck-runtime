"""Terminal actions that fail by themselves, with a real Docker daemon and no hold.

docs/GOVERNANCE_HOLD.md, "Failures that end by themselves": a connector operation that raised by
itself settles its lease, but the terminal lane keeps a stricter rule because it can leave a process
behind. Only cleanup the runtime verified at its bound Docker endpoint settles a terminal lease.
`tests/test_hold_direct_paths.py` proves the unverified half in-process, with a coroutine that
raises. Here each terminal action is the real operator command in its own process, enrolled only
through `XENTECK_GOVERNANCE_CONFIG`, against a real Docker daemon, and each failure is the
container's own:

- `python -m xenteck.project_tests` runs a project test that ends its interpreter with status 3,
  which the runner does not accept ("container did not return an expected test exit status");
- `python -m xenteck.cli bash-job run` runs a script that prints more than its output limit and then
  keeps running.

With the real docker the runtime removes the container and confirms at the same endpoint that it is
gone, so the terminal lease settles: nothing blocks, generation 0, no notification. With the
runtime's docker a wrapper that refuses only `rm`, the same project test failure leaves its exited
container on the daemon, and the lease stays `unverified` and blocking. The operator removes the
container; a `clear` (there is no hold), the governance key's review and a review of a lease the store
never issued are refused; the human key's review of that exact lease settles it.

The test's own Docker client, separate from the runtime's, checks the daemon. The project test
runner's own receipt names the container it made. No hold is ever in effect. These run in hosted
CI's sandbox job, which has native Docker and the pinned Bash image; the project tests use that same
digest-pinned Python image.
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

from xenteck import bash_job, project_tests
from xenteck.governance import ControlCommand, HoldCoordinator

DOCKER = "/usr/bin/docker"
SOCKET = "/var/run/docker.sock"
IMAGE = bash_job.IMAGE  # digest-pinned Python 3.12; the sandbox job pulls it for the Bash jobs
PROJECT_LABEL = project_tests.LABEL  # org.xenteck.purpose=project-tests
BASH_LABEL = bash_job._LABEL + "=v1"
NAP = 50  # seconds the Bash job sleeps after its flood; it never gets there

# A project test that ends its own interpreter with a status the runner does not accept.
EXITS = '''import os
import unittest


class Exits(unittest.TestCase):
    def test_exits_by_itself(self):
        print("fixture: ending the interpreter with status 3", flush=True)
        os._exit(3)
'''

PASSES = '''import unittest


class Passes(unittest.TestCase):
    def test_passes(self):
        self.assertEqual(2 + 2, 4)
'''

# A Bash job that says it is ready, waits, prints past its 32,768-byte limit, then keeps running.
FLOOD = f"printf 'ready\\n'\nsleep 3\nhead -c 40000 /dev/zero | tr '\\0' x\nsleep {NAP}\n"

# The runtime's docker for the unconfirmed case: the real command, except that `rm` is refused and
# logged. Every other call, including create, start and the cleanup readback, reaches the daemon.
REFUSE_RM = '''#!{python}
import json, os, sys
args = sys.argv[1:]
rest = args
while rest and (rest[0] == "--config" or rest[0].startswith("--host=")):
    rest = rest[2:] if rest[0] == "--config" else rest[1:]
if rest[:1] == ["rm"]:
    with open({log!r}, "a") as log:
        log.write(json.dumps(rest) + "\\n")
    sys.exit(1)
os.execv({docker!r}, [{docker!r}, *args])
'''


def _image_present():
    if not os.path.exists(DOCKER):
        return False
    try:
        return subprocess.run([DOCKER, "image", "inspect", IMAGE], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@unittest.skipUnless(Ed25519PrivateKey is not None and sys.platform == "linux" and os.getuid() != 0
                     and os.environ.get("XENTECK_GOVERNED_BASH_DOCKER") == "1"
                     and os.path.exists(SOCKET) and _image_present(),
                     "requires an ordinary user, native Docker, the pinned Python image and the approval extra")
class TerminalFailureWithRealDocker(unittest.TestCase):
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
        self.workspace = self.root / "workspace"
        (self.workspace / "tests").mkdir(parents=True)
        (self.workspace / "tests" / "test_exits.py").write_text(EXITS)
        (self.workspace / "tests" / "test_passes.py").write_text(PASSES)
        (self.workspace / "flood.sh").write_text(FLOOD)
        self.receipts = self.root / "receipts"
        self.receipts.mkdir(mode=0o700)
        self.refused = self.root / "refused-rm.jsonl"
        self.wrapper = self.root / "docker"
        self.wrapper.write_text(REFUSE_RM.format(python=sys.executable, log=str(self.refused), docker=DOCKER))
        self.wrapper.chmod(0o755)
        # The launcher's environment: enrolled only through this variable, never an option.
        self.env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        self.mine = set()
        self.addCleanup(self.remove_mine)

    # The operator's view of the hold, through the separate control process.
    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, timeout=20, text=True)

    def status(self):
        done = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def notifications(self):
        done = self.control("notifications")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["notifications"]

    def submit(self, action, detail, key):
        """A signed command for the current generation, through the separate control process."""
        generation = self.status()["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path))

    def leases(self):
        """Every lease the store recorded, read-only: an observation of the record, nothing more."""
        with closing(sqlite3.connect(f"file:{self.gate.path}?mode=ro", uri=True)) as db:
            return sorted(db.execute("SELECT lane,status,generation FROM lease").fetchall())

    # The test's own Docker client, independent of the runtime's.
    def daemon(self, *args, check=True):
        return subprocess.run([DOCKER, "--host=unix://" + SOCKET, *args], capture_output=True, text=True,
                              timeout=30, check=check)

    def listed(self, label):
        """Full ids of every container on the daemon with this label, in any state."""
        raw = self.daemon("ps", "--all", "--quiet", "--no-trunc", "--filter", "label=" + label).stdout
        return set(raw.split())

    def gone(self, identity):
        """True only when the daemon lists no such container and cannot inspect it."""
        listed = self.daemon("ps", "--all", "--quiet", "--no-trunc", "--filter", "id=" + identity).stdout
        return not listed.strip() and self.daemon("inspect", identity, check=False).returncode != 0

    def remove_mine(self):
        for identity in self.mine:
            self.daemon("rm", "--force", identity, check=False)

    # The operator commands, each in its own process.
    def project_tests(self, path, *, docker, approve=None, receipt=None):
        argv = [sys.executable, "-m", "xenteck.project_tests", "--workspace", str(self.workspace),
                "--image", IMAGE, "--docker", docker, "--socket", SOCKET, "--timeout", "40"]
        if approve is not None:
            argv += ["--governance-generation", "0", "--approve", approve, "--stream",
                     "--receipt-dir", str(receipt)]
        done = subprocess.run([*argv, path], env=self.env, capture_output=True, timeout=120, text=True)
        events = [json.loads(line) for line in done.stdout.splitlines()] if approve is not None else None
        return done, events

    def approved(self, path):
        done, _ = self.project_tests(path, docker=DOCKER)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["snapshot"]

    def bound_container(self, receipt):
        """The container the runner's own receipt says it created, for this run."""
        start = json.loads((receipt / "start.json").read_text())
        binding = json.loads((receipt / "container.json").read_text())
        self.assertEqual(binding["run_id"], start["run_id"])
        return binding["container_id"], "xenteck-" + start["run_id"]

    def result(self, receipt):
        return json.loads((receipt / "result.json").read_text())["state"]

    def nothing_blocks_at_generation_zero(self):
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(self.notifications(), [])

    def test_confirmed_cleanup_settles_a_project_test_run_that_failed_by_itself(self):
        before = self.listed(PROJECT_LABEL)
        # Control: the same runner, image and daemon complete a passing test.
        receipt = self.receipts / "passes"
        done, events = self.project_tests("tests/test_passes.py", docker=DOCKER,
                                          approve=self.approved("tests/test_passes.py"), receipt=receipt)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((events[-1]["type"], events[-1]["exit_code"]), ("result", 0))
        self.assertEqual(self.result(receipt), "passed")
        passed, _ = self.bound_container(receipt)
        self.assertTrue(self.gone(passed))
        self.assertEqual(self.leases(), [("terminal", "finished", 0)])

        receipt = self.receipts / "exits"
        done, events = self.project_tests("tests/test_exits.py", docker=DOCKER,
                                          approve=self.approved("tests/test_exits.py"), receipt=receipt)
        self.assertEqual(done.returncode, 2, done.stderr)
        # The container really ran the test, which ended itself with status 3.
        output = "".join(event["text"] for event in events if event["type"] == "output")
        self.assertIn("fixture: ending the interpreter with status 3", output)
        self.assertEqual(events[-1], {"type": "error", "exit_code": 2,
                                      "message": "container did not return an expected test exit status"})
        self.assertNotIn("result", [event["type"] for event in events])
        self.assertEqual(self.result(receipt), "error")
        identity, _ = self.bound_container(receipt)
        self.assertNotEqual(identity, passed)
        # The runtime removed it, and the test's own client confirms the exact container is gone.
        self.assertTrue(self.gone(identity))
        self.assertEqual(self.listed(PROJECT_LABEL), before)
        # So its terminal lease settled by itself: nothing waits for review.
        self.assertEqual(self.leases(), [("terminal", "finished", 0), ("terminal", "finished", 0)])
        self.nothing_blocks_at_generation_zero()
        print("A real project test that ended itself with status 3 failed its terminal run; the runtime "
              "removed the container, an independent Docker client confirmed it gone, and the terminal "
              "lease settled with nothing to review")

    def test_confirmed_cleanup_settles_a_bash_job_that_exceeded_its_output_limit(self):
        self.assertEqual(self.listed(BASH_LABEL), set())
        preview = subprocess.run([sys.executable, "-m", "xenteck.cli", "bash-job", "--workspace",
                                  str(self.workspace), "preview", "--script", "flood.sh", "--timeout", "60"],
                                 env=self.env, capture_output=True, timeout=60, text=True)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        approve = json.loads(preview.stdout)["run_sha256"]
        process = subprocess.Popen([sys.executable, "-m", "xenteck.cli", "bash-job", "--workspace",
                                    str(self.workspace), "--governance-generation", "0", "run", "--script",
                                    "flood.sh", "--timeout", "60", "--approve", approve, "--stream"],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        first = json.loads(process.stdout.readline())
        self.assertEqual(first, {"type": "output", "text": "ready\n"})
        ready = monotonic()
        # While the script sleeps before its flood, the test's own client finds its running container.
        # A container's first output can come before `ps` lists it running; wait briefly.
        running = set()
        while not running and monotonic() < ready + 5:
            raw = self.daemon("ps", "--quiet", "--no-trunc", "--filter", "label=" + BASH_LABEL,
                              "--filter", "status=running").stdout
            running = set(raw.split())
            if not running:
                sleep(0.05)
        self.assertEqual(len(running), 1)
        [identity] = running
        self.mine.add(identity)
        stdout, stderr = process.communicate(timeout=60)
        ended = monotonic() - ready
        self.assertEqual(process.returncode, 2, stderr)
        self.assertEqual(stderr, "Bash backend was unavailable, exceeded a limit or did not confirm its outcome\n")
        # It failed at the output limit, long before its own sleep or the 60 s timeout could end it.
        self.assertLess(ended, 30)
        events = [json.loads(line) for line in stdout.splitlines()]
        self.assertEqual({event["type"] for event in events}, {"output"})
        streamed = "ready\n" + "".join(event["text"] for event in events)
        self.assertGreater(streamed.count("x"), 0)
        self.assertLessEqual(len(streamed.encode()), bash_job._OUTPUT)
        # The container was still running when the limit struck; the runtime removed it and the test's
        # own client confirms the exact container is gone.
        self.assertTrue(self.gone(identity))
        self.assertEqual(self.listed(BASH_LABEL), set())
        self.assertEqual(self.leases(), [("terminal", "finished", 0)])
        self.nothing_blocks_at_generation_zero()
        print("A real Bash job that printed past its output limit failed while its container still ran; the "
              "runtime removed the container, an independent Docker client confirmed it gone, and the "
              "terminal lease settled with nothing to review")

    def test_unconfirmed_cleanup_keeps_the_terminal_lease_until_the_container_goes_and_a_person_signs(self):
        before = self.listed(PROJECT_LABEL)
        receipt = self.receipts / "exits"
        done, events = self.project_tests("tests/test_exits.py", docker=str(self.wrapper),
                                          approve=self.approved("tests/test_exits.py"), receipt=receipt)
        self.assertEqual(done.returncode, 2, done.stderr)
        output = "".join(event["text"] for event in events if event["type"] == "output")
        self.assertIn("fixture: ending the interpreter with status 3", output)
        identity, name = self.bound_container(receipt)
        self.mine.add(identity)
        self.assertEqual(events[-1], {"type": "error", "exit_code": 2,
                                      "message": "could not verify container removal: " + name})
        self.assertEqual(self.result(receipt), "error")
        # The runtime asked to remove exactly that container and the wrapper refused.
        refused = [json.loads(line) for line in self.refused.read_text().splitlines()]
        self.assertEqual(refused, [["rm", "--force", identity]])
        # The daemon still has it: exited with the test's own status 3, never removed.
        self.assertEqual(self.listed(PROJECT_LABEL) - before, {identity})
        state = self.daemon("inspect", "--format", "{{.State.Status}} {{.State.ExitCode}} {{.Name}}",
                            identity).stdout.split()
        self.assertEqual(state, ["exited", "3", "/" + name])
        # So the terminal lease is unverified and blocking, with no hold in effect.
        self.assertEqual(self.leases(), [("terminal", "unverified", 0)])
        held = self.status()
        self.assertEqual((held["cause"], held["generation"]), (None, 0))
        self.assertEqual([(lease["lane"], lease["status"]) for lease in held["blocking"]],
                         [("terminal", "unverified")])
        [lease] = held["blocking"]
        # The operator removes the container with their own client and sees it gone.
        self.daemon("rm", "--force", identity)
        self.assertTrue(self.gone(identity))
        self.assertEqual(self.status()["blocking"], held["blocking"])  # removal alone settles nothing
        # No hold, so nothing to clear; the governance key and an unknown lease are refused.
        refused = self.submit("clear", "human_clearance", 1)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("no hold to clear", refused.stderr)
        refused = self.submit("reconcile", lease["id"] + ":" + "c" * 64, 0)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("signature rejected", refused.stderr)
        refused = self.submit("reconcile", uuid4().hex + ":" + "c" * 64, 1)
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(self.status()["blocking"], held["blocking"])
        # The human key's review of that exact lease settles it.
        accepted = self.submit("reconcile", lease["id"] + ":" + "c" * 64, 1)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(self.leases(), [("terminal", "human_reconciled", 0)])
        self.nothing_blocks_at_generation_zero()
        # The lane works as before: the same run with the real docker settles by itself.
        receipt = self.receipts / "after"
        done, events = self.project_tests("tests/test_passes.py", docker=DOCKER,
                                          approve=self.approved("tests/test_passes.py"), receipt=receipt)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((events[-1]["type"], events[-1]["exit_code"]), ("result", 0))
        self.assertEqual(self.leases(), [("terminal", "finished", 0), ("terminal", "human_reconciled", 0)])
        self.assertEqual(self.listed(PROJECT_LABEL), before)
        self.nothing_blocks_at_generation_zero()
        print("A real project test that ended itself with status 3, whose container removal the runtime "
              "could not confirm, kept its terminal lease unverified with no hold while the exited container "
              "stayed on the daemon; only the human key's review of that lease settled it")


if __name__ == "__main__":
    unittest.main()
