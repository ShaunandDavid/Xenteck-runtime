"""Exercise a metadata-only Git tree comparison in disposable repositories."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

_GIT = shutil.which("git")


@unittest.skipUnless(_GIT, "requires trusted local Git")
class GitChangedPaths(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", self.work)

    def put(self, name, content):
        file = self.work / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content + "\n")

    def commit(self, message):
        self.git.call(self.work, "add", "--all", "--", ".")
        self.git.call(self.work, "commit", "--quiet", "-m", message)
        return self.git.oid(self.work, "HEAD")

    def switch(self):
        self.git.call(self.work, "switch", "--quiet", "-c", "review/right")

    def snapshot(self):
        witness = {}
        for path in self.work.rglob("*"):
            m = path.lstat()
            if stat.S_ISREG(m.st_mode) or stat.S_ISLNK(m.st_mode):
                payload = os.readlink(path) if stat.S_ISLNK(m.st_mode) else path.read_bytes()
                witness[path.relative_to(self.work).as_posix()] = (m.st_mode, m.st_mtime_ns, payload)
        return witness

    def cli(self, left, right, left_name="fixture", right_name="review/right"):
        return subprocess.run([sys.executable, "-m", "xenteck.repository", "--workspace",
                               str(self.work), "--git", _GIT, "changed-paths",
                               left_name, right_name, "--left-tip", left, "--right-tip", right],
                              capture_output=True, text=True, timeout=15)

    def test_real_tree_statuses_omit_private_paths_and_keep_checkout_unchanged(self):
        for name, content in {
            "modify.txt": "left text sentinel", "deleted.txt": "deleted bytes sentinel",
            "old-name.txt": "fixed moved payload", "type-change.txt": "regular",
            ".env": "private baseline", "mode.txt": "same contents",
        }.items():
            self.put(name, content)
        left = self.commit("Private baseline message")
        self.switch()
        (self.work / "old-name.txt").rename(self.work / "new-name.txt")
        (self.work / "deleted.txt").unlink()
        (self.work / "type-change.txt").unlink()
        (self.work / "type-change.txt").symlink_to(self.root / "must-not-be-followed")
        (self.work / "mode.txt").chmod(0o755)
        self.put("sub/file with spaces.txt", "right text sentinel")
        self.put("modify.txt", "updated")
        self.put(".env", "private changed content")
        self.put("path\nwith-control.txt", "unrepresentable")
        self.put("nonutf-\udcff.txt", "not valid UTF-8")
        right = self.commit("Private right message")
        self.put("modify.txt", "uncommitted worktree sentinel")
        self.put("untracked.txt", "untracked worktree sentinel")
        self.git.call(self.work, "branch", "same-tip", right)
        before = self.snapshot()
        result = self.cli(left, right)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report, {
            "left": {"name": "fixture", "commit": left},
            "right": {"name": "review/right", "commit": right},
            "paths": [
                {"path": "deleted.txt", "status": "deleted"},
                {"path": "mode.txt", "status": "modified"},
                {"path": "modify.txt", "status": "modified"},
                {"path": "new-name.txt", "status": "added"},
                {"path": "old-name.txt", "status": "deleted"},
                {"path": "sub/file with spaces.txt", "status": "added"},
                {"path": "type-change.txt", "status": "type_changed"},
            ],
            "omitted_path_count": 3,
        })
        for withheld in (".env", "nonutf-", "with-control", "sentinel", "message",
                         "must-not-be-followed", "untracked.txt"):
            self.assertNotIn(withheld, result.stdout)
        empty = self.cli(right, right, left_name="same-tip")
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(json.loads(empty.stdout)["paths"], [])
        self.assertEqual(json.loads(empty.stdout)["omitted_path_count"], 0)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual({x.name for x in Repository(Workspace(self.work), _GIT).specs()},
                         {"git.tracked", "git.history", "git.inspect"})
        print("Real Git listed exact changed path statuses without exposing file contents or changing the checkout")

    def test_stale_pins_and_post_read_drift_are_refused(self):
        self.put("sample.txt", "baseline")
        left = self.commit("Base")
        self.switch()
        self.put("sample.txt", "changed")
        right = self.commit("Right")
        before = self.snapshot()
        wrong = self.cli(left, left)
        self.assertEqual(wrong.returncode, 2, wrong.stderr)
        self.assertEqual(wrong.stdout, "")
        self.assertIn("stale or missing", wrong.stderr)
        self.assertEqual(self.snapshot(), before)
        repo = Repository(Workspace(self.work), _GIT)
        capture = repo._git

        async def read_then_move(*args, **kwargs):
            data = await capture(*args, **kwargs)
            if args[0] == "diff-tree":
                # External mutation by the generated fixture, never by the view.
                self.git.call(self.work, "update-ref", "refs/heads/fixture", right, left)
            return data

        with patch.object(repo, "_git", side_effect=read_then_move):
            with self.assertRaisesRegex(RepositoryError, "stale or missing"):
                asyncio.run(repo.changed_paths("fixture", "review/right", left, right))
        after = self.snapshot()
        changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
        self.assertEqual(changed, {".git/refs/heads/fixture", ".git/logs/refs/heads/fixture"})

    def test_cap_counts_omissions_and_refuses_overflow(self):
        self.put("sample.txt", "base")
        left = self.commit("Base")
        self.switch()
        self.put(".env", "protected")
        self.put("sample.txt", "changed")
        exact = self.commit("Two")
        self.put("third.txt", "additional file")
        more = self.commit("Three")
        repo = Repository(Workspace(self.work), _GIT)
        before = self.snapshot()
        with patch("xenteck.repository._CHANGED_PATH_LIMIT", 2):
            with self.assertRaisesRegex(RepositoryError, "count limit exceeded"):
                asyncio.run(repo.changed_paths("fixture", "review/right", left, more))
        self.assertEqual(self.snapshot(), before)
        self.git.call(self.work, "update-ref", "refs/heads/review/right", exact, more)
        before = self.snapshot()
        with patch("xenteck.repository._CHANGED_PATH_LIMIT", 2):
            report = asyncio.run(repo.changed_paths("fixture", "review/right", left, exact))
            self.assertEqual(report["omitted_path_count"], 1)
            self.assertEqual(report["paths"], [{"path": "sample.txt", "status": "modified"}])
        self.assertEqual(self.snapshot(), before)

    def test_corrupt_tree_diagnostic_cannot_escape_as_path_data(self):
        self.put("sample.txt", "base")
        left = self.commit("Base")
        self.switch()
        self.put("sample.txt", "right")
        right = self.commit("Right")
        tree = self.git.oid(self.work, "HEAD^{tree}")
        (self.work / ".git/objects" / tree[:2] / tree[2:]).unlink()
        before = self.snapshot()
        result = self.cli(left, right)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("Git reported a diagnostic", result.stderr)
        self.assertNotIn(tree, result.stderr)
        self.assertEqual(self.snapshot(), before)


class ChangedPathProjection(unittest.TestCase):
    def test_strict_framing_status_and_duplicates(self):
        parser = Repository._changed_path_rows
        self.assertEqual(parser(b""), ([], 0))
        self.assertEqual(parser(b"A\0file\0M\0.env\0T\0bad\xff\0D\0dir/\nodd\0"),
                         ([{"path": "file", "status": "added"}], 3))
        for raw in (b"A\0file", b"A\0", b"M\0\0", b"C100\0old\0new\0",
                    b"?\0p\0", b"A\0p\0D\0p\0", b"A\0.env\0D\0.env\0"):
            with self.subTest(raw=raw), self.assertRaises(RepositoryError):
                parser(raw)
