from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.python_dependencies import _Layout, dependencies
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return sha256(data).hexdigest()


class DependencyNavigation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "workspace"
        self.root.mkdir()
        self.workspace = Workspace(self.root)
        self.source = "src/pkg/sub/job.py"
        for name in ("src/pkg/__init__.py", "src/pkg/sub/__init__.py"):
            self.put(name, "raise RuntimeError('PROJECT BODY MUST NEVER RUN')\n")

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = text.encode()
        path.write_bytes(raw)
        return digest(raw)

    def scan(self, text):
        pin = self.put(self.source, text)
        return dependencies(self.workspace, self.source, "src", pin)

    def test_local_literal_and_relative_dependencies_have_exact_digest_anchors(self):
        util = self.put("src/pkg/util.py", "PRIVATE MODULE BODY\n")
        peer = self.put("src/pkg/sub/peer.py", "# neighbor\r\n")
        source = ("import pkg.util as helper\r\nfrom .. import util as up\r\n"
                  "from .peer import handler\r\nfrom . import peer\r\nfrom pkg import *\r\n")
        report = self.scan(source)
        self.assertEqual(report["source_sha256"], digest(source.encode()))
        self.assertEqual(report["resolution"], "static_local_candidates_only")
        rows = report["imports"]
        self.assertEqual([row["line"] for row in rows], [1, 2, 3, 4, 5])
        self.assertEqual([row["column_utf8"] for row in rows], [1] * 5)
        self.assertEqual(rows[0]["alias"], "helper")
        target = {"path": "src/pkg/util.py", "kind": "module", "sha256": util}
        self.assertEqual(rows[0]["candidates"], [target])
        self.assertEqual(rows[1]["from"], "..")
        self.assertEqual(rows[1]["alias"], "up")
        self.assertEqual(rows[1]["candidates"][0]["kind"], "package")
        self.assertEqual(rows[1]["possible_submodule"]["candidates"], [target])
        self.assertEqual(rows[1]["member_resolution"], "not_established")
        self.assertEqual(rows[2]["candidates"], [{"path": "src/pkg/sub/peer.py", "kind": "module", "sha256": peer}])
        self.assertNotIn("possible_submodule", rows[2])
        self.assertEqual(rows[3]["possible_submodule"]["candidates"][0]["sha256"], peer)
        self.assertNotIn("possible_submodule", rows[4])
        self.assertNotIn("PROJECT BODY", repr(report))
        self.assertNotIn("PRIVATE MODULE", repr(report))

    def test_external_missing_namespace_ambiguity_and_dynamic_spelling_do_not_claim_resolution(self):
        self.put("src/pkg/dual.py", "# file")
        self.put("src/pkg/dual/__init__.py", "# package")
        self.put("src/pkg/namespace/item.py", "# no init marker")
        self.put("src/pkg/module.py", "# plain module")
        rows = self.scan(
            "import outside.dep, pkg.missing\nimport pkg.dual, pkg.namespace.item\n"
            "import pkg.module.child\nfrom ... import outside\nimport_module('PRIVATE_DYNAMIC')\n"
            "importlib.import_module('PRIVATE_ARGUMENT')\n"
        )["imports"]
        self.assertEqual([row["state"] for row in rows], [
            "external_or_unresolved", "missing_in_local_package", "ambiguous_layout",
            "unsupported_namespace_layout", "not_a_package", "relative_outside_layout",
            "not_resolved", "not_resolved",
        ])
        self.assertEqual(len(rows[2]["candidates"]), 2)
        self.assertEqual(rows[-1]["kind"], "dynamic_spelling")
        self.assertNotIn("PRIVATE", repr(rows))

    def test_symlinks_hardlinks_excluded_generated_and_explicit_root(self):
        elsewhere = self.root.parent / "else.py"
        elsewhere.write_text("OUTSIDE\n")
        (self.root / "src/pkg/symlink.py").symlink_to(elsewhere)
        os.link(elsewhere, self.root / "src/pkg/hard.py")
        self.put("vendor/pkg/excluded.py", "# not in selected root")
        r = self.scan("import pkg.symlink, pkg.hard, pkg.excluded, pkg.build\n")
        self.assertEqual([item["state"] for item in r["imports"]],
                         ["unsupported_path", "unsupported_path", "missing_in_local_package", "unsupported_spelling"])
        self.assertNotIn(str(elsewhere), repr(r))
        self.assertNotIn("vendor", repr(r))
        for selected in ("../", "src/../src", "src/.hidden", "vendor", "./src"):
            with self.subTest(root=selected), self.assertRaises(ValueError):
                dependencies(self.workspace, self.source, selected, r["source_sha256"])

    def test_rejects_stale_bad_syntax_and_unsupported_source_layout(self):
        pin = self.put(self.source, "import safe\n")
        with self.assertRaisesRegex(ValueError, "source changed"):
            dependencies(self.workspace, self.source, "src", "0" * 64)
        with self.assertRaisesRegex(ValueError, "supported UTF-8"):
            self.scan("BAD_PRIVATE_SYNTAX(\n")
        pin = self.put(self.source, "from . import item\n")
        (self.root / "src/pkg/sub/__init__.py").unlink()
        with self.assertRaisesRegex(ValueError, "package layout"):
            dependencies(self.workspace, self.source, "src", pin)
        pin = self.put("top.py", "from . import invalid\n")
        self.assertEqual(dependencies(self.workspace, "top.py", ".", pin)["imports"][0]["state"],
                         "relative_outside_layout")
        pin = self.put("src/pkg/__init__.py", "from . import sub\n")
        row = dependencies(self.workspace, "src/pkg/__init__.py", "src", pin)["imports"][0]
        self.assertEqual(row["possible_submodule"]["state"], "unsupported_namespace_layout")

    def test_rejects_layout_drift_and_budget_overflow_without_partial_report(self):
        self.put("src/pkg/util.py", "# initial\n")
        pin = self.put(self.source, "import pkg.util\n")
        original = _Layout.candidate

        def change(layout, pieces, kind):
            result = original(layout, pieces, kind)
            if pieces[-1] == "util.py":
                self.put("src/pkg/util.py", "# changed\n")
            return result

        with patch.object(_Layout, "candidate", change):
            with self.assertRaisesRegex(ValueError, "layout changed"):
                dependencies(self.workspace, self.source, "src", pin)
        with self.assertRaisesRegex(ValueError, "row budget"):
            self.scan("import pkg.util\n" * 41)

    def test_actual_forward_cli_never_imports_selected_code_or_uses_network_writes(self):
        pin = self.put(self.source, "raise RuntimeError('must not execute source')\nimport pkg.util\n")
        self.put("src/pkg/util.py", "raise RuntimeError('must not execute dependency')\n")
        guard = """
import os, sys
def offline(event,args):
    if (event.startswith(('socket.', 'subprocess.', 'os.exec'))
            or event in {'os.rename','os.link','os.unlink','os.remove','os.mkdir'}
            or event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
        print('AUDIT REFUSED', file=sys.stderr)
        raise RuntimeError(event)
    if event == 'import' and (args[0] == 'pkg' or args[0].startswith('pkg.')):
        raise RuntimeError('attempted project import')
sys.addaudithook(offline)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        options = [sys.executable, "-B", "-c", guard, "source", "--workspace", str(self.root),
                   "dependencies", self.source, "--import-root", "src", "--sha256"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src") + os.pathsep + str(self.root / "src"))
        result = subprocess.run(options + [pin], capture_output=True, text=True, timeout=8, cwd=ROOT, env=env)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["imports"][0]["line"], 2)
        self.assertNotIn("must not execute", result.stdout)
        result = subprocess.run(options + ["f" * 64], capture_output=True, text=True, timeout=8, cwd=ROOT, env=env)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("source changed", result.stderr)
        print("Real static Python dependency CLI traced exact local candidates without importing, networking or writing")
