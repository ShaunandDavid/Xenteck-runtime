import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.runtime_checks import tool_run, tool_trials
from xenteck.workspace import Workspace


class RuntimeCheckTests(unittest.IsolatedAsyncioTestCase):
    def test_fixture_cli_is_complete_and_controls_fail_independently(self):
        result = subprocess.run([sys.executable, "-m", "xenteck.runtime_checks"],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["fixture_only"])
        self.assertTrue(report["all_expected_outcomes"])
        self.assertEqual(report["backend"], "sqlite")
        self.assertEqual(report["summary"], {
            "tool_calls": {"cases": 20, "passed": 20, "controls": 20, "controls_rejected": 20},
            "memory_recovery": {"cases": 10, "passed": 10, "controls": 10, "controls_rejected": 10},
        })
        self.assertEqual(len(report["trials"]), 60)
        # Reject claims because actual tool execution was absent, not because of
        # the provider's message or because a case ID was marked wrong.
        rejected = next(r for r in report["trials"] if r["case"] == "read-settings" and r["mode"] == "claim_only")
        self.assertTrue(rejected["checks"]["terminal lifecycle"])
        self.assertFalse(rejected["checks"]["exact call queued"])
        self.assertFalse(rejected["passed_oracle"])

    async def test_read_reports_wrong_payload_despite_success_status(self):
        async def changed_read(workspace, path):
            return "wrong value"

        with TemporaryDirectory() as temp, patch.object(Workspace, "read", changed_read):
            result = await tool_run(Path(temp), tool_trials()[0], False)
        self.assertTrue(result.checks["terminal lifecycle"])
        self.assertTrue(result.checks["execution count"])
        self.assertTrue(result.checks["exact final file bytes"])
        self.assertFalse(result.checks["exact tool observation"])
        self.assertFalse(result.passed)
