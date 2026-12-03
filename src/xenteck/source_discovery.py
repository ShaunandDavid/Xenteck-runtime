"""Bounded workspace navigation used by the local coding tools."""
from contextlib import contextmanager
from itertools import islice
import json
import os
import stat

_MAX_ENTRIES = 384
_MAX_FILES = 64
_MAX_DEPTH = 6
_MAX_RESULT = 1800  # Keep structured results below the engine's audit text limit.
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_IGNORED = frozenset({"node_modules", "vendor", "__pycache__", "dist", "build", "target"})


def _visible(name):
    return (0 < len(name) <= 160 and not name.startswith(".") and name.casefold() not in _IGNORED
            and "\\" not in name and all(char.isprintable() for char in name))


@contextmanager
def _directory(workspace, directory):
    if directory == ".":
        fd = os.open(workspace.root, _DIR_FLAGS)
        base = ""
    else:
        parts = directory.split("/")
        if len(parts) > _MAX_DEPTH or not all(_visible(part) for part in parts):
            raise ValueError("select a confined visible workspace directory, or '.'")
        with workspace.entry(directory + "/.discovery-entry") as (parent, _):
            fd = os.dup(parent)
        base = directory + "/"
    try:
        yield fd, base
    finally:
        os.close(fd)


class _Scan:
    def __init__(self, field):
        self.field = field
        self.items = []
        self.remaining = _MAX_ENTRIES
        self.truncated = False

    def report(self):
        return {self.field: self.items, "truncated": self.truncated}

    def push(self, item):
        self.items.append(item)
        if len(json.dumps(self.report())) > _MAX_RESULT:
            self.items.pop()
            self.truncated = True
            return False
        return True

    @staticmethod
    def _kind(fd, name):
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if stat.S_ISDIR(info.st_mode):
            return "directory"
        if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            return "file"
        return None

    def entries(self, fd):
        if not self.remaining:
            self.truncated = True
            return
        with os.scandir(fd) as scan:
            names = [item.name for item in islice(scan, self.remaining + 1)]
        if len(names) > self.remaining:
            self.truncated = True
        names = sorted(names[:self.remaining])
        self.remaining -= len(names)
        for name in names:
            if _visible(name) and (kind := self._kind(fd, name)):
                yield name, kind


async def list_directory(workspace, directory):
    scan = _Scan("entries")
    with _directory(workspace, directory) as (fd, base):
        for name, kind in scan.entries(fd):
            if not scan.push({"path": base + name, "kind": kind}):
                break
    return scan.report()


async def grep_directory(workspace, directory, term):
    if not term or len(term) > 128 or any(not char.isprintable() for char in term):
        raise ValueError("supply a nonempty printable literal of at most 128 characters")
    scan = _Scan("matches")
    files = _MAX_FILES

    def visit(fd, base, depth):
        nonlocal files
        entries = list(scan.entries(fd))
        for name, kind in entries:
            path = base + name
            if kind == "file":
                if not files:
                    scan.truncated = True
                    return False
                files -= 1
                try:
                    content = workspace._read(fd, name)
                except (OSError, ValueError):
                    continue  # Only readable, bounded UTF-8 files are searched.
                if "\x00" in content:
                    continue
                for number, line in enumerate(content.splitlines(), 1):
                    position = line.find(term)
                    if position >= 0:
                        start = max(0, position - 24)
                        if not scan.push({"path": path, "line": number, "column": position + 1,
                                          "text": line[start:position + len(term) + 24]}):
                            return False
            else:
                if depth >= _MAX_DEPTH:
                    scan.truncated = True
                    continue
                try:
                    child = os.open(name, _DIR_FLAGS, dir_fd=fd)
                except OSError:
                    continue
                try:
                    if not visit(child, path + "/", depth + 1):
                        return False
                finally:
                    os.close(child)
        return True

    with _directory(workspace, directory) as (fd, base):
        visit(fd, base, 1)
    return scan.report()
