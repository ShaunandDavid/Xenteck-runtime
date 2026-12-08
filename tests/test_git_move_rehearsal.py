"""The fixed move uses real Git and rejects operator checkout arguments."""
import json
import shutil
import subprocess
import sys
from unittest import TestCase, skipUnless

_GIT = shutil.which("git")
_COMMAND = [sys.executable, "-m", "scripts.git_move_rehearsal"]


class GitMoveRehearsal(TestCase):
    @skipUnless(_GIT, "trusted local Git is required")
    def test_real_move_reverse_staleness_and_witness(self):
        result = subprocess.run(_COMMAND, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)
        self.assertEqual((evidence["forward"], evidence["reverse"]), ("R100", "R100"))
        self.assertEqual(len(set(evidence["commits"].values())), 3)
        self.assertEqual(set(evidence["checks"]), {
            "altered_patch_refused", "data_consumer_validated", "dirty_rollback_refused",
            "exact_baseline_tree_restored", "existing_and_protected_destination_or_source_refused",
            "isolated_tree_and_witness_preserved", "linked_source_and_destination_refused",
            "stale_and_wrong_approval_refused"})
        self.assertTrue(all(evidence["checks"].values()))

    def test_cli_cannot_select_paths_or_an_existing_checkout(self):
        for args in (["--workspace", "."], ["--from", "file.txt"], ["--to", "file.txt"]):
            result = subprocess.run(_COMMAND + args, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2, args)
            self.assertEqual(result.stdout, b"")
