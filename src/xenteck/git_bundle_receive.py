"""Reopen a trusted XenTeck review export in a new private bare Git repository."""
import argparse
import asyncio
from hashlib import sha1, sha256
import hmac
import json
import os
import re
import shutil
import stat
from uuid import uuid4

from .checkout import _MAX_TOTAL
from .git_snapshot import _absent, _private, _write
from .local_paths import _file_stamp, _folder_at, _path, _root, _stamp
from .move_transition import _rename_no_replace
from .repository import Repository, RepositoryError
from .review_git_bundle import _BUNDLE_LIMIT, _REF, _SHA, _commit_bytes, _open_commits, _portable, _tree
from .workspace import MAX_FILE, Workspace

_OID = re.compile(r"[a-f0-9]{40}", re.ASCII)
_DEST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,89}\.git", re.ASCII)
_ROW = re.compile(rb"100644 blob ([a-f0-9]{40})\t([^\x00]+)")
_BARE_CONFIG = b"[core]\n\trepositoryformatversion = 0\n\tbare = true\n"


def _read(path, expected):
    with _root(path.parent) as owner:
        _private(owner)
        fd = os.open(path.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=owner)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or not 1 <= info.st_size <= _BUNDLE_LIMIT):
                raise ValueError("select one bounded private regular Git bundle (0600)")
            stamp = _file_stamp(info)
            with open(f"/proc/self/fd/{fd}", "rb") as stream:
                raw = stream.read(_BUNDLE_LIMIT + 1)
                if (len(raw) != info.st_size or _file_stamp(os.fstat(stream.fileno())) != stamp
                        or _file_stamp(os.stat(path.name, dir_fd=owner, follow_symlinks=False)) != stamp):
                    raise ValueError("bundle changed during capture")
        finally:
            os.close(fd)
    if not hmac.compare_digest(sha256(raw).hexdigest(), expected):
        raise ValueError("bundle bytes do not match the independently reviewed SHA-256")
    return raw


def _check_header(raw, tip):
    ref = f"{tip} {_REF}\n\n".encode("ascii")
    for header in (b"# v2 git bundle\n", b"# v3 git bundle\n@object-format=sha1\n"):
        if raw.startswith(header + ref):
            offset = len(header) + len(ref)
            pack = raw[offset:]
            objects = int.from_bytes(pack[8:12], "big")
            if (len(pack) > 32 and pack[:8] in {b"PACK\0\0\0\x02", b"PACK\0\0\0\x03"}
                    and 4 <= objects <= 1600 and sha1(pack[:-20]).digest() == pack[-20:]):
                return
    raise ValueError("bundle must have one exact XenTeck ref, bounded SHA-1 pack and no prerequisites")


def _oid(kind, data):
    return sha1(kind + b" " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


async def _read_commit(git, commit, parent=None):
    rows = (await git("ls-tree", "-r", "-z", commit, limit=64 * 640)).split(b"\0")
    if rows[-1] or not 1 <= len(rows) - 1 <= 64:
        raise RepositoryError("import requires one to 64 selected regular text files")
    files, decoded, total = {}, {}, 0
    for row in rows[:-1]:
        match = _ROW.fullmatch(row)
        if not match:
            raise RepositoryError("import requires only ordinary reviewed Git blobs")
        path = match[2].decode("ascii")
        if path in files:
            raise RepositoryError("duplicate path in imported Git tree")
        digest = match[1].decode("ascii")
        data = await git("cat-file", "blob", digest, limit=MAX_FILE)
        total += len(data)
        if total > _MAX_TOTAL or _oid(b"blob", data) != digest:
            raise RepositoryError("imported Git bytes exceed review bounds or disagree with object ID")
        files[path], decoded[path] = data, data.decode("utf-8")
    _portable(decoded)
    tree, _ = _tree(None, files, store=_oid)
    if await git("cat-file", "commit", commit, limit=1024) != _commit_bytes(tree, parent):
        raise RepositoryError("Git commit or tree differs from the canonical XenTeck snapshot")
    return files


def _sync_repository(path):
    for directory, _, names in os.walk(path, topdown=False):
        with _root(_path(directory)) as fd:
            for name in names:
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    info = os.fstat(handle)
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError("Git import produced an unexpected filesystem entry")
                    os.fsync(handle)
                finally:
                    os.close(handle)
            os.fsync(fd)


def _existing_git(path):
    marker = path / ".git"
    if marker.is_symlink() or marker.is_file() or (marker / "HEAD").is_file():
        return True
    return all(os.path.lexists(path / name) for name in ("HEAD", "objects", "refs"))


async def receive(source, output, bundle_sha256, baseline, tip, *, expect=None, git=None):
    source, output = _path(source), _path(output)
    if (source.suffix != ".bundle" or not _DEST.fullmatch(output.name)
            or not _SHA.fullmatch(bundle_sha256) or any(not _OID.fullmatch(x) for x in (baseline, tip))
            or baseline == tip):
        raise ValueError("select a private .bundle, a new .git target and exact reviewed IDs")
    if any(_existing_git(p) for p in output.parents):
        raise ValueError("choose a destination outside existing Git repositories")
    raw = _read(source, bundle_sha256)
    _check_header(raw, tip)
    with _root(output.parent) as parent:
        anchor = _private(parent)
        _absent(parent, output.name)
        view = {"schema": "verified-review-git-receive-v1", "bundle_sha256": bundle_sha256,
                "snapshot_base": baseline, "snapshot_tip": tip, "snapshot_ref": _REF,
                "bytes": len(raw), "promotable_branch": False}
        metadata = view | {"destination": [str(output), anchor]}
        pin = sha256(json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
        view |= {"review_sha256": pin}
        if expect is None:
            return view | {"status": "preview_no_git"}
        if not _SHA.fullmatch(expect) or not hmac.compare_digest(expect, pin):
            raise ValueError("bundle import fingerprint changed since destination review")
        if not git or not os.path.isabs(git):
            raise ValueError("configure an absolute trusted Git executable")
        temp = ".xenteck-git-receive-" + uuid4().hex
        os.mkdir(temp, mode=0o700, dir_fd=parent)
        stage = output.parent / temp
        published = False
        try:
            async with asyncio.timeout(45):
                with _folder_at(parent, temp) as staging:
                    _write(staging, "review.bundle", raw)
                    runner = Repository(Workspace(stage), git)
                    opened = stage / "repository.git"
                    run = await _open_commits(runner, stage / "review.bundle", opened, baseline, tip)
                    before = await _read_commit(run, baseline)
                    after = await _read_commit(run, tip, baseline)
                    if before.keys() != after.keys() or before == after:
                        raise RepositoryError("import requires a change within the same selected files")
                    with _folder_at(staging, "repository.git") as built:
                        identity = _stamp(os.fstat(built))
                        _write(built, "config", _BARE_CONFIG)
                        if await run("rev-parse", "--is-bare-repository") != b"true\n" or await run("remote"):
                            raise RepositoryError("import did not create a disconnected bare repository")
                        _sync_repository(opened)
                        if _read(source, bundle_sha256) != raw:
                            raise ValueError("bundle changed before publication")
                        with _root(output.parent) as current:
                            if _private(current) != anchor:
                                raise ValueError("bundle destination parent changed")
                        _rename_no_replace(staging, "repository.git", parent, output.name)
                        published = True
                os.fsync(parent)
                with _root(output.parent) as current, _folder_at(current, output.name) as observed:
                    if _private(current) != anchor or _private(observed) != identity:
                        raise ValueError("could not verify the published repository")
        except TimeoutError:
            raise RepositoryError("private Git import exceeded its time limit") from None
        except (OSError, ValueError, RepositoryError):
            if published:
                raise ValueError("publication could not be confirmed; inspect the destination before retrying") from None
            raise
        finally:
            shutil.rmtree(temp, dir_fd=parent)
    return view | {"status": "imported_bare", "selected_files": len(before),
                   "changed_files": sum(before[p] != after[p] for p in before)}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck git-bundle-receive", description=__doc__)
    parser.add_argument("bundle")
    parser.add_argument("--bundle-sha256", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--tip", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--approve", help="Exact destination review SHA-256; otherwise preview without Git")
    parser.add_argument("--git", default=shutil.which("git", path=os.defpath))
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        result = asyncio.run(receive(args.bundle, args.destination, args.bundle_sha256, args.base, args.tip,
                                     expect=args.approve, git=args.git))
    except (OSError, UnicodeError):
        parser.exit(2, "cannot access the selected private bundle or portable destination\n")
    except (ValueError, RepositoryError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result))
    return 0
