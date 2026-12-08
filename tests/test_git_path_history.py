"""Observe literal committed path history with real disposable Git."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

_GIT = shutil.which("git")
_TIMESTAMP = 946684800


@unittest.skipUnless(_GIT, "requires trusted local Git")
class GitPathHistory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "source"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=left", self.work)
        self.path = "src/:(glob)priced*.py"

    def put(self, name, data):
        target = self.work / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def commit(self, label):
        self.git.call(self.work, "add", "--all", "--", ".")
        self.git.call(self.work, "commit", "--quiet", "-m", label)
        return self.git.oid(self.work, "HEAD")

    def cli(self, pin, *, path=None, branch="left", limit=16, workspace=None):
        return subprocess.run([sys.executable, "-B", "-m", "xenteck.repository", "--workspace",
                               str(workspace or self.work), "--git", _GIT, "path-history", branch,
                               "--tip", pin, "--limit", str(limit), "--", self.path if path is None else path],
                              capture_output=True, text=True, timeout=15)

    def report(self, pin, **kwargs):
        result = self.cli(pin, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def state(self):
        return {p.relative_to(self.work): (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes())
                for p in self.work.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_real_git_cli_shows_first_parent_merge_and_no_worktree_or_private_text(self):
        self.put(self.path, b"private original")
        base = self.commit("private original subject")
        self.git.call(self.work, "branch", "side")
        self.put("src/priced-one.py", b"unrelated glob match")
        unrelated = self.commit("unrelated sibling")
        self.git.call(self.work, "switch", "--quiet", "side")
        self.put(self.path, b"private merged content")
        side = self.commit("private side subject")
        self.git.call(self.work, "switch", "--quiet", "left")
        self.git.call(self.work, "merge", "--quiet", "--no-ff", "-m", "private merge subject", "side")
        tip = self.git.oid(self.work, "HEAD")
        self.put(self.path, b"private staged content")
        self.git.call(self.work, "add", "--all", "--", ".")
        self.put(self.path, b"private worktree content")
        before = self.state()
        result = self.cli(tip)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "branch": "left", "tip": tip, "path": self.path, "basis": "first_parent_literal_path",
            "present_at_tip": True, "truncated": False,
            "commits": [{"commit": tip, "committed_at_unix": _TIMESTAMP, "status": "modified"},
                        {"commit": base, "committed_at_unix": _TIMESTAMP, "status": "added"}],
        })
        for value in (unrelated, side, "private", "priced-one", str(self.root), "XenTeck Fixture"):
            self.assertNotIn(value, result.stdout)
        self.assertEqual(self.state(), before)
        self.assertEqual({x.name for x in Repository(Workspace(self.work), _GIT).specs()},
                         {"git.tracked", "git.history", "git.inspect"})
        print("Real Git traced one exact first-parent path without revealing text or changing the checkout")

    def test_deletion_and_no_rename_follow_make_limits_and_absence_explicit(self):
        self.put(self.path, b"content")
        base = self.commit("original")
        self.put(self.path, b"content2")
        later = self.commit("modified")
        moved = "src/moved.py"
        self.put(moved, (self.work / self.path).read_bytes())
        (self.work / self.path).unlink()
        tip = self.commit("rename as literal add/delete")
        selected = self.report(tip, limit=2)
        self.assertFalse(selected["present_at_tip"])
        self.assertTrue(selected["truncated"])
        self.assertEqual([(r["commit"], r["status"]) for r in selected["commits"]],
                         [(tip, "deleted"), (later, "modified")])
        self.assertEqual(self.report(tip)["commits"][-1]["commit"], base)
        moved_result = self.report(tip, path=moved)
        self.assertTrue(moved_result["present_at_tip"])
        self.assertEqual([(r["commit"], r["status"]) for r in moved_result["commits"]], [(tip, "added")])
        missing = self.report(tip, path="not-in-history.py")
        self.assertFalse(missing["present_at_tip"])
        self.assertFalse(missing["truncated"])
        self.assertEqual(missing["commits"], [])

    def test_commit_not_a_tip_invalid_path_unsupported_file_and_oversized_limit_are_refused(self):
        self.put(self.path, b"base")
        old = self.commit("base")
        self.put(".env", b"private-token")
        self.put("src/normal.py", b"text")
        (self.work / "alias").symlink_to("src/normal.py")
        tip = self.commit("current")
        for pin, kwargs in ((old, {}), (tip[:12], {}), (tip, {"branch": "missing"}),
                            (tip, {"path": "../outside"}), (tip, {"path": ".env"}),
                            (tip, {"path": "alias"}), (tip, {"path": "src"}),
                            (tip, {"limit": 0}), (tip, {"limit": 17})):
            with self.subTest(pin=pin, kwargs=kwargs):
                result = self.cli(pin, **kwargs)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("private-token", result.stderr)

    def test_real_shallow_checkout_is_refused_without_partial_results(self):
        self.put(self.path, b"first")
        self.commit("base")
        self.put(self.path, b"new")
        tip = self.commit("current")
        shallow = self.root / "shallow-clone"
        self.git.call(self.root, "clone", "--quiet", "--no-local", "--depth=1", self.work, shallow)
        result = self.cli(tip, workspace=shallow)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("non-shallow", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_branch_change_during_git_read_refuses_return_of_whole_report(self):
        self.put(self.path, b"first")
        old = self.commit("initial")
        self.put(self.path, b"second")
        tip = self.commit("tip")
        repo = Repository(Workspace(self.work), _GIT)
        real = repo._git

        async def concurrent(*args, **kwargs):
            result = await real(*args, **kwargs)
            if args[0] == "log":
                self.git.call(self.work, "update-ref", "refs/heads/left", old, tip)
            return result

        with patch.object(repo, "_git", side_effect=concurrent):
            with self.assertRaisesRegex(RepositoryError, "stale or missing"):
                asyncio.run(repo.path_history("left", tip, self.path))

    def test_projection_refuses_extra_or_unmatched_fields(self):
        path = "src/foo"
        row = b"a" * 40 + b" 946684800\0\nM\0src/foo\0"
        for raw in (row[:-1], row + b"A\0", row.replace(b"src/foo", b"src/bar"),
                    row.replace(b"\nM", b"\nR100"), row + row,
                    row.replace(b"946684800", b"999999999999")):
            with self.subTest(raw=raw), self.assertRaises(RepositoryError):
                Repository._path_history_rows(raw, 40, path, 16)

    def test_real_sha256_commit_identifiers(self):
        work = self.root / "sha256"
        try:
            self.git.call(self.root, "init", "--quiet", "--initial-branch=left", "--object-format=sha256", work)
        except ValueError:
            self.skipTest("installed Git lacks SHA-256 object format")
        self.work = work
        self.put(self.path, b"file content")
        tip = self.commit("base")
        self.assertEqual(len(tip), 64)
        report = self.report(tip)
        self.assertEqual(report["commits"], [{"commit": tip, "committed_at_unix": _TIMESTAMP, "status": "added"}])
