"""Descriptor-relative opens for bounded local operator artifacts."""
from contextlib import contextmanager
import os
from pathlib import Path

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _path(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise ValueError("select an absolute real directory path")
    return path


def _stamp(value):
    return value.st_dev, value.st_ino


def _file_stamp(value):
    return (*_stamp(value), value.st_mode, value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


@contextmanager
def _root(path):
    with _folder_at(None, "/") as first:
        fd = os.dup(first)
        try:
            for name in path.parts[1:]:
                opened = os.open(name, _DIR, dir_fd=fd)
                os.close(fd)
                fd = opened
            yield fd
        finally:
            os.close(fd)


@contextmanager
def _folder_at(parent, name):
    handle = os.open(name, _DIR, dir_fd=parent)
    try:
        yield handle
    finally:
        os.close(handle)


