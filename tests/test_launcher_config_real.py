"""No command-line entry lets a caller replace or drop the launcher's hold configuration, shown with real processes.

`docs/GOVERNANCE_HOLD.md` labels "launcher configuration cannot be replaced" Fixture-tested: the
selection is checked in process, and one real command (`connectors`) is checked for the refusal.
Here every entry that takes `--governance-config` and reaches the selection is run as its own
process under an enrolled launcher (`XENTECK_GOVERNANCE_CONFIG` names system A):

- with `--governance-config` naming another enrolled system (B), and
- with the inherited value set but empty, and no option.

Each must exit 2 with "cannot replace or drop the launcher's hold configuration" and start
nothing: no lease row in either hold store, no ledger database, no call to the Docker stand-ins
(one first on PATH, one passed with `--docker`), the workspace and the connector store unchanged.

Control: with A held and `--governance-config` naming A itself, each entry gets past the selection
and reaches A ("execution is held", or for the servers the next step after selection), so the same
probes would have seen a start.

Not covered: `pty_rehearsal --continue-turn` (its refusal is reported with one generic message, so
a process cannot tell the selection's refusal from a missing mailbox) and `project-tests recipe run`
(it hands its flags to `project-tests` in the same process).
"""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import ControlCommand, HoldCoordinator

REFUSAL = "cannot replace or drop the launcher's hold configuration"
HELD = "execution is held or its grant predates a governance decision"
IMAGE = "python@sha256:" + "a" * 64


def tree(path):
    """Every file under a directory with its SHA-256, to show nothing was written."""
    return {str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in sorted(path.rglob("*")) if item.is_file()}


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra required")
class LauncherConfigurationReal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.systems = {name: self.enroll(name) for name in ("a", "b")}
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "job.sh").write_text("echo ready\n")
        (self.workspace / "job.ps1").write_text("echo ready\n")
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        self.docker_log = self.root / "docker.log"
        self.docker = bin_dir / "docker"
        self.docker.write_text(f"#!/bin/sh\necho \"$@\" >> '{self.docker_log}'\nexit 1\n")
        self.docker.chmod(0o755)
        self.env = {key: value for key, value in os.environ.items() if key != "XENTECK_GOVERNANCE_CONFIG"}
        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env.get("PATH", "")
        self.connectors = self.root / "connectors"
        self.connectors.mkdir(mode=0o700)
        enrolled = self.run_entry(["xenteck.cli", "connectors", "--store", str(self.connectors), "enroll",
                                   "fixture", "fixture-search"], None)
        self.assertEqual(enrolled.returncode, 0, enrolled.stderr)
        self.pins = {}
        for name, script in (("bash-job", "job.sh"), ("powershell-job", "job.ps1")):
            preview = self.run_entry(["xenteck.cli", name, "--workspace", str(self.workspace), "preview",
                                      "--script", script], None)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            self.pins[name] = json.loads(preview.stdout)["run_sha256"]

    def enroll(self, name):
        store = self.root / ("control-" + name)
        store.mkdir(mode=0o700)
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in keys]
        system = uuid4().hex
        gate = HoldCoordinator.initialize(store / "hold.sqlite", system, *public)
        config = store / "launch.json"
        config.touch(mode=0o600)
        config.write_text(json.dumps({"system": system, "store": str(gate.path),
                                      "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        return {"gate": gate, "keys": keys, "system": system, "config": config}

    def run_entry(self, args, inherited, timeout=30):
        env = dict(self.env)
        if inherited is not None:
            env["XENTECK_GOVERNANCE_CONFIG"] = inherited
        return subprocess.run([sys.executable, "-m", *args], env=env, cwd=str(self.root), capture_output=True,
                              text=True, timeout=timeout)

    def leases(self, name):
        with sqlite3.connect(f"file:{self.systems[name]['gate'].path}?mode=ro", uri=True) as store:
            return store.execute("SELECT count(*) FROM lease").fetchone()[0]

    def ledger(self, name):
        return self.root / f"ledger-{name}.sqlite"

    def entries(self, option):
        """Each entry's command line, built to reach its hold configuration selection."""
        workspace = str(self.workspace)
        return {
            "bash-job run": ["xenteck.cli", "bash-job", "--workspace", workspace, *option, "--governance-generation",
                             "0", "run", "--script", "job.sh", "--approve", self.pins["bash-job"]],
            "powershell-job run": ["xenteck.cli", "powershell-job", "--workspace", workspace, *option,
                                   "--governance-generation", "0", "run", "--script", "job.ps1",
                                   "--approve", self.pins["powershell-job"]],
            "connectors search": ["xenteck.cli", "connectors", "--store", str(self.connectors), *option, "search",
                                  "fixture", "python"],
            "project-tests": ["xenteck.cli", "project-tests", "--workspace", workspace, "--image", IMAGE,
                              "--docker", str(self.docker), "--governance-generation", "0", "--approve", "a" * 64,
                              *option, "--", "tests/test_fixture.py"],
            "pty_rehearsal --image": ["xenteck.pty_rehearsal", "--image", IMAGE, "--governance-generation", "0",
                                      *option],
            "api": ["xenteck.api", "--db", str(self.ledger("api")), "--workspace", workspace, *option],
            "tui": ["xenteck.tui", "--db", str(self.ledger("tui")), "--workspace", workspace, *option],
            "xenteck start": ["xenteck.cli", "--db", str(self.ledger("start")), "--workspace", workspace, *option,
                              "start", "synthetic task", "--queue-only"],
        }

    def nothing_started(self, before):
        self.assertEqual((self.leases("a"), self.leases("b")), (0, 0))
        self.assertEqual(sorted(path.name for path in self.root.glob("ledger-*")), [])
        self.assertFalse(self.docker_log.exists())
        self.assertEqual((tree(self.workspace), tree(self.connectors)), before)

    def test_no_entry_lets_its_hold_configuration_be_replaced_or_dropped(self):
        """Every entry that takes --governance-config, run as its own process under an enrolled launcher, refused another system's configuration and an empty inherited one before starting anything; with the launcher's own configuration each reached its hold"""
        launcher, other = (str(self.systems[name]["config"]) for name in ("a", "b"))
        before = (tree(self.workspace), tree(self.connectors))
        for case, inherited, option in (("another system", launcher, ("--governance-config", other)),
                                        ("empty inherited", "", ())):
            for name, args in self.entries(option).items():
                with self.subTest(case=case, entry=name):
                    refused = self.run_entry(args, inherited)
                    self.assertEqual(refused.returncode, 2, refused.stderr)
                    self.assertEqual(refused.stdout, "")
                    self.assertEqual(refused.stderr.strip().splitlines()[-1].split("error: ")[-1], REFUSAL)
                    self.nothing_started(before)

        # Control: A held, and the option naming A itself. Each entry gets past the selection and reaches A.
        a = self.systems["a"]
        trigger = ControlCommand(a["system"], 0, "trigger", "required_unanimity_failed", uuid4().hex,
                                 int(time.time()) + 45)
        a["gate"].submit(trigger, a["keys"][0].sign(trigger.signable()))
        reached = {}
        for name, args in self.entries(("--governance-config", launcher)).items():
            if name == "tui":
                continue  # an interactive application; checked below
            with self.subTest(case="control", entry=name):
                result = self.run_entry(args, launcher)
                self.assertNotIn(REFUSAL, result.stderr)
                self.assertNotEqual(result.returncode, 0)
                reached[name] = result.stderr.strip().splitlines()[-1]
        self.assertEqual({name: line for name, line in reached.items() if name != "api"},
                         {name: HELD for name in reached if name != "api"})
        # The API server selects its hold before it builds the app; without an operator token it stops there.
        self.assertIn("operator token", reached["api"])
        env = dict(self.env, XENTECK_GOVERNANCE_CONFIG=launcher)
        tui = subprocess.Popen([sys.executable, "-m", *self.entries(("--governance-config", launcher))["tui"]],
                               env=env, cwd=str(self.root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 20
            while not self.ledger("tui").exists() and tui.poll() is None and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertTrue(self.ledger("tui").exists(), "the cockpit did not reach its runtime")
        finally:
            tui.kill()
            _, err = tui.communicate(timeout=10)
        self.assertNotIn(REFUSAL, err.decode(errors="replace"))
        self.assertEqual((self.leases("a"), self.leases("b")), (0, 0))
        self.assertFalse(self.docker_log.exists())
        print("Every entry that takes --governance-config, run as its own process under an enrolled launcher, "
              "refused another system's configuration and an empty inherited one before starting anything; "
              "with the launcher's own configuration each reached its hold")


if __name__ == "__main__":
    unittest.main()
