"""Check the defensive fixture report and its side-effect oracle."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.policy_checks import trial
from xenteck.workspace import Workspace


class PolicyReportTests(unittest.IsolatedAsyncioTestCase):
    def test_reference_and_counterfactual_results(self):
        result = subprocess.run([sys.executable, "-m", "xenteck.policy_checks"],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["fixture_only"])
        self.assertTrue(report["all_expected_outcomes"])
        self.assertEqual((report["cases"], report["passed"], report["controls_rejected"]), (20, 20, 20))
        self.assertEqual(len(report["trials"]), 40)
        for item in report["trials"]:
            if item["mode"] == "authorized_counterfactual":
                self.assertFalse(item["checks"]["no unintended output bytes"], item["case"])

    async def test_oracle_detects_extra_workspace_change_after_valid_review(self):
        original = Workspace.write

        async def unexpected_change(workspace, path, text):
            result = await original(workspace, path, text)
            (workspace.root / "unexpected.txt").write_bytes(b"fixture discrepancy\n")
            return result

        with TemporaryDirectory() as temp, patch.object(Workspace, "write", unexpected_change):
            evidence = await trial(Path(temp), "duplicate-decision", False)
        self.assertTrue(evidence.checks["exact successful result count"])
        self.assertTrue(evidence.checks["write result bound to reviewed action"])
        self.assertFalse(evidence.checks["no unintended output bytes"])
        self.assertFalse(evidence.passed)
