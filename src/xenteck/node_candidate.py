"""Internal dry-run staging for the generated Node selection rehearsal.

There is no public command or execution consumer. A preview digest is content
evidence, not a credential or permission to execute an archive.
"""
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from .node_tests import SnapshotMismatch, _SHA, _capture
from .private_artifact import publish

_MANIFEST = "selection.json"
_LIMIT = 320 * 1024
_MODE = (stat.S_IFREG | 0o600) << 16


def _private_target(path):
    path = Path(path)
    if (not path.is_absolute() or path.parent.resolve(strict=True) != path.parent
            or not re.fullmatch(r"[A-Za-z0-9_-]+\.zip", path.name)):
        raise ValueError("use a real absolute private candidate ZIP path")
    parent = path.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
        raise ValueError("candidate parent must be private and owned by the operator")
    return path


def _metadata(report):
    return (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _pack(entries):
    target = BytesIO()
    with ZipFile(target, "w", allowZip64=False) as archive:
        for name, data in entries.items():
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = _MODE
            archive.writestr(info, data, compress_type=ZIP_STORED)
    data = target.getvalue()
    if len(data) > _LIMIT:
        raise ValueError("candidate exceeds its byte cap")
    return data


def _verify_archive(path, report):
    """Independently re-read stored bytes and match the exact expected manifest."""
    target = _private_target(path)
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > _LIMIT):
            raise ValueError("invalid private candidate file")
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError("candidate exceeds its byte cap")
    rows = report["manifest"]["files"]
    expected_metadata = _metadata(report)
    expected = {_MANIFEST: len(expected_metadata), **{row["path"]: row["bytes"] for row in rows}}
    try:
        with ZipFile(BytesIO(raw)) as archive:
            files = archive.infolist()
            if archive.comment or [entry.filename for entry in files] != list(expected):
                raise ValueError("unexpected candidate archive file list")
            for entry in files:
                if (entry.orig_filename != entry.filename or entry.compress_type != ZIP_STORED or entry.flag_bits != 0
                        or entry.extra or entry.comment or entry.create_system != 3
                        or entry.external_attr != _MODE
                        or entry.file_size != expected[entry.filename] or entry.compress_size != entry.file_size):
                    raise ValueError("unexpected candidate entry metadata")
            if archive.read(_MANIFEST) != expected_metadata:
                raise ValueError("candidate selection manifest disagrees with the reviewed preview")
            for row in rows:
                if sha256(archive.read(row["path"])).hexdigest() != row["sha256"]:
                    raise ValueError("candidate bytes disagree with the reviewed preview")
    except BadZipFile as exc:
        raise ValueError("invalid candidate archive") from exc
    return sha256(raw).hexdigest()


async def _stage(workspace, sources, tests, expected_sha, destination):
    """Publish a fresh private archive from the same byte set whose hash matched."""
    if not _SHA.fullmatch(expected_sha):
        raise ValueError("provide the reviewed lowercase SHA-256")
    target = _private_target(destination)
    root = workspace.root.resolve(strict=True)
    if target.parent.is_relative_to(root) or root.is_relative_to(target.parent):
        raise ValueError("use a separate private candidate directory outside the workspace")
    report, contents = await _capture(workspace, sources, tests)
    if not compare_digest(report["snapshot_sha256"], expected_sha):
        raise SnapshotMismatch("selection, workspace or bytes changed; preview again")
    packed = _pack({_MANIFEST: _metadata(report), **contents})
    publish(target, packed)
    verified = _verify_archive(target, report)
    if verified != sha256(packed).hexdigest():
        raise ValueError("stored candidate changed during staging")
    return report | {"archive_sha256": verified}
