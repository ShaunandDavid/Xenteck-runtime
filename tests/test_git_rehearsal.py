"""Verify the real operator Git rehearsal without a live remote or model."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(shutil.which("git"), "requires local Git")
class GitRehearsalTests(unittest.TestCase):
    def run_cli(self, *args, env=None, cwd=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "git-rehearsal", *args],
                              capture_output=True, text=True, env=env, cwd=cwd, timeout=25)

    def test_real_worktree_and_file_transport_workflow_ignores_ambient_git_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "bad-config"
            config.write_text("not a valid Git configuration\n")
            wrapper = {"GIT_CONFIG_GLOBAL": str(config), "GIT_DIR": str(root / "unexpected"),
                       "GIT_ALLOW_PROTOCOL": "https", "TMPDIR": folder}
            result = self.run_cli("--json", env=os.environ | wrapper)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(sorted(item.name for item in root.iterdir()), ["bad-config"])
        report = json.loads(result.stdout)
        self.assertEqual(report["transport"], "local-file")
        self.assertFalse(report["live_github_tested"])
        self.assertFalse(report["model_tested"])
        self.assertEqual(report["checks"], {
            "baseline_unchanged": True, "approved_bytes_only": True,
            "independent_clone_and_fetch": True, "worktree_isolation": True,
            "fast_forward_pull": True, "divergent_push_rejected": True,
            "divergent_pull_rejected": True, "incomplete_repair_detected": True})
        oids = {report[key] for key in ("base_commit", "review_commit", "peer_commit",
                                        "remote_tip", "rejected_peer_tip")}
        self.assertEqual(len(oids), 5)
        self.assertTrue(all(re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", oid) for oid in oids))

    def test_input_cannot_select_a_repository_or_remote(self):
        for args in (("--remote", "https://example.invalid/repo"), ("--workspace", "/tmp")):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("unrecognized arguments", result.stderr)
                self.assertEqual(result.stdout, "")
