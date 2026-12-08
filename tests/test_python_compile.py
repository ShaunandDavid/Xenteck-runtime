"""Real compile-only CLI with independent checks that no project code runs."""
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.python_compile import _compile, compile_selected
from xenteck.workspace import Workspace


class PythonCompile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "project"
        self.work.mkdir()
        self.good = self.work / "should-not-run.py"
        self.good.write_text("from pathlib import Path\nPath('executed').write_text('unexpected')\nfinish = 'ready'\n")
        self.bad = self.work / "compile-only.py"
        self.bad.write_text("return 'private fragment'\n")

    def cli(self, *paths):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace",
                               str(self.work), "compile-python", *paths], cwd=self.work,
                              env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"},
                              capture_output=True, text=True, timeout=10)

    def test_real_cli_fails_when_ast_passes_and_does_not_execute_any_source(self):
        ast.parse(self.bad.read_text())  # A return at module scope parses but cannot compile.
        files = (self.good, self.bad)
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in files}
        result = self.cli(*(p.name for p in files))
        self.assertEqual((result.returncode, result.stderr), (1, ""))
        self.assertNotIn("private fragment", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["basis"], "cpython_compile_without_execution")
        self.assertEqual(report["state"], "rejected")
        first, second = report["files"]
        self.assertEqual(first, {"path": self.good.name, "state": "compiled", "diagnostic": None,
                                 "sha256": sha256(before[self.good.name][0]).hexdigest()})
        self.assertEqual(second["state"], "rejected")
        self.assertEqual(second["diagnostic"]["kind"], "SyntaxError")
        self.assertEqual(second["diagnostic"]["line"], 1)
        accepted = self.cli(self.good.name)
        self.assertEqual((accepted.returncode, accepted.stderr), (0, ""))
        self.assertEqual(json.loads(accepted.stdout)["state"], "compiled")
        self.assertEqual({p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.work.iterdir()}, before)
        print("Real CPython compiler distinguished AST-accepted invalid source without importing executing or writing bytecode")

    def test_refuses_ambiguous_protected_linked_and_unreadable_inputs(self):
        outside = self.root / "outside.py"
        outside.write_text("x = 'external'\n")
        (self.work / "linked.py").symlink_to(outside)
        (self.work / "hard.py").hardlink_to(outside)
        giant = self.work / "too-large.py"
        giant.write_bytes(b"#" * 65_537)
        for paths in (("linked.py",), ("hard.py",), ("../outside.py",), (".ssh/private.py",),
                      (self.good.name, self.good.name), ("missing.py",), (giant.name,),
                      ("readme.md",), ("a.py",) * 17):
            with self.subTest(paths=paths):
                result = self.cli(*paths)
                self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_no_project_codec_and_no_raw_source_warning(self):
        other = self.work / "other.py"
        other.write_bytes(b"#!/usr/bin/python\r# coding: private_project_codec\rvalue = 1\r")
        disallowed = self.cli(other.name)
        self.assertEqual((disallowed.returncode, disallowed.stdout), (2, ""))
        self.assertNotIn("private_project_codec", disallowed.stderr)
        other.write_bytes(b"# coding: utf-8\nvalue = '\\q'\n")
        allowed = self.cli(other.name)
        self.assertEqual((allowed.returncode, allowed.stderr), (0, ""))

    def test_replaced_file_after_compile_discards_batch(self):
        def changed(text):
            result = _compile(text)
            replacement = self.work / "replacement"
            replacement.write_text("value = 2")
            replacement.replace(self.good)
            return result

        with patch("xenteck.python_compile._compile", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "changed during inspection"):
                compile_selected(Workspace(self.work), [self.good.name])
