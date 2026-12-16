"""How long a signed command waits for a busy store, with real processes only.

`governance-control submit` retries a signed command while the hold store is busy, for up to
SUBMIT_RETRY_SECONDS, and nothing else (2026-12-16, the attended chat, under Grandpa's standing
"pick the best one and do it"; it changes no promise of the hold). tests/test_governance_submit_retry.py
shows the window with a stand-in gate and a fake clock. Here every party is its own process: a
separate Python process holds an exclusive SQLite lock on the real store, and the real control CLI
sends real signed envelopes.

Opening the store reads it too, so a signer meeting a busy store waits at the opening as well as at
the submit; a command's signature is checked only once the store has been opened.

Pass lines:
- A signed hold sent while another process held the store past the retry window was given up when
  the window ran out, before the store freed, and applied nothing; a wrongly signed command sent
  alongside it was refused as the same busy store; the signed bytes landed once the store was free.
- A wrongly signed command and a replay, each sent while another process held the store, waited
  only until the store freed and were then refused at once, not retried.
"""
from dataclasses import asdict
import json
import os
from pathlib import Path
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

from xenteck.governance import ControlCommand, HoldCoordinator
from xenteck.governance_control import SUBMIT_RETRY_SECONDS

BUSY = "Governance control refused: governance store is unavailable; execution fenced"

# Holds an exclusive lock on the store for the given seconds, in its own process. It writes the
# moment it holds the lock, and the moment it has released it, each as a wall-clock time.
HOLDER = r'''
import sqlite3, sys, time
store, seconds, ready, released = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
db = sqlite3.connect(store, isolation_level=None)
db.execute("BEGIN EXCLUSIVE")
open(ready, "w").write(repr(time.time()))
time.sleep(seconds)
db.execute("COMMIT")
db.close()
open(released, "w").write(repr(time.time()))
'''


@unittest.skipUnless(Ed25519PrivateKey is not None and hasattr(os, "geteuid"), "needs the approval extra and POSIX")
class SubmitWindowReal(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        control = self.root / "control"
        control.mkdir(mode=0o700)
        self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        self.system = uuid4().hex
        self.store = control / "hold.sqlite"
        HoldCoordinator.initialize(self.store, self.system, *public)
        self.config = control / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.store),
                                           "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        self.holders = []
        self.addCleanup(self.stop_holders)

    def stop_holders(self):
        for holder in self.holders:
            if holder.poll() is None:
                holder.kill()
            holder.communicate()

    def control(self, *args):
        started = monotonic()
        done = subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, text=True, timeout=60)
        return done, monotonic() - started, time()

    def status(self):
        done, _, _ = self.control("status")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def envelope(self, action, detail, key):
        command = ControlCommand(self.system, self.status()["generation"], action, detail, uuid4().hex,
                                 int(time()) + 110)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return str(path)

    def busy(self, seconds, name):
        """Start a holder process and return once it holds the lock, with its marker files."""
        ready, released = self.root / f"{name}.ready", self.root / f"{name}.released"
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(self.store), str(seconds), str(ready),
                                   str(released)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.holders.append(holder)
        deadline = monotonic() + 30
        while not ready.exists() or not ready.read_text():
            self.assertIsNone(holder.poll(), "the lock holder ended before it held the lock")
            self.assertLess(monotonic(), deadline, "the lock holder never held the lock")
            sleep(0.02)
        return holder, released

    def finished(self, holder, released):
        holder.communicate(timeout=60)
        self.assertEqual(holder.returncode, 0)
        return float(released.read_text())

    def test_a_signed_hold_meeting_a_store_busy_past_the_window_gives_up_and_applies_nothing(self):
        trigger = self.envelope("trigger", "threshold_reached", 0)
        forged = self.envelope("trigger", "threshold_reached", 1)  # signed with the human key
        holder, released = self.busy(SUBMIT_RETRY_SECONDS + 7, "long")
        # Both sent at once, while the store is held: neither can be read before the store opens.
        started = monotonic()
        signers = [subprocess.Popen([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                                     str(self.config), "submit", path], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True) for path in (trigger, forged)]
        ends = []
        for signer in signers:
            out, err = signer.communicate(timeout=60)
            ends.append((time(), monotonic() - started))
            self.assertEqual((signer.returncode, out, err.strip()), (2, "", BUSY))
        self.assertGreaterEqual(min(elapsed for _, elapsed in ends), SUBMIT_RETRY_SECONDS)
        self.assertFalse(released.exists(), "a signer outwaited the lock instead of giving up")
        freed = self.finished(holder, released)
        self.assertLess(max(ended for ended, _ in ends), freed)
        state = self.status()
        self.assertEqual((state["generation"], state["cause"]), (0, None))
        notices, _, _ = self.control("notifications")
        self.assertEqual(json.loads(notices.stdout), {"notifications": []})
        # Nothing was used up by the busy attempts: the same signed bytes land now.
        again, _, _ = self.control("submit", trigger)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout), {"accepted": True, "generation": 1})
        self.assertEqual(self.status()["cause"], "threshold_reached")
        print("A signed hold sent while another process held the store past the retry window was given up "
              "when the window ran out, before the store freed, and applied nothing; a wrongly signed command "
              "sent alongside it was refused as the same busy store; the signed bytes landed once the store was free")

    def test_other_refusals_wait_only_for_the_store_to_open_and_are_not_retried(self):
        trigger = self.envelope("trigger", "threshold_reached", 0)
        accepted, _, _ = self.control("submit", trigger)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        # A trigger signed with the human key, and a replay of the accepted trigger.
        forged = self.envelope("trigger", "threshold_reached", 1)
        for path, refusal in ((forged, "control signature rejected"),
                              (trigger, "stale, replayed, or expired control command")):
            holder, released = self.busy(2.0, Path(path).stem)
            done, elapsed, ended = self.control("submit", path)
            freed = self.finished(holder, released)
            self.assertEqual((done.returncode, done.stderr.strip()), (2, f"Governance control refused: {refusal}"))
            # It waited for the store to open (it could not check anything before), then was refused
            # at once: a retry would have kept it going until its window ran out.
            self.assertGreater(ended, freed)
            self.assertLess(ended - freed, 2.5)
            self.assertLess(elapsed, SUBMIT_RETRY_SECONDS + 2.5)
        state = self.status()
        self.assertEqual((state["generation"], state["cause"]), (1, "threshold_reached"))
        print("A wrongly signed command and a replay, each sent while another process held the store, waited "
              "only until the store freed and were then refused at once, not retried")


if __name__ == "__main__":
    unittest.main()
