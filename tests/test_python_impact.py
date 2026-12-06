from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck import python_impact as impact
from xenteck.python_dependencies import _Layout
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


class PythonImpact(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = Workspace(self.root)
        self.put("src/pkg/__init__.py", "# inert\n")
        self.pin = self.put("src/pkg/base.py", "FROM_TARGET = 1\n")

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode()
        path.write_bytes(data)
        return sha256(data).hexdigest()

    def review(self, *, path="src/pkg/base.py", pin=None, scan="src", depth=3, expect=None):
        return impact.review_impact(self.workspace, path, "src", scan, pin or self.pin, depth, expect=expect)

    def test_reverse_distances_locations_diamonds_and_real_cycles(self):
        self.pin = self.put("src/pkg/base.py", "from . import token\nimport pkg.left\n")
        left = self.put("src/pkg/left.py", "from .base import FROM_TARGET\n")
        self.put("src/pkg/right.py", "import pkg.base as b\n")
        self.put("src/app.py", "import pkg.right, pkg.left\n")
        self.put("src/entry.py", "import app\n")
        result = self.review()
        self.assertEqual([(x["path"], x["distance"]) for x in result["importers"]],
                         [("src/pkg/left.py", 1), ("src/pkg/right.py", 1), ("src/app.py", 2), ("src/entry.py", 3)])
        sites = result["import_sites"]
        self.assertEqual([(x["source"], x["target"]["path"]) for x in sites if x["observed_cycle"]],
                         [("src/pkg/base.py", "src/pkg/left.py"), ("src/pkg/left.py", "src/pkg/base.py")])
        location = next(x for x in sites if x["source"].endswith("/left.py"))
        self.assertEqual((location["line"], location["column_utf8"], location["source_sha256"],
                          location["target"]["sha256"]), (1, 1, left, self.pin))
        small = self.review(depth=1)
        self.assertEqual(small["beyond_depth"], 2)
        self.assertEqual(len(small["importers"]), 2)

    def test_uncertain_members_are_never_promoted_and_returns_scan_scope(self):
        self.put("src/pkg/member_user.py", "from . import base\n")
        self.put("src/pkg/indirect.py", "import pkg.member_user\n")
        self.put("src/outside_scan.py", "import pkg.base\n")
        result = self.review(scan="src/pkg")
        self.assertEqual(result["importers"], [])
        self.assertEqual([(x["source"], x["target"]["path"]) for x in result["possible_from_member_sites"]],
                         [("src/pkg/member_user.py", "src/pkg/base.py")])
        self.assertNotIn("outside_scan", json.dumps(result))
        self.assertEqual(result["scan"], "src/pkg")

    def test_stale_review_and_copied_workspace_refuse_even_when_target_is_unchanged(self):
        self.put("src/pkg/other.py", "# unrelated inert source\n")
        result = self.review()
        review = result["review_sha256"]
        self.assertEqual(self.review(expect=review), result)
        copy = self.root.parent / f"{self.root.name}-copy"
        shutil.copytree(self.root, copy)
        self.addCleanup(shutil.rmtree, copy)
        with self.assertRaisesRegex(ValueError, "changed since inspection"):
            impact.review_impact(Workspace(copy), "src/pkg/base.py", "src", "src", self.pin, 3, expect=review)
        self.put("src/pkg/other.py", "# changed, still unrelated\n")
        with self.assertRaisesRegex(ValueError, "changed since inspection"):
            self.review(expect=review)
        with self.assertRaisesRegex(ValueError, "source changed"):
            self.review(pin="0" * 64)

    def test_refuses_scan_alias_and_target_ambiguity_and_skips_unadmitted_sources(self):
        outside = self.put("outside.py", "import pkg.base\n")
        (self.root / "src/linked.py").symlink_to(self.root / "outside.py")
        (self.root / "src/alias").symlink_to(self.root / "src/pkg")
        os.link(self.root / "outside.py", self.root / "src/hard.py")
        self.put("src/not_package/probe.py", "import pkg.base\n")
        self.put("src/pkg/bad.py", "malformed syntax?\n")
        r = self.review()
        self.assertEqual(r["importers"], [])
        self.assertEqual(r["omitted_or_unresolved"],
                         {"namespace_or_ambiguous_source": 1,
                          "unsupported_source_entries": 2, "unsupported_source_syntax": 1})
        self.assertNotIn(outside, json.dumps(r))
        with self.assertRaises(OSError):
            self.review(scan="src/alias")
        with self.assertRaisesRegex(ValueError, "inside"):
            self.review(scan=".")
        self.put("src/pkg/base/__init__.py", "VALUE = 2\n")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.review()

    def test_inventory_mutation_and_caps_fail_without_partial_output(self):
        self.put("src/pkg/caller.py", "import pkg.base\n")
        with patch.object(impact, "_ENTRY_LIMIT", 1), self.assertRaisesRegex(ValueError, "entry budget"):
            self.review()
        with patch.object(impact, "_FILE_LIMIT", 1), self.assertRaisesRegex(ValueError, "file budget"):
            self.review()
        with patch.object(impact, "_SITE_LIMIT", 0), self.assertRaisesRegex(ValueError, "site budget"):
            self.review()
        original = _Layout.read
        changed = False

        def race(layout, parts):
            nonlocal changed
            if parts[-1] == "caller.py" and not changed:
                changed = True
                self.put("src/pkg/late.py", "import pkg.base\n")
            return original(layout, parts)

        with patch.object(_Layout, "read", race), self.assertRaisesRegex(ValueError, "inventory changed"):
            self.review()
        self.assertTrue(changed)

    def test_real_guarded_cli_identifies_importers_without_code_execution_or_writes(self):
        self.put("src/pkg/consumer.py", "raise RuntimeError('NEVER RUN THIS')\nfrom .base import FROM_TARGET\n")
        self.put("src/pkg/next_step.py", "import pkg.consumer\n")
        guard = """
import os, sys
def offline(event, args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec')) or event in {'os.rename','os.mkdir','os.unlink'}:
        raise RuntimeError(event)
    if event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise RuntimeError(event)
    if event == 'import' and args[0].split('.')[0] == 'pkg':
        raise RuntimeError('project import')
sys.addaudithook(offline)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        cmd = [sys.executable, "-B", "-c", guard, "source", "--workspace", str(self.root),
               "impact-python", "src/pkg/base.py", "--import-root", "src", "--scan", "src", "--sha256", self.pin]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src") + os.pathsep + str(self.root / "src"))
        first = subprocess.run(cmd, text=True, capture_output=True, cwd=ROOT, env=env, timeout=8)
        self.assertEqual((first.returncode, first.stderr), (0, ""))
        report = json.loads(first.stdout)
        self.assertNotIn("NEVER RUN THIS", first.stdout)
        self.assertEqual([(x["path"], x["distance"]) for x in report["importers"]],
                         [("src/pkg/consumer.py", 1), ("src/pkg/next_step.py", 2)])
        same = subprocess.run(cmd + ["--expect", report["review_sha256"]], text=True,
                              capture_output=True, cwd=ROOT, env=env, timeout=8)
        self.assertEqual((same.returncode, same.stdout), (0, first.stdout))
        self.put("src/pkg/consumer.py", "# caller removed\n")
        stale = subprocess.run(cmd + ["--expect", report["review_sha256"]], text=True,
                               capture_output=True, cwd=ROOT, env=env, timeout=8)
        self.assertEqual((stale.returncode, stale.stdout), (2, ""))
        print("Real guarded Python impact CLI traced direct and indirect importers and refused a stale review")
