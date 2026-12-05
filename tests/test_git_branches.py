"""Observe actual local Git branch tips without changing repository state."""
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
from xenteck.workspace import Workspace

_GIT = shutil.which("git")


@unittest.skipUnless(_GIT, "requires trusted local Git")
class GitBranchView(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.checkout = self.root / "seed"
        self.git = FixtureGit(_GIT, self.root)

    def initialize(self, *flags):
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", *flags, self.checkout)
        self.file = self.checkout / "tracked.txt"
        self.file.write_text("fixture baseline\n")
        return self.git.commit(self.checkout, ("tracked.txt",), "Private fixture commit message")

    def cli(self, env=None):
        return subprocess.run([sys.executable, "-m", "xenteck.repository", "--workspace",
                               str(self.checkout), "--git", _GIT, "branches"],
                              capture_output=True, text=True, env=env, timeout=15)

    def snapshot(self):
        # Independent byte/mtime witness, including refs, packed refs, index,
        # HEAD, reflog and working/untracked files. Access times are immaterial.
        return {path.relative_to(self.checkout).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.checkout.rglob("*") if path.is_file()}

    def test_real_loose_and_packed_branches_and_detached_head_without_changes(self):
        base = self.initialize()
        self.git.call(self.checkout, "switch", "--quiet", "-c", "release/fixture")
        self.file.write_text("second synthetic revision\n")
        newer = self.git.commit(self.checkout, ("tracked.txt",), "Another private fixture commit message")
        self.git.call(self.checkout, "update-ref", "refs/remotes/fake/remote-only", newer)
        self.git.call(self.checkout, "tag", "tag-only", newer)
        self.git.call(self.checkout, "config", "remote.fake.url", "https://fixture.example.invalid/private-marker")
        self.git.call(self.checkout, "pack-refs", "--all", "--prune")
        self.git.call(self.checkout, "branch", "loose", base)
        self.file.write_text("uncommitted working sentinel\n")
        (self.checkout / "untracked.txt").write_text("untracked sentinel")
        expected = [{"name": "fixture", "commit": base}, {"name": "loose", "commit": base},
                    {"name": "release/fixture", "commit": newer}]
        frozen = self.snapshot()
        attached = self.cli(os.environ | {"GIT_DIR": str(self.root / "not-this-checkout"),
                                          "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor",
                                          "GIT_CONFIG_VALUE_0": "ambient-sentinel"})
        self.assertEqual(attached.returncode, 0, attached.stderr)
        self.assertEqual(json.loads(attached.stdout),
                         {"head": {"state": "attached", "branch": "release/fixture", "commit": newer},
                          "branches": expected})
        self.assertEqual(self.snapshot(), frozen)
        for secret in ("remote-only", "tag-only", "private-marker", "commit message",
                       "working sentinel", "untracked sentinel", "ambient-sentinel"):
            self.assertNotIn(secret, attached.stdout)

        self.git.call(self.checkout, "switch", "--quiet", "--detach", newer)
        before = self.snapshot()
        detached = self.cli()
        self.assertEqual(detached.returncode, 0, detached.stderr)
        self.assertEqual(json.loads(detached.stdout),
                         {"head": {"state": "detached", "branch": None, "commit": newer},
                          "branches": expected})
        self.assertEqual(self.snapshot(), before)
        self.assertEqual({s.name for s in Repository(Workspace(self.checkout), _GIT).specs()},
                         {"git.tracked", "git.history", "git.inspect"})
        print("Real Git branch CLI reported attached and detached HEAD without changing the checkout")

    def test_sha256_detached_checkout_with_no_local_branches(self):
        tip = self.initialize("--object-format=sha256")
        self.git.call(self.checkout, "switch", "--quiet", "--detach", tip)
        self.git.call(self.checkout, "branch", "-D", "fixture")
        before = self.snapshot()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(tip), 64)
        self.assertEqual(json.loads(result.stdout), {
            "head": {"state": "detached", "branch": None, "commit": tip}, "branches": [],
        })
        self.assertEqual(self.snapshot(), before)

    def assert_refused(self, expected):
        before = self.snapshot()
        result = self.cli()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(expected, result.stderr)
        self.assertEqual(self.snapshot(), before)
        return result.stderr

    def test_count_limit_fails_without_returning_partial_listing(self):
        self.initialize()
        for i in range(64):
            self.git.call(self.checkout, "branch", f"branch-{i:02d}")
        self.assert_refused("branch count limit")

    def test_untrusted_configuration_and_corrupt_or_symbolic_refs_are_refused(self):
        tip = self.initialize()
        self.git.call(self.checkout, "config", "core.fsmonitor", str(self.root / "private-do-not-launch"))
        error = self.assert_refused("read-only allowlist")
        self.assertNotIn("private-do-not-launch", error)
        self.git.call(self.checkout, "config", "--unset", "core.fsmonitor")
        self.git.call(self.checkout, "update-ref", "refs/remotes/fake/source", tip)
        alias = self.checkout / ".git/refs/heads/private-alias"
        self.git.call(self.checkout, "symbolic-ref", "refs/heads/private-alias", "refs/remotes/fake/source")
        self.assertNotIn("private-alias", self.assert_refused("local branch listing"))
        alias.unlink()
        broken = self.checkout / ".git/refs/heads/private-broken"
        broken.write_text("not an object ID\n")
        self.assertNotIn("private-broken", self.assert_refused("local branch listing"))

    def test_unborn_and_nonlocal_head_are_refused(self):
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture", self.checkout)
        self.assert_refused("could not read")
        (self.checkout / ".git/HEAD").write_text("ref: refs/remotes/fake/private-head\n")
        self.assertNotIn("private-head", self.assert_refused("local branch ref"))


class BranchProjection(unittest.TestCase):
    def test_framing_bad_object_ids_and_nonlocal_or_invisible_names_fail_closed(self):
        oid = b"a" * 40
        row = b"refs/heads/valid\0" + oid + b"\0commit\0\n"
        self.assertEqual(Repository._branch_rows(row, 40), {"valid": "a" * 40})
        for invalid in (
            row[:-1], row + row, row.replace(oid, b"0" * 40), row.replace(oid, b"a" * 64),
            row.replace(b"commit", b"tag"), row.replace(b"heads", b"remotes"),
            row.replace(b"valid", b"bad\xff"), row.replace(b"valid", "bad\u202e".encode()),
            row.replace(b"valid", b"bad//path"), row.replace(b"valid", b"group/suffix.lock"),
            row.replace(b"\0\n", b"\0refs/heads/other\n"), b"warning: ignored ref\n" + row,
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RepositoryError):
                Repository._branch_rows(invalid, 40)
