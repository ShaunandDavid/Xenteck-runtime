"""Exercise the operator import navigation path without importing target code."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PythonImporters(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.parent = Path(folder.name)
        self.root = self.parent / "project"
        self.root.mkdir()
        self.src = self.root / "src"
        self.src.mkdir()

    def cli(self, *args, okay=True):
        run = subprocess.run(
            [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root), *args],
            capture_output=True, timeout=8,
        )
        self.assertEqual(run.returncode, 0 if okay else 2, run.stderr.decode())
        if okay:
            return json.loads(run.stdout)
        self.assertEqual(run.stdout, b"")
        return run.stderr

    def test_cites_exact_imports_with_aliases_and_ignores_unrelated_spellings(self):
        code = """# import acme.billing
if False:
    import acme.billing as bill, acme.other
from acme.billing import invoice as issue
from acme import (
    billing as legacy,
)
from .acme import billing
from .acme.billing import invoice
from acme.billing.compat import alias
import acme.billings
import acme.billing.compat
from acme import *
alias = "import acme.billing"
__import__("acme.billing")
raise RuntimeError("this file must never execute")
"""
        (self.src / "orders.py").write_text(code)
        (self.src / "stub.pyi").write_text("import acme.billing\n")
        out = self.cli("importers", "acme.billing", "--directory", "src")
        self.assertEqual(out["analysis"], "unresolved_absolute_imports")
        self.assertFalse(out["skipped_unparseable"])
        self.assertFalse(out["truncated"])
        items = out["candidates"]
        self.assertEqual([(m["path"], m["line"], m["kind"], m.get("alias")) for m in items], [
            ("src/orders.py", 3, "import", "bill"),
            ("src/orders.py", 4, "from_module", None),
            ("src/orders.py", 6, "from_parent_member_candidate", "legacy"),
            ("src/stub.pyi", 1, "import", None),
        ])
        self.assertEqual([m["byte_column"] for m in items], [12, 1, 5, 8])
        self.assertEqual(items[0]["sha256"], sha256(code.encode()).hexdigest())
        self.assertNotIn("RuntimeError", str(out))

    def test_separate_line_open_rejects_changed_snapshot(self):
        p = self.src / "a.py"
        p.write_text("import os, services as svc\n")
        result, = self.cli("importers", "services")["candidates"]
        args = ("line", result["path"], str(result["line"]), "--sha256", result["sha256"])
        self.assertEqual(self.cli(*args)["text"], "import os, services as svc")
        p.write_text("import services\n")
        self.assertIn(b"source changed", self.cli(*args, okay=False))

    def test_hidden_escaping_linked_and_unreadable_files_do_not_inject_candidates(self):
        path = self.parent / "outside.py"
        path.write_text("import acme.billing\n")
        (self.src / "outside.py").symlink_to(path)
        (self.src / "outside").symlink_to(self.parent, target_is_directory=True)
        os.link(path, self.src / "hard.py")
        (self.src / ".hidden.py").write_text(path.read_text())
        (self.src / "broken.py").write_text("import (\n")
        (self.src / "oversized.py").write_text("x" * 70_000)
        (self.src / "invalid.py").write_bytes(b"\xff")
        out = self.cli("importers", "acme.billing")
        self.assertTrue(out["skipped_unparseable"])
        self.assertEqual(out["candidates"], [])
        for directory in ("..", str(self.parent), "src/outside"):
            self.cli("importers", "acme.billing", "--directory", directory, okay=False)
        for term in ("acme.*", ".acme", "acme..billing", "if", "acme for", "a" * 121):
            self.cli("importers", term, okay=False)

    def test_file_and_output_caps_do_not_imply_complete_search(self):
        for i in range(70):
            (self.src / f"no_{i:02}.py").write_text("import unrelated\n")
        (self.src / "zz_match.py").write_text("import acme.billing\n")
        filtered = self.cli("importers", "acme.billing", "--directory", "src")
        self.assertTrue(filtered["truncated"])
        self.assertEqual(filtered["candidates"], [])
        (self.src / "aa_match.py").write_text("import acme.billing\n" * 80)
        clipped = self.cli("importers", "acme.billing", "--directory", "src")
        self.assertTrue(clipped["truncated"])
        self.assertGreater(len(clipped["candidates"]), 0)
        self.assertLess(len(clipped["candidates"]), 80)
        self.assertLessEqual(len(json.dumps(clipped)), 1800)
