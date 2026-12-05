"""Exercise offline operator receipt discovery with real CLI and private files."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.execution_receipt import ExecutionReceipt
from xenteck.workspace import Workspace


class ReceiptReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "work"
        self.root.mkdir()
        self.ws = Workspace(self.root)
        self.store = self.base / "private"
        self.store.mkdir(mode=0o700)

    def record(self, name, day, result=None, digest="a" * 64):
        with patch("xenteck.execution_receipt._now", return_value=f"2026-11-{day:02d}T08:00:00+00:00"):
            receipt = ExecutionReceipt(self.store / name, self.ws, digest)
            receipt.observe("raw-output-should-not-appear")
            if result:
                receipt.finish(result)
        return receipt

    def cli(self, *options, store=None, action="receipts"):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", action,
                               str(self.store if store is None else store), *options],
                              capture_output=True, text=True, timeout=8)

    def test_offline_inventory_distinguishes_outcomes_and_leaves_files_unchanged(self):
        self.record("first", 1, "passed")
        self.record("second", 2, "failed")
        pending = self.record("third", 3)
        pending.bind("b" * 64, "c" * 64)
        self.record("fourth", 4, "cancelled")
        before = {p: p.read_bytes() for p in self.store.glob("*/*.json")}
        response = self.cli()
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["source"], "local_receipts_only")
        self.assertEqual([(r["receipt"], r["state"]) for r in report["receipts"]],
                         [("fourth", "cancelled"), ("third", "incomplete"), ("second", "failed"), ("first", "passed")])
        self.assertEqual(report["counts"]["incomplete"], 1)
        self.assertEqual(report["counts"]["unknown"], 0)
        self.assertFalse(report["truncated"])
        self.assertNotIn("raw-output-should-not-appear", response.stdout)
        self.assertNotIn("b" * 64, response.stdout)
        self.assertNotIn("a" * 64, response.stdout)
        limited = json.loads(self.cli("--limit", "1").stdout)
        self.assertEqual(limited["counts"], report["counts"])
        self.assertEqual(limited["receipts"], report["receipts"][:1])
        self.assertTrue(limited["truncated"])
        status = self.cli(store=self.store / "third", action="status")
        self.assertEqual(json.loads(status.stdout)["run_id"], pending.run_id)
        self.assertEqual(before, {p: p.read_bytes() for p in self.store.glob("*/*.json")})

    def test_corrupt_or_missing_records_are_unknown_without_disclosing_payload(self):
        corrupt = self.record("corrupt-result", 1, "passed")
        (corrupt.directory / "result.json").write_text("SENSITIVE-NOT-A-RECEIPT")
        (self.store / "no-start").mkdir(mode=0o700)
        weird = self.record("time", 2)
        start = weird.directory / "start.json"
        value = json.loads(start.read_text())
        value["started_at"] = "SENSITIVE-BAD-TIME"
        start.write_text(json.dumps(value))
        (self.store / "public-child").mkdir(mode=0o755)
        (self.store / "public-child").chmod(0o755)
        (self.store / "link").symlink_to(self.root, target_is_directory=True)
        report = self.cli()
        self.assertEqual(report.returncode, 0, report.stderr)
        value = json.loads(report.stdout)
        self.assertNotIn("SENSITIVE", report.stdout)
        self.assertEqual(value["counts"]["unknown"], 4)
        self.assertEqual([(r["receipt"], r["state"]) for r in value["receipts"]],
                         [(name, "unknown") for name in ("corrupt-result", "no-start", "public-child", "time")])

    def test_rejects_nonprivate_missing_and_overlarge_stores(self):
        empty = self.cli()
        self.assertEqual(json.loads(empty.stdout)["receipts"], [])
        missing = self.base / "missing"
        for flag in ("0", "25"):
            self.assertEqual(self.cli("--limit", flag).returncode, 2)
        self.assertEqual(self.cli(store=missing).returncode, 2)
        self.assertFalse(missing.exists())
        alias = self.base / "alias"
        alias.symlink_to(self.store, target_is_directory=True)
        self.assertEqual(self.cli(store=alias).returncode, 2)
        self.store.chmod(0o755)
        self.assertEqual(self.cli().returncode, 2)
        self.store.chmod(0o700)
        for i in range(129):
            (self.store / str(i)).touch()
        response = self.cli()
        self.assertEqual(response.returncode, 2)
        self.assertIn("more than 128 entries", response.stderr)
        self.assertEqual(response.stdout, "")

    def test_compare_uses_real_snapshot_digests_without_inferring_source_causation(self):
        from xenteck.project_tests import ProjectTests
        import asyncio

        (self.root / "tests").mkdir()
        target = self.root / "tests/test_calc.py"
        target.write_text("import unittest\n")
        runner = ProjectTests("/usr/bin/false", "/no-fixture-socket", "python@sha256:" + "a" * 64,
                              timeout=20)

        def snapshot():
            return asyncio.run(runner.snapshot(self.ws, ["tests/test_calc.py"]))[1]

        one = snapshot()
        self.record("first", 1, "failed", one)
        self.record("repeat", 2, "passed", snapshot())
        target.write_text("import unittest\n# harmless edit\n")
        two = snapshot()
        self.assertNotEqual(one, two)
        self.record("later", 3, "failed", two)
        pairs = [("first", "repeat", "same_snapshot", "failed_to_passed"),
                 ("repeat", "later", "different_snapshot", "passed_to_failed"),
                 ("first", "later", "different_snapshot", "same_test_result")]
        before = {p: p.read_bytes() for p in self.store.glob("*/*.json")}
        for left, right, relation, outcome in pairs:
            response = self.cli(left, right, action="compare-receipts")
            self.assertEqual(response.returncode, 0, response.stderr)
            data = json.loads(response.stdout)
            self.assertEqual((data["before"]["receipt"], data["after"]["receipt"]), (left, right))
            self.assertEqual(data["run_relation"], "different_run_ids")
            self.assertEqual(data["snapshot_relation"], relation)
            self.assertEqual(data["outcome_comparison"], outcome)
            self.assertNotIn(one, response.stdout)
            self.assertNotIn(two, response.stdout)
            self.assertNotIn("raw-output-should-not-appear", response.stdout)
        self.assertEqual(before, {p: p.read_bytes() for p in self.store.glob("*/*.json")})

    def test_compare_does_not_treat_duplicate_incomplete_or_unknown_as_two_results(self):
        original = self.record("first", 1, "failed")
        duplicate = self.store / "copy"
        shutil.copytree(original.directory, duplicate)
        data = json.loads(self.cli("first", "copy", action="compare-receipts").stdout)
        self.assertEqual((data["run_relation"], data["snapshot_relation"], data["outcome_comparison"]),
                         ("same_run_id", "same_snapshot", "not_comparable"))
        copied_start = duplicate / "start.json"
        copied = json.loads(copied_start.read_text())
        copied["snapshot"] = "b" * 64
        copied_start.write_text(json.dumps(copied))
        data = json.loads(self.cli("first", "copy", action="compare-receipts").stdout)
        self.assertEqual(data["snapshot_relation"], "conflicting_records")
        pending = self.record("pending", 2)
        broken = self.record("broken", 3, "passed")
        (broken.directory / "result.json").write_text("SENSITIVE-BAD-DATA")
        (self.store / "linked").symlink_to(pending.directory, target_is_directory=True)
        for name, state, relation in (("pending", "incomplete", "same_snapshot"),
                                       ("missing", "unknown", "unknown"),
                                       ("broken", "unknown", "unknown"),
                                       ("linked", "unknown", "unknown")):
            response = self.cli("first", name, action="compare-receipts")
            self.assertNotIn("SENSITIVE", response.stdout)
            data = json.loads(response.stdout)
            self.assertEqual(data["after"]["state"], state)
            self.assertEqual(data["snapshot_relation"], relation)
            self.assertEqual(data["outcome_comparison"], "not_comparable")
        for name in ("../first", "first", "folder/name"):
            invalid = self.cli("first", name, action="compare-receipts")
            self.assertEqual(invalid.returncode, 2)
            self.assertEqual(invalid.stdout, "")
