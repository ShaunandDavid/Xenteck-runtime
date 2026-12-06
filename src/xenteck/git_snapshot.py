"""Materialize explicitly selected committed text for isolated testing."""
from contextlib import ExitStack
from hashlib import sha256
import hmac
import json
import os
import re
import shutil
import stat
from uuid import uuid4

from .local_paths import _folder_at, _path, _root, _stamp
from .move_transition import _rename_no_replace
from .repository import _valid_path

_FILE_LIMIT = 16
_MAX_BLOB_BYTES = 256 * 1024
_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)
_PART = re.compile(r"[A-Za-z0-9_.-]{1,95}", re.ASCII)
_WINDOWS = {"con", "prn", "aux", "nul"} | {f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)}
_PROTECTED = {".gitattributes", ".gitignore", ".gitmodules", ".netrc", ".npmrc",
              ".pypirc", ".dockerconfigjson", "credentials", "secrets"}


def _selection(paths):
    if not 1 <= len(paths) <= _FILE_LIMIT or len(set(paths)) != len(paths):
        raise ValueError("choose between one and sixteen distinct exact files")
    folded = set()
    for path in paths:
        if (not _valid_path(path) or len(path.split("/")) > 12
                or any(not _PART.fullmatch(part) or part.endswith(".")
                       or part.casefold().split(".")[0] in _WINDOWS for part in path.split("/"))):
            raise ValueError("choose portable confined repository file paths")
        parts = path.casefold().split("/")
        if (any(part in _PROTECTED or part.startswith((".git", "id_rsa", "id_ed25519"))
                or part.endswith((".pem", ".key", ".p12", ".pfx")) for part in parts)
                or path.casefold() in folded):
            raise ValueError("protected or aliased repository path is not selectable")
        folded.add(path.casefold())
    # Distinct files must not share a platform-ambiguous directory spelling.
    prefixes = {}
    for path in paths:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            original = prefixes.setdefault(prefix.casefold(), prefix)
            if original != prefix:
                raise ValueError("protected or aliased repository path is not selectable")
    return sorted(paths)


def _private(fd):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("choose a private operator-owned destination parent (0700)")
    return _stamp(info)


def _new_directory(parent, name):
    os.mkdir(name, mode=0o700, dir_fd=parent)


def _write(parent, name, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=parent), "wb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _stage_file(root, path, data):
    parts = path.split("/")
    with ExitStack() as owned:
        fd = root
        for part in parts[:-1]:
            try:
                _new_directory(fd, part)
            except FileExistsError:
                pass  # Created only by us inside the private staging directory.
            os.fsync(fd)
            fd = owned.enter_context(_folder_at(fd, part))
        _write(fd, parts[-1], data)
        os.fsync(fd)


def _absent(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("snapshot destination already exists")


def _encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


async def snapshot_files(repo, head, paths, *, output=None, expect=None):
    paths = _selection(paths)
    if (output is None) != (expect is None) or (expect is not None and (not isinstance(expect, str) or not _PIN.fullmatch(expect))):
        raise ValueError("staging requires both a fresh output path and an exact review SHA-256")
    identity = repo._gitdir_identity()
    base_tip = await repo.head_pin()
    if head != base_tip:
        raise ValueError("current Git HEAD does not match the selected commit")

    async def recheck():
        if await repo.head_pin() != base_tip or repo._gitdir_identity() != identity:
            raise ValueError("Git HEAD changed during snapshot preparation")

    assets, data, total = [], {}, 0
    for path in paths:
        record = repo._blob_id(await repo._git("ls-tree", "-z", base_tip, "--", path, limit=4096,
                                             reject_diagnostics=True), path, True)
        if record is None:
            raise ValueError("selected file does not exist in the pinned commit")
        mode, oid = record
        oid = repo._required_oid(oid, len(base_tip))
        contents = "".join(await repo._branch_text(oid, len(base_tip), allow_crlf=True)).encode("utf-8")
        total += len(contents)
        if total > _MAX_BLOB_BYTES:
            raise ValueError("selected committed files exceed the aggregate snapshot limit")
        data[path] = contents
        assets.append({"path": path, "git_mode": mode.decode("ascii"), "git_oid": oid,
                       "sha256": sha256(contents).hexdigest(), "bytes": len(contents)})
    manifest = {"version": 1, "head": base_tip, "files": assets}
    digest = sha256(_encoded(manifest | {"checkout": repo.identity, "git_directory": identity})).hexdigest()
    review = manifest | {"review_sha256": digest}
    await recheck()
    if output is None:
        return review | {"status": "preview"}
    if not hmac.compare_digest(expect, digest):
        raise ValueError("committed file snapshot changed since review")
    output = _path(output)
    if (not _PART.fullmatch(output.name) or output.name.startswith(".")
            or output.is_relative_to(repo.root) or repo.root.is_relative_to(output)):
        raise ValueError("choose a new snapshot outside the source checkout")

    with _root(output.parent) as parent:
        anchor = _private(parent)
        _absent(parent, output.name)
        temp = ".xenteck-git-snapshot-" + uuid4().hex
        _new_directory(parent, temp)
        published = False
        try:
            with _folder_at(parent, temp) as stage:
                staged = _stamp(os.fstat(stage))
                _new_directory(stage, "workspace")
                with _folder_at(stage, "workspace") as workspace:
                    for path in paths:
                        _stage_file(workspace, path, data[path])
                    os.fsync(workspace)
                _write(stage, "snapshot.json", _encoded(review))
                os.fsync(stage)
                await recheck()
                with _root(output.parent) as current:
                    if _private(current) != anchor:
                        raise ValueError("snapshot destination directory changed")
                _rename_no_replace(parent, temp, parent, output.name)
                published = True
            os.fsync(parent)
            with _root(output.parent) as current, _folder_at(current, output.name) as visible:
                if _private(current) != anchor or _private(visible) != staged:
                    raise ValueError("could not verify published snapshot; inspect the destination before retrying")
        finally:
            if not published:
                shutil.rmtree(temp, dir_fd=parent)
    return review | {"status": "staged"}
