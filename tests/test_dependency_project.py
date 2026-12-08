"""Offline fixture pins and real Docker evidence for a dependency-bound project test."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import dependency_project as project
from xenteck import dependency_rehearsal as runner
from xenteck.wheel_fixture import EXPECTED_SHA256, checked_wheel

IMAGE = "python@sha256:" + "1" * 64


class DependencyProject(unittest.IsolatedAsyncioTestCase):
    def test_generated_fixture_reconciles_exact_metadata_wheel_and_fixed_sources(self):
        data = checked_wheel()
        result = project.preflight(data)
        self.assertEqual(result["manifest_sha256"], project.MANIFEST_SHA256)
        self.assertEqual(result["lock_sha256"], project.LOCK_SHA256)
        self.assertEqual(result["wheel_sha256"], EXPECTED_SHA256)
        self.assertEqual(set(result["source_sha256"]), {"driver", "good", "regression", "test"})
        self.assertNotEqual(result["source_sha256"]["good"], result["source_sha256"]["regression"])
        args = runner._command(runner._PROJECT_CASE, data)
        program = args[-1]
        compile(program, "<fixed isolated bootstrap>", "exec")
        self.assertIn("SOURCES = ", program)
        self.assertIn("PROJECT_OUTCOMES = ", program)
        self.assertNotIn("SOURCES = ", runner._command("good", data)[-1])

    async def test_wheel_manifest_lock_and_source_drift_refuse_before_docker(self):
        for owner, field, replacement in (
            (project, "GOOD", project.GOOD + b"# changed\n"),
            (project, "MANIFEST", project.MANIFEST + "# changed\n"),
            (project, "LOCK_SHA256", "0" * 64),
            (runner, "checked_wheel", lambda: checked_wheel() + b"modified"),
        ):
            with self.subTest(field=field):
                with patch.object(owner, field, replacement), patch.object(runner, "socket_identity") as endpoint:
                    with self.assertRaises(ValueError):
                        await runner.qualify(IMAGE, "/unused/docker", project_test=True)
                    endpoint.assert_not_called()

    async def test_qualifier_selects_only_fixed_case_after_preflight(self):
        docker = AsyncMock(return_value=(0, b"sha256:" + b"2"*64))
        case = AsyncMock(return_value={"tests": {}, "container_removed": True})
        with (patch.object(runner, "_docker", docker), patch.object(runner, "_one", case),
              patch.object(runner, "socket_identity", return_value="exact-endpoint")):
            report = await runner.qualify(IMAGE, "/unused/docker", project_test=True)
        self.assertEqual(case.await_args.args[-2:], (runner._PROJECT_CASE, checked_wheel()))
        self.assertEqual(case.await_count, 1)
        self.assertEqual(report["verified_fixture"]["wheel_sha256"], EXPECTED_SHA256)
        self.assertFalse(report["project_install_enabled"])
        self.assertEqual(report["status"], "offline_dependency_project_fixture")

    def test_cli_refuses_any_workspace_or_test_program(self):
        for option in ("--workspace", "--command", "--package"):
            run = subprocess.run([sys.executable, "-m", "xenteck.cli", "dependency-rehearsal", "--image",
                                  IMAGE, "--fixture-project-test", option, "OUTSIDE"], capture_output=True,
                                 text=True, timeout=8)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn("unrecognized arguments", run.stderr)
            self.assertFalse(run.stdout)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires the real Docker fixture")
class DockerDependencyProject(unittest.TestCase):
    def test_dependency_required_project_passes_and_real_negative_controls_fail(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            caller = root / "untouched"
            caller.write_bytes(b"not mounted")
            src = Path(__file__).resolve().parents[1] / "src"
            run = subprocess.run([sys.executable, "-m", "xenteck.cli", "dependency-rehearsal", "--image",
                                  os.environ["XENTECK_TEST_SANDBOX_IMAGE"], "--fixture-project-test"],
                                 cwd=root, env=os.environ | {"PYTHONPATH": str(src), "PYTHONDONTWRITEBYTECODE": "1"},
                                 capture_output=True, text=True, timeout=45)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertFalse(run.stderr)
            result = json.loads(run.stdout)
            self.assertEqual(result["tests"], {
                "missing": {"exit_code": 2, "outcome": "missing_dependency"},
                "pass": {"exit_code": 0, "outcome": "passed"},
                "regression": {"exit_code": 1, "outcome": "assertion_failed"},
            })
            self.assertTrue(result["container_removed"])
            self.assertFalse(result["project_install_enabled"])
            self.assertEqual(result["verified_fixture"]["lock_sha256"], project.LOCK_SHA256)
            self.assertEqual(set(root.iterdir()), {caller})
            self.assertEqual(caller.read_bytes(), b"not mounted")
        print("Real Docker dependency project observed named missing import, installed-wheel pass, assertion regression, and cleanup")
