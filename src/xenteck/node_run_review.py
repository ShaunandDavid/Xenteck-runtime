"""A private, expiring Node review request; deliberately not an approval or launcher."""
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import stat
from time import time
from uuid import uuid4

from .js_parser_image import BASE
from .node_candidate import _digest, inspect_candidate
from .node_tests import SnapshotMismatch, _canonical
from .private_artifact import publish

_TTL = 600
_CAP = 4096
_ID = re.compile(r"[0-9a-f]{32}")


def _policy():
    """Prospective constrained work only; no daemon or executable is selected."""
    return {
        "profile": "node_explicit_test_plan_v1", "workload": "node:test_selected_cjs_mjs",
        "backend_family": "local_linux_oci", "base_image_digest": BASE,
        "backend_enrolled": False, "workspace_mounts": False, "read_only": True,
        "network": "none", "credentials": False, "no_new_privileges": True,
        "capabilities": "drop_all", "uid": 65534, "gid": 65534, "pids": 64,
        "memory_bytes": 256 * 1024 * 1024, "cpu_count": 1, "timeout_seconds": 12,
        "output_bytes": 8192,
    }


def _path(value):
    path = Path(value)
    if (not path.is_absolute() or path.parent.resolve(strict=True) != path.parent
            or not re.fullmatch(r"[A-Za-z0-9_-]+\.json", path.name)):
        raise ValueError("use a real absolute private review JSON path")
    meta = path.parent.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
        raise ValueError("review directory must be private and owner-controlled")
    return path


def _bytes(body):
    return _canonical(body) + b"\n"


def _read(path):
    with os.fdopen(os.open(_path(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        stat_info = os.fstat(f.fileno())
        if (not stat.S_ISREG(stat_info.st_mode) or stat_info.st_nlink != 1
                or stat_info.st_uid != os.geteuid() or stat_info.st_mode & 0o077):
            raise ValueError("invalid private review file")
        raw = f.read(_CAP + 1)
    if len(raw) > _CAP:
        raise ValueError("review request is oversized")
    return raw


def _body(candidate, request_id, issued):
    return {
        "schema_version": 1, "purpose": "node_test_run_review_only", "request_id": request_id,
        "issued_unix": issued, "expires_unix": issued + _TTL,
        "candidate": {"archive_sha256": candidate["archive_sha256"],
                      "snapshot_sha256": candidate["snapshot_sha256"],
                      "workspace_sha256": candidate["manifest"]["workspace_sha256"]},
        "policy": _policy(), "authorization": "not_granted", "execution_enabled": False,
    }


def _reply(status, body, raw, candidate):
    return {"status": status, "review": body, "review_sha256": sha256(raw).hexdigest(),
            "files": candidate["manifest"]["files"]}


def prepare_review(archive, expected_archive, expected_snapshot, destination, *, clock=time):
    candidate = inspect_candidate(archive, expected_archive, expected_snapshot)
    body = _body(candidate, uuid4().hex, int(clock()))
    raw = _bytes(body)
    target = _path(destination)
    publish(target, raw)
    if _read(target) != raw:
        raise ValueError("saved run review changed during publication")
    return _reply("run_review_prepared", body, raw, candidate)


def inspect_review(archive, review_path, expected_review, *, clock=time):
    if not _digest(expected_review):
        raise ValueError("provide the independently reviewed lowercase review SHA-256")
    raw = _read(review_path)
    if not compare_digest(sha256(raw).hexdigest(), expected_review):
        raise SnapshotMismatch("run review digest changed; prepare a new run review")
    try:
        body = json.loads(raw.decode("ascii"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid run review JSON") from exc
    if not isinstance(body, dict) or set(body) != {
        "schema_version", "purpose", "request_id", "issued_unix", "expires_unix",
        "candidate", "policy", "authorization", "execution_enabled",
    }:
        raise ValueError("invalid run review schema")
    request_id, issued, expires = body["request_id"], body["issued_unix"], body["expires_unix"]
    if (not isinstance(request_id, str) or not _ID.fullmatch(request_id)
            or type(issued) is not int or type(expires) is not int or expires != issued + _TTL):
        raise ValueError("invalid run review time or identity")
    now = int(clock())
    if not 0 <= issued <= now < expires:
        raise SnapshotMismatch("run review is not current; prepare a new run review")
    if (body["policy"] != _policy() or body["authorization"] != "not_granted"
            or body["execution_enabled"] is not False):
        raise ValueError("run review does not match the current no-authority policy")
    binding = body["candidate"]
    if not isinstance(binding, dict) or set(binding) != {"archive_sha256", "snapshot_sha256", "workspace_sha256"}:
        raise ValueError("invalid run review candidate binding")
    candidate = inspect_candidate(archive, binding["archive_sha256"], binding["snapshot_sha256"])
    expected = _body(candidate, request_id, issued)
    if _bytes(expected) != raw:
        raise ValueError("run review context does not match the verified candidate and policy")
    return _reply("run_review_verified_not_authorized", expected, raw, candidate)
