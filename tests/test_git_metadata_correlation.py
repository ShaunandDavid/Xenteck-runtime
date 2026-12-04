"""End-to-end disposable Git and synthetic commit-check association."""
import json
import shutil
import subprocess
import sys
import unittest


@unittest.skipUnless(shutil.which("git"), "requires local Git")
class CorrelatedGitEvidence(unittest.TestCase):
    def test_real_git_review_head_does_not_inherit_a_different_fixtures_checks(self):
        result = subprocess.run([sys.executable, "-m", "scripts.git_metadata_correlation"],
                                capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)
        self.assertFalse(evidence["live_github"])
        self.assertEqual(evidence["mode"], "disposable_local_git_and_synthetic_github")
        local = evidence["local_review"]
        for key in ("reviewed_commit", "newer_commit"):
            self.assertRegex(local[key], r"^[a-f0-9]{40}$")
        self.assertNotEqual(local["reviewed_commit"], local["newer_commit"])
        self.assertEqual(evidence["simulated_observations"],
                         {"reviewed": "observed_runs_succeeded", "newer_before": "pending_observed",
                          "newer_after": "observed_runs_succeeded"})
        self.assertEqual(len(evidence["controls"]), 4)
        self.assertTrue(all(evidence["controls"].values()))
