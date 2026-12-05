"""Operator CLI coding rehearsal contracts."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck.project_tests import ProjectTests
from xenteck.rehearsal import CASES, _fixture_impact, _test, run_case
from xenteck.workspace import Workspace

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
            sites = complete["impact_sites"]
            self.assertEqual(incomplete["impact_sites"], sites)
            module, dependency = CASES[item["case"]].changed
            self.assertEqual([
                (module, 1, "static_import"), (module, 3, "unresolved_read_candidate"),
                (dependency, 1, "fixture_assignment"),
            ], [(pin["path"], pin["line"], pin["kind"]) for pin in sites])
            baseline = CASES[item["case"]].project()
            for pin in sites:
                self.assertEqual(set(pin), {"path", "line", "kind", "sha256"})
                self.assertEqual(sha256(baseline[pin["path"]].encode()).hexdigest(), pin["sha256"])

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


class RehearsalInputBinding(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(GIT, "requires trusted local Git")
    async def test_changed_impact_site_stops_before_any_test_snapshot(self):
        async def discover_then_change(case, workspace):
            sites = await _fixture_impact(case, workspace)
            await workspace.write(case.changed[0], case.base[0] + "# drift on a different line\n")
            return sites

        runner = AsyncMock(spec=ProjectTests)
        with patch("xenteck.rehearsal._fixture_impact", side_effect=discover_then_change):
            with self.assertRaisesRegex(ValueError, "source changed since discovery"):
                await run_case("pricing", git=GIT, runner=runner)
        runner.snapshot.assert_not_awaited()
        runner.run_tests.assert_not_awaited()

    async def test_changed_candidate_refused_before_isolated_runner_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(folder)
            (workspace.root / "tests").mkdir()
            path = "tests/test_fixture.py"
            original = {path: "import unittest\n"}
            await workspace.write(path, original[path] + "# differs from the reviewed bytes\n")
            # Use real snapshot and run_tests implementations with no daemon calls.
            runner = ProjectTests("/bin/false", "/var/run/docker.sock", "python@sha256:" + "a" * 64, 20)
            with patch.object(runner, "_run_approved", new_callable=AsyncMock) as isolated:
                with self.assertRaisesRegex(ValueError, "differs from the verified fixture snapshot"):
                    await _test(runner, workspace, original)
                isolated.assert_not_awaited()

    async def test_real_runner_rechecks_pin_after_a_post_review_change(self):
        with tempfile.TemporaryDirectory() as folder:
            workspace = Workspace(folder)
            (workspace.root / "tests").mkdir()
            path = "tests/test_fixture.py"
            original = {path: "import unittest\n"}
            await workspace.write(path, original[path])
            runner = ProjectTests("/bin/false", "/var/run/docker.sock", "python@sha256:" + "a" * 64, 20)
            run = runner.run_tests

            async def drift_before_recapture(*args, **kwargs):
                await workspace.write(path, original[path] + "# changed after capture\n")
                return await run(*args, **kwargs)

            with (patch.object(runner, "run_tests", side_effect=drift_before_recapture),
                  patch.object(runner, "_run_approved", new_callable=AsyncMock) as isolated):
                with self.assertRaisesRegex(ValueError, "approval does not match"):
                    await _test(runner, workspace, original)
                isolated.assert_not_awaited()
