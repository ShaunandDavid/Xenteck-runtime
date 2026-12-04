"""Prove abort and exact resolution of a generated Git conflict."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from xenteck.git_rehearsal import FixtureGit, _require
from xenteck.workspace import Workspace

_FILE = "settings.txt"
_WITNESS = "unrelated.txt"
_BASE = b"limit=10\n"
_OURS = b"limit=12\n"
_THEIRS = b"limit=14\n"
_RESOLVED = b"limit=13\n"
_UNRELATED = b"Keep this file unchanged.\n"
_REVIEW = "refs/heads/review/recovery"
_PEER = "refs/heads/peer"


def _clean(git, path):
    return git.call(path, "status", "--porcelain=v1", "-z", "--untracked-files=all") == b""


def _start(git, path):
    _require(_clean(git, path), "A clean disposable worktree is required")
    git.call(path, "merge", "--no-commit", "--no-ff", _PEER, expect_failure=b"CONFLICT (content)")
    listing = git.call(path, "ls-files", "--unmerged", "-z")
    return listing


async def rehearse(executable):
    with TemporaryDirectory(prefix="xenteck-conflict-") as tmp:
        root = Path(tmp).resolve()
        git = FixtureGit(executable, root)
        seed, review = root / "seed", root / "review"
        git.call(root, "init", "--quiet", "--initial-branch=fixture", seed)
        (seed / _FILE).write_bytes(_BASE)
        (seed / _WITNESS).write_bytes(_UNRELATED)
        base = git.commit(seed, (_FILE, _WITNESS), "Seed fixture settings")
        git.call(seed, "switch", "--quiet", "-c", "peer")
        (seed / _FILE).write_bytes(_THEIRS)
        peer = git.commit(seed, (_FILE,), "Peer chooses a different limit")
        git.call(seed, "switch", "--quiet", "fixture")
        git.call(seed, "worktree", "add", "--quiet", "-b", "review/recovery", review, base)
        (review / _FILE).write_bytes(_OURS)
        ours = git.commit(review, (_FILE,), "Review chooses a different limit")

        # Starting over a dirty checkout must not discard anyone's edits.
        dirty = _UNRELATED + b"Uncommitted synthetic note.\n"
        (review / _WITNESS).write_bytes(dirty)
        try:
            _start(git, review)
        except ValueError as exc:
            if str(exc) != "A clean disposable worktree is required":
                raise
        else:
            raise ValueError("Dirty worktree was accepted")
        _require((review / _WITNESS).read_bytes() == dirty and git.oid(review, "HEAD") == ours,
                 "Dirty-start refusal modified local work")
        (review / _WITNESS).write_bytes(_UNRELATED)

        expected_index = b"".join(
            f"100644 {git.oid(review, f'{rev}:{_FILE}')} {stage}\t{_FILE}\0".encode("ascii")
            for stage, rev in enumerate((base, ours, peer), 1)
        )
        listing = _start(git, review)
        _require(listing == expected_index, "Unexpected unmerged paths, modes or stage objects")
        for stage, content in enumerate((_BASE, _OURS, _THEIRS), 1):
            _require(git.call(review, "show", f":{stage}:{_FILE}") == content, "Conflict stage bytes changed")
        _require(git.oid(review, "HEAD") == ours and git.oid(review, "MERGE_HEAD") == peer,
                 "Uncommitted conflict moved the review or selected the wrong peer")
        markers = (review / _FILE).read_bytes()
        _require(all(value in markers for value in (b"<<<<<<<", _OURS, _THEIRS, b">>>>>>>")),
                 "Expected working conflict markers")
        git.call(review, "merge", "--abort")
        _require(_clean(git, review) and git.oid(review, "HEAD") == ours
                 and git.call(review, "ls-files", "--unmerged", "-z") == b""
                 and (review / _FILE).read_bytes() == _OURS
                 and (review / _WITNESS).read_bytes() == _UNRELATED,
                 "Abort did not restore the pre-merge index, tip and working bytes")
        # An empty listing plus clean worktree is not proof that MERGE_HEAD is gone.
        git.call(review, "rev-parse", "--verify", "MERGE_HEAD", expect_failure=b"Needed a single revision")

        _require(_start(git, review) == expected_index and git.oid(review, "MERGE_HEAD") == peer,
                 "Retry did not reproduce the exact conflict")
        conflicted = (review / _FILE).read_bytes()
        _require(conflicted == markers, "Retry changed conflict preview bytes")
        target = Workspace(review)
        try:
            await target.replace_if_digest(_FILE, sha256(_OURS).hexdigest(), _RESOLVED.decode())
        except ValueError as exc:
            if str(exc) != "source file changed since the approved preview":
                raise
        else:
            raise ValueError("A stale pre-conflict preview was accepted")
        _require((review / _FILE).read_bytes() == conflicted
                 and git.call(review, "ls-files", "--unmerged", "-z") == listing,
                 "Stale preview rejection modified files or stages")

        await target.replace_if_digest(_FILE, sha256(conflicted).hexdigest(), _RESOLVED.decode())
        git.call(review, "add", "--", _FILE)
        _require(git.call(review, "diff", "--cached", "--name-only", "-z", "HEAD", "--") == _FILE.encode() + b"\0"
                 and git.call(review, "ls-files", "--unmerged", "-z") == b""
                 and git.call(review, "show", f":{_FILE}") == _RESOLVED,
                 "Index did not contain exactly the intended resolved file")
        resolved = git.commit(review, (_FILE,), "Record exact fixture conflict resolution")
        # Observe shared refs and Git objects from the original checkout.
        _require(git.oid(seed, f"{resolved}^1") == ours and git.oid(seed, f"{resolved}^2") == peer
                 and git.call(seed, "rev-list", "--parents", "-n", "1", resolved).split()
                 == [value.encode() for value in (resolved, ours, peer)],
                 "Resolution did not preserve exactly both parents")
        _require(git.call(seed, "diff", "--name-only", "-z", ours, resolved, "--") == _FILE.encode() + b"\0"
                 and git.call(seed, "show", f"{resolved}:{_FILE}") == _RESOLVED
                 and (review / _FILE).read_bytes() == _RESOLVED
                 and (review / _WITNESS).read_bytes() == _UNRELATED and _clean(git, review),
                 "Resolved tree or worktree contains unexpected changes")
        refs = git.call(seed, "for-each-ref", "--format=%(refname) %(objectname)").decode().splitlines()
        _require(refs == [f"refs/heads/fixture {base}", f"{_PEER} {peer}", f"{_REVIEW} {resolved}"]
                 and git.oid(seed, "HEAD") == base and _clean(git, seed)
                 and (seed / _FILE).read_bytes() == _BASE and (seed / _WITNESS).read_bytes() == _UNRELATED,
                 "Unexpected ref, source checkout change, or non-fixture state")
        return {"schema_version": 1, "mode": "generated_local_git_conflict", "live_github": False,
                "commits": {"base": base, "ours": ours, "theirs": peer, "resolved": resolved},
                "conflict_stages": [1, 2, 3], "resolved_sha256": sha256(_RESOLVED).hexdigest(),
                "checks": {"dirty_start_refused": True, "abort_restored": True, "exact_retry": True,
                           "stale_preview_refused": True, "only_expected_file_committed": True,
                           "two_parents_verified": True, "baseline_and_peer_preserved": True}}


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    executable = shutil.which("git")
    if not executable:
        raise SystemExit("Local Git is required")
    try:
        result = asyncio.run(rehearse(str(Path(executable).resolve())))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Git conflict rehearsal did not complete: {exc}") from exc
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
