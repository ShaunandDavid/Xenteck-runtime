"""Operator CLI coding rehearsal contracts."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_repository import GIT, git


@unittest.skipUnless(GIT, "requires trusted local Git")
class RehearsalCli(unittest.TestCase):
    def run_cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-m", "xenteck.rehearsal", *args],
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr.decode())
        return result

    def test_both_controls_for_two_projects_and_honest_no_container_report(self):
        report = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(report["mode"], "scripted-fixtures")
        self.assertFalse(report["model_tested"])
        self.assertFalse(report["container_tests_ran"])
        self.assertEqual([item["case"] for item in report["cases"]], ["pricing", "shipping"])
        for item in report["cases"]:
            self.assertTrue(item["source_unchanged"])
            self.assertIsNone(item["baseline_test_exit"])
            complete, incomplete = (item["controls"][label] for label in ("complete", "incomplete"))
            self.assertTrue(complete["exact_result"])
            self.assertFalse(incomplete["exact_result"])
            self.assertEqual(complete["approved_edits"], 2)
            self.assertEqual(incomplete["approved_edits"], 1)
            self.assertEqual(len(incomplete["mismatched_files"]), 1)
            self.assertEqual(complete["discovered"], incomplete["discovered"])
            self.assertIsNone(complete["test_exit"])

    def test_output_has_transferable_baseline_and_verified_review_after_rehearsal_exits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dest = root / "evidence"
            self.assertIn(b"two-file", self.run_cli("--case", "shipping", "--output", str(dest)).stdout)
            report = json.loads((dest / "rehearsal-report.json").read_bytes())
            case = report["cases"][0]
            self.assertEqual(case["case"], "shipping")
            fixture = root / "baseline"
            git(root, "clone", "-q", "-b", "fixture", "--", str(dest / case["baseline_file"]), str(fixture))
            self.assertEqual(git(fixture, "rev-parse", "HEAD").decode().strip(), case["baseline_commit"])
            evidence = case["controls"]["complete"]
            finished = subprocess.check_output([
                sys.executable, "-m", "xenteck.checkout", "--source", str(fixture), "verify-bundle",
                str(dest / evidence["review_file"]), "--expect", evidence["review_sha256"],
            ], timeout=10)
            self.assertEqual([c["path"] for c in json.loads(finished)["review"]["changes"]],
                             ["src/shipping.py", "src/tariff.py"])
            old = (dest / "rehearsal-report.json").read_bytes()
            self.run_cli("--output", str(dest), ok=False)
            self.assertEqual((dest / "rehearsal-report.json").read_bytes(), old)
