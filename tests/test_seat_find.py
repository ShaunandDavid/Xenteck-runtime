"""file.find: glob search over the visible workspace, newest first, never following links."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime
from xenteck.seat_find import MAX_RESULTS, compile_pattern, find
from xenteck.workspace import Workspace


@unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires POSIX")
class SeatFind(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        for path in ("a.py", "src/app.py", "src/lib/util.py", "src/lib/test_util.py", "tests/test_app.py",
                     "README.md", "node_modules/pkg/index.py", ".git/hooks/x.py", ".env", "docs/a?.txt"):
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret.py").write_text("x")
        os.symlink(outside, self.work / "linked")
        os.utime(self.work / "src/lib/util.py", (1, 1))

    def paths(self, pattern):
        return find(self.work, pattern)["matches"]

    def test_patterns(self):
        self.assertEqual(sorted(self.paths("*.py")),
                         ["a.py", "src/app.py", "src/lib/test_util.py", "src/lib/util.py", "tests/test_app.py"])
        self.assertEqual(sorted(self.paths("src/**/*.py")), ["src/app.py", "src/lib/test_util.py", "src/lib/util.py"])
        self.assertEqual(sorted(self.paths("**/test_*.py")), ["src/lib/test_util.py", "tests/test_app.py"])
        self.assertEqual(self.paths("src/*.py"), ["src/app.py"])
        self.assertEqual(self.paths("README.[mM]d"), ["README.md"])
        self.assertEqual(self.paths("node_modules/**/*.py"), ["node_modules/pkg/index.py"])
        self.assertEqual(self.paths("docs/a?.txt"), ["docs/a?.txt"])
        self.assertEqual(self.paths("*.py")[-1], "src/lib/util.py")  # oldest last
        print("file.find matched names and paths by glob, newest first")

    def test_never_lists_hidden_names_or_follows_links(self):
        everything = self.paths("**")
        self.assertFalse([p for p in everything if p.startswith((".git", ".env", "linked/"))])
        self.assertNotIn("node_modules/pkg/index.py", everything)
        self.assertEqual(self.paths("linked/*.py"), [])

    def test_bad_patterns_and_bounds(self):
        for bad in ("", "/etc/*", "../*", "a/../b", "a\\b", "[abc", None, "x" * 300):
            with self.subTest(bad), self.assertRaises(ValueError):
                compile_pattern(bad)
        many = self.work / "many"
        many.mkdir()
        for n in range(MAX_RESULTS + 5):
            (many / f"f{n}.log").write_text("")
        result = find(self.work, "*.log")
        self.assertEqual((len(result["matches"]), result["count"], result["truncated"]),
                         (MAX_RESULTS, MAX_RESULTS + 5, True))

    def test_offered_to_every_workspace_runtime(self):
        _, engine = build_runtime(self.root / "rt.sqlite", Workspace(self.work))
        spec = engine.broker.specs["file.find"]
        self.assertEqual((spec.scope, spec.risk), ("files:read", "allow"))
        self.assertEqual(sorted(asyncio.run(spec.handler(pattern="tests/*.py"))["matches"]), ["tests/test_app.py"])
