"""Operator-only offline test recipe input hints from bounded static Python reads."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.project_tests import main
from xenteck.python_dependencies import dependency_walk

_TEST = "tests/test_math.py"
_SELECTED = "project/selected.py"
_MISSING = "project/missing.py"


class RecipeInputReview(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.recipe = self.root / "private-recipe.json"
        self.write(_TEST, "import project.selected\nimport project.missing\n")
        self.write("project/__init__.py", "raise RuntimeError('must never import package')\n")
        self.write(_SELECTED, "raise RuntimeError('must never import selected input')\n")
        self.write(_MISSING, "raise RuntimeError('must never import missing input')\n")
        result = self.call("create", self.recipe, "--workspace", self.work, "--image",
                           "python@sha256:" + "a" * 64, "--", _TEST, _SELECTED)
        self.assertEqual(result[0], 0, result[2])

    def write(self, name, text):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def pin(self, name=_TEST):
        return sha256((self.work / name).read_bytes()).hexdigest()

    def flags(self, *, workspace=None, test=_TEST, import_root=".", depth=2, sha=None, recipe=None):
        return ("review-inputs", recipe or self.recipe, "--workspace", workspace or self.work,
                "--test", test, "--sha256", sha or self.pin(), "--import-root", import_root, "--depth", depth)

    @staticmethod
    def call(*args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = main(["recipe", *map(str, args)])
            except SystemExit as exc:
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def review(self, **kwargs):
        with (patch("asyncio.create_subprocess_exec", side_effect=AssertionError("no subprocess")),
              patch("subprocess.Popen", side_effect=AssertionError("no subprocess")),
              patch("socket.create_connection", side_effect=AssertionError("no networking"))):
            code, stdout, stderr = self.call(*self.flags(**kwargs))
        self.assertEqual((code, stderr), (0, ""))
        return json.loads(stdout)

    def test_real_reopened_cli_lists_only_static_candidate_paths_without_mutating_files(self):
        def witness():
            return {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_ino)
                    for p in self.root.rglob("*") if p.is_file()}

        before = witness()
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", "recipe",
                                 *map(str, self.flags())], capture_output=True, text=True, timeout=8)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        expected = {"basis": "bounded_static_local_candidates_only", "depth_limit": 2, "test_path": _TEST,
                    "frontier_sites": 0, "missing_candidate_paths": [_MISSING],
                    "selected_candidate_paths": [_SELECTED], "uncertain_import_sites": 0,
                    "uninspected_candidates": 0}
        self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(self.review(), expected)
        self.assertEqual(witness(), before)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn(self.pin(), result.stdout)
        print("Offline recipe review found static input hints without running tests or changing the recipe",
              flush=True)

    def test_frontier_dynamic_and_unknown_layout_remain_uncertain(self):
        self.write(_TEST, "import project.selected\nimport never_resolved_name\n"
                          "__import__('must_never_run')\nfrom . import loose_relative\n")
        self.write(_SELECTED, "import project.missing\n")
        self.write(_MISSING, "import project.deeper\n")
        self.write("project/deeper.py", "this is not valid python !!!")
        limited = self.review(depth=1)
        self.assertEqual(limited["frontier_sites"], 1)
        self.assertEqual(limited["missing_candidate_paths"], [])
        self.assertEqual(limited["uncertain_import_sites"], 3)
        deeper = self.review(depth=3)
        self.assertEqual(deeper["missing_candidate_paths"], [_MISSING])
        self.assertEqual(deeper["uninspected_candidates"], 1)

    def test_foreign_workspace_unselected_stale_and_bad_source_are_refused_without_output(self):
        other = self.root / "other"
        other.mkdir()
        self.write("tests/test_elsewhere.py", "pass\n")
        for flags in (
            self.flags(workspace=other), self.flags(test="tests/test_elsewhere.py"),
            self.flags(sha="0" * 64), self.flags(import_root="../other"),
            self.flags(recipe=self.work / "local.json"),
        ):
            code, stdout, stderr = self.call(*flags)
            self.assertEqual((code, stdout), (2, ""), stderr)
            self.assertNotIn(str(self.root), stderr)

    def test_recipe_replacement_during_dependency_walk_discards_review(self):
        def drift(*args, **kwargs):
            result = dependency_walk(*args, **kwargs)
            renamed = self.recipe.with_name("old-recipe.json")
            self.recipe.rename(renamed)
            self.recipe.touch(mode=0o600)
            self.recipe.write_bytes(renamed.read_bytes())
            return result

        with patch("xenteck.python_dependencies.dependency_walk", side_effect=drift):
            code, stdout, _ = self.call(*self.flags())
        self.assertEqual((code, stdout), (2, ""))

    def test_review_does_not_read_recipe_paths_outside_a_selected_graph(self):
        (self.work / _SELECTED).unlink()
        self.write(_TEST, "import project.missing\n")
        row = self.review()
        self.assertEqual(row["missing_candidate_paths"], [_MISSING])
        self.assertEqual(row["selected_candidate_paths"], [])
        self.assertFalse((self.work / _SELECTED).exists())
