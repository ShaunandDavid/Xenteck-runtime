"""Model-free, three-way worktree review on real disposable Git checkouts."""
import asyncio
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

from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

GIT = shutil.which("git")


@unittest.skipUnless(GIT, "requires trusted local Git")
class GitWorktreeFile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "checkout"
        self.git = FixtureGit(GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=work", self.work)
        self.repo = Repository(Workspace(self.work), GIT)

    def put(self, path, data):
        file = self.work / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def stage(self, path):
        self.git.call(self.work, "add", "--", path)

    def commit(self):
        self.git.call(self.work, "add", "--all", "--", ".")
        self.git.call(self.work, "commit", "--quiet", "-m", "fixture")
        return self.git.oid(self.work, "HEAD")

    def inspect(self, tip, path, *, success=True):
        p = subprocess.run([sys.executable, "-B", "-m", "xenteck.repository", "--workspace",
                            str(self.work), "--git", GIT, "worktree-file", "--head", tip, "--", path],
                           capture_output=True, text=True, timeout=15)
        self.assertEqual(p.returncode, 0 if success else 2, p.stderr)
        if not success:
            self.assertEqual(p.stdout, "")
            return p.stderr
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def witness(self):
        return {p.relative_to(self.work).as_posix(): (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes())
                for p in self.work.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_independent_cli_preserves_two_layers_no_other_files(self):
        name = "src/:(glob)literal name.py"
        self.put(name, b"shared\ncommitted")
        self.put("neighbor.txt", b"NOT SELECTED CONTENT")
        tip = self.commit()
        self.put(name, "shared\nstaged café\n".encode())
        self.stage(name)
        working = b"shared\r\nnot staged\r\n"
        self.put(name, working)
        before = self.witness()
        row = self.inspect(tip, name)
        self.assertEqual(row["head_commit"], tip)
        self.assertEqual(row["working_sha256"], sha256(working).hexdigest())
        self.assertFalse(row["authorizes_mutation"])
        self.assertIn("-committed\n\\ No newline at end of file\n+staged café\n", row["staged"]["preview"])
        self.assertIn("-staged café\n+shared\r\n+not staged\r\n", row["unstaged"]["preview"])
        self.assertNotIn("not staged", row["staged"]["preview"])
        self.assertNotIn("NOT SELECTED CONTENT", str(row))
        self.assertEqual(self.witness(), before)
        self.assertNotIn("git.worktree_file", {p.name for p in self.repo.specs()})
        print("Real Git separated staged and unstaged text against one pinned HEAD without changing the checkout",
              flush=True)

    def test_empty_add_intent_to_add_and_deleted_parent_are_distinct(self):
        self.put("sub/old", b"old file\n")
        tip = self.commit()
        self.put("new-empty", b"")
        self.stage("new-empty")
        self.put("intent", b"draft\n")
        self.git.call(self.work, "add", "-N", "--", "intent")
        self.put("untracked", b"not reviewed")
        new = self.inspect(tip, "new-empty")
        self.assertEqual((new["staged"]["status"], new["unstaged"]["status"]), ("added", "unchanged"))
        self.assertFalse(new["index_intent_to_add"])
        intent = self.inspect(tip, "intent")
        self.assertEqual((intent["staged"]["status"], intent["unstaged"]["status"]), ("unchanged", "added"))
        self.assertTrue(intent["index_intent_to_add"])
        self.assertIsNone(intent["index_oid"])
        self.inspect(tip, "untracked", success=False)
        shutil.rmtree(self.work / "sub")
        deleted = self.inspect(tip, "sub/old")
        self.assertEqual((deleted["staged"]["status"], deleted["unstaged"]["status"]), ("unchanged", "deleted"))
        self.assertIsNone(deleted["working_sha256"])
        self.stage("sub/old")
        deleted = self.inspect(tip, "sub/old")
        self.assertEqual((deleted["staged"]["status"], deleted["unstaged"]["status"]), ("deleted", "unchanged"))

    def test_refuses_protected_links_binary_stale_head_and_nonexistent_input(self):
        for name in (".env.test", "link", "hard", "binary", "tracked"):
            self.put(name, b"old\n")
        tip = self.commit()
        outside = self.root / "private"
        outside.write_bytes(b"outside")
        (self.work / "link").unlink()
        (self.work / "link").symlink_to(outside)
        (self.work / "hard").unlink()
        os.link(outside, self.work / "hard")
        self.put("binary", b"nonprinting\0\n")
        for name in (".env.test", "link", "hard", "binary", "absent", "../private"):
            with self.subTest(name=name):
                self.inspect(tip, name, success=False)
        self.put("tracked", b"later\n")
        self.stage("tracked")
        self.git.call(self.work, "commit", "--quiet", "-m", "advanced")
        self.assertIn("Git HEAD changed", self.inspect(tip, "tracked", success=False))
        self.assertEqual(outside.read_bytes(), b"outside")

    def test_late_independent_index_and_worktree_changes_discard_diff(self):
        self.put("item", b"baseline\n")
        tip = self.commit()
        self.put("item", b"initial staged\n")
        self.stage("item")
        original = self.repo._branch_text
        for layer, expected in (("index", "Git index changed"), ("worktree", "worktree file changed")):
            with self.subTest(layer=layer):
                called = False

                async def change(*args, **kwargs):
                    nonlocal called
                    text = await original(*args, **kwargs)
                    if not called:
                        called = True
                        self.put("item", (layer + " advanced\n").encode())
                        if layer == "index":
                            self.stage("item")
                    return text

                with patch.object(self.repo, "_branch_text", side_effect=change), self.assertRaisesRegex(
                        RepositoryError, expected):
                    asyncio.run(self.repo.worktree_file(tip, "item"))

    def test_preview_marks_clipping_and_does_not_split_a_diff_line(self):
        self.put("item", b"x" * 14000 + b"\n")
        tip = self.commit()
        self.put("item", b"new\n")
        row = self.inspect(tip, "item")
        self.assertTrue(row["unstaged"]["truncated"])
        self.assertNotIn("xxxxxxxx", row["unstaged"]["preview"])
        self.assertTrue(row["unstaged"]["preview"].endswith("\n"))

    def test_real_sha256_ids_mode_only_and_conflict_refusal(self):
        alternative = self.root / "sha256"
        try:
            self.git.call(self.root, "init", "--quiet", "--initial-branch=work",
                          "--object-format=sha256", alternative)
        except ValueError:
            self.skipTest("trusted Git does not support SHA-256 repositories")
        self.work = alternative
        item = self.put("mode", b"executable text\n")
        self.put("conflict", b"initial\n")
        base = self.commit()
        self.assertEqual(len(base), 64)
        item.chmod(0o755)
        row = self.inspect(base, "mode")
        self.assertEqual(row["unstaged"], {"status": "mode_changed", "preview": "", "truncated": False})
        item.chmod(0o644)
        self.git.call(self.work, "switch", "--quiet", "-c", "other")
        self.put("conflict", b"other\n")
        self.commit()
        self.git.call(self.work, "switch", "--quiet", "work")
        self.put("conflict", b"ours\n")
        tip = self.commit()
        self.git.call(self.work, "merge", "--no-edit", "other", expect_failure=b"CONFLICT")
        before = self.witness()
        self.assertIn("unmerged", self.inspect(tip, "conflict", success=False))
        self.assertEqual(self.witness(), before)
