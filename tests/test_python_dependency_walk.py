from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import python_dependencies as nav
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


class DependencyWalk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.workspace = Workspace(self.root)

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode()
        path.write_bytes(data)
        return sha256(data).hexdigest()

    def walk(self, pin, depth=3):
        return nav.dependency_walk(self.workspace, "src/main.py", "src", pin, depth)

    def test_breadth_first_diamond_and_true_cycles_have_pinned_edges(self):
        pin = self.put("src/main.py", "import left, right\n")
        self.put("src/left.py", "import joint\n")
        self.put("src/right.py", "import joint\n")
        joint = self.put("src/joint.py", "import left\n")
        r = self.walk(pin)
        self.assertEqual([(n["path"], n["depth"]) for n in r["nodes"]],
                         [("src/main.py", 0), ("src/left.py", 1), ("src/right.py", 1), ("src/joint.py", 2)])
        self.assertEqual([(e["source"], e["target"]["path"]) for e in r["imports"] if e["observed_cycle"]],
                         [("src/left.py", "src/joint.py"), ("src/joint.py", "src/left.py")])
        self.assertEqual(r["imports"][2]["target"]["sha256"], joint)
        self.assertEqual(r["imports"][2]["line"], 1)
        self.assertEqual(r["frontier"], 0)

    def test_relative_base_but_not_member_candidates_and_ambiguous_or_linked_stops(self):
        pin = self.put("src/main.py", "import pkg.entry, dual, linked, namespace.leaf\n")
        self.put("src/pkg/__init__.py", "# inert package\n")
        self.put("src/pkg/entry.py", "from . import member\n")
        self.put("src/pkg/member.py", "PRIVATE BODY shouldn't be opened\n")
        self.put("src/dual.py", "# file\n")
        self.put("src/dual/__init__.py", "# pkg\n")
        self.put("src/namespace/leaf.py", "# no initializer\n")
        (self.root / "src/linked.py").symlink_to(self.root / "src/pkg/member.py")
        original = nav._Layout.read
        reads = []

        def watch(layout, parts):
            reads.append(parts[-1])
            return original(layout, parts)

        with patch.object(nav._Layout, "read", watch):
            r = self.walk(pin)
        self.assertNotIn("member.py", reads)
        self.assertEqual([n["path"] for n in r["nodes"]], ["src/main.py", "src/pkg/entry.py", "src/pkg/__init__.py"])
        self.assertEqual([e["state"] for e in r["imports"]][1:4],
                         ["ambiguous_layout", "unsupported_path", "unsupported_namespace_layout"])
        self.assertEqual(r["imports"][-1]["member_resolution"], "not_established")
        self.assertNotIn("possible_submodule", r["imports"][-1])

    def test_depth_and_node_frontiers_and_unsupported_syntax_are_distinct(self):
        pin = self.put("src/main.py", "import first, malformed, huge\n")
        self.put("src/first.py", "import another\n")
        self.put("src/malformed.py", "not valid(\n")
        self.put("src/huge.py", "x" * 65537)
        self.put("src/another.py", "import never_expand\n")
        r = self.walk(pin, 1)
        self.assertEqual(r["frontier"], 1)
        self.assertEqual(r["imports"][-1]["disposition"], "depth_frontier")
        self.assertEqual(r["imports"][2]["state"], "unsupported_path")
        self.assertEqual(r["nodes"][-1]["state"], "unsupported_source_syntax")
        for i in range(12):
            self.put(f"src/node{i}.py", "# inert\n")
        pin = self.put("src/main.py", "import " + ", ".join(f"node{i}" for i in range(12)))
        r = self.walk(pin)
        self.assertEqual(len(r["nodes"]), 12)
        self.assertEqual(r["frontier"], 1)
        self.assertEqual(r["imports"][-1]["disposition"], "node_frontier")

    def test_staleness_and_global_caps_refuse_instead_of_claiming_complete_graph(self):
        pin = self.put("src/main.py", "import nextfile\n")
        self.put("src/nextfile.py", "import other\n")
        self.put("src/other.py", "# inert\n")
        for rejected in (0, 4, True):
            with self.assertRaises(ValueError):
                self.walk(pin, rejected)
        with self.assertRaisesRegex(ValueError, "changed since review"):
            self.walk("0" * 64)
        with patch.object(nav, "_WALK_BYTES", 24), self.assertRaisesRegex(ValueError, "aggregate byte"):
            self.walk(pin)
        with patch.object(nav, "_WALK_EDGES", 1), self.assertRaisesRegex(ValueError, "edge budget"):
            self.walk(pin)
        original = nav._cycle_edges

        def swap(edges, nodes):
            self.put("src/nextfile.py", "# changed\n")
            original(edges, nodes)

        with patch.object(nav, "_cycle_edges", swap), self.assertRaisesRegex(ValueError, "changed during inspection"):
            self.walk(pin)

    def test_opened_workspace_identity_refuses_identical_replacement_before_reading(self):
        pin = self.put("src/main.py", "import job\n")
        self.put("src/job.py", "# original\n")
        old = self.root / "previous"
        project = self.root / "project"
        project.mkdir()
        (self.root / "src").rename(project / "src")
        workspace = Workspace(project)
        current = workspace.identity()
        project.rename(old)
        project.mkdir()
        self.put("project/src/main.py", "import job\n")
        self.put("project/src/job.py", "# this replacement must not be opened\n")
        with patch.object(nav._Layout, "read", side_effect=AssertionError("wrong workspace opened")) as reader:
            with self.assertRaisesRegex(ValueError, "workspace changed before inspection"):
                nav.dependency_walk(workspace, "src/main.py", "src", pin, 2, expected_workspace=current)
            reader.assert_not_called()

    def test_actual_guarded_walk_never_imports_project_or_writes(self):
        pin = self.put("src/main.py", "import nextfile\n")
        self.put("src/nextfile.py", "raise RuntimeError('never execute')\nimport third\n")
        self.put("src/third.py", "# inert\n")
        guard = """
import os, sys
def offline(event,args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec')) or event in {'os.rename','os.mkdir','os.unlink'}:
        raise RuntimeError(event)
    if event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise RuntimeError(event)
    if event == 'import' and args[0] in {'main', 'nextfile', 'third'}:
        raise RuntimeError('project import')
sys.addaudithook(offline)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        cmd = [sys.executable, "-B", "-c", guard, "source", "--workspace", str(self.root),
               "dependency-walk", "src/main.py", "--import-root", "src", "--sha256", pin, "--depth", "2"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src") + os.pathsep + str(self.root / "src"))
        r = subprocess.run(cmd, text=True, capture_output=True, cwd=ROOT, env=env, timeout=8)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(len(json.loads(r.stdout)["nodes"]), 3)
        self.assertNotIn("never execute", r.stdout)
        print("Real guarded Python dependency walk traced local imports without executing or writing")
