"""Offline operator comparison against real saved recipe and receipt formats."""
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import execution_receipt
from xenteck.execution_receipt import ExecutionReceipt
from xenteck.project_tests import main
from xenteck.test_recipe import preview_bound_recipe
from xenteck.workspace import Workspace


class RecipeReceiptComparison(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = self.root / "private-runs"
        self.store.mkdir(mode=0o700)
        work = self.root / "work"
        (work / "tests").mkdir(parents=True)
        self.workspace = Workspace(work)
        self.source = work / "tests/test_math.py"
        self.source.write_text("raise RuntimeError('private source marker')\n")
        self.recipe = self.root / "private-test-recipe.json"
        code, _, _ = self.call(
            "create", self.recipe, "--workspace", work, "--image",
            "python@sha256:" + "b" * 64, "--", "tests/test_math.py")
        self.assertEqual(code, 0)
        preview = asyncio.run(preview_bound_recipe(self.recipe, self.workspace, self.workspace.identity()))
        self.run_receipt = ExecutionReceipt(self.store / "earlier-run", self.workspace, preview["snapshot"])
        self.run_receipt.bind("9" * 64, "8" * 64)
        self.run_receipt.observe("private output marker")

    @staticmethod
    def call(*args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main(["recipe", *map(str, args)])
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def flags(self, workspace=None, name="earlier-run", store=None):
        return ("compare-receipt", self.recipe, "--workspace", workspace or self.workspace.root,
                "--store", store or self.store, "--receipt", name)

    def assert_comparison(self, state, relation, **options):
        with patch("asyncio.create_subprocess_exec", side_effect=AssertionError("must not spawn")), \
                patch("subprocess.Popen", side_effect=AssertionError("must not spawn")), \
                patch("socket.create_connection", side_effect=AssertionError("must stay offline")):
            code, stdout, stderr = self.call(*self.flags(**options))
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), {"receipt_state": state, "snapshot_relation": relation})

    def test_reopened_match_and_edit_report_only_metadata_without_writes(self):
        self.run_receipt.finish("passed")

        def witness():
            return {str(p.relative_to(self.root)): (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ino)
                    for p in self.root.rglob("*") if p.is_file()}

        before = witness()
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", "recipe",
                                 *map(str, self.flags())], text=True, capture_output=True, timeout=8)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), {"receipt_state": "passed", "snapshot_relation": "same_snapshot"})
        self.assert_comparison("passed", "same_snapshot")
        self.assertEqual(witness(), before)
        self.source.write_text("pass\n")
        before = witness()
        self.assert_comparison("passed", "different_snapshot")
        self.assertEqual(witness(), before)
        print("Offline recipe comparison matched saved test evidence without executing or changing either input",
              flush=True)

    def test_incomplete_missing_and_corrupt_are_distinct(self):
        self.assert_comparison("incomplete", "same_snapshot")
        self.assert_comparison("missing", "unknown", name="not-present")
        self.run_receipt.finish("failed")
        self.assert_comparison("failed", "same_snapshot")
        (self.run_receipt.directory / "result.json").write_text('{"private":"a"}')
        self.assert_comparison("corrupt", "unknown")
        (self.store / "linked").symlink_to(self.run_receipt.directory, target_is_directory=True)
        self.assert_comparison("corrupt", "unknown", name="linked")
        (self.run_receipt.directory / "start.json").unlink()
        self.assert_comparison("corrupt", "unknown")

    def test_refuses_foreign_workspace_traversal_and_workspace_store(self):
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        in_project = self.workspace.root / "private-runs"
        in_project.mkdir(mode=0o700)
        for options in ({"workspace": unrelated}, {"name": "../earlier-run"}, {"store": in_project}):
            with patch.object(Workspace, "read", side_effect=AssertionError("unexpected file read")):
                code, stdout, stderr = self.call(*self.flags(**options))
            self.assertEqual((code, stdout), (2, ""))
            self.assertNotIn(str(self.root), stderr)

    def test_changed_receipt_cannot_return_a_verified_snapshot(self):
        self.run_receipt.finish("passed")
        read = execution_receipt._read

        def changed(directory, entry, **kwargs):
            result = read(directory, entry, **kwargs)
            if entry == "result.json":
                start = self.run_receipt.directory / "start.json"
                start.write_bytes(start.read_bytes() + b" ")
            return result

        with patch.object(execution_receipt, "_read", side_effect=changed):
            self.assert_comparison("corrupt", "unknown")

    def test_replaced_store_is_rejected_after_recipe_preview(self):
        read = Workspace.read

        async def moved(workspace, path):
            self.store.rename(self.root / "original-store")
            self.store.mkdir(mode=0o700)
            return await read(workspace, path)

        with patch.object(Workspace, "read", new=moved):
            code, stdout, stderr = self.call(*self.flags())
        self.assertEqual((code, stdout), (2, ""))
        self.assertNotIn(str(self.root), stderr)
