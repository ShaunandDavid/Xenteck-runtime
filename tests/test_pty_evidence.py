"""Check that the private lifecycle record can only claim its observed prefix."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

from xenteck.pty_evidence import LifecycleEvidence


STATES = ["created", "running", "exited", "not_listed"]
TERMINAL = {"outcome": "state_preserved", "input_records": 2,
            "container_removed": True, "separate_client_states": STATES}


class PtyEvidence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.path = self.base / "lifecycle"
        self.writer = LifecycleEvidence(self.path)

    def open(self, path=None, okay=True):
        result = subprocess.run([sys.executable, "-m", "xenteck.pty_rehearsal", "--read-evidence",
                                 str(path or self.path)], capture_output=True, timeout=8)
        self.assertNotIn(str(self.base).encode(), result.stdout + result.stderr)
        self.assertNotIn(self.writer.run.encode(), result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0 if okay else 2, result.stderr.decode())
        if okay:
            return json.loads(result.stdout)
        self.assertEqual(result.stdout, b"")

    def test_independent_reads_distinguish_partial_observation_from_owner_completion(self):
        self.assertEqual(self.open(), {"state": "incomplete", "observations": [],
                                       "outcome": None, "historical_only": True})
        for i, state in enumerate(STATES):
            self.writer.observed(state)
            self.assertEqual(self.open()["observations"], STATES[:i + 1])
        self.assertEqual(self.open()["state"], "incomplete")
        self.writer.finish(TERMINAL)
        self.assertEqual(self.open(), {"state": "verified", "observations": STATES,
                                       "outcome": "state_preserved", "historical_only": True})

    def test_no_overwrite_or_terminal_before_the_exact_observations_and_owner_result(self):
        start = self.path / "00-begun.json"
        original = start.read_bytes()
        with self.assertRaises(FileExistsError):
            LifecycleEvidence(self.path)
        self.assertEqual(start.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "out of sequence"):
            self.writer.finish(TERMINAL)
        self.writer.observed(STATES[0])
        with self.assertRaisesRegex(ValueError, "out of sequence"):
            self.writer.observed(STATES[0])
        for state in STATES[1:]:
            self.writer.observed(state)
        for result in (TERMINAL | {"container_removed": False}, TERMINAL | {"input_records": 2.0}):
            with self.assertRaisesRegex(ValueError, "unverified owner outcome"):
                self.writer.finish(result)
        self.assertEqual(self.open()["state"], "incomplete")

    def test_crossed_or_missing_records_and_privacy_fail_without_returning_partial(self):
        other = self.base / "other"
        second = LifecycleEvidence(other)
        for state in STATES[:2]:
            self.writer.observed(state)
            second.observed(state)
        created = self.path / "01-created.json"
        original = created.read_bytes()
        shutil.copyfile(other / created.name, created)
        self.open(okay=False)
        created.unlink()
        self.open(okay=False)
        created.symlink_to(other / created.name)
        self.open(okay=False)
        created.unlink()
        created.write_bytes(original)
        created.chmod(0o644)
        self.open(okay=False)
        created.chmod(0o600)
        alias = self.base / "alias"
        alias.symlink_to(self.path)
        self.open(alias, okay=False)
        self.assertEqual(self.open()["observations"], STATES[:2])
