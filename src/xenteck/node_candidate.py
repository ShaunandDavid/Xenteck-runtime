"""Private staging and offline metadata verification, without an execution consumer.

A preview digest is content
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

from .node_tests import SnapshotMismatch, _MAX_TOTAL, _SHA, _capture, _fingerprint, _paths
from .workspace import MAX_FILE
from .private_artifact import publish

_MANIFEST = "selection.json"
_LIMIT = 320 * 1024
_MANIFEST_LIMIT = 16 * 1024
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


def _read_archive(path):
    target = _private_target(path)
    with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > _LIMIT):
            raise ValueError("invalid private candidate file")
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError("candidate exceeds its byte cap")
    return raw


def _entry(info, size):
    if (info.orig_filename != info.filename or info.compress_type != ZIP_STORED or info.flag_bits != 0
            or info.extra or info.comment or info.create_system != 3 or info.external_attr != _MODE
            or info.file_size != size or info.compress_size != size):
        raise ValueError("unexpected candidate entry metadata")


def _check_contents(archive, report):
    rows = report["manifest"]["files"]
    expected_metadata = _metadata(report)
    expected = {_MANIFEST: len(expected_metadata), **{row["path"]: row["bytes"] for row in rows}}
    files = archive.infolist()
    if archive.comment or [entry.filename for entry in files] != list(expected):
        raise ValueError("unexpected candidate archive file list")
    for entry in files:
        _entry(entry, expected[entry.filename])
    if archive.read(_MANIFEST) != expected_metadata:
        raise ValueError("candidate selection manifest disagrees with the reviewed preview")
    contents = {_MANIFEST: expected_metadata}
    for row in rows:
        data = archive.read(row["path"])
        if b"\0" in data or len(data) != row["bytes"] or sha256(data).hexdigest() != row["sha256"]:
            raise ValueError("candidate bytes disagree with the reviewed preview")
        data.decode("utf-8")
        contents[row["path"]] = data
    return contents


def _verify_archive(path, report):
    """Independently re-read stored bytes and match the exact expected manifest."""
    raw = _read_archive(path)
    try:
        with ZipFile(BytesIO(raw)) as archive:
            _check_contents(archive, report)
    except BadZipFile as exc:
        raise ValueError("invalid candidate archive") from exc
    return sha256(raw).hexdigest()


def _digest(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _decode_manifest(raw):
    report = json.loads(raw.decode("ascii"))
    if (not isinstance(report, dict) or set(report) != {"manifest", "snapshot_sha256", "execution_enabled"}
            or report["execution_enabled"] is not False or not _digest(report["snapshot_sha256"])):
        raise ValueError("invalid candidate review schema")
    manifest = report["manifest"]
    if (not isinstance(manifest, dict)
            or set(manifest) != {"files", "purpose", "schema_version", "total_bytes", "workspace_sha256"}
            or manifest["purpose"] != "node_test_selection_preview"
            or type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1
            or not _digest(manifest["workspace_sha256"]) or not isinstance(manifest["files"], list)
            or type(manifest["total_bytes"]) is not int):
        raise ValueError("invalid candidate manifest schema")
    rows = manifest["files"]
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"path", "role", "bytes", "sha256"}
                or not isinstance(row["path"], str) or row["role"] not in ("source", "test")
                or type(row["bytes"]) is not int or not 0 <= row["bytes"] <= MAX_FILE
                or not _digest(row["sha256"])):
            raise ValueError("invalid candidate file metadata")
    selected = _paths([row["path"] for row in rows if row["role"] == "source"],
                      [row["path"] for row in rows if row["role"] == "test"])
    total = sum(row["bytes"] for row in rows)
    if (selected != [(row["path"], row["role"]) for row in rows]
            or total != manifest["total_bytes"] or total > _MAX_TOTAL or _metadata(report) != raw
            or _fingerprint(manifest) != report["snapshot_sha256"]):
        raise ValueError("candidate manifest is inconsistent with its selection")
    return report


def inspect_candidate(path, expected_archive, expected_snapshot):
    """Read metadata only using two separately supplied content digests."""
    if not _digest(expected_archive) or not _digest(expected_snapshot):
        raise ValueError("provide separate lowercase archive and snapshot SHA-256 digests")
    raw = _read_archive(path)
    actual = sha256(raw).hexdigest()
    if not compare_digest(actual, expected_archive):
        raise SnapshotMismatch("candidate archive does not match its expected SHA-256")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            files = archive.infolist()
            if not files or files[0].filename != _MANIFEST or not 0 < files[0].file_size <= _MANIFEST_LIMIT:
                raise ValueError("missing or oversized candidate manifest")
            _entry(files[0], files[0].file_size)
            report = _decode_manifest(archive.read(files[0]))
            if not compare_digest(report["snapshot_sha256"], expected_snapshot):
                raise SnapshotMismatch("candidate snapshot does not match the reviewed SHA-256")
            if _pack(_check_contents(archive, report)) != raw:
                raise ValueError("candidate uses a noncanonical ZIP layout")
    except (BadZipFile, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid candidate archive or manifest") from exc
    return {"status": "candidate_verified", **report, "archive_sha256": actual}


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
