"""Test the public CLI sequence on an automatically generated local fixture."""
import json
import subprocess
import sys
import unittest


class PolyglotRehearsal(unittest.TestCase):
    def test_offline_rehearsal_is_explicit_about_missing_isolated_parser(self):
        response = subprocess.run([sys.executable, "-m", "scripts.polyglot_rehearsal"], capture_output=True,
                                  text=True, timeout=20)
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["sources"]["typescript"]["parser"], "not_run_no_enrollment")
        self.assertEqual(report["sources"]["python"]["static_import"], "pricing.calculate")
        self.assertTrue(all(report["controls"].values()))
        self.assertNotIn("outside fixture", response.stdout)
        self.assertNotIn("hidden fixture", response.stdout)
