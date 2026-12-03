"""Confined UTF-8 file operations with no symlink following (Linux/WSL)."""
from contextlib import contextmanager
import os
from pathlib import Path, PurePosixPath
import stat
from uuid import uuid4

from .policy import ToolSpec

MAX_FILE = 65_536
PRIVATE = {".git", ".env", ".aws", ".ssh", ".codex"}


class Workspace:
    def __init__(self, root):
        self.root = Path(root).absolute()
        if not self.root.is_dir() or self.root.is_symlink():
            raise ValueError("workspace must be an existing directory")

    def identity(self):
        meta = self.root.stat(follow_symlinks=False)
        return f"{self.root}:{meta.st_dev}:{meta.st_ino}"

    @contextmanager
    def entry(self, path):
        if not path or path.startswith("/") or "\\" in path or "\x00" in path:
            raise ValueError("invalid workspace path")
        parts = path.split("/")
        if any(p in {"", ".", ".."} or p.casefold() in PRIVATE or p.casefold().startswith(".env.")
               for p in parts) or PurePosixPath(path).is_absolute():
            raise ValueError("invalid workspace path")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(self.root, flags)
        try:
            for part in parts[:-1]:
                nxt = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = nxt
            yield fd, parts[-1]
        finally:
            os.close(fd)

    async def read(self, path):
        with self.entry(path) as (fd, name):
            file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(file, "rb") as stream:
                meta = os.fstat(stream.fileno())
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                    raise ValueError("not a regular workspace file")
                data = stream.read(MAX_FILE + 1)
                if len(data) > MAX_FILE:
                    raise ValueError("file exceeds output limit")
                return data.decode("utf-8")

    async def write(self, path, text):
        data = text.encode()
        if len(data) > MAX_FILE:
            raise ValueError("file exceeds size limit")
        with self.entry(path) as (fd, name):
            try:
                meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                    raise ValueError("not a regular workspace file")
                mode = stat.S_IMODE(meta.st_mode) & 0o777
            except FileNotFoundError:
                mode = 0o600
            tmp = f".xenteck-{uuid4().hex}"
            file = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=fd)
            try:
                with os.fdopen(file, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
                os.fsync(fd)
            finally:
                try:
                    os.unlink(tmp, dir_fd=fd)
                except FileNotFoundError:
                    pass
        return {"path": path, "bytes": len(data)}

    def specs(self):
        return [
            ToolSpec("file.read", "Read a workspace UTF-8 file", {"path": 1024}, "files:read", "allow", self.read),
            ToolSpec("file.write", "Replace a workspace UTF-8 file", {"path": 1024, "text": MAX_FILE},
                     "files:write", "ask", self.write),
        ]
