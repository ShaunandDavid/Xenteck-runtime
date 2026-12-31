"""Seat writes report a parse-only check, so a model sees the file it just broke."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.edit_check import check
from xenteck.workspace import Workspace

BROKEN = 'def add(a, b):\n    """Return the sum of a and b."\n    return a + b\n'


class EditCheck(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(check("calc.py", b"def f():\n    return 1\n"), "python parses")
        self.assertEqual(check("calc.py", BROKEN.encode()),
                         "python syntax error at line 2: unterminated triple-quoted string literal (detected at line 3)")
        self.assertRegex(check("a/b.json", b'{"a": 1,}'), r"^json error at line 1, column \d+: ")
        self.assertEqual(check("pyproject.toml", b'[x]\na = 1\n'), "toml parses")
        self.assertTrue(check("pyproject.toml", b"[x\n").startswith("toml error"))
        self.assertIsNone(check("README.md", b"# x"))
        self.assertEqual(check("x.py", b"\xff"), "python could not be parsed (bad bytes)")
        self.assertEqual(check("x.py", b"(" * 5000), "python syntax error at line 1: too many nested parentheses")

    def test_parsing_never_runs_the_file(self):
        with TemporaryDirectory() as directory:
            marker = Path(directory) / "ran"
            check("x.py", f"open({str(marker)!r}, 'w').write('x')\nimport os\n".encode())
            self.assertFalse(marker.exists())

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires POSIX")
    def test_write_and_patch_report_the_check(self):
        with TemporaryDirectory() as directory:
            work = Workspace(Path(directory))
            result = asyncio.run(work.write("calc.py", BROKEN))
            self.assertEqual(result["check"],
                             "python syntax error at line 2: unterminated triple-quoted string literal (detected at line 3)")
            digest = asyncio.run(work.diff("calc.py", BROKEN))["sha256"]
            fixed = asyncio.run(work.patch("calc.py", digest, '."\n', '."""\n'))
            self.assertEqual(fixed["check"], "python parses")
            self.assertNotIn("check", asyncio.run(work.write("notes.txt", "x")))
            # Both seats of 2026-12-31 read a file, went to patch it, and had no hash and no word on where one comes
            # from. The tool and both of its refusals now say.
            said = {spec.name: spec.description for spec in work.specs()}
            self.assertIn("file.diff returns it as sha256", said["file.patch"])
            self.assertIn("which file.patch asks for", said["file.diff"])
            for wrong, words in (("0" * 64, "is not what expected_sha256 says it is, so nothing was changed"),
                                 ("short", "file.diff returns it as sha256; in a terminal, sha256sum gives the same")):
                with self.assertRaisesRegex(ValueError, words):
                    asyncio.run(work.patch("notes.txt", wrong, "x", "y"))
            self.assertEqual((Path(directory) / "notes.txt").read_text(), "x")
            print("A broken Python write was reported to the seat and the patched file parsed")
