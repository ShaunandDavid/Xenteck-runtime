"""Operator conflict projection against actual Git index and read-only witnesses."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck.git_rehearsal import FixtureGit
from xenteck.repository import Repository, RepositoryError

_GIT = shutil.which("git")


@unittest.skipUnless(_GIT, "requires trusted local Git")
class GitConflictView(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.seed = self.root / "seed"
        self.git = FixtureGit(_GIT, self.root)
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", self.seed)

    def cli(self, path=None, env=None):
        return subprocess.run([sys.executable, "-m", "xenteck.repository", "--workspace",
                               str(path or self.seed), "conflicts"],
                              capture_output=True, text=True, timeout=10, env=env)

    def write(self, files):
        for name, content in files.items():
            (self.seed / name).write_text(content)

    def test_real_index_stages_and_private_omissions_without_writes(self):
        initial = {"with space.txt": "base\n", ".env": "private base\n", "removed.txt": "base\n"}
        self.write(initial)
        base = self.git.commit(self.seed, initial, "fixture initial")
        self.git.call(self.seed, "switch", "--quiet", "-c", "peer")
        self.write({name: "incoming\n" for name in initial})
        peer = self.git.commit(self.seed, initial, "peer changes")
        self.git.call(self.seed, "switch", "--quiet", "fixture")
        self.write({"with space.txt": "current\n", ".env": "private current\n"})
        self.git.call(self.seed, "rm", "--", "removed.txt")
        ours = self.git.commit(self.seed, ("with space.txt", ".env"), "current changes")
        clean = self.cli()
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertEqual(json.loads(clean.stdout), {"index_state": "no_unmerged_entries", "paths": [],
                                                   "omitted_path_count": 0})
        self.git.call(self.seed, "merge", "--no-commit", "--no-ff", "peer", expect_failure=b"CONFLICT")
        witness = [self.seed / name for name in initial]
        witness += [self.seed / ".git" / name for name in ("index", "HEAD", "MERGE_HEAD", "ORIG_HEAD")]

        def snapshot():
            return [(p.stat().st_mtime_ns, p.read_bytes()) for p in witness], self.git.call(
                self.seed, "for-each-ref", "--format=%(refname) %(objectname)")

        before = snapshot()
        completed = self.cli(env=os.environ | {"GIT_INDEX_FILE": "/not-the-selected-index"})
        after = snapshot()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(before, after)
        evidence = json.loads(completed.stdout)
        self.assertEqual(evidence["index_state"], "unmerged_entries")
        self.assertEqual(evidence["omitted_path_count"], 1)
        self.assertNotIn(".env", completed.stdout)
        self.assertNotIn("private current", completed.stdout)
        items = {entry["path"]: entry["stages"] for entry in evidence["paths"]}
        self.assertEqual(set(items), {"with space.txt", "removed.txt"})
        for path, versions in (
            ("with space.txt", [(1, base), (2, ours), (3, peer)]),
            ("removed.txt", [(1, base), (3, peer)]),
        ):
            self.assertEqual(items[path], [
                {"stage": stage, "mode": "100644", "object_id": self.git.oid(self.seed, f"{rev}:{path}")}
                for stage, rev in versions
            ])
        self.assertFalse((self.seed / ".git/index.lock").exists())

    def test_linked_worktree_is_refused_without_touching_its_index(self):
        self.write({"sample.txt": "seed\n"})
        base = self.git.commit(self.seed, ("sample.txt",), "seed")
        linked = self.root / "linked"
        self.git.call(self.seed, "worktree", "add", "--quiet", "-b", "review", linked, base)
        manifest = linked / ".git"
        index = self.seed / ".git/worktrees/linked/index"
        before = (manifest.read_bytes(), index.read_bytes(), index.stat().st_mtime_ns)
        error = self.cli(linked)
        self.assertEqual(error.returncode, 2)
        self.assertEqual(error.stdout, "")
        self.assertIn("real, local .git directory", error.stderr)
        self.assertEqual(before, (manifest.read_bytes(), index.read_bytes(), index.stat().st_mtime_ns))

    def test_more_than_64_conflicted_paths_fail_without_partial_output(self):
        initial = {f"setting-{i}.txt": "base\n" for i in range(65)}
        self.write(initial)
        self.git.commit(self.seed, initial, "base")
        self.git.call(self.seed, "switch", "--quiet", "-c", "peer")
        self.write(dict.fromkeys(initial, "peer\n"))
        self.git.commit(self.seed, initial, "peer")
        self.git.call(self.seed, "switch", "--quiet", "fixture")
        self.write(dict.fromkeys(initial, "current\n"))
        self.git.commit(self.seed, initial, "current")
        self.git.call(self.seed, "merge", "--no-commit", "--no-ff", "peer", expect_failure=b"CONFLICT")
        before = (self.seed / ".git/index").read_bytes()
        error = self.cli()
        self.assertEqual(error.returncode, 2)
        self.assertEqual(error.stdout, "")
        self.assertIn("path count limit", error.stderr)
        self.assertEqual(before, (self.seed / ".git/index").read_bytes())

    def test_no_conflict_tool_is_registered_for_agents(self):
        from xenteck.workspace import Workspace
        names = {spec.name for spec in Repository(Workspace(self.seed), _GIT).specs()}
        self.assertEqual(names, {"git.tracked", "git.history", "git.inspect"})


class ConflictIndexProjection(unittest.TestCase):
    def test_invalid_records_fail_and_hidden_records_are_not_clean(self):
        oid = b"a" * 40
        record = b"100644 " + oid + b" 1\tpath\0"
        for bad in (record[:-1], record + record, record.replace(b" 1\t", b" 0\t"),
                    record.replace(b"100644", b"000000"), record.replace(oid, b"0" * 40),
                    record.replace(oid, b"a" * 64), record.replace(b"\tpath", b" path")):
            with self.subTest(bad=bad), self.assertRaises(RepositoryError):
                Repository._conflict_index(bad, 40)
        hidden = record.replace(b"path\0", b".ssh/key\0") + record.replace(b"path\0", b"bad\xff\0")
        self.assertEqual(Repository._conflict_index(hidden, 40),
                         {"index_state": "unmerged_entries", "paths": [], "omitted_path_count": 2})
