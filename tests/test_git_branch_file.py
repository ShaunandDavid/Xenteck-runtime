"""Verify a deliberately selected committed text preview using disposable real Git."""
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


@unittest.skipUnless(_GIT, "requires trusted local Git")
class GitBranchFile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "source"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=left", self.work)

    def put(self, name, data):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def commit(self):
        self.git.call(self.work, "add", "--all", "--", ".")
        self.git.call(self.work, "commit", "--quiet", "-m", "fixture")
        return self.git.oid(self.work, "HEAD")

    def split(self):
        left = self.commit()
        self.git.call(self.work, "switch", "--quiet", "-c", "right")
        return left

    def cli(self, left, right, path):
        return subprocess.run([sys.executable, "-m", "xenteck.repository", "--workspace",
                               str(self.work), "--git", _GIT, "branch-file", "left", "right",
                               "--left-tip", left, "--right-tip", right, "--", path],
                              capture_output=True, text=True, timeout=15)

    def report(self, left, right, path):
        result = self.cli(left, right, path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def witness(self):
        return {p.relative_to(self.work).as_posix(): (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes())
                for p in self.work.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_real_cli_reads_only_committed_file_and_preserves_checkout(self):
        filename = "src/:(glob)literal name.py"
        self.put(filename, b"common\nold")
        self.put("neighbor.py", b"other file marker")
        left = self.split()
        self.put(filename, "common\nnew café\n".encode())
        right = self.commit()
        self.put(filename, b"staged marker")
        self.git.call(self.work, "add", "--", filename)
        self.put(filename, b"worktree marker")
        before = self.witness()
        row = self.report(left, right, filename)
        self.assertEqual(row, {"path": filename, "status": "modified", "left_mode": "100644",
                               "right_mode": "100644", "truncated": False,
                               "preview": "--- left\n+++ right\n@@ -1,2 +1,2 @@\n common\n-old\n"
                                          "\\ No newline at end of file\n+new café\n"})
        self.assertEqual(self.witness(), before)
        self.assertEqual({x.name for x in Repository(Workspace(self.work), _GIT).specs()},
                         {"git.tracked", "git.history", "git.inspect"})
        print("Real Git previewed one pinned branch file without reading uncommitted content or changing the checkout",
              flush=True)

    def test_add_delete_mode_only_and_unchanged(self):
        for filename in ("stable", "mode", "gone"):
            self.put(filename, b"hello\n")
        left = self.split()
        (self.work / "mode").chmod(0o755)
        (self.work / "gone").unlink()
        self.put("new", b"new\n")
        self.put("empty", b"")
        right = self.commit()
        for path, status, old, new, marker in (
            ("stable", "unchanged", "100644", "100644", None),
            ("mode", "mode_changed", "100644", "100755", None),
            ("gone", "deleted", "100644", None, "-hello\n"),
            ("new", "added", None, "100644", "+new\n"),
            ("empty", "added", None, "100644", None),
        ):
            row = self.report(left, right, path)
            self.assertEqual((row["status"], row["left_mode"], row["right_mode"]), (status, old, new))
            if marker is None:
                self.assertFalse(row["preview"])
            else:
                self.assertIn(marker, row["preview"])

    def test_non_regular_protected_missing_and_unsafe_text_return_no_partial_output(self):
        self.put(".env", b"private")
        self.put("path", b"original")
        self.put("dir/file", b"child")
        self.put("binary", b"contains a null: \x00")
        self.put("decode", b"invalid: \xff")
        self.put("control", "text with \u202e direction override".encode())
        left = self.split()
        (self.work / "path").unlink()
        (self.work / "path").symlink_to(self.root / "do not follow")
        right = self.commit()
        for path in (".env", "../path", "path", "dir", "binary", "decode", "control", "not-present"):
            result = self.cli(left, right, path)
            self.assertEqual((result.returncode, result.stdout), (2, ""), path)
            self.assertNotIn("do not follow", result.stderr)
            self.assertNotIn("private", result.stderr)

    def test_bounded_preview_truncates_only_before_a_complete_row_and_input_has_caps(self):
        self.put("bounded", b"before\n")
        self.put("too-large", b"a" * 32_769)
        self.put("too-many-lines", b"\n" * 801)
        left = self.split()
        self.put("bounded", b"".join(f"{i}: ".encode() + b"x" * 75 + b"\n" for i in range(300)))
        right = self.commit()
        row = self.report(left, right, "bounded")
        self.assertTrue(row["truncated"])
        self.assertLessEqual(len(row["preview"].encode()), 12_288)
        self.assertTrue(row["preview"].endswith("x" * 75 + "\n"))
        for path in ("too-large", "too-many-lines"):
            result = self.cli(left, right, path)
            self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_real_sha256_object_format(self):
        self.work = self.root / "sha256"
        self.git.call(self.root, "init", "--quiet", "--object-format=sha256", "--initial-branch=left", self.work)
        self.put("sample.txt", b"before\n")
        left = self.split()
        self.put("sample.txt", b"after\n")
        right = self.commit()
        self.assertEqual((len(left), len(right)), (64, 64))
        self.assertIn("+after\n", self.report(left, right, "sample.txt")["preview"])

    def test_pins_rechecked_and_wrong_blob_not_projected(self):
        self.put("a", b"baseline\n")
        left = self.split()
        self.put("a", b"updated\n")
        right = self.commit()
        wrong = self.cli(left, left, "a")
        self.assertEqual((wrong.returncode, wrong.stdout), (2, ""))
        repo = Repository(Workspace(self.work), _GIT)
        call = repo._git

        async def corrupt(*args, **kwargs):
            return b"corrupt replacement" if args[0] == "cat-file" else await call(*args, **kwargs)

        with patch.object(repo, "_git", side_effect=corrupt):
            with self.assertRaisesRegex(RepositoryError, "recorded identity"):
                asyncio.run(repo.branch_file("left", "right", left, right, "a"))

        moved = False

        async def move_after_object_read(*args, **kwargs):
            nonlocal moved
            value = await call(*args, **kwargs)
            if args[0] == "cat-file" and not moved:
                self.git.call(self.work, "update-ref", "refs/heads/right", left, right)
                moved = True
            return value

        with patch.object(repo, "_git", side_effect=move_after_object_read):
            with self.assertRaisesRegex(RepositoryError, "stale or missing"):
                asyncio.run(repo.branch_file("left", "right", left, right, "a"))
