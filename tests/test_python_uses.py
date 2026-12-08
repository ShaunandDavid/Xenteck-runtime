"""Operator Python use candidates are confined, bounded, and never resolved or run."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from xenteck.workspace import Workspace


class PythonUses(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def write(self, path, text):
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.work),
                               *args], capture_output=True, text=True, timeout=8)

    async def test_reads_calls_and_ambiguous_candidates_without_execution(self):
        source = '''from no_such_module import calculate as alias
def calculate(): pass
def f(calculate):
    résumé = calculate()
    return calculate
alias()
brand.calculate()
other.calculate
other.calculate = 0
calculate = "ignored"  # calculate()
raise RuntimeError("must never evaluate this file")
'''
        self.write("pkg/a.py", source)
        self.write("again.py", "different.calculate()\n")
        response = self.cli("uses", "calculate")
        self.assertEqual(response.returncode, 0, response.stderr)
        data = json.loads(response.stdout)
        self.assertEqual(data["analysis"], "unresolved_ast_uses")
        self.assertFalse(data["truncated"])
        self.assertEqual([(row["path"], row["line"], row["kind"], row["role"]) for row in data["candidates"]], [
            ("again.py", 1, "attribute", "call"), ("pkg/a.py", 4, "name", "call"),
            ("pkg/a.py", 5, "name", "read"), ("pkg/a.py", 7, "attribute", "call"),
            ("pkg/a.py", 8, "attribute", "read")])
        hit = data["candidates"][1]
        self.assertEqual(hit["expression_byte_column"], len("    résumé = ".encode("utf-8")) + 1)
        self.assertEqual(hit["sha256"], sha256(source.encode()).hexdigest())
        alias = await self.ws.python_uses(".", "alias")
        self.assertEqual([row["line"] for row in alias["candidates"]], [6])
        self.assertNotIn("must never evaluate", response.stdout)
        self.assertFalse(any(spec.name.startswith("python.uses") for spec in self.ws.specs()))

    async def test_open_location_only_while_exact_source_pin_matches(self):
        target = self.write("pkg/a.pyi", "v = calculate()\n")
        result = self.cli("uses", "calculate", "--directory", "pkg")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)["candidates"][0]
        args = ("line", row["path"], str(row["line"]), "--sha256", row["sha256"])
        self.assertEqual(json.loads(self.cli(*args).stdout)["text"], "v = calculate()")
        target.write_text("new = calculate()\n")
        refused = self.cli(*args)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("source changed", refused.stderr)
        self.assertEqual(refused.stdout, "")

    async def test_refuses_hidden_external_and_invalid_selection(self):
        outside = self.root / "external.py"
        outside.write_text("calculate()\n")
        (self.work / "link.py").symlink_to(outside)
        (self.work / "hard.py").hardlink_to(outside)
        (self.work / "outside").symlink_to(self.root, target_is_directory=True)
        for name in (".env.extra/a.py", ".git/a.py", "build/a.py", "vendor/a.py", ".hidden.py", "plain.txt"):
            self.write(name, "calculate()\n")
        self.write("broken.py", "def invalid(")
        self.write("oversized.py", " " * 65_537)
        result = await self.ws.python_uses(".", "calculate")
        self.assertEqual(result["candidates"], [])
        self.assertTrue(result["skipped_unparseable"])
        for bad in ("../", ".git", ".env.extra", "outside", "vendor"):
            response = self.cli("uses", "calculate", "--directory", bad)
            self.assertEqual((response.returncode, response.stdout), (2, ""), bad)
        for name in ("calculate()", "pkg.calculate", "class", "a" * 101):
            self.assertEqual(self.cli("uses", name).returncode, 2)

    async def test_output_and_file_scan_have_independent_caps(self):
        self.write("a.py", "calculate()\n" * 500)
        result = await self.ws.python_uses(".", "calculate")
        self.assertTrue(result["truncated"])
        self.assertGreater(len(result["candidates"]), 0)
        self.assertLessEqual(len(json.dumps(result)), 1800)
        for n in range(70):
            self.write(f"p{n:02}.py", "0\n")
        absent = await self.ws.python_uses(".", "not_here")
        self.assertEqual(absent["candidates"], [])
        self.assertTrue(absent["truncated"])
