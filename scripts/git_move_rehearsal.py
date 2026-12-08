"""Review, apply, and reverse a fixed move in a disposable Git worktree."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from xenteck.git_rehearsal import FixtureGit, _require
from xenteck.private_artifact import publish
from xenteck.workspace import Workspace

_BEFORE = "src/ingredients.txt"
_AFTER = "src/parts.txt"
_WITNESS = "notes.txt"
_CONTENT = b"spindle=1\nfixture=2\n"
_NOTE = b"Keep these independent bytes.\n"
_BRANCH = "refs/heads/review/move"


def _digest(data):
    return sha256(data).hexdigest()


def _clean(git, work):
    return git.call(work, "status", "--porcelain=v1", "-z", "--untracked-files=all") == b""


def _patch(before, after):
    # No caller-provided paths enter the generated mutation or patch grammar.
    if (before, after) != (_BEFORE, _AFTER):
        raise ValueError("move selection is outside the disposable fixture")
    return (f"diff --git a/{before} b/{after}\n"
            f"similarity index 100%\nrename from {before}\nrename to {after}\n").encode("ascii")


async def _review(git, work, base, before, after):
    raw = _patch(before, after)
    workspace = Workspace(work)
    data = (await workspace.read(before)).encode()
    if data != _CONTENT:
        raise ValueError("reviewed source bytes changed")
    with workspace.entry(after) as (fd, name):
        try:
            os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise ValueError("reviewed move destination exists")
    if git.oid(work, "HEAD") != base or not _clean(git, work):
        raise ValueError("move review requires the exact clean fixture baseline")
    review = {"schema_version": 1, "base_commit": base,
              "workspace_sha256": _digest(workspace.identity().encode()),
              "remove": before, "add": after, "source_sha256": _digest(data),
              "destination_absent": True, "patch_sha256": _digest(raw)}
    pin = _digest(json.dumps(review, sort_keys=True, separators=(",", ":")).encode("ascii"))
    return review, pin


async def _apply_review(git, work, base, patch_file, pin):
    review, current = await _review(git, work, base, _BEFORE, _AFTER)
    if pin != current or _digest(patch_file.read_bytes()) != review["patch_sha256"]:
        raise ValueError("move approval or patch does not match the current fixture")
    git.call(work, "apply", "--index", "--check", "--", patch_file)
    git.call(work, "apply", "--index", "--", patch_file)


def _reverse(git, work, moved, patch_file):
    if (not _clean(git, work) or git.oid(work, "HEAD") != moved
            or patch_file.read_bytes() != _patch(_BEFORE, _AFTER)):
        raise ValueError("rollback no longer matches the clean moved fixture")
    git.call(work, "apply", "--reverse", "--index", "--check", "--", patch_file)
    git.call(work, "apply", "--reverse", "--index", "--", patch_file)


async def _refused(call, expected):
    try:
        await call()
    except (ValueError, OSError) as exc:
        if expected and expected not in str(exc):
            raise
    else:
        raise ValueError("fixture unexpectedly accepted a denied move")


def _assert_layout(git, work, commit, path, missing):
    _require(git.call(work, "show", f"{commit}:{path}") == _CONTENT
             and git.call(work, "show", f"{commit}:{_WITNESS}") == _NOTE
             and git.call(work, "ls-tree", "--name-only", "-r", "-z", commit, "--", missing) == b""
             and (work / path).read_bytes() == _CONTENT and not (work / missing).exists()
             and (work / _WITNESS).read_bytes() == _NOTE and _clean(git, work),
             "candidate layout or unrelated bytes changed")
    # Check the simple data consumer's complete result rather than assuming a
    # syntactically correct rename keeps the workload's input contract.
    values = dict(line.split("=") for line in (work / path).read_text().splitlines())
    _require(values == {"spindle": "1", "fixture": "2"}, "moved fixture data failed validation")


async def rehearse(executable):
    with TemporaryDirectory(prefix="xenteck-generated-move-") as tmp:
        root = Path(tmp).resolve()
        git = FixtureGit(executable, root)
        seed, work, private = root / "seed", root / "candidate", root / "review"
        private.mkdir(mode=0o700)
        git.call(root, "init", "--quiet", "--initial-branch=fixture", seed)
        (seed / "src").mkdir()
        (seed / _BEFORE).write_bytes(_CONTENT)
        (seed / _WITNESS).write_bytes(_NOTE)
        base = git.commit(seed, (_BEFORE, _WITNESS), "Seed generated move fixture")
        git.call(seed, "worktree", "add", "--quiet", "-b", "review/move", work, base)
        patch_file = private / "move.diff"
        good = _patch(_BEFORE, _AFTER)
        review, pin = await _review(git, work, base, _BEFORE, _AFTER)
        publish(patch_file, good)
        await _refused(lambda: _review(git, work, base, ".git/config", _AFTER), "outside the disposable fixture")
        await _refused(lambda: _apply_review(git, work, base, patch_file, "0" * 64), "approval or patch")
        (work / _BEFORE).write_bytes(b"stale candidate bytes\n")
        await _refused(lambda: _apply_review(git, work, base, patch_file, pin), "source bytes changed")
        _require((work / _BEFORE).read_bytes() == b"stale candidate bytes\n", "stale refusal changed source")
        (work / _BEFORE).write_bytes(_CONTENT)
        (work / _AFTER).write_bytes(b"unreviewed destination\n")
        await _refused(lambda: _apply_review(git, work, base, patch_file, pin), "destination exists")
        _require((work / _AFTER).read_bytes() == b"unreviewed destination\n", "refusal overwrote destination")
        (work / _AFTER).unlink()
        (work / _AFTER).symlink_to(seed / _WITNESS)
        await _refused(lambda: _apply_review(git, work, base, patch_file, pin), "destination exists")
        _require((work / _AFTER).is_symlink() and (seed / _WITNESS).read_bytes() == _NOTE, "link was modified")
        (work / _AFTER).unlink()
        (work / _BEFORE).unlink()
        (work / _BEFORE).hardlink_to(seed / _BEFORE)
        await _refused(lambda: _apply_review(git, work, base, patch_file, pin), "not a regular workspace file")
        _require((seed / _BEFORE).read_bytes() == _CONTENT, "linked source was changed")
        (work / _BEFORE).unlink()
        (work / _BEFORE).write_bytes(_CONTENT)
        patch_file.write_bytes(good + b"unexpected\n")
        await _refused(lambda: _apply_review(git, work, base, patch_file, pin), "approval or patch")
        _assert_layout(git, work, base, _BEFORE, _AFTER)
        patch_file.write_bytes(good)

        await _apply_review(git, work, base, patch_file, pin)
        forward = f"R100\0{_BEFORE}\0{_AFTER}\0".encode()
        reverse = f"R100\0{_AFTER}\0{_BEFORE}\0".encode()
        diff_args = ("diff", "--cached", "--find-renames=100%", "--name-status", "-z")
        _require(git.call(work, *diff_args) == forward, "move staged changes beyond the reviewed rename")
        _require(git.call(work, "show", f":{_AFTER}") == _CONTENT, "staged bytes did not follow the move")
        git.call(work, "commit", "--quiet", "-m", "Apply reviewed fixture rename")
        moved = git.oid(work, "HEAD")
        _require(git.oid(work, "HEAD^") == base and git.oid(seed, _BRANCH) == moved, "wrong move parent or ref")
        _assert_layout(git, work, moved, _AFTER, _BEFORE)

        (work / _WITNESS).write_bytes(_NOTE + b"Uncommitted synthetic note.\n")
        try:
            _reverse(git, work, moved, patch_file)
        except ValueError as exc:
            if str(exc) != "rollback no longer matches the clean moved fixture":
                raise
        else:
            raise ValueError("rollback accepted unrelated uncommitted content")
        _require((work / _WITNESS).read_bytes() == _NOTE + b"Uncommitted synthetic note.\n"
                 and (work / _AFTER).read_bytes() == _CONTENT and not (work / _BEFORE).exists(),
                 "rollback refusal overwrote fixture state")
        (work / _WITNESS).write_bytes(_NOTE)
        _reverse(git, work, moved, patch_file)
        _require(git.call(work, *diff_args) == reverse, "rollback changed more than the reviewed paths")
        git.call(work, "commit", "--quiet", "-m", "Reverse reviewed fixture rename")
        restored = git.oid(work, "HEAD")
        _assert_layout(git, work, restored, _BEFORE, _AFTER)
        _assert_layout(git, seed, base, _BEFORE, _AFTER)
        _require(git.oid(work, "HEAD^") == moved and git.oid(seed, "HEAD") == base
                 and git.oid(seed, _BRANCH) == restored
                 and git.oid(work, f"{restored}^{{tree}}") == git.oid(seed, f"{base}^{{tree}}"),
                 "rollback did not restore the exact baseline tree")
        return {"schema_version": 1, "mode": "generated_exact_git_move_and_reverse",
                "commits": {"baseline": base, "moved": moved, "restored": restored},
                "review_sha256": pin, "content_sha256": review["source_sha256"], "forward": "R100", "reverse": "R100",
                "checks": {"stale_and_wrong_approval_refused": True, "linked_source_and_destination_refused": True,
                           "existing_and_protected_destination_or_source_refused": True,
                           "altered_patch_refused": True, "isolated_tree_and_witness_preserved": True,
                           "exact_baseline_tree_restored": True, "dirty_rollback_refused": True, "data_consumer_validated": True}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    executable = shutil.which("git")
    if not executable:
        parser.exit(2, "Local Git is required.\n")
    try:
        print(json.dumps(asyncio.run(rehearse(executable)), sort_keys=True))
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"Fixed Git move rehearsal did not verify: {exc}\n")


if __name__ == "__main__":
    main()
