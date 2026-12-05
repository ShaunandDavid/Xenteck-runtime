"""Compare exact local pins against generated commit graphs."""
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
class GitBranchComparison(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", self.work)
        self.base = self.commit("Baseline")
        self.git.call(self.work, "branch", "alias", self.base)

    def commit(self, value):
        (self.work / "sample.txt").write_text(value + "\n")
        return self.git.commit(self.work, ("sample.txt",), "Private fixture message: " + value)

    def snapshot(self, root=None):
        root = root or self.work
        return {path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in root.rglob("*") if path.is_file()}

    def cli(self, left, right, left_tip, right_tip, work=None):
        return subprocess.run([sys.executable, "-m", "xenteck.repository", "--workspace",
                               str(work or self.work), "--git", _GIT, "compare-branches",
                               left, right, "--left-tip", left_tip, "--right-tip", right_tip],
                              capture_output=True, text=True, timeout=15)

    def comparison(self, left, right, left_tip, right_tip, relation, lc, rc):
        before = self.snapshot()
        result = self.cli(left, right, left_tip, right_tip)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "left": {"name": left, "commit": left_tip, "unique_commits": lc},
            "right": {"name": right, "commit": right_tip, "unique_commits": rc},
            "relation": relation,
        })
        self.assertNotIn("Private fixture", result.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_equal_linear_and_divergent_local_pins_without_writes(self):
        self.comparison("fixture", "alias", self.base, self.base, "same_tip", 0, 0)
        self.git.call(self.work, "switch", "--quiet", "-c", "review/left")
        left = self.commit("Left")
        self.comparison("fixture", "review/left", self.base, left, "left_ancestor", 0, 1)
        self.comparison("review/left", "fixture", left, self.base, "right_ancestor", 1, 0)
        self.git.call(self.work, "switch", "--quiet", "-c", "review/right", self.base)
        first_right = self.commit("Right one")
        right = self.commit("Right two")
        self.git.call(self.work, "pack-refs", "--all", "--prune")
        self.git.call(self.work, "tag", "not-a-local-branch", first_right)
        (self.work / "sample.txt").write_text("Unstaged bytes are still private\n")
        self.comparison("review/left", "review/right", left, right, "neither_is_ancestor", 1, 2)
        tree = self.git.oid(self.work, "fixture^{tree}")
        separate = self.git.call(self.work, "commit-tree", tree, "-m", "Independent fixture root")
        unrelated = separate.strip().decode("ascii")
        self.git.call(self.work, "update-ref", "refs/heads/independent", unrelated)
        self.comparison("fixture", "independent", self.base, unrelated, "neither_is_ancestor", 1, 1)
        self.assertEqual({s.name for s in Repository(Workspace(self.work), _GIT).specs()},
                         {"git.tracked", "git.history", "git.inspect"})
        print("Real Git compared exact local branch pins without changing checkout state")

    def test_rejects_stale_remote_only_and_invalid_pins(self):
        self.git.call(self.work, "update-ref", "refs/remotes/fake/remote-only", self.base)
        self.git.call(self.work, "switch", "--quiet", "alias")
        newest = self.commit("New tip")
        before = self.snapshot()
        for selected, pin, error in (
            ("alias", self.base, "stale or missing"),
            ("remote-only", self.base, "stale or missing"),
            ("alias", newest[:12], "unexpected Git object ID"),
            ("alias", newest + "^", "unexpected Git object ID"),
            ("alias@{1}", newest, "branch name is not supported"),
        ):
            with self.subTest(selected=selected, error=error):
                result = self.cli("fixture", selected, self.base, pin)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn(error, result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_second_tip_check_refuses_drift_after_a_real_walk(self):
        self.git.call(self.work, "switch", "--quiet", "alias")
        tip = self.commit("Moved later")
        self.git.call(self.work, "switch", "--quiet", "fixture")
        repo = Repository(Workspace(self.work), _GIT)
        capture = repo._git

        async def read_then_move(*args, **kwargs):
            data = await capture(*args, **kwargs)
            if args[0] == "rev-list":
                # This mutation is performed by the independent fixture, not the command.
                self.git.call(self.work, "update-ref", "refs/heads/alias", self.base, tip)
            return data

        before = self.snapshot()
        with patch.object(repo, "_git", side_effect=read_then_move):
            with self.assertRaisesRegex(RepositoryError, "stale or missing"):
                asyncio.run(repo.compare_branches("fixture", "alias", self.base, tip))
        after = self.snapshot()
        for name in set(before) | set(after):
            if name not in {".git/refs/heads/alias", ".git/logs/refs/heads/alias"}:
                self.assertEqual(before[name], after[name], name)

    def test_walk_overflow_is_refused_but_exact_limit_is_allowed(self):
        self.git.call(self.work, "switch", "--quiet", "alias")
        self.commit("One")
        tip = self.commit("Two")
        repo = Repository(Workspace(self.work), _GIT)
        with patch("xenteck.repository._COMPARE_LIMIT", 2):
            before = self.snapshot()
            self.assertEqual(asyncio.run(repo.compare_branches("fixture", "alias", self.base, tip))
                             ["right"]["unique_commits"], 2)
            self.assertEqual(self.snapshot(), before)
            tip = self.commit("Three")
            before = self.snapshot()
            with self.assertRaisesRegex(RepositoryError, "commit limit exceeded"):
                asyncio.run(repo.compare_branches("fixture", "alias", self.base, tip))
            self.assertEqual(self.snapshot(), before)

    def test_real_shallow_clone_is_refused(self):
        new = self.commit("Newer")
        shallow = self.root / "shallow"
        self.git.call(self.root, "clone", "--quiet", "--depth=1", "--no-local",
                      self.work.as_uri(), shallow)
        self.assertTrue((shallow / ".git/shallow").is_file())
        before = self.snapshot(shallow)
        result = self.cli("fixture", "fixture", new, new, work=shallow)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("requires a non-shallow local checkout", result.stderr)
        self.assertEqual(self.snapshot(shallow), before)


class GitComparisonProjection(unittest.TestCase):
    def test_malformed_ambiguous_or_incomplete_records_fail_closed(self):
        left, right = "a" * 40, "b" * 40
        row_l, row_r = ("<"+left+"\n").encode(), (">"+right+"\n").encode()
        parser = Repository._comparison_rows
        self.assertEqual(parser(row_l + row_r, 40, left, right), (1, 1))
        for raw in (b"", row_l[:-1], row_l + row_l, row_r.replace(b">", b"<"),
                    row_l.replace(b"a", b"0"), row_r + b"warning: unexpected\n",
                    row_l + b">" + b"c" * 41 + b"\n"):
            with self.subTest(raw=raw), self.assertRaises(RepositoryError):
                parser(raw, 40, left, right)
        with self.assertRaises(RepositoryError):
            parser(row_l, 40, left, left)
