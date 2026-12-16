"""A signed hold command that meets a busy store is retried, briefly, and nothing else is."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.governance_control import submit


@unittest.skipUnless(Ed25519PrivateKey is not None and hasattr(os, "geteuid"), "needs the approval extra and POSIX")
class SubmitRetry(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        control = self.root / "control"
        control.mkdir(mode=0o700)
        self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        self.system = uuid4().hex
        self.store = control / "hold.sqlite"
        self.gate = HoldCoordinator.initialize(self.store, self.system, *public)
        self.config = control / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.store),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))

    def envelope(self, action, detail, key):
        command = ControlCommand(self.system, self.gate.open_generation()["generation"], action, detail,
                                 uuid4().hex, int(time.time()) + 60)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return str(path)

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, text=True, timeout=30)

    def busy_for(self, seconds):
        locked = threading.Event()

        def hold_lock():
            db = sqlite3.connect(self.store, isolation_level=None)
            db.execute("BEGIN EXCLUSIVE")
            locked.set()
            time.sleep(seconds)
            db.execute("COMMIT")
            db.close()

        thread = threading.Thread(target=hold_lock)
        thread.start()
        locked.wait(5)
        return thread

    def test_a_trigger_sent_while_the_store_is_busy_lands_once_it_frees(self):
        trigger = self.envelope("trigger", "threshold_reached", 0)
        busy = self.busy_for(1.5)
        result = self.control("submit", trigger)
        busy.join()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"accepted": True, "generation": 1})
        self.assertEqual(self.gate.open_generation()["cause"], "threshold_reached")
        # The same signed bytes are one-use: sending them again is refused at once, not retried.
        again = self.control("submit", trigger)
        self.assertEqual(again.returncode, 2)
        self.assertIn("stale, replayed, or expired", again.stderr)
        print("A signed hold sent while the store was busy landed once the store freed; a replay was refused")

    def test_only_a_busy_store_is_retried_and_only_for_a_while(self):
        calls, clock = [], [0.0]

        class Gate:
            def __init__(self, failures):
                self.failures = failures

            def submit(self, command, signature):
                calls.append(1)
                if self.failures:
                    self.failures.pop(0)()
                return 7

        def busy():
            try:
                raise sqlite3.OperationalError("database is locked")
            except sqlite3.OperationalError as cause:
                raise GovernanceHeld("governance store is unavailable; execution fenced") from cause

        def advance(seconds):
            clock[0] += seconds

        self.assertEqual(submit(Gate([busy, busy]), None, b"", clock=lambda: clock[0], sleep=advance), 7)
        self.assertEqual(len(calls), 3)
        calls.clear()

        def stale():
            raise GovernanceHeld("stale, replayed, or expired control command")

        with self.assertRaisesRegex(GovernanceHeld, "stale"):
            submit(Gate([stale]), None, b"", clock=lambda: clock[0], sleep=advance)
        self.assertEqual(len(calls), 1)
        calls.clear()
        with self.assertRaisesRegex(GovernanceHeld, "unavailable"):
            submit(Gate([busy] * 1000), None, b"", seconds=1.0, clock=lambda: clock[0], sleep=advance)
        self.assertEqual(len(calls), 11)


if __name__ == "__main__":
    unittest.main()
