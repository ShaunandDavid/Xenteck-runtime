"""An operator-selected name for one original local workspace, not a grant."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from .local_paths import _file_stamp, _path, _root, _stamp
from .workspace import Workspace

_MAX = 4096


class PinnedWorkspace(Workspace):
    def __init__(self, path, marker):
        self.root = _path(path)
        self.readonly_prefixes = frozenset()
        self._marker = marker

    def identity(self):
        fd = self.open_root()
        try:
            return f"{self.root}:{self._marker[0]}:{self._marker[1]}"
        finally:
            os.close(fd)

    def open_root(self):
        with _root(self.root) as fd:
            if _stamp(os.fstat(fd)) != self._marker:
                raise ValueError("workspace profile no longer points to its original directory")
            return os.dup(fd)


def _profile(value):
    path = _path(value)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}\.json", path.name):
        raise ValueError("select an explicitly named private profile file ending in .json")
    return path


def _private_parent(fd):
    st = os.fstat(fd)
    if st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_mode & 0o700 != 0o700:
        raise ValueError("workspace profile needs an operator-owned private directory")


def _separate(path, workspace):
    if path.is_relative_to(workspace):
        raise ValueError("workspace profile must sit outside the tool workspace")


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate workspace profile field")
        result[name] = value
    return result


def create(destination, source):
    path, workspace = _profile(destination), _path(source)
    if not str(workspace).isprintable():
        raise ValueError("select a printable workspace path")
    _separate(path, workspace)
    with _root(workspace) as root, _root(path.parent) as parent:
        _private_parent(parent)
        data = json.dumps({"version": 1, "root": str(workspace),
                           "directory": list(_stamp(os.fstat(root)))}, ensure_ascii=True).encode()
        if len(data) > _MAX:
            raise ValueError("workspace profile exceeds its size limit")
        temporary = ".xenteck-profile-" + uuid4().hex
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(temporary, flags, 0o600, dir_fd=parent), "wb") as stream:
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                # Atomic, no replacement even if the name was taken after opening.
                os.link(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent,
                        follow_symlinks=False)
            finally:
                os.unlink(temporary, dir_fd=parent)
            os.fsync(parent)
    return path.stem


def load(destination):
    path = _profile(destination)
    with _root(path.parent) as parent:
        _private_parent(parent)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=parent), "rb") as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                    or before.st_nlink != 1 or before.st_mode & 0o7777 != 0o600
                    or before.st_size > _MAX):
                raise ValueError("workspace profile must be one private 0600 regular file")
            raw = stream.read(_MAX + 1)
            current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            if (len(raw) != before.st_size or _file_stamp(before) != _file_stamp(current)
                    or _file_stamp(before) != _file_stamp(os.fstat(stream.fileno()))):
                raise ValueError("workspace profile changed while reading")
    try:
        body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("workspace profile has invalid contents") from None
    if (not isinstance(body, dict) or body.keys() != {"version", "root", "directory"}
            or type(body["version"]) is not int or body["version"] != 1
            or not isinstance(body["root"], str) or not body["root"].isprintable()
            or not isinstance(body["directory"], list) or len(body["directory"]) != 2
            or any(type(v) is not int or v < 0 for v in body["directory"])):
        raise ValueError("workspace profile has invalid fields")
    workspace = PinnedWorkspace(body["root"], tuple(body["directory"]))
    _separate(path, workspace.root)
    workspace.identity()
    return workspace


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workspace-profile")
    parser.add_argument("command", choices=["create"])
    parser.add_argument("--file", required=True, metavar="ABS_FILE")
    parser.add_argument("--workspace", required=True, metavar="ABS_DIRECTORY")
    args = parser.parse_args(argv)
    try:
        print(json.dumps({"profile": create(args.file, args.workspace)}))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0
