"""Test saved recipes through the real operator entry point."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

IMAGE = "python@sha256:" + "b" * 64
PATH = "tests/test_math.py"


class TestRecipes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.work = self.root / "work"
        (self.work / "tests").mkdir(parents=True)
        self.source = self.work / PATH
        self.source.write_text("raise RuntimeError('never run this fixture on the host')\n")
        self.recipe = self.root / "approved-tests.json"

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests", *map(str, args)],
                              text=True, capture_output=True, timeout=8)

    def create(self, path=None, files=(PATH,)):
        return self.cli("recipe", "create", path or self.recipe, "--workspace", self.work,
                        "--image", IMAGE, "--", *files)

    def test_preview_matches_direct_cli_and_edit_requires_fresh_approval(self):
        saved = self.create()
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(self.recipe.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(saved.stdout), {"created": True, "file_count": 1})
        preview = self.cli("recipe", "preview", self.recipe)
        direct = self.cli("--workspace", self.work, "--image", IMAGE, PATH)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout), json.loads(direct.stdout))
        old = json.loads(preview.stdout)["snapshot"]
        self.source.write_text("raise RuntimeError('changed fixture')\n")
        receipt = self.root / "receipt"
        result = self.cli("recipe", "run", self.recipe, "--approve", old, "--docker", "/usr/bin/false",
                          "--socket", self.root / "not-a-socket", "--receipt-dir", receipt)
        self.assertEqual(result.returncode, 2)
        self.assertIn("approval does not match", result.stderr)
        self.assertFalse(receipt.exists())
        preview = json.loads(self.cli("recipe", "preview", self.recipe).stdout)
        self.assertNotEqual(old, preview["snapshot"])
        result = self.cli("recipe", "run", self.recipe, "--approve", preview["snapshot"],
                          "--docker", "/usr/bin/false", "--socket", self.root / "not-a-socket",
                          "--receipt-dir", receipt)
        self.assertEqual(result.returncode, 2)
        self.assertIn("socket", result.stderr)
        self.assertEqual(json.loads(self.cli("status", receipt).stdout)["state"], "error")

    def test_rejects_scope_changes_and_unsafe_recipes(self):
        self.assertEqual(self.create(self.work / "recipe.json").returncode, 2)
        self.assertEqual(self.create(files=("../elsewhere.py", PATH)).returncode, 2)
        self.assertEqual(self.create().returncode, 0)
        original = self.recipe.read_bytes()
        self.assertEqual(self.create().returncode, 2)
        self.assertEqual(self.recipe.read_bytes(), original)
        link = self.root / "link.json"
        link.symlink_to(self.recipe.name)
        self.assertEqual(self.cli("recipe", "preview", link).returncode, 2)
        self.recipe.write_text(json.dumps(json.loads(original) | {"command": "not a valid recipe field"}))
        self.assertIn("invalid recipe fields", self.cli("recipe", "preview", self.recipe).stderr)
        self.recipe.write_bytes(original)
        self.work.rename(self.root / "original-work")
        (self.work / "tests").mkdir(parents=True)
        self.source.write_text("pass\n")
        self.assertIn("workspace identity changed", self.cli("recipe", "preview", self.recipe).stderr)
