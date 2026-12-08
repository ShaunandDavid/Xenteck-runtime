"""Exact-case selection for the isolated unittest launcher."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from xenteck.project_tests import LABEL, ProjectTests, _BOOTSTRAP, _CASE_BOOTSTRAP
from xenteck.workspace import Workspace

_IMAGE = "python@sha256:" + "2" * 64
_PATHS = ("src/value.py", "tests/test_calc.py", "tests/test_unrelated.py")
_PASS = "test_calc.CalculatorTest.test_fast"
_FAIL = "test_calc.CalculatorTest.test_regression"


class TargetedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = Workspace(self.root)
        self.put(_PATHS[0], "VALUE = 4\n")
        self.put(_PATHS[1], """import unittest
from src.value import VALUE

def load_tests(loader, standard_tests, pattern):
    raise RuntimeError('DISCOVERY_MUST_NOT_RUN')

class CalculatorTest(unittest.TestCase):
    def test_fast(self):
        self.assertEqual(VALUE, 4)

    def test_regression(self):
        self.assertEqual(VALUE, 9)
""")
        self.put(_PATHS[2], "raise RuntimeError('UNRELATED_MODULE_IMPORTED')\n")

    def put(self, path, contents):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents)

    def runner(self, cases=(), *, docker="/usr/bin/false", image=_IMAGE):
        return ProjectTests(docker, "/var/run/docker.sock", image, 20, cases=cases)

    def snapshot(self, cases=(), paths=_PATHS):
        return asyncio.run(self.runner(cases).snapshot(self.workspace, paths))

    def test_input_validation_rejects_nonliteral_duplicate_and_unselected_cases(self):
        for cases in (("-k",), ("test_calc.CalculatorTest.run",), ("src.value.X.test_f",),
                      (_PASS, _PASS), ("test_calc/CalculatorTest.test_fast",),
                      tuple(f"test_calc.X.test_{i}" for i in range(17))):
            with self.subTest(cases=cases), self.assertRaisesRegex(ValueError, "distinct cases"):
                self.runner(cases)
        with self.assertRaisesRegex(ValueError, "include the exact"):
            self.snapshot(("test_missing.A.test_fast",))
        with self.assertRaisesRegex(ValueError, "include the exact"):
            self.snapshot((_PASS,), (_PATHS[2],))

    def test_pins_preserve_legacy_discovery_and_bind_canonical_case_names(self):
        legacy, old, _ = self.snapshot()
        baseline_runner = sha256((LABEL + _BOOTSTRAP).encode()).hexdigest()
        self.assertEqual(legacy["runner"], baseline_runner)
        self.assertNotIn("cases", legacy)
        focused, pin, _ = self.snapshot((_FAIL, _PASS))
        self.assertEqual(self.snapshot((_PASS, _FAIL))[1], pin)
        self.assertEqual(focused["cases"], [_PASS, _FAIL])
        self.assertNotEqual(focused["runner"], legacy["runner"])
        self.assertNotEqual(old, pin)
        self.assertNotEqual(self.snapshot((_PASS,))[1], self.snapshot((_FAIL,))[1])
        self.assertEqual(focused["files"], legacy["files"])

    def test_fixed_command_keeps_cases_as_separate_operands_not_code_or_flags(self):
        target = self.runner((_FAIL, _PASS))
        command = target.create_command("xenteck-" + "a" * 32, self.root)
        self.assertEqual(command[-5:], ["-u", "-c", _CASE_BOOTSTRAP, _PASS, _FAIL])
        self.assertNotIn(_PASS, _CASE_BOOTSTRAP)
        self.assertIn("--network=none", command)
        self.assertIn("--read-only", command)
        self.assertIn("--security-opt=no-new-privileges", command)
        compile(_CASE_BOOTSTRAP, "<trusted bootstrap>", "exec")

    def test_refuses_a_changed_case_before_backend_io(self):
        _, old, _ = self.snapshot((_PASS,))
        selected = self.runner((_FAIL,))
        with self.assertRaisesRegex(AttributeError, "immutable"):
            selected._cases = (_PASS,)
        with patch.object(ProjectTests, "_run_approved", new_callable=AsyncMock) as launch:
            with self.assertRaisesRegex(ValueError, "preview again"):
                asyncio.run(selected.run_tests(self.workspace, _PATHS, old))
            launch.assert_not_awaited()

    def cli(self, cases, *options, image=_IMAGE):
        args = [sys.executable, "-B", "-m", "xenteck.project_tests", "--workspace", str(self.root),
                "--image", image, *options]
        for case in cases:
            args.extend(("--case", case))
        return subprocess.run([*args, *_PATHS], capture_output=True, text=True, timeout=35)

    def test_real_preview_returns_exact_cases_without_importing_selected_files(self):
        result = self.cli((_PASS,), "--docker", "/no/dockerd")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertNotIn("UNRELATED_MODULE_IMPORTED", result.stdout)
        data = json.loads(result.stdout)
        self.assertEqual(data["manifest"]["cases"], [_PASS])
        self.assertEqual(data["snapshot"], self.snapshot((_PASS,))[1])
        refused = self.cli((_FAIL,), "--docker", "/no/dockerd", "--approve", data["snapshot"])
        self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
        self.assertIn("does not match", refused.stderr)

    @unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires preloaded Docker fixture")
    def test_native_docker_runs_exact_cases_refuses_missing_and_preserves_receipts(self):
        image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]
        receipt = self.root.parent / (self.root.name + "-private-receipt")
        self.addCleanup(shutil.rmtree, receipt, True)
        receipt.mkdir(mode=0o700)

        def approved(cases):
            preview = self.cli(cases, image=image)
            self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
            return json.loads(preview.stdout)["snapshot"]

        good_pin = approved((_PASS,))
        good = self.cli((_PASS,), "--approve", good_pin, "--receipt-dir", str(receipt / "pass"), image=image)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        out = json.loads(good.stdout)["output"]
        self.assertIn("test_fast", out)
        self.assertIn("Ran 1 test", out)
        for unintended in ("test_regression", "DISCOVERY_MUST_NOT_RUN", "UNRELATED_MODULE_IMPORTED"):
            self.assertNotIn(unintended, out)
        stale = self.cli((_FAIL,), "--approve", good_pin, image=image)
        self.assertEqual(stale.returncode, 2, stale.stdout + stale.stderr)
        self.assertIn("does not match", stale.stderr)
        bad = self.cli((_FAIL,), "--approve", approved((_FAIL,)), image=image)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("4 != 9", json.loads(bad.stdout)["output"])
        missing = (_PASS, "test_calc.CalculatorTest.test_missing")
        absent = self.cli(missing, "--approve", approved(missing), "--receipt-dir", str(receipt / "missing"),
                          image=image)
        self.assertEqual(absent.returncode, 2, absent.stdout + absent.stderr)
        out = json.loads(absent.stdout)["output"]
        self.assertIn("no selected methods ran", out)
        self.assertNotIn("Ran 1 test", out)
        states = []
        for name in ("pass", "missing"):
            status = subprocess.run([sys.executable, "-m", "xenteck.project_tests", "status", str(receipt / name)],
                                    text=True, capture_output=True, timeout=8)
            self.assertEqual(status.returncode, 0, status.stderr)
            states.append(json.loads(status.stdout)["state"])
        self.assertEqual(states, ["passed", "no_tests"])
        runner = self.runner(docker=shutil.which("docker"), image=image)
        self.assertEqual(subprocess.check_output(runner.base() + [
            "ps", "--all", "--quiet", "--filter", f"label={LABEL}"], timeout=5).splitlines(), [])
        print("Real Docker ran exact pinned Python test cases without discovery or unselected imports")

    @unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires preloaded Docker fixture")
    def test_native_focus_recipe_reopens_and_only_runs_its_pinned_case(self):
        image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]
        with TemporaryDirectory() as folder:
            parent = Path(folder)
            recipe, receipt = parent / "focused.json", parent / "receipt"

            def invoke(*args):
                return subprocess.run(
                    [sys.executable, "-B", "-m", "xenteck.project_tests", "recipe", *map(str, args)],
                    capture_output=True, text=True, timeout=35)

            saved = invoke("create", recipe, "--workspace", self.root, "--image", image, "--case", _PASS, *_PATHS)
            self.assertEqual(saved.returncode, 0, saved.stdout + saved.stderr)
            preview = invoke("preview", recipe)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            approved = json.loads(preview.stdout)
            self.assertEqual(approved["manifest"]["cases"], [_PASS])
            run = invoke("run", recipe, "--approve", approved["snapshot"], "--receipt-dir", receipt)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            output = json.loads(run.stdout)["output"]
            self.assertIn("test_fast", output)
            self.assertIn("Ran 1 test", output)
            self.assertNotIn("test_regression", output)
            self.assertNotIn("UNRELATED_MODULE_IMPORTED", output)
            self.assertNotIn("DISCOVERY_MUST_NOT_RUN", output)
            match = invoke("compare-receipt", recipe, "--workspace", self.root,
                           "--store", parent, "--receipt", receipt.name)
            self.assertEqual(json.loads(match.stdout), {"receipt_state": "passed", "snapshot_relation": "same_snapshot"})
            record = json.loads(recipe.read_bytes())
            recipe.write_text(json.dumps(record | {"cases": [_FAIL]}))
            later = invoke("compare-receipt", recipe, "--workspace", self.root,
                           "--store", parent, "--receipt", receipt.name)
            self.assertEqual(json.loads(later.stdout)["snapshot_relation"], "different_snapshot")
            expired = invoke("run", recipe, "--approve", approved["snapshot"])
            self.assertEqual(expired.returncode, 2, expired.stdout + expired.stderr)
            self.assertIn("does not match", expired.stderr)
        runner = self.runner(docker=shutil.which("docker"), image=image)
        self.assertEqual(subprocess.check_output(runner.base() + [
            "ps", "--all", "--quiet", "--filter", f"label={LABEL}"], timeout=5).splitlines(), [])
        print("Real Docker reopened a focused recipe and matched its independent receipt without widening discovery")
