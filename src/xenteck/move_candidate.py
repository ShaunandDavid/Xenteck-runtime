"""Stage exact reviewed move bytes in a private, separate, inert candidate."""
import json
import os
from pathlib import Path
import re
import shutil
import stat

from .move_preview import _PIN, _capture_move, _digest, _directory_identity, _observe_source, preview_move
from .private_artifact import publish
from .workspace import Workspace

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


def _target(workspace, output):
    path = Path(output)
    if (not path.is_absolute() or not _NAME.fullmatch(path.name)
            or path.parent.resolve(strict=True) != path.parent):
        raise ValueError("use an absolute, separate private candidate path without links")
    root = workspace.root.resolve(strict=True)
    if path.parent.is_relative_to(root) or root.is_relative_to(path.parent):
        raise ValueError("candidate parent must be separate from the source workspace")
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o077):
        raise ValueError("candidate parent must be a private operator-owned directory")
    if os.path.lexists(path):
        raise ValueError("candidate must use a fresh destination; overwrite is not allowed")
    return path, _directory_identity(parent)


def _owns_reserved_directory(path, identity):
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.geteuid() and not (meta.st_mode & 0o077)
            and path.parent.resolve(strict=True) == path.parent and _directory_identity(meta) == identity)


def _verify_payload(staging, destination, report, data):
    with Workspace(staging).entry(destination) as (fd, name):
        observed, digest, actual = _observe_source(fd, name)
    if (actual != data or digest != report["source_sha256"]
            or len(actual) != report["source_bytes"] or stat.S_IMODE(observed[2]) != 0o600):
        raise ValueError("private staged bytes disagree with the exact move preview")


def stage_move(workspace, source, destination, expected, output, *, before=False):
    """Publish a one-file candidate workspace, not a checkout or application."""
    if not isinstance(expected, str) or not _PIN.fullmatch(expected):
        raise ValueError("provide the reviewed lowercase move preview SHA-256")
    target, parent = _target(workspace, output)
    report, data = _capture_move(workspace, source, destination, expected)
    if _target(workspace, output) != (target, parent):
        raise ValueError("candidate parent changed before staging")
    # Exclusive mkdir reserves a private fresh root. Do not merge with
    # existing content, or present partially copied bytes as a workspace.
    try:
        target.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("candidate must use a fresh destination; overwrite is not allowed") from None
    created = _directory_identity(target.lstat())
    try:
        staging = target / ".building"
        staging.mkdir(mode=0o700)
        moved_path = source if before else destination
        if before:
            # Make each nested parent with an explicit private mode.
            for path in (source, destination):
                current = staging
                for part in path.split("/")[:-1]:
                    current = current / part
                    current.mkdir(mode=0o700, exist_ok=True)
        leaf = staging / moved_path
        leaf.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if _digest(data) != report["source_sha256"]:
            raise ValueError("captured move content changed before staging")
        publish(leaf, data)
        _verify_payload(staging, moved_path, report, data)
        # Reject checkout/absence drift while staging; the destination is not
        # reserved and the caller must still review any future apply operation.
        preview_move(workspace, source, destination, expected)
        if (_directory_identity(target.parent.lstat()) != parent
                or not _owns_reserved_directory(target, created)):
            raise ValueError("private candidate location changed during staging")
        result = report | {"status": "move_candidate_staged", "operation_applied": False}
        if before:
            leaf_info = leaf.stat(follow_symlinks=False)
            result["status"] = "move_candidate_prepared"
            result["transition"] = {
                "version": 1,
                "origin_sha256": _digest(workspace.identity().encode()),
                "candidate": list(created),
                "tree": list(_directory_identity(staging.stat(follow_symlinks=False))),
                "file": list(_directory_identity(leaf_info)),
                "file_mtime_ns": leaf_info.st_mtime_ns,
            }
        manifest = (json.dumps(result, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
        publish(target / "candidate.json", manifest)
        staging.rename(target / "workspace")
        return result | {"workspace": str(target / "workspace")}
    except BaseException:
        if _owns_reserved_directory(target, created):
            shutil.rmtree(target)
        raise
