"""Seat checkpoints: save the visible workspace and rewind it to an earlier save.

The operator turns this on with --checkpoint-dir, a private folder outside the
workspace (the seat can write the workspace and must not be able to edit its own
history). A task's first run saves a "start" checkpoint before the model's first turn,
so the operator can always rewind everything a task did. An open seat also gets three
tools: checkpoint.save (name a point to come back to), checkpoint.list and
checkpoint.restore (put the workspace back exactly as it was then). The operator rewinds
with "xenteck checkpoints TASK" and "xenteck rewind TASK N", refused while a worker runs.

A checkpoint covers what the seat can see: regular files and symbolic links (saved as
link text, never followed) under the workspace, except the private names the file tools
hide (.git, .env, .env.*, .aws, .ssh, .codex). Restoring writes changed and missing
files, removes visible files and links the checkpoint did not have, and never touches
the hidden names or special files (pipes, sockets, devices). Contents are stored once
by SHA-256 and checked again before a restore writes anything. A restore rewinds files,
not the seat's memory of its turns, and a running shell job can write during it.
"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from time import time

from .policy import ToolSpec
from .workspace import workspace_path_parts

SCOPE = "seat:checkpoints"
NAME = "checkpoint.restore"
MAX_FILES = 20_000
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_BYTES = 256 * 1024 * 1024
MAX_CHECKPOINTS = 200
_TASK = re.compile(r"[A-Za-z0-9_-]{1,80}")
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class CheckpointError(ValueError):
    pass


def _visible(path):
    try:
        workspace_path_parts(path)
        return True
    except ValueError:
        return False


def _walk(root):
    """{path: ("file", mode) | ("link", target) | ("dir", None)} for visible entries."""
    found, total = {}, 0

    def visit(fd, prefix):
        nonlocal total
        with os.scandir(fd) as entries:
            rows = sorted((entry.name, entry.stat(follow_symlinks=False)) for entry in entries)
        for name, info in rows:
            path = f"{prefix}{name}"
            if not _visible(path):
                continue
            if stat.S_ISDIR(info.st_mode):
                found[path] = ("dir", None)
                child = os.open(name, _DIR, dir_fd=fd)
                try:
                    visit(child, path + "/")
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                found[path] = ("file", info.st_mode & 0o777)
                total += info.st_size
            elif stat.S_ISLNK(info.st_mode):
                found[path] = ("link", os.readlink(name, dir_fd=fd))
            if len(found) > MAX_FILES:
                raise CheckpointError(f"the workspace has more than {MAX_FILES} entries to checkpoint")
            if total > MAX_BYTES:
                raise CheckpointError("the workspace is larger than the checkpoint limit")

    fd = os.open(root, _DIR)
    try:
        visit(fd, "")
    finally:
        os.close(fd)
    return found


def _parent(root_fd, path, *, create=False):
    """Open the directory holding path without following links; return (fd, name)."""
    parts = path.split("/")
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(part, 0o755, dir_fd=fd)
                nxt = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def _read(root_fd, path):
    fd, name = _parent(root_fd, path)
    try:
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
    finally:
        os.close(fd)
    with os.fdopen(handle, "rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise CheckpointError(f"{path} is larger than the checkpoint file limit")
    return data


def _private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("the checkpoint folder must be private to you (mode 700)")
    return path


def _publish(path, data):
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(temp, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temp, 0o600)
    os.replace(temp, path)


class Checkpoints:
    def __init__(self, folder, workspace, identity=None):
        self.workspace = Path(workspace.root)
        folder = Path(folder).absolute()
        if folder.resolve().is_relative_to(self.workspace.resolve()):
            raise ValueError("the checkpoint folder must sit outside the workspace")
        self.folder = _private_dir(folder)
        self.objects = _private_dir(folder / "objects")
        self.tasks = _private_dir(folder / "tasks")
        self.identity = identity or workspace.identity()
        self.ledger = None

    # Storage -------------------------------------------------------------------------

    def _manifest(self, task_id):
        if not isinstance(task_id, str) or not _TASK.fullmatch(task_id):
            raise ValueError("invalid task id")
        return self.tasks / f"{task_id}.json"

    def entries(self, task_id):
        path = self._manifest(task_id)
        if not path.exists():
            return []
        rows = json.loads(path.read_bytes())
        if any(row.get("workspace") != self.identity for row in rows):
            raise CheckpointError("these checkpoints belong to a different workspace")
        return rows

    def listing(self, task_id):
        return [{"id": n, "label": row["label"], "created": row["created"], "files": row["files"]}
                for n, row in enumerate(self.entries(task_id))]

    def save(self, task_id, label):
        rows = self.entries(task_id)
        if len(rows) >= MAX_CHECKPOINTS:
            raise CheckpointError(f"this task already has {MAX_CHECKPOINTS} checkpoints")
        tree = _walk(self.workspace)
        root = os.open(self.workspace, _DIR)
        files = {}
        try:
            for path, (kind, extra) in tree.items():
                if kind != "file":
                    continue
                data = _read(root, path)
                digest = sha256(data).hexdigest()
                target = self.objects / digest
                if not target.exists():
                    _publish(target, data)
                files[path] = [digest, extra]
        finally:
            os.close(root)
        row = {"label": label, "created": int(time()), "workspace": self.identity,
               "files": len(files), "tree": {path: ([kind] + ([files[path]] if kind == "file" else
                                                              [extra] if kind == "link" else []))
                                             for path, (kind, extra) in tree.items()}}
        rows.append(row)
        _publish(self._manifest(task_id), json.dumps(rows, sort_keys=True).encode())
        return {"id": len(rows) - 1, "label": label, "files": len(files)}

    def _object(self, digest):
        data = (self.objects / digest).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise CheckpointError("a saved file no longer matches its checksum; nothing was restored")
        return data

    async def restore(self, task_id, number):
        rows = self.entries(task_id)
        if type(number) is not int or not 0 <= number < len(rows):
            raise CheckpointError("no such checkpoint for this task")
        want = rows[number]["tree"]
        if any(not _visible(path) for path in want):
            raise CheckpointError("the checkpoint names a hidden path; nothing was restored")
        for kind, *rest in want.values():  # check every saved file before changing anything
            if kind == "file":
                self._object(rest[0][0])
        have = _walk(self.workspace)
        root = os.open(self.workspace, _DIR)
        removed = written = unchanged = 0
        try:
            # Remove what the checkpoint did not have, or has as another kind, deepest first.
            for path in sorted(have, key=lambda p: p.count("/"), reverse=True):
                kind = have[path][0]
                if path in want and want[path][0] == kind:
                    continue
                fd, name = _parent(root, path)
                try:
                    if kind == "dir":
                        try:
                            os.rmdir(name, dir_fd=fd)
                        except OSError:
                            # Hidden or special entries keep it; a kind clash cannot be resolved.
                            if path in want:
                                raise CheckpointError(f"{path} holds files the checkpoint cannot replace")
                            continue
                    else:
                        os.unlink(name, dir_fd=fd)
                    removed += 1
                finally:
                    os.close(fd)
                await asyncio.sleep(0)
            for path in sorted(want, key=lambda p: p.count("/")):
                kind, *rest = want[path]
                fd, name = _parent(root, path, create=True)
                try:
                    if kind == "dir":
                        try:
                            os.mkdir(name, 0o755, dir_fd=fd)
                            written += 1
                        except FileExistsError:
                            unchanged += 1
                    elif kind == "link":
                        try:
                            if os.readlink(name, dir_fd=fd) == rest[0]:
                                unchanged += 1
                                continue
                            os.unlink(name, dir_fd=fd)
                        except FileNotFoundError:
                            pass
                        os.symlink(rest[0], name, dir_fd=fd)
                        written += 1
                    else:
                        digest, mode = rest[0]
                        if path in have and sha256(_read(root, path)).hexdigest() == digest:
                            if have[path][1] != mode:
                                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                                try:
                                    os.fchmod(handle, mode)
                                finally:
                                    os.close(handle)
                            unchanged += 1
                            continue
                        handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode,
                                         dir_fd=fd)
                        with os.fdopen(handle, "wb") as stream:
                            stream.write(self._object(digest))
                            os.fchmod(stream.fileno(), mode)
                        written += 1
                finally:
                    os.close(fd)
                await asyncio.sleep(0)
        finally:
            os.close(root)
        return {"restored": number, "label": rows[number]["label"], "written": written, "removed": removed,
                "unchanged": unchanged}

    # Runtime wiring ------------------------------------------------------------------

    def _wants(self, task_id):
        return self.ledger is not None and SCOPE in json.loads(self.ledger.get(task_id)["scopes"])

    async def start(self, task_id):
        """Engine start hook: the first run of a checkpointed task saves "start"."""
        if self._wants(task_id) and not self.entries(task_id):
            self.save(task_id, "start")

    def specs(self):
        from .seat_agents import CALLER

        def task():
            caller = CALLER.get()
            if caller is None:
                raise CheckpointError("checkpoints are only available inside a task")
            return caller[0]

        async def save(label):
            return self.save(task(), label)

        async def listing():
            return {"checkpoints": self.listing(task())}

        async def restore(id):
            return await self.restore(task(), id)

        return [
            ToolSpec("checkpoint.save", "Save the whole visible workspace as a named point you can restore later",
                     {"label": 80}, SCOPE, "allow", save, timeout=60),
            ToolSpec("checkpoint.list", "List this task's saved checkpoints (0 is the task's start)",
                     {}, SCOPE, "allow", listing),
            ToolSpec(NAME, "Put the whole visible workspace back exactly as it was at a checkpoint; "
                     "later changes, including new files, are removed", {"id": MAX_CHECKPOINTS - 1}, SCOPE,
                     "allow", restore, timeout=120, types={"id": "integer"}),
        ]
