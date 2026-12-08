"""Transfer an exact review as disconnected, selected-file Git history."""
import asyncio
from hashlib import sha1, sha256
import os
from pathlib import Path
import re
import tempfile
import zlib

from .checkout import _committed, _destination, _digest, _verified_content
from .execution_receipt import _private_dir
from .private_artifact import publish
from .repository import RepositoryError, _valid_path
from .workspace import Workspace

_REF = "refs/heads/review-snapshot"
_BUNDLE_LIMIT = 3 * 1024 * 1024
_SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)
_PART = re.compile(r"[A-Za-z0-9_.-]{1,120}", re.ASCII)
_GIT_CONTROL = {".gitattributes", ".gitmodules", ".gitconfig"}
_WINDOWS = {"con", "prn", "aux", "nul"} | {f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)}
_IDENTITY = b"XenTeck Review Snapshot <review@xenteck.invalid> 946684800 +0000"


def _portable(files):
    # A bundle is safe to inspect without checkout. Do not include files that
    # change how a future Git consumer interprets the snapshot.
    seen = {}
    for path, text in files.items():
        if not _valid_path(path) or "\0" in text:
            raise RepositoryError("choose portable regular text paths for Git review export")
        parts = path.split("/")
        if len(parts) > 12:
            raise RepositoryError("Git review export supports at most twelve path components")
        ancestry = []
        for part in parts:
            key = part.casefold()
            ancestry.append(part)
            prefix = "/".join(ancestry)
            folded = prefix.casefold()
            if (not _PART.fullmatch(part) or part.endswith(".") or key in _GIT_CONTROL
                    or key.split(".")[0] in _WINDOWS or seen.setdefault(folded, prefix) != prefix):
                raise RepositoryError("choose portable regular text paths for Git review export")


def _prepare_bare(directory):
    directory.mkdir(mode=0o700)
    for folder in ("objects", "refs", "refs/heads"):
        (directory / folder).mkdir(mode=0o700)
    (directory / "HEAD").write_bytes(f"ref: {_REF}\n".encode("ascii"))


def _object(directory, kind, data):
    raw = kind + b" " + str(len(data)).encode("ascii") + b"\0" + data
    oid = sha1(raw).hexdigest()  # Git on-disk object format; not review authentication.
    bucket = directory / "objects" / oid[:2]
    bucket.mkdir(mode=0o700, exist_ok=True)
    target = bucket / oid[2:]
    if not target.exists():
        target.write_bytes(zlib.compress(raw))
    return oid


def _tree(directory, files, *, store=None):
    if store is None:
        def store(kind, data):
            return _object(directory, kind, data)

    leaves = {path: store(b"blob", data) for path, data in files.items()}
    root = {}
    for path, oid in leaves.items():
        *parts, name = path.split("/")
        fields = root
        for part in parts:
            fields = fields.setdefault(part.encode("ascii"), {})
        fields[name.encode("ascii")] = oid

    def emit(fields):
        rows = []
        for name, node in sorted(fields.items(), key=lambda item: item[0] + (b"/" if isinstance(item[1], dict) else b"")):
            mode, oid = (b"40000", emit(node)) if isinstance(node, dict) else (b"100644", node)
            rows.append(mode + b" " + name + b"\0" + bytes.fromhex(oid))
        return store(b"tree", b"".join(rows))

    return emit(root), leaves


def _commit_bytes(tree, parent=None):
    header = b"tree " + tree.encode("ascii") + b"\n"
    if parent:
        header += b"parent " + parent.encode("ascii") + b"\n"
    return (header + b"author " + _IDENTITY + b"\ncommitter " + _IDENTITY + b"\n\n"
            + (b"Reviewed selected files\n" if parent else b"Selected baseline only\n"))


def _commit(directory, tree, parent=None):
    return _object(directory, b"commit", _commit_bytes(tree, parent))


async def _open_commits(repo, packed, opened, baseline, candidate):
    _prepare_bare(opened)

    async def git(*args, limit=4096):
        return await repo._capture(["--git-dir=" + str(opened), *args], limit=limit)

    head = f"{candidate} {_REF}\n".encode("ascii")
    if await git("bundle", "list-heads", str(packed)) != head:
        raise RepositoryError("Git bundle referenced an unexpected history")
    # Empty repository: no original Git objects or prerequisite history.
    if await git("bundle", "unbundle", str(packed)) != head:
        raise RepositoryError("Git could not independently reopen the exact bundle")
    (opened / _REF).write_bytes(f"{candidate}\n".encode("ascii"))
    await git("fsck", "--strict", "--no-reflogs")
    graph = f"{candidate} {baseline}\n{baseline}\n".encode("ascii")
    if await git("rev-list", "--parents", _REF) != graph:
        raise RepositoryError("Git bundle did not contain exactly the two disconnected snapshots")
    # Inspect the entire object store, not just ref history. A valid pack can
    # otherwise carry unrelated unreachable blobs.
    reachable = (await git("rev-list", "--objects", "--no-object-names", _REF, limit=100_000)).splitlines()
    packed_ids = (await git("cat-file", "--batch-all-objects", "--batch-check=%(objectname)",
                            limit=100_000)).splitlines()
    if len(reachable) != len(packed_ids) or set(reachable) != set(packed_ids):
        raise RepositoryError("Git bundle contained objects outside the reviewed snapshots")
    return git


async def _round_trip(repo, packed, opened, baseline, candidate, before, after, before_ids, after_ids):
    git = await _open_commits(repo, packed, opened, baseline, candidate)
    for oid, files, identities in ((baseline, before, before_ids), (candidate, after, after_ids)):
        tree = await git("ls-tree", "-r", "-z", oid, limit=64 * 640)
        expected = {f"100644 blob {identities[path]}\t{path}".encode("ascii") for path in files}
        rows = tree.split(b"\0")
        if rows[-1] or len(rows) != len(expected) + 1 or set(rows[:-1]) != expected:
            raise RepositoryError("Git bundle tree differed from the selected file set")
        for path, data in files.items():
            if await git("cat-file", "blob", identities[path], limit=len(data)+1) != data:
                raise RepositoryError("Git bundle file bytes differed from the exact review")


async def export_git_bundle(repo, artifact, destination, expected):
    """Publish one private Git bundle whose two commits contain selected text only."""
    if not isinstance(expected, str) or not _SHA.fullmatch(expected):
        raise ValueError("provide the exact lowercase review SHA-256")
    if not Path(destination).is_absolute():
        raise ValueError("choose a new absolute private .bundle path")
    target = _destination(repo, destination)
    if target.suffix != ".bundle" or os.path.lexists(target):
        raise ValueError("choose a new absolute private .bundle path")
    _private_dir(target.parent)
    parent = Workspace(target.parent)
    pinned_parent = parent.identity()
    review, after_text = await _verified_content(repo, artifact, expected)
    before_text = await _committed(repo, review["commit"], tuple(after_text), check_clean=True)
    if {path: _digest(text) for path, text in before_text.items()} != review["baseline"]:
        raise RepositoryError("source bytes did not match the verified review")
    for files in (before_text, after_text):
        _portable(files)
    before = {path: text.encode("utf-8") for path, text in before_text.items()}
    after = {path: text.encode("utf-8") for path, text in after_text.items()}
    try:
        async with asyncio.timeout(45):
            with tempfile.TemporaryDirectory(prefix=".xenteck-git-review-", dir=target.parent) as scratch:
                scratch = Path(scratch)
                created = scratch / "created.git"
                _prepare_bare(created)
                old_tree, before_ids = _tree(created, before)
                new_tree, after_ids = _tree(created, after)
                baseline = _commit(created, old_tree)
                candidate = _commit(created, new_tree, baseline)
                (created / _REF).write_bytes(f"{candidate}\n".encode("ascii"))
                packed = scratch / "selected.bundle"
                await repo._capture(["--git-dir=" + str(created), "bundle", "create", str(packed), _REF], limit=4096)
                with packed.open("rb") as stream:
                    raw = stream.read(_BUNDLE_LIMIT + 1)
                if not 0 < len(raw) <= _BUNDLE_LIMIT:
                    raise RepositoryError("private Git bundle exceeded its byte limit")
                await _round_trip(repo, packed, scratch / "opened.git", baseline, candidate,
                                  before, after, before_ids, after_ids)
                with packed.open("rb") as stream:
                    if stream.read(_BUNDLE_LIMIT + 1) != raw:
                        raise RepositoryError("Git bundle bytes changed during independent verification")
                if await _verified_content(repo, artifact, expected) != (review, after_text):
                    raise RepositoryError("source review changed before Git bundle publication")
                _private_dir(target.parent)
                if parent.identity() != pinned_parent:
                    raise RepositoryError("private destination directory changed before publication")
                publish(target, raw)
    except TimeoutError:
        raise RepositoryError("private Git review export exceeded its time limit") from None
    return {"source_commit": review["commit"], "review_sha256": expected,
            "snapshot_base": baseline, "snapshot_tip": candidate, "snapshot_ref": _REF,
            "changed_files": len(review["changes"]), "selected_files": len(after),
            "bundle_sha256": sha256(raw).hexdigest(), "bytes": len(raw), "promotable_branch": False}
