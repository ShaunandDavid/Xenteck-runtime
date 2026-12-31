"""Confined UTF-8 file operations with no symlink following (Linux/WSL)."""
from contextlib import contextmanager
from difflib import unified_diff
import errno
import fcntl
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import stat
from uuid import uuid4

from .edit_check import check as edit_check
from .policy import ToolSpec
from .python_navigation import python_imports, python_symbols, python_uses
from .source_discovery import grep_directory, list_directory
from .source_line import source_line
from .source_page import text_page
from .source_rank import rank_source

MAX_FILE = 65_536
PRIVATE = {".git", ".env", ".aws", ".ssh", ".codex"}


def workspace_path_parts(path, private=PRIVATE):
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or "\x00" in path:
        raise ValueError("invalid workspace path")
    parts = path.split("/")
    if any(p in {"", ".", ".."} or private and (p.casefold() in private or p.casefold().startswith(".env."))
           for p in parts) or PurePosixPath(path).is_absolute():
        raise ValueError("invalid workspace path")
    return parts

class Workspace:
    private = PRIVATE  # for every kind of workspace, also one that makes itself (cli's PinnedWorkspace)

    def __init__(self, root, readonly_prefixes=(), private=PRIVATE):
        """private: names the file tools refuse. Empty in tryout mode, whose folder is the model's own."""
        self.root, self.private = Path(root).absolute(), private
        self.readonly_prefixes = frozenset(readonly_prefixes)
        if not self.root.is_dir() or self.root.is_symlink():
            raise ValueError("workspace must be an existing directory")

    def identity(self):
        return self.identity_for_stat(self.root.stat(follow_symlinks=False))

    def identity_for_stat(self, meta):
        """Format the scope of an already-open workspace directory."""
        boundary = f"{self.root}:{meta.st_dev}:{meta.st_ino}"
        if self.readonly_prefixes:
            boundary += ":readonly=" + ",".join(sorted(self.readonly_prefixes))
        return boundary

    def open_root(self):
        return os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    @contextmanager
    def entry(self, path, create=False):
        """The open folder of a workspace path and its last name, every folder opened without
        following links. create=True makes missing folders on the way (private, like the files the
        tools write); each one made is then opened the same way, so a link put in its place is
        refused, never followed."""
        parts = workspace_path_parts(path, self.private)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = self.open_root()
        try:
            for part in parts[:-1]:
                try:
                    nxt = os.open(part, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    try:
                        os.mkdir(part, 0o700, dir_fd=fd)
                    except FileExistsError:
                        pass  # made meanwhile: opened below like any existing folder
                    nxt = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = nxt
            yield fd, parts[-1]
        finally:
            os.close(fd)

    @staticmethod
    def _plain_file(fd, name):
        meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("not a regular workspace file")
        return meta

    @staticmethod
    def _read(fd, name):
        file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(file, "rb") as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError("not a regular workspace file")
            data = stream.read(MAX_FILE + 1)
            if len(data) > MAX_FILE:
                raise ValueError("file exceeds output limit")
            return data.decode("utf-8")

    def read_text(self, path):
        with self.entry(path) as (fd, name):
            return self._read(fd, name)

    async def read(self, path):
        return self.read_text(path)

    async def search(self, path, term):
        if not term or "\n" in term:
            raise ValueError("provide a nonempty single-line search term")
        original = await self.read(path)
        matches = []
        for number, line in enumerate(original.splitlines(), 1):
            if term in line:
                matches.append({"line": number, "text": line[:160]})
                if len(matches) == 10:
                    break
        return {"sha256": sha256(original.encode()).hexdigest(), "matches": matches}

    async def diff(self, path, text):
        original = await self.read(path)
        delta = "".join(unified_diff(original.splitlines(keepends=True), text.splitlines(keepends=True),
                                     fromfile="original", tofile="proposed", n=2))
        return {"sha256": sha256(original.encode()).hexdigest(), "diff": delta[:1400],
                "truncated": len(delta) > 1400}

    def writable(self, path):
        if path.split("/", 1)[0] in self.readonly_prefixes:
            raise ValueError("workspace path is read-only")

    async def patch(self, path, expected_sha256, old, new):
        self.writable(path)
        if not old or len(expected_sha256) != 64:
            raise ValueError("file.patch needs old (the fragment to replace) and expected_sha256, the 64 hex characters of the "
                             "SHA-256 of the file's text as it is now. file.diff returns it as sha256; in a terminal, "
                             "sha256sum gives the same")
        with self.entry(path) as (fd, name):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = self._read(fd, name)
            if sha256(previous.encode()).hexdigest() != expected_sha256:
                raise ValueError("the file's text is not what expected_sha256 says it is, so nothing was changed. Take the hash "
                                 "again (file.diff returns it as sha256) and read the file if it may have changed")
            if previous.count(old) != 1 or previous.find(old) != previous.rfind(old):
                raise ValueError("patch requires an unambiguous match")
            data = previous.replace(old, new, 1).encode()
            if len(data) > MAX_FILE:
                raise ValueError("file exceeds size limit")
            result = self._write(fd, name, path, data)
            return self._checked(result | {"before": expected_sha256, "after": sha256(data).hexdigest()}, path, data)

    async def replace_if_digest(self, path, expected_sha256, text):
        """Operator-side whole-file replacement for separately approved proposals."""
        self.writable(path)
        data = text.encode("utf-8")
        if len(data) > MAX_FILE:
            raise ValueError("file exceeds size limit")
        with self.entry(path) as (fd, name):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            current = self._read(fd, name)
            if sha256(current.encode("utf-8")).hexdigest() != expected_sha256:
                raise ValueError("source file changed since the approved preview")
            return self._write(fd, name, path, data)

    async def write(self, path, text):
        self.writable(path)
        data = text.encode()
        if len(data) > MAX_FILE:
            raise ValueError("file exceeds size limit")
        with self.entry(path, create=True) as (fd, name):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self._checked(self._write(fd, name, path, data), path, data)

    async def move(self, source, destination):
        """Give one plain workspace file a new path inside the workspace, never replacing a file.

        The file keeps its bytes and mode (same inode). The new name is made with a hard link, which
        fails when the destination exists, then the old name is removed; where the filesystem will
        not link, an unoccupied destination is renamed onto. Missing destination folders are made."""
        self.writable(source)
        self.writable(destination)
        workspace_path_parts(destination, self.private)  # refuse a bad destination before anything is made
        with self.entry(source) as (sfd, sname):
            fcntl.flock(sfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            meta = self._plain_file(sfd, sname)
            with self.entry(destination, create=True) as (dfd, dname):
                try:
                    os.link(sname, dname, src_dir_fd=sfd, dst_dir_fd=dfd, follow_symlinks=False)
                    linked = True
                except FileExistsError:
                    raise ValueError("the destination exists; file.move never replaces a file") from None
                except OSError as exc:
                    if exc.errno not in {errno.EPERM, errno.EOPNOTSUPP, errno.ENOTSUP, errno.EMLINK}:
                        raise
                    linked = False
                if linked:
                    try:
                        moved = os.stat(dname, dir_fd=dfd, follow_symlinks=False)
                        if (moved.st_dev, moved.st_ino) != (meta.st_dev, meta.st_ino) or not stat.S_ISREG(moved.st_mode):
                            raise ValueError("the file changed while it was moved")
                        os.unlink(sname, dir_fd=sfd)
                    except BaseException:
                        os.unlink(dname, dir_fd=dfd)
                        raise
                else:
                    try:
                        os.stat(dname, dir_fd=dfd, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise ValueError("the destination exists; file.move never replaces a file")
                    os.rename(sname, dname, src_dir_fd=sfd, dst_dir_fd=dfd)
                os.fsync(dfd)
            os.fsync(sfd)
        return {"source": source, "destination": destination, "bytes": meta.st_size}

    async def delete(self, path):
        """Remove one plain workspace file; never a folder, a link or a file with other names."""
        self.writable(path)
        with self.entry(path) as (fd, name):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            meta = self._plain_file(fd, name)
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)
        return {"path": path, "bytes": meta.st_size}

    @staticmethod
    def _checked(result, path, data):
        verdict = edit_check(path, data)
        return result if verdict is None else result | {"check": verdict}

    @staticmethod
    def _write(fd, name, path, data):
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

    async def list_directory(self, directory):
        return await list_directory(self, directory)

    async def grep_directory(self, directory, term):
        return await grep_directory(self, directory, term)

    async def python_symbols(self, directory, name):
        return await python_symbols(self, directory, name)

    async def python_imports(self, path):
        return await python_imports(self, path)

    async def python_uses(self, directory, name):
        return await python_uses(self, directory, name)

    async def rank_source(self, directory, query, language=None):
        return await rank_source(self, directory, query, language)

    async def source_line(self, path, line, expected_sha256):
        return await source_line(self, path, line, expected_sha256)

    async def text_page(self, path, cursor):
        return await text_page(self, path, cursor)

    def specs(self):
        return [
            ToolSpec("file.read", "Read a workspace UTF-8 file", {"path": 1024}, "files:read", "allow", self.read),
            ToolSpec("file.search", "Find literal matches in one workspace file", {"path": 1024, "term": 256},
                     "files:read", "allow", self.search),
            ToolSpec("file.diff", "Preview a proposed file replacement; also returns sha256, the hash of the file as it is "
                     "now, which file.patch asks for", {"path": 1024, "text": MAX_FILE},
                     "files:read", "allow", self.diff),
            # Both seats of 2026-12-31 read a file, went to patch it, and had no hash: file.read gives none, and nothing
            # said where one comes from. One wrote itself a skill for the way round. Now the tool says.
            ToolSpec("file.patch", "Replace one uniquely matching fragment of a file. expected_sha256 is the SHA-256 of the "
                     "file's text as it is now: file.diff returns it as sha256, and sha256sum in a terminal gives the same",
                     {"path": 1024, "expected_sha256": 64, "old": MAX_FILE, "new": MAX_FILE},
                     "files:write", "ask", self.patch),
            ToolSpec("file.write", "Replace a workspace UTF-8 file", {"path": 1024, "text": MAX_FILE},
                     "files:write", "ask", self.write),
            ToolSpec("file.move", "Move a workspace file to a new path; never replaces an existing file",
                     {"source": 1024, "destination": 1024}, "files:write", "ask", self.move),
            ToolSpec("file.delete", "Delete one workspace file (not a folder or a link)", {"path": 1024},
                     "files:write", "ask", self.delete),
            ToolSpec("file.list", "List a workspace directory; use '.' for root", {"directory": 512},
                     "files:read", "allow", self.list_directory),
            ToolSpec("file.grep", "Search bounded readable text files for one literal; narrow directory if truncated",
                     {"directory": 512, "term": 128}, "files:read", "allow", self.grep_directory),
            ToolSpec("file.rank", "Rank visible source locations by distinct identifier and text matches",
                     {"directory": 512, "query": 180}, "files:read", "allow", self.rank_source),
            ToolSpec("file.rank_language", "Rank source by lexical matches, filtered by file extension family",
                     {"directory": 512, "query": 180, "language": 20}, "files:read", "allow", self.rank_source),
            ToolSpec("file.line", "Read one complete line of a source snapshot pinned by its SHA-256",
                     {"path": 1024, "line": 5, "expected_sha256": 64}, "files:read", "allow", self.source_line),
            ToolSpec("file.page", "Read a bounded UTF-8 page; use an empty cursor to start",
                     {"path": 1024, "cursor": 100}, "files:read", "allow", self.text_page),
            ToolSpec("python.symbols", "Find exact class and function declarations in visible Python source",
                     {"directory": 512, "name": 100}, "files:read", "allow", self.python_symbols),
            ToolSpec("python.imports", "List lexical Python import statements without resolving or running them",
                     {"path": 1024}, "files:read", "allow", self.python_imports),
        ]
