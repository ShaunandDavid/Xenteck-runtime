"""Real Git committed-content snapshot and private no-replace staging."""
import asyncio
from hashlib import sha256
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
from xenteck.git_snapshot import snapshot_files, _rename_no_replace
from xenteck.repository import Repository
from xenteck.workspace import Workspace

GIT = shutil.which("git")


@unittest.skipUnless(GIT, "requires trusted local Git")
class GitSnapshot(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "source"
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.out = self.private / "candidate"
        self.git = FixtureGit(GIT, self.root)
        self.init(self.work)
        self.expected = b"from src.quote import run\r\n# COMMITTED_CONTENT"
        file = self.put("tests/test_example.py", self.expected)
        file.chmod(0o755)
        self.put("src/quote.py", b"def run():\n    return 42\n")
        self.put("src/excluded.py", b"DO NOT READ THE EXCLUDED FILE\n")
        self.head = self.commit()

    def init(self, target, object_format="sha1"):
        self.git.call(self.root, "init", "--quiet", "--initial-branch=fixture",
                      "--object-format=" + object_format, target)

    def put(self, path, data):
        file = self.work / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        return file

    def commit(self):
        self.git.call(self.work, "add", "--all", "--", ".")
        self.git.call(self.work, "commit", "--quiet", "-m", "fixture")
        return self.git.oid(self.work, "HEAD")

    def cli(self, *extra, paths=("tests/test_example.py", "src/quote.py"), head=None, root=None):
        argv = [sys.executable, "-B", "-m", "xenteck.repository", "--workspace", str(root or self.work),
                "--git", GIT, "snapshot-files", "--head", head or self.head, *map(str, extra), "--", *paths]
        return subprocess.run(argv, capture_output=True, text=True, timeout=15)

    def result(self, observed):
        self.assertEqual((observed.returncode, observed.stderr), (0, ""))
        for private in ("COMMITTED_CONTENT", "STAGED_ONLY", "UNSTAGED_ONLY", str(self.root)):
            self.assertNotIn(private, observed.stdout)
        return json.loads(observed.stdout)

    def test_independent_real_git_cli_stages_pinned_committed_bytes_from_dirty_checkout(self):
        self.put("tests/test_example.py", b"STAGED_ONLY\n")
        self.git.call(self.work, "add", "--", "tests/test_example.py")
        self.put("tests/test_example.py", b"UNSTAGED_ONLY\n")
        index = (self.work / ".git/index").read_bytes()
        preview = self.result(self.cli())
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(list(self.private.iterdir()), [])
        self.assertEqual(preview, self.result(self.cli(paths=("src/quote.py", "tests/test_example.py"))))
        assembled = self.result(self.cli("--output", self.out, "--expect", preview["review_sha256"]))
        self.assertEqual(assembled, preview | {"status": "staged"})
        self.assertEqual(json.loads((self.out / "snapshot.json").read_bytes()),
                         {key: value for key, value in preview.items() if key != "status"})
        target = self.out / "workspace/tests/test_example.py"
        self.assertEqual(target.read_bytes(), self.expected)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(assembled["files"][1]["git_mode"], "100755")
        self.assertEqual(assembled["files"][1]["sha256"], sha256(self.expected).hexdigest())
        self.assertFalse((self.out / "workspace/src/excluded.py").exists())
        self.assertFalse((self.out / "workspace/.git").exists())
        self.assertEqual((self.work / "tests/test_example.py").read_bytes(), b"UNSTAGED_ONLY\n")
        self.assertEqual((self.work / ".git/index").read_bytes(), index)
        self.assertEqual(self.git.oid(self.work, "HEAD"), self.head)
        print("Real Git staged exact committed text for isolated testing without reading staged or unstaged edits")

    def test_standalone_git_contains_only_reviewed_files_and_can_commit_independently(self):
        self.git.call(self.work, "remote", "add", "origin", (self.root / "unused-remote").as_uri())
        hook = self.work / ".git/hooks/post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho unexpected > hook-ran\n")
        hook.chmod(0o700)
        self.put("src/quote.py", b"STAGED_ONLY\n")
        self.git.call(self.work, "add", "--", "src/quote.py")
        self.put("src/quote.py", b"UNSTAGED_ONLY\n")
        source_index = (self.work / ".git/index").read_bytes()
        source_repo_config = (self.work / ".git/config").read_bytes()

        plain = self.result(self.cli())
        preview = self.result(self.cli("--with-git"))
        self.assertEqual(preview["destination_kind"], "standalone-git")
        self.assertEqual(preview["object_format"], "sha1")
        self.assertNotEqual(plain["review_sha256"], preview["review_sha256"])
        for flags, pin in (((), preview["review_sha256"]), (("--with-git",), plain["review_sha256"])):
            rejected = self.cli(*flags, "--output", self.out, "--expect", pin)
            self.assertEqual((rejected.returncode, rejected.stdout), (2, ""))
        self.assertEqual(list(self.private.iterdir()), [])

        result = self.result(self.cli("--with-git", "--output", self.out, "--expect", preview["review_sha256"]))
        target = self.out / "workspace"
        commit = result["local_git"]["commit"]
        self.assertEqual(self.git.call(target, "branch", "--show-current"), b"xenteck-review\n")
        self.assertEqual(self.git.call(target, "rev-list", "--parents", "HEAD"), (commit + "\n").encode())
        self.assertEqual(result["local_git"]["tree"], self.git.oid(target, "HEAD^{tree}"))
        self.assertEqual(self.git.call(target, "status", "--porcelain"), b"")
        self.assertEqual(self.git.call(target, "remote"), b"")
        self.assertFalse((target / ".git/hooks/post-checkout").exists())
        self.assertFalse((target / ".git/objects/info/alternates").exists())
        self.assertFalse((target / "hook-ran").exists())
        self.assertFalse((target / "snapshot.json").exists())
        self.assertEqual(self.git.call(target, "ls-files"), b"src/quote.py\ntests/test_example.py\n")
        self.assertEqual(self.git.call(target, "show", "HEAD:tests/test_example.py"), self.expected)
        self.assertNotIn(b"100755", self.git.call(target, "ls-tree", "-r", "HEAD"))
        self.assertEqual(stat.S_IMODE((target / "tests/test_example.py").stat().st_mode), 0o600)
        self.assertFalse((target / "src/excluded.py").exists())
        self.assertNotEqual(
            subprocess.run([GIT, "-C", target, "cat-file", "-e", self.head],
                           capture_output=True, timeout=3).returncode, 0)
        metadata = json.loads((self.out / "snapshot.json").read_bytes())
        self.assertEqual(metadata, {k: v for k, v in result.items() if k != "status"})
        (target / "src/quote.py").write_bytes(b"def run():\n    return 43\n")
        local = self.git.commit(target, ["src/quote.py"], "Local-only change")
        self.assertNotEqual(local, commit)
        self.assertEqual(self.git.oid(target, "HEAD^"), commit)
        self.assertEqual((self.work / "src/quote.py").read_bytes(), b"UNSTAGED_ONLY\n")
        self.assertEqual((self.work / ".git/index").read_bytes(), source_index)
        self.assertEqual((self.work / ".git/config").read_bytes(), source_repo_config)
        self.assertEqual(self.git.oid(self.work, "HEAD"), self.head)
        self.assertFalse((self.work / "hook-ran").exists())
        print("Real Git made an independent local commit from an exact disposable workspace without touching its source")

    def test_linked_worktree_reopens_after_atomic_publication_and_commits_separately(self):
        self.git.call(self.work, "remote", "add", "origin", (self.root / "unused-remote").as_uri())
        self.put("src/quote.py", b"STAGED_ONLY\n")
        self.git.call(self.work, "add", "--", "src/quote.py")
        self.put("src/quote.py", b"UNSTAGED_ONLY\n")
        originals = {p: p.read_bytes() for p in (
            self.work / ".git/index", self.work / ".git/config", self.work / "src/quote.py",
        )}
        standalone = self.result(self.cli("--with-git"))
        preview = self.result(self.cli("--with-worktree"))
        self.assertEqual(preview["destination_kind"], "linked-git-worktree")
        self.assertNotEqual(preview["review_sha256"], standalone["review_sha256"])
        bad = self.cli("--with-worktree", "--output", self.out, "--expect", standalone["review_sha256"])
        self.assertEqual((bad.returncode, bad.stdout), (2, ""))
        self.assertEqual(list(self.private.iterdir()), [])
        result = self.result(self.cli("--with-worktree", "--output", self.out, "--expect", preview["review_sha256"]))
        primary, candidate = self.out / "workspace", self.out / "candidate"
        commit = result["local_git"]["commit"]
        self.assertEqual(result["local_worktree"], {
            "path": "candidate", "branch": "xenteck-candidate", "commit": commit,
            "tree": result["local_git"]["tree"], "common_scope": "new_snapshot_only",
        })
        self.assertEqual((candidate / ".git").read_text(), "gitdir: ../workspace/.git/worktrees/candidate\n")
        listing = self.git.call(primary, "worktree", "list", "--porcelain")
        self.assertIn(("worktree " + str(candidate) + "\n").encode(), listing)
        self.assertIn(b"branch refs/heads/xenteck-candidate\n", listing)
        self.assertEqual(self.git.call(candidate, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(),
                         os.fsencode(primary / ".git"))
        self.assertEqual(self.git.call(candidate, "ls-files"), b"src/quote.py\ntests/test_example.py\n")
        self.assertEqual((candidate / "tests/test_example.py").read_bytes(), self.expected)
        self.assertEqual(stat.S_IMODE((candidate / "tests/test_example.py").stat().st_mode), 0o600)
        self.assertFalse((candidate / "src/excluded.py").exists())
        self.assertEqual(self.git.call(candidate, "remote"), b"")
        (candidate / "src/quote.py").write_bytes(b"def run():\n    return 43\n")
        local = self.git.commit(candidate, ["src/quote.py"], "Candidate-only change")
        self.assertNotEqual(local, commit)
        self.assertEqual(self.git.oid(candidate, "HEAD^"), commit)
        self.assertEqual(self.git.oid(primary, "HEAD"), commit)
        self.assertEqual(self.git.call(primary, "status", "--porcelain"), b"")
        self.assertEqual(self.git.oid(self.work, "HEAD"), self.head)
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})
        self.assertFalse((self.work / ".git/worktrees").exists())
        print("Real Git reopened the atomically published relative worktree and committed only in the disposable candidate")

    def test_linked_worktree_failure_before_publication_preserves_source_and_empty_parent(self):
        repo = Repository(Workspace(self.work), GIT)
        paths = ["src/quote.py"]
        pins = asyncio.run(snapshot_files(repo, self.head, paths, with_worktree=True))
        before = (self.work / ".git/index").read_bytes()
        with patch("xenteck.git_snapshot._verify_worktree", side_effect=ValueError("link refused")):
            with self.assertRaisesRegex(ValueError, "link refused"):
                asyncio.run(snapshot_files(repo, self.head, paths, with_worktree=True, output=self.out,
                                           expect=pins["review_sha256"]))
        self.assertEqual(list(self.private.iterdir()), [])
        self.assertEqual((self.work / ".git/index").read_bytes(), before)
        self.assertFalse((self.work / ".git/worktrees").exists())
        conflict = self.cli("--with-git", "--with-worktree")
        self.assertEqual((conflict.returncode, conflict.stdout), (2, ""))

    def test_failed_worktree_readback_keeps_published_candidate_for_inspection(self):
        from xenteck.git_snapshot import _verify_worktree
        repo = Repository(Workspace(self.work), GIT)
        paths = ["src/quote.py"]
        pins = asyncio.run(snapshot_files(repo, self.head, paths, with_worktree=True))
        calls = 0

        def verify(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("post-publication refusal")
            return _verify_worktree(*args)

        with patch("xenteck.git_snapshot._verify_worktree", side_effect=verify):
            with self.assertRaisesRegex(ValueError, "inspect it before retrying"):
                asyncio.run(snapshot_files(repo, self.head, paths, with_worktree=True, output=self.out,
                                           expect=pins["review_sha256"]))
        self.assertTrue((self.out / "candidate/.git").is_file())
        self.assertEqual(list(self.private.iterdir()), [self.out])
        self.assertEqual(self.git.oid(self.work, "HEAD"), self.head)

    def test_failed_seed_is_removed_without_publication(self):
        repo = Repository(Workspace(self.work), GIT)
        paths = ["src/quote.py"]
        preview = asyncio.run(snapshot_files(repo, self.head, paths, with_git=True))
        with patch("xenteck.git_snapshot._seed_git", side_effect=ValueError("seed refused")):
            with self.assertRaisesRegex(ValueError, "seed refused"):
                asyncio.run(snapshot_files(repo, self.head, paths, with_git=True, output=self.out,
                                           expect=preview["review_sha256"]))
        self.assertEqual(list(self.private.iterdir()), [])

    def test_copied_checkout_stale_head_and_wrong_review_are_refused(self):
        preview = self.result(self.cli())
        clone = self.root / "copy"
        shutil.copytree(self.work, clone)
        for wrong, source in (("1" * 64, None), (preview["review_sha256"], clone)):
            rejected = self.cli("--output", self.out, "--expect", wrong, root=source)
            self.assertEqual((rejected.returncode, rejected.stdout), (2, ""))
        self.put("src/quote.py", b"new HEAD\n")
        self.commit()
        stale = self.cli("--output", self.out, "--expect", preview["review_sha256"])
        self.assertEqual((stale.returncode, stale.stdout), (2, ""))
        self.assertEqual(list(self.private.iterdir()), [])

    def test_protected_link_nontext_and_case_aliases_are_not_staged(self):
        self.put("private.key", b"synthetic protected material\n")
        self.put("raw.bin", b"opaque\0bytes")
        self.put("SRC/alternate.py", b"case alias\n")
        (self.work / "alias.py").symlink_to("src/quote.py")
        self.head = self.commit()
        for paths in (("private.key",), ("raw.bin",), ("alias.py",), ("src",), ("missing.py",),
                      ("src/quote.py", "SRC/alternate.py"), ("src/quote.py", "src/quote.py")):
            with self.subTest(paths=paths):
                result = self.cli(paths=paths)
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                self.assertNotIn("synthetic protected material", result.stderr)
        self.assertEqual(list(self.private.iterdir()), [])

    def test_refuses_existing_linked_or_in_checkout_output_and_concurrent_destination(self):
        preview = self.result(self.cli())
        pin = preview["review_sha256"]
        self.out.symlink_to(self.private / "not-created")
        for path in (self.out, self.work / "not-created"):
            failed = self.cli("--output", path, "--expect", pin)
            self.assertEqual((failed.returncode, failed.stdout), (2, ""))
        self.assertTrue(self.out.is_symlink())
        self.out.unlink()
        repo = Repository(Workspace(self.work), GIT)

        def collide(old_fd, old, new_fd, new):
            os.mkdir(new, mode=0o700, dir_fd=new_fd)
            return _rename_no_replace(old_fd, old, new_fd, new)

        with patch("xenteck.git_snapshot._rename_no_replace", side_effect=collide):
            with self.assertRaisesRegex(ValueError, "destination appeared"):
                asyncio.run(snapshot_files(repo, self.head, ["tests/test_example.py", "src/quote.py"],
                                           output=self.out, expect=pin))
        self.assertEqual(list(self.private.iterdir()), [self.out])
        self.assertEqual(list(self.out.iterdir()), [])

    def test_sha256_object_format_and_exact_git_operations(self):
        self.work = self.root / "sha256-repo"
        self.init(self.work, "sha256")
        self.put("a.py", b"print('synthetic')\n")
        self.head = self.commit()
        repo = Repository(Workspace(self.work), GIT)
        run = repo._git
        calls = []

        async def record(*args, **kwargs):
            calls.append(args[0])
            return await run(*args, **kwargs)

        with patch.object(repo, "_git", side_effect=record):
            review = asyncio.run(snapshot_files(repo, self.head, ["a.py"]))
        self.assertEqual(set(calls), {"rev-parse", "ls-tree", "cat-file"})
        self.assertEqual(len(review["files"][0]["git_oid"]), 64)
        preview = self.result(self.cli("--with-git", paths=("a.py",)))
        result = self.result(self.cli("--with-git", "--output", self.out, "--expect",
                                      preview["review_sha256"], paths=("a.py",)))
        self.assertEqual(len(result["local_git"]["commit"]), 64)

    @unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires a preloaded fixture Docker image")
    def test_real_docker_runs_only_approved_committed_candidate_then_detects_regression(self):
        from xenteck.project_tests import LABEL, ProjectTests

        paths = ("src/quote.py", "tests/test_example.py")
        self.put("tests/test_example.py",
                 b"import unittest\nfrom src.quote import run\n\n"
                 b"class TestQuote(unittest.TestCase):\n    def test_committed(self):\n        self.assertEqual(run(), 42)\n")
        self.head = self.commit()
        self.put("src/quote.py", b"def run(): return 1\n")
        self.git.call(self.work, "add", "--", "src/quote.py")
        self.put("src/quote.py", b"def run(): return 2\n")
        index = (self.work / ".git/index").read_bytes()
        review = self.result(self.cli(paths=paths))
        self.result(self.cli("--output", self.out, "--expect", review["review_sha256"], paths=paths))
        workspace = self.out / "workspace"
        image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]
        cli = [sys.executable, "-B", "-m", "xenteck.project_tests",
               "--workspace", str(workspace), "--image", image, "--timeout", "20"]

        def invocation(*args):
            return subprocess.run([*cli, *args, *paths], capture_output=True, text=True, timeout=35)

        def pin():
            result = invocation()
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["snapshot"]

        accepted = pin()
        good = invocation("--approve", accepted)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertIn("Ran 1 test", json.loads(good.stdout)["output"])
        (workspace / paths[0]).write_text("def run(): return 3\n")
        stale = invocation("--approve", accepted)
        self.assertEqual(stale.returncode, 2, stale.stdout + stale.stderr)
        new = pin()
        self.assertNotEqual(new, accepted)
        fails = invocation("--approve", new)
        self.assertEqual(fails.returncode, 1, fails.stdout + fails.stderr)
        self.assertIn("test_committed", json.loads(fails.stdout)["output"])
        self.assertIn("3 != 42", json.loads(fails.stdout)["output"])
        self.assertEqual((self.work / "src/quote.py").read_bytes(), b"def run(): return 2\n")
        self.assertEqual((self.work / ".git/index").read_bytes(), index)
        self.assertEqual(self.git.oid(self.work, "HEAD"), self.head)
        runner = ProjectTests(shutil.which("docker"), "/var/run/docker.sock", image, timeout=20)
        self.assertEqual(subprocess.check_output(runner.base() + [
            "ps", "--all", "--quiet", "--filter", f"label={LABEL}"], timeout=5).splitlines(), [])
        print("Real Docker tested the pinned committed baseline and rejected stale approval after an isolated change")
