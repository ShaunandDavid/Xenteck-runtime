"""Exercise exact paged lexical locations and unavailable or stale source."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.source_matches import matches
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]


class ExactSourceMatches(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.workspace = Workspace(self.root)
        (self.root / "src").mkdir()
        (self.root / "src/a.py").write_bytes("α token token\r\nTOKEN token\n".encode())
        (self.root / "src/b.py").write_text("token")
        (self.root / "src/z.ts").write_text("token token")

    def cli(self, *args, workspace=None):
        return subprocess.run([sys.executable, "-B", "-m", "xenteck.cli", "source", "--workspace",
                               str(workspace or self.root), *map(str, args)], cwd=self.base,
                              env=os.environ | {"PYTHONPATH": str(ROOT / "src")},
                              capture_output=True, text=True, timeout=10)

    def result(self, *args):
        completed = self.cli(*args)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        return json.loads(completed.stdout)

    def test_real_cli_pages_exact_locations_and_opens_selected_pin(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        options = ("matches", "token", "--directory", "src", "--language", "python")
        first = self.result(*options, "--limit", "2")
        page = first["matches"]
        self.assertEqual(first["visible_sites"], 4)
        self.assertEqual(first["next_after"], 2)
        self.assertEqual(first["incomplete_reasons"], [])
        self.assertEqual([(r["path"], r["line"], r["column"]) for r in page],
                         [("src/a.py", 1, 3), ("src/a.py", 1, 9)])
        self.assertEqual(set(page[0]), {"path", "line", "column", "sha256"})
        selection = self.result("line", page[0]["path"], page[0]["line"], "--sha256", page[0]["sha256"])
        self.assertEqual(selection["text"], "α token token")
        later = self.result(*options, "--after", first["next_after"], "--expect", first["snapshot_sha256"])
        self.assertEqual([(r["path"], r["line"], r["column"]) for r in later["matches"]],
                         [("src/a.py", 2, 7), ("src/b.py", 1, 1)])
        self.assertIsNone(later["next_after"])
        self.assertEqual(later["snapshot_sha256"], first["snapshot_sha256"])
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, before)
        (self.root / "src/a.py").write_text("changed after capture")
        stale_page = self.cli(*options, "--after", 2, "--expect", first["snapshot_sha256"])
        stale_line = self.cli("line", page[0]["path"], 1, "--sha256", page[0]["sha256"])
        for stale in (stale_page, stale_line):
            self.assertEqual((stale.returncode, stale.stdout), (2, ""))
        print("Real source CLI paged exact repeated literals across files, reopened one pinned line, and refused stale sites")

    def test_scope_query_language_and_unrelated_files(self):
        options = ("matches", "token", "--directory", "src", "--language", "python")
        exact = self.result(*options)
        pin = exact["snapshot_sha256"]
        (self.root / "src/z.ts").write_text("changed outside Python selection")
        self.assertEqual(self.result(*options, "--expect", pin), exact)
        for args in (("matches", "TOKEN", "--directory", "src", "--language", "python"),
                     ("matches", "token", "--directory", "src", "--language", "typescript"),
                     ("matches", "token", "--language", "python")):
            result = self.cli(*args, "--expect", pin)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
        (self.root / "src/c.py").write_text("unrelated Python text is still part of the observation")
        out = self.cli(*options, "--expect", pin)
        self.assertEqual((out.returncode, out.stdout), (2, ""))

    def test_excludes_links_hidden_generated_and_binary_and_reports_unavailable(self):
        secret = self.base / "outside.py"
        secret.write_text("secret token")
        (self.root / "src/linked.py").symlink_to(secret)
        os.link(secret, self.root / "src/hard.py")
        (self.root / "src/.env").write_text("secret token")
        (self.root / "src/node_modules").mkdir()
        (self.root / "src/node_modules/leak.py").write_text("secret token")
        (self.root / "src/binary.py").write_bytes(b"\x00token")
        (self.root / "src/huge.py").write_bytes(b"token" * 14000)
        result = self.result("matches", "token", "--directory", "src", "--language", "python")
        self.assertEqual(result["unreadable_files"], 2)
        self.assertEqual(result["incomplete_reasons"], ["unavailable_input"])
        self.assertEqual({r["path"] for r in result["matches"]}, {"src/a.py", "src/b.py"})
        source = self.root / "src/limited"
        source.mkdir()
        (source / "alone.py").write_text("token")
        calls = os.open

        def reject(name, *args, **kwargs):
            if name == "limited":
                raise PermissionError
            return calls(name, *args, **kwargs)

        with patch("xenteck.source_discovery.os.open", side_effect=reject):
            partial = matches(self.workspace, "src", "token", language="python")
        self.assertEqual(partial["unavailable_directories"], 1)
        self.assertEqual(partial["incomplete_reasons"], ["unavailable_input"])

    def test_site_and_scan_limits_mark_partial_results_after_final_local_page(self):
        with patch("xenteck.source_matches._MAX_SITES", 3):
            first = matches(self.workspace, "src", "token", language="python", limit=1)
            last = matches(self.workspace, "src", "token", language="python", limit=10,
                           after=first["next_after"], expect=first["snapshot_sha256"])
        self.assertEqual(first["visible_sites"], 3)
        self.assertEqual(first["incomplete_reasons"], ["site_limit"])
        self.assertEqual(last["incomplete_reasons"], first["incomplete_reasons"])
        self.assertIsNone(last["next_after"])
        self.assertEqual(len(last["matches"]), 2)
        with patch("xenteck.source_matches._MAX_FILES", 1):
            limited = matches(self.workspace, "src", "token", language="python")
        self.assertEqual((limited["files_considered"], limited["incomplete_reasons"]), (1, ["file_limit"]))

    def test_validates_paged_input_and_counts_literal_nonoverlapping_sites(self):
        (self.root / "src/a.py").write_text("aaaaa [.] [.]")
        view = matches(self.workspace, "src", "aa", language="python")
        self.assertEqual([r["column"] for r in view["matches"]], [1, 3])
        punctuation = matches(self.workspace, "src", "[.]", language="python")
        self.assertEqual([r["column"] for r in punctuation["matches"]], [7, 11])
        for values in ({"after": 1}, {"expect": "bogus"}, {"after": 9999},
                       {"limit": 21}, {"language": "all"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                matches(self.workspace, "src", "aa", **values)
        for literal in ("", "aa\n", "a" * 129):
            with self.assertRaises(ValueError):
                matches(self.workspace, "src", literal)
