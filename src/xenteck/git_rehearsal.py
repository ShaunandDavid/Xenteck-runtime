"""Exercise the reviewed-edit Git workflow against a generated, file-only remote."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .checkout import materialize
from .ledger import Conflict
from .rehearsal import CASES, run_case
from .repository import Repository, RepositoryError
from .workspace import Workspace

_BASE = "refs/heads/fixture"
_REVIEW = "refs/heads/review/pricing"
_TRACKING = "refs/remotes/origin/review/pricing"
_NOTE = "review-note.txt"
_NOTE_TEXT = b"Peer verified the reviewed candidate.\n"
_AHEAD = b"Operator recorded the accepted follow-up.\n"
_DIVERGED = b"Peer made an independent unshared edit.\n"


class FixtureGit:
    """Internal runner for generated repositories and constant arguments only."""

    def __init__(self, executable, root):
        self.executable = executable
        self.env = {
            "PATH": os.defpath, "HOME": str(root), "XDG_CONFIG_HOME": str(root / "unused-config"),
            "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ATTR_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file", "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "XenTeck Fixture", "GIT_COMMITTER_NAME": "XenTeck Fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
        }

    def call(self, repo, *args, expect_failure=None):
        result = subprocess.run(
            [self.executable, "--no-pager", "-c", "core.hooksPath=/dev/null",
             "-c", "init.templateDir=", "-c", "commit.gpgSign=false", "-c", "gc.auto=0",
             "-c", "maintenance.auto=false", "-C", str(repo), *map(str, args)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self.env, timeout=12, check=False)
        if expect_failure is None and result.returncode:
            raise ValueError(f"Generated Git fixture could not run '{args[0]}' (exit {result.returncode})")
        if expect_failure is not None:
            if not result.returncode or expect_failure not in result.stdout + result.stderr:
                raise ValueError(f"Expected Git '{args[0]}' to reject the divergent fixture history")
        return result.stdout

    def oid(self, repo, ref):
        return self.call(repo, "rev-parse", "--verify", ref).strip().decode("ascii")

    def commit(self, repo, files, message):
        self.call(repo, "add", "--", *files)
        self.call(repo, "commit", "--quiet", "-m", message)
        return self.oid(repo, "HEAD")


def _require(observation, message):
    if not observation:
        raise ValueError(message)


async def rehearse(executable):
    case = CASES["pricing"]
    baseline_files = case.project()
    expected = baseline_files | dict(zip(case.changed, case.fixed, strict=True))
    with TemporaryDirectory(prefix="xenteck-git-rehearsal-") as tmp:
        root = Path(tmp).resolve()
        evidence = await run_case("pricing", git=executable, destination=root)
        baseline = evidence["baseline_commit"]
        digest = evidence["controls"]["complete"]["review_sha256"]
        git = FixtureGit(executable, root)
        seed, bare, operator, peer, worktree = (root / x for x in ("seed", "remote.git", "operator", "peer", "worktree"))
        git.call(root, "clone", "--quiet", "--no-local", "--branch", "fixture", root / evidence["baseline_file"], seed)
        git.call(root, "init", "--quiet", "--bare", "--initial-branch=fixture", bare)
        git.call(seed, "push", "--quiet", bare, f"{_BASE}:{_BASE}")
        for checkout in (operator, peer):
            git.call(root, "clone", "--quiet", "--no-local", bare, checkout)
            _require(git.oid(checkout, "HEAD") == baseline, "Clone did not reproduce the baseline")

        # Validate the exact approved bundle again against the real remote clone.
        source = Repository(Workspace(operator), executable)
        rebuilt = await materialize(source, root / evidence["controls"]["complete"]["review_file"],
                                    root / "verified-candidate", digest)
        git.call(operator, "worktree", "add", "--quiet", "-b", "review/pricing", worktree, baseline)
        candidate, target = Workspace(rebuilt["workspace"]), Workspace(worktree)
        for path in baseline_files:
            _require(await candidate.read(path) == expected[path], "Rebuilt candidate bytes disagree with the fixture")
            _require(await target.read(path) == baseline_files[path], "Operator worktree was not clean")
        for path in case.changed:
            await target.replace_if_digest(path, sha256(baseline_files[path].encode()).hexdigest(),
                                           await candidate.read(path))
        reviewed = git.commit(worktree, case.changed, "Apply the reviewed pricing changes")
        _require(git.oid(worktree, "HEAD^") == baseline, "Reviewed commit parent changed")
        git.call(worktree, "push", "--quiet", "origin", f"{_REVIEW}:{_REVIEW}")

        git.call(peer, "fetch", "--quiet", "origin", f"{_REVIEW}:{_TRACKING}")
        git.call(peer, "switch", "--quiet", "--track", "origin/review/pricing")
        _require(git.oid(peer, "HEAD") == reviewed, "Peer did not fetch the exact reviewed commit")
        for path, text in expected.items():
            _require((peer / path).read_bytes() == text.encode(), "Peer checkout bytes disagree with the candidate")
            _require(git.call(bare, "show", f"{reviewed}:{path}") == text.encode(), "Remote tree bytes disagree")
        names = git.call(bare, "diff-tree", "--no-commit-id", "--name-only", "-r", reviewed).decode().splitlines()
        _require(sorted(names) == sorted(case.changed), "The reviewed commit contains unapproved files")

        (peer / _NOTE).write_bytes(_NOTE_TEXT)
        peer_tip = git.commit(peer, [_NOTE], "Add a peer review note")
        git.call(peer, "push", "--quiet", "origin", f"{_REVIEW}:{_REVIEW}")
        git.call(worktree, "pull", "--quiet", "--ff-only", "origin", _REVIEW)
        _require(git.oid(worktree, "HEAD") == peer_tip and (worktree / _NOTE).read_bytes() == _NOTE_TEXT,
                 "Fast-forward pull did not reproduce the peer commit and file")

        (worktree / _NOTE).write_bytes(_AHEAD)
        accepted = git.commit(worktree, [_NOTE], "Record follow-up on the review branch")
        git.call(worktree, "push", "--quiet", "origin", f"{_REVIEW}:{_REVIEW}")
        (peer / _NOTE).write_bytes(_DIVERGED)
        divergent = git.commit(peer, [_NOTE], "Make a divergent change without publishing it")
        git.call(peer, "push", "origin", f"{_REVIEW}:{_REVIEW}", expect_failure=b"[rejected]")
        git.call(peer, "pull", "--ff-only", "origin", _REVIEW, expect_failure=b"Not possible to fast-forward")
        _require(git.oid(bare, _REVIEW) == accepted and git.call(bare, "show", f"{_REVIEW}:{_NOTE}") == _AHEAD,
                 "Rejected divergence changed the remote review branch")
        _require(git.oid(peer, "HEAD") == divergent and (peer / _NOTE).read_bytes() == _DIVERGED,
                 "Rejected divergence changed local unshared work")
        _require(git.call(peer, "status", "--porcelain") == b"", "Rejected pull left the peer dirty")
        _require(git.oid(bare, _BASE) == baseline and git.oid(operator, "HEAD") == baseline
                 and git.call(operator, "status", "--porcelain") == b"", "The baseline changed")
        for path, text in baseline_files.items():
            _require((operator / path).read_bytes() == text.encode(), "Base checkout bytes changed")
        return {
            "schema_version": 1, "transport": "local-file", "case": "pricing",
            "model_tested": False, "live_github_tested": False,
            "review_sha256": digest, "base_commit": baseline, "review_commit": reviewed,
            "peer_commit": peer_tip, "remote_tip": accepted, "rejected_peer_tip": divergent,
            "checks": {"baseline_unchanged": True, "approved_bytes_only": True,
                       "independent_clone_and_fetch": True, "worktree_isolation": True,
                       "fast_forward_pull": True, "divergent_push_rejected": True,
                       "divergent_pull_rejected": True, "incomplete_repair_detected": True},
        }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck git-rehearsal", description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print only synthetic Git evidence")
    args = parser.parse_args(argv)
    executable = shutil.which("git")
    if not executable:
        parser.error("a local Git executable is required")
    try:
        results = asyncio.run(rehearse(str(Path(executable).resolve())))
    except (OSError, Conflict, ValueError, RepositoryError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"Git rehearsal did not complete: {exc}\n")
    if args.json:
        print(json.dumps(results, sort_keys=True))
    else:
        print("Local Git rehearsal passed: reviewed commit, linked worktree, clone, push, fetch and pull.")
        print("Divergent pushes and pulls were refused; baseline and unshared edits were preserved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
