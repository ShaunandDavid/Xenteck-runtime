"""Observe a proposed file move without performing it or granting authority."""
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
import stat

from .source_discovery import _visible
from .workspace import MAX_FILE

_PIN = re.compile(r"[0-9a-f]{64}")


def _selection(workspace, path):
    parts = path.split("/")
    if (len(path) > 512 or len(parts) > 12 or not all(_visible(part) for part in parts)
            or parts[0] in workspace.readonly_prefixes
            or any(part.casefold() == "agents.md" for part in parts)):
        raise ValueError("select a confined visible file outside protected paths")


def _file_observation(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_uid, meta.st_gid,
            meta.st_size, meta.st_nlink, meta.st_mtime_ns, meta.st_ctime_ns)


def _directory_identity(meta):
    return meta.st_dev, meta.st_ino


def _observe_source(parent, name):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        entry = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if stat.S_ISLNK(entry.st_mode):
            raise ValueError("move source is missing, linked, or inaccessible")
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise ValueError("move source must be a single-link regular file")
        with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
            before = os.fstat(stream.fileno())
            if _file_observation(entry) != _file_observation(before):
                raise ValueError("move source changed before observation")
            if before.st_size > MAX_FILE:
                raise ValueError("move source exceeds the preview byte limit")
            data = stream.read(MAX_FILE + 1)
            after = os.fstat(stream.fileno())
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
            observed = _file_observation(before)
            if (len(data) != before.st_size or len(data) > MAX_FILE
                    or observed != _file_observation(after) or observed != _file_observation(current)):
                raise ValueError("move source changed during observation")
            return observed, _digest(data), data
    except OSError:
        raise ValueError("move source is missing, linked, or inaccessible") from None


def _digest(data):
    return sha256(data).hexdigest()


def _absent(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("move destination already exists; overwrite is not allowed")


def _capture_move(workspace, source, destination, expected=None):
    _selection(workspace, source)
    _selection(workspace, destination)
    if source.casefold() == destination.casefold():
        raise ValueError("choose distinct paths; case-only moves are not supported")
    if expected is not None and not _PIN.fullmatch(expected):
        raise ValueError("provide the exact lowercase SHA-256 move preview")
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("select a real workspace path with no linked parents")
    root = workspace.identity()
    root_dev = workspace.root.stat(follow_symlinks=False).st_dev
    with workspace.entry(source) as (source_fd, source_name), workspace.entry(destination) as (dest_fd, dest_name):
        source_parent = _directory_identity(os.fstat(source_fd))
        dest_parent = _directory_identity(os.fstat(dest_fd))
        if source_parent[0] != root_dev or dest_parent[0] != root_dev:
            raise ValueError("move preview does not cross filesystem boundaries")
        _absent(dest_fd, dest_name)
        observation, content_pin, data = _observe_source(source_fd, source_name)
        if observation[0] != root_dev:
            raise ValueError("move preview does not cross filesystem boundaries")
        # Re-open the path entries so an old directory descriptor alone cannot
        # certify the observation after a visible parent replacement.
        with workspace.entry(source) as (source_again, _), workspace.entry(destination) as (dest_again, _):
            if (_directory_identity(os.fstat(source_again)) != source_parent
                    or _directory_identity(os.fstat(dest_again)) != dest_parent
                    or workspace.identity() != root):
                raise ValueError("move path boundary changed during observation")
            _absent(dest_again, dest_name)
            try:
                current = _file_observation(os.stat(source_name, dir_fd=source_again, follow_symlinks=False))
            except OSError:
                raise ValueError("move source changed during observation") from None
            if current != observation:
                raise ValueError("move source changed during observation")
    selection = {"source": source, "destination": destination, "source_bytes": len(data),
                 "source_sha256": content_pin, "destination_absent": True}
    binding = {"schema_version": 1, "purpose": "single_file_move_preview_only",
               "workspace": root, "source_parent": source_parent, "destination_parent": dest_parent,
               "file_observation": observation, "selection": selection}
    pin = _digest(json.dumps(binding, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii"))
    if expected is not None and not compare_digest(expected, pin):
        raise ValueError("move preview changed; review the current paths and bytes again")
    report = selection | {"preview_sha256": pin, "schema_version": 1,
                          "status": "move_preview" if expected is None else "move_preview_verified",
                          "authorization": "not_granted", "workspace_mutated": False}
    return report, data


def preview_move(workspace, source, destination, expected=None):
    """Return private review metadata; a matching pin is not move authorization."""
    return _capture_move(workspace, source, destination, expected)[0]
