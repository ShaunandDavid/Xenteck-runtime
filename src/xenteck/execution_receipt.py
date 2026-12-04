"""Private, metadata-only receipts for one operator-approved test execution."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from .private_artifact import publish

_HEX = re.compile("[0-9a-f]{64}")
_ID = re.compile("[0-9a-f]{32}")
_CODES = {"passed": 0, "failed": 1, "no_tests": 2, "error": 2, "cancelled": 130}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _private_dir(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or path.resolve() != path
            or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise ValueError("receipt directory must be a private, real operator-owned directory")


def _read(directory, name):
    with os.fdopen(os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError("invalid private receipt file")
        data = stream.read(4097)
        if len(data) > 4096:
            raise ValueError("receipt exceeds its byte limit")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("invalid receipt record")
    return value


def _write(directory, name, record):
    publish(directory / name, (json.dumps(record, sort_keys=True) + "\n").encode())


class ExecutionReceipt:
    def __init__(self, directory, workspace, snapshot):
        self.directory = Path(directory).absolute()
        if self.directory.resolve() != self.directory or self.directory.is_relative_to(workspace.root.resolve()):
            raise ValueError("receipt must be outside the project workspace and use a real path")
        _private_dir(self.directory.parent)
        self.directory.mkdir(mode=0o700)
        self.run_id = uuid4().hex
        self.observed_bytes = 0
        self.output = sha256()
        _write(self.directory, "start.json", {"version": 1, "run_id": self.run_id, "snapshot": snapshot,
                                              "started_at": _now()})
        self._sync_directory(self.directory)
        self._sync_directory(self.directory.parent)

    @staticmethod
    def _sync_directory(directory):
        with_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(with_fd)
        finally:
            os.close(with_fd)

    def bind(self, container_id, endpoint):
        if not _HEX.fullmatch(container_id) or not _HEX.fullmatch(endpoint):
            raise ValueError("invalid container binding")
        _write(self.directory, "container.json", {"run_id": self.run_id, "container_id": container_id,
                                                  "endpoint_sha256": endpoint})
        self._sync_directory(self.directory)

    def observe(self, text):
        data = text.encode("utf-8")
        self.output.update(data)
        self.observed_bytes += len(data)

    def finish(self, state):
        if state not in _CODES:
            raise ValueError("invalid execution state")
        _write(self.directory, "result.json",
               {"run_id": self.run_id, "state": state, "exit_code": _CODES[state], "ended_at": _now(),
                "observed_utf8_bytes": self.observed_bytes, "observed_utf8_sha256": self.output.hexdigest()})
        self._sync_directory(self.directory)


def read_receipt(path):
    directory = Path(path).absolute()
    _private_dir(directory)
    start = _read(directory, "start.json")
    if (set(start) != {"version", "run_id", "snapshot", "started_at"} or start.get("version") != 1
            or not _ID.fullmatch(str(start.get("run_id", "")))
            or not _HEX.fullmatch(str(start.get("snapshot", "")))
            or not isinstance(start["started_at"], str)):
        raise ValueError("invalid start receipt")
    try:
        result = _read(directory, "result.json")
    except FileNotFoundError:
        return start | {"state": "incomplete"}
    if (set(result) != {"run_id", "state", "exit_code", "ended_at",
                         "observed_utf8_bytes", "observed_utf8_sha256"}
            or result["run_id"] != start["run_id"]
            or not isinstance(result["state"], str) or result["state"] not in _CODES
            or type(result["exit_code"]) is not int or result["exit_code"] != _CODES[result["state"]]
            or not isinstance(result["ended_at"], str)
            or type(result["observed_utf8_bytes"]) is not int or result["observed_utf8_bytes"] < 0
            or not _HEX.fullmatch(str(result["observed_utf8_sha256"]))):
        raise ValueError("invalid result receipt")
    return start | result


def socket_identity(path):
    """Bind observation to the same local socket inode, not merely a reusable name."""
    resolved = Path(path).resolve(strict=True)
    info = resolved.stat()
    if not stat.S_ISSOCK(info.st_mode):
        raise OSError("not a local Docker socket")
    return sha256(os.fsencode(resolved) + f"\0{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}".encode()).hexdigest()


def backend_binding(path, run_id):
    directory = Path(path).absolute()
    _private_dir(directory)
    try:
        value = _read(directory, "container.json")
    except FileNotFoundError:
        return None
    if (set(value) != {"run_id", "container_id", "endpoint_sha256"} or value["run_id"] != run_id
            or not _HEX.fullmatch(str(value["container_id"])) or not _HEX.fullmatch(str(value["endpoint_sha256"]))):
        raise ValueError("invalid container binding")
    return value
