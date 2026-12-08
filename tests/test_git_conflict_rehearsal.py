"""CLI-level qualification of conflict inspection and recovery on real Git."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(shutil.which("git"), "requires local Git")
class GitConflictRehearsalTest(unittest.TestCase):
    def run_fixture(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "scripts.git_conflict_rehearsal", *args],
            capture_output=True, text=True, timeout=30,
        )

    def test_real_git_conflict_aborts_retries_and_commits_only_reviewed_bytes(self):
        completed = self.run_fixture()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        evidence = json.loads(completed.stdout)
        self.assertFalse(evidence["live_github"])
        self.assertEqual(evidence["mode"], "generated_local_git_conflict")
        self.assertEqual(evidence["conflict_stages"], [1, 2, 3])
        commits = evidence["commits"]
        self.assertEqual(set(commits), {"base", "ours", "theirs", "resolved"})
        self.assertEqual(len(set(commits.values())), 4)
        for commit in commits.values():
            self.assertRegex(commit, r"^[0-9a-f]{40}$")
        self.assertEqual(evidence["resolved_sha256"], sha256(b"limit=13\n").hexdigest())
        self.assertEqual(evidence["checks"], dict.fromkeys((
            "dirty_start_refused", "abort_restored", "exact_retry", "stale_preview_refused",
            "only_expected_file_committed", "two_parents_verified", "baseline_and_peer_preserved",
        ), True))

    def test_no_repository_or_ref_can_be_selected(self):
        with TemporaryDirectory() as directory:
            witness = Path(directory) / "settings.txt"
            witness.write_bytes(b"operator files are not inputs\n")
            for args in ((directory,), ("--repository", directory), ("--ref", "refs/heads/main")):
                with self.subTest(args=args):
                    result = self.run_fixture(*args)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("unrecognized arguments", result.stderr)
            self.assertEqual(list(Path(directory).iterdir()), [witness])
            self.assertEqual(witness.read_bytes(), b"operator files are not inputs\n")
