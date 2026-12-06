"""Check exact multi-file preflight selection and contained read-only outcomes."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import python_lint as ruff, python_preflight as checks
from xenteck.workspace import Workspace


class PythonPreflight(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "work"
        self.root.mkdir()
        self.one = self.root / "alpha.py"
        self.two = self.root / "beta.py"
        self.one.write_bytes(b"alpha = 1\n")
        self.two.write_bytes(b"beta = 2\n")
        self.files = ["alpha.py", "beta.py"]

    def run_check(self, expected=None, files=None, root=None):
        return asyncio.run(checks.preflight(Workspace(root or self.root), files or self.files, expected))

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source",
                               "--workspace", str(self.root), "preflight-python", *args],
                              capture_output=True, text=True, timeout=75)

    def test_preview_is_order_independent_pins_workspace_and_does_not_use_backend(self):
        with patch.object(ruff, "_endpoint") as endpoint, patch.object(ruff, "_run", new_callable=AsyncMock) as run:
            result = self.run_check(files=self.files[::-1])
            self.assertEqual(result, self.run_check())
            self.assertEqual(result["state"], "preview")
            self.assertEqual([r["path"] for r in result["files"]], self.files)
            self.assertNotIn(str(self.root), json.dumps(result))
            copy = self.base / "copy"
            shutil.copytree(self.root, copy)
            with self.assertRaisesRegex(ValueError, "changed"):
                self.run_check(result["snapshot_sha256"], root=copy)
            with self.assertRaisesRegex(ValueError, "changed"):
                self.run_check(result["snapshot_sha256"], files=self.files[:1])
            self.two.write_bytes(b"beta = 7\n")
            with self.assertRaisesRegex(ValueError, "changed"):
                self.run_check(result["snapshot_sha256"])
            run.assert_not_called()
            endpoint.assert_not_called()

    def test_compilation_rejection_skips_only_that_files_containers(self):
        self.one.write_bytes(b"return 'PRIVATE'\n")
        digest = self.run_check()["snapshot_sha256"]
        with patch.object(ruff, "_endpoint", return_value="a" * 64), patch.object(
                ruff, "_run", new_callable=AsyncMock, side_effect=[(0, b"[]", b""), (0, b"", b"")]) as run:
            report = self.run_check(digest)
        self.assertEqual(report["state"], "findings")
        rejected, checked = report["files"]
        self.assertEqual(rejected["compile"]["state"], "rejected")
        self.assertEqual(rejected["lint"], {"state": "not_checked", "reason": "compile_rejected"})
        self.assertEqual(rejected["format"], rejected["lint"])
        self.assertEqual(checked["format"], {"state": "formatted"})
        self.assertEqual([c.kwargs for c in run.await_args_list], [
            {"mode": "lint", "expected_endpoint": "a" * 64},
            {"mode": "format", "expected_endpoint": "a" * 64},
        ])
        self.assertEqual([c.args[0] for c in run.await_args_list], [self.two.read_bytes()] * 2)
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_backend_failure_reports_incomplete_and_never_retries_later_files(self):
        digest = self.run_check()["snapshot_sha256"]
        with patch.object(ruff, "_endpoint", return_value="a" * 64), patch.object(
                ruff, "_run", new_callable=AsyncMock,
                side_effect=[(0, b"[]", b""), ValueError("PRIVATE backend")]) as run:
            report = self.run_check(digest)
        self.assertEqual(report["state"], "incomplete")
        first, second = report["files"]
        self.assertEqual(first["lint"], {"state": "clean", "diagnostics": [], "truncated": False})
        self.assertEqual(first["format"], {"state": "unavailable"})
        self.assertEqual(second["compile"]["state"], "compiled")
        for mode in ("lint", "format"):
            self.assertEqual(second[mode], {"state": "not_checked", "reason": "backend_unavailable"})
        self.assertEqual(run.await_count, 2)
        self.assertNotIn("PRIVATE", json.dumps(report))

    def test_cross_file_drift_invalidates_the_whole_batch_before_another_call(self):
        digest = self.run_check()["snapshot_sha256"]

        async def drift(data, *, mode, expected_endpoint):
            self.assertEqual((data, mode, expected_endpoint), (b"alpha = 1\n", "lint", "a" * 64))
            self.two.write_bytes(b"beta = 8\n")
            return 0, b"[]", b""

        with patch.object(ruff, "_endpoint", return_value="a" * 64), patch.object(
                ruff, "_run", side_effect=drift) as run:
            with self.assertRaisesRegex(ValueError, "changed"):
                self.run_check(digest)
            self.assertEqual(run.await_count, 1)

    def test_links_duplicate_and_size_bounds_never_reach_backend(self):
        link = self.root / "link.py"
        link.symlink_to(self.one)
        huge = self.root / "huge.py"
        huge.write_bytes(b" " * (ruff._SOURCE + 1))
        with patch.object(ruff, "_endpoint") as endpoint:
            for files in ([self.files[0]] * 2, [self.files[0]] * 5, ["link.py"], ["huge.py"], ["../a.py"]):
                with self.subTest(files=files), self.assertRaises((ValueError, OSError)):
                    self.run_check(files=files)
            endpoint.assert_not_called()

    def test_real_cli_stale_selection_returns_no_result(self):
        preview = self.cli(*self.files)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        digest = json.loads(preview.stdout)["snapshot_sha256"]
        self.two.write_bytes(b"beta = 3\n")
        stale = self.cli(*self.files, "--expect", digest)
        self.assertEqual(stale.returncode, 2)
        self.assertEqual(stale.stdout, "")
        self.assertIn("preview again", stale.stderr)

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_FORMAT_FIXTURE"), "no verified Ruff OCI binary")
    def test_preflight_with_real_pinned_binary_on_generated_input(self):
        binary = Path(os.environ["XENTECK_RUFF_FORMAT_FIXTURE"]).resolve(strict=True)
        self.assertEqual(sha256(binary.read_bytes()).hexdigest(),
                         "025f4fb898089322c4046a46e5309559023063a058939bc101d687ac92ff4cb6")
        self.two.write_bytes(b"import os\nbeta=3\n")
        seen = []

        async def parsed(data, *, mode, expected_endpoint):
            self.assertEqual(expected_endpoint, "a" * 64)
            self.assertIn(data, (b"alpha = 1\n", b"import os\nbeta=3\n"))
            done = subprocess.run([str(binary), *ruff._FIXED[mode]], input=data, cwd=self.root,
                                  env={"PATH": "/usr/bin:/bin"}, capture_output=True, timeout=5)
            seen.append(mode)
            return done.returncode, done.stdout, done.stderr

        pin = self.run_check()["snapshot_sha256"]
        with patch.object(ruff, "_endpoint", return_value="a" * 64), patch.object(ruff, "_run", side_effect=parsed):
            report = self.run_check(pin)
        self.assertEqual(report["state"], "findings")
        self.assertEqual([r["format"]["state"] for r in report["files"]], ["formatted", "would_change"])
        self.assertEqual(report["files"][1]["lint"]["diagnostics"][0]["code"], "F401")
        self.assertEqual(seen, ["lint", "format", "lint", "format"])

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_DOCKER") == "1", "requires pinned Docker Ruff")
    def test_real_docker_preflight_separates_compile_lint_and_format_without_edits(self):
        self.one.write_bytes(b'raise RuntimeError("never execute this checked file")\n' )
        self.two.write_bytes(b"import os\nbeta=3\n")
        invalid = self.root / "broken.py"
        invalid.write_bytes(b"return 5\n")
        paths = self.files + [invalid.name]
        before = {p: (self.root / p).read_bytes() for p in paths}

        def containers():
            return ruff.local_docker("ps", "-a", "--format", "{{.Names}}").splitlines()

        starting_containers = containers()
        preview = self.cli(*reversed(paths))
        self.assertEqual(preview.returncode, 0, preview.stderr)
        pin = json.loads(preview.stdout)["snapshot_sha256"]
        checked = self.cli(*paths, "--expect", pin)
        self.assertEqual(checked.returncode, 1, checked.stderr)
        self.assertEqual(checked.stderr, "")
        report = json.loads(checked.stdout)
        self.assertEqual((report["snapshot_sha256"], report["state"]), (pin, "findings"))
        clean, style, bad = report["files"]
        self.assertEqual(clean["compile"]["state"], "compiled")
        self.assertEqual(clean["lint"]["state"], "clean")
        self.assertEqual(clean["format"]["state"], "formatted")
        self.assertEqual(style["lint"]["diagnostics"], [{"code": "F401", "line": 1, "column": 8}])
        self.assertEqual(style["format"]["state"], "would_change")
        self.assertEqual(bad["compile"]["state"], "rejected")
        self.assertEqual(bad["lint"], {"state": "not_checked", "reason": "compile_rejected"})
        self.assertEqual(bad["format"], bad["lint"])
        self.assertNotIn("never execute", checked.stdout)
        self.assertEqual({p: (self.root / p).read_bytes() for p in paths}, before)
        self.assertEqual(sorted(containers()), sorted(starting_containers))
        print("Real Docker Python preflight checked one multi-file snapshot without editing or running it", flush=True)
