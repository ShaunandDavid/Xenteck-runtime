"""Private, metadata-only receipts for one operator-approved test execution."""

from datetime import datetime, timezone
from hashlib import sha256
from itertools import islice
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
    return info


def receipt_store_identity(path):
    """Bind an already selected private receipt store to its directory identity."""
    root = Path(path)
    if not root.is_absolute():
        raise ValueError("expected an absolute receipt store")
    info = _private_dir(root)
    return info.st_dev, info.st_ino


def _marker(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read(directory, name, *, dir_fd=None, observed=None):
    entry = name if dir_fd is not None else directory / name
    with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError("invalid private receipt file")
        data = stream.read(4097)
        if len(data) > 4096:
            raise ValueError("receipt exceeds its byte limit")
        if observed is not None:
            observed[name] = _marker(info)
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
    return _decode_receipt(lambda name: _read(directory, name))


def _decode_receipt(read):
    start = read("start.json")
    if (set(start) != {"version", "run_id", "snapshot", "started_at"} or start.get("version") != 1
            or not _ID.fullmatch(str(start.get("run_id", "")))
            or not _HEX.fullmatch(str(start.get("snapshot", "")))
            or not isinstance(start["started_at"], str)):
        raise ValueError("invalid start receipt")
    try:
        result = read("result.json")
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


_INDEX_SCAN_LIMIT = 128
_INDEX_ROW_LIMIT = 24
_RECEIPT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_UTC_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00")


def _review_time(value):
    if not isinstance(value, str) or not _UTC_TIME.fullmatch(value):
        raise ValueError("invalid receipt timestamp")
    return datetime.fromisoformat(value)


def _review_row(root, name):
    receipt = read_receipt(root / name)
    if not isinstance(receipt["run_id"], str) or not isinstance(receipt["snapshot"], str):
        raise ValueError("invalid receipt identity")
    started = _review_time(receipt["started_at"])
    state = receipt["state"]
    row = {"receipt": name, "run_id": receipt["run_id"], "started_at": receipt["started_at"], "state": state}
    if state != "incomplete":
        _review_time(receipt["ended_at"])
        row.update(ended_at=receipt["ended_at"], exit_code=receipt["exit_code"])
    return started, row, receipt["snapshot"]


def validate_receipt_name(name):
    if not _RECEIPT_NAME.fullmatch(name):
        raise ValueError("choose one immediate receipt name")


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_receipt_store(root, identity):
    fd = os.open(root, _DIR_FLAGS)
    try:
        info = os.fstat(fd)
        if ((info.st_dev, info.st_ino) != identity or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise ValueError("receipt store changed")
        return fd
    except BaseException:
        os.close(fd)
        raise


class _ReceiptMissing(FileNotFoundError):
    """Only the requested directory was absent, not one of its metadata files."""


def _bound_record(store_fd, name):
    try:
        directory_fd = os.open(name, _DIR_FLAGS, dir_fd=store_fd)
    except FileNotFoundError:
        raise _ReceiptMissing from None
    try:
        info = os.fstat(directory_fd)
        observed = {}
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("invalid receipt directory")
        record = _decode_receipt(
            lambda entry: _read(None, entry, dir_fd=directory_fd, observed=observed))
        for entry, marker in observed.items():
            if _marker(os.stat(entry, dir_fd=directory_fd, follow_symlinks=False)) != marker:
                raise ValueError("receipt metadata changed")
        if (_marker(os.stat(name, dir_fd=store_fd, follow_symlinks=False)) != _marker(info)
                or type(record["version"]) is not int or not isinstance(record["snapshot"], str)
                or not isinstance(record["run_id"], str)):
            raise ValueError("invalid receipt identity")
        _review_time(record["started_at"])
        if record["state"] != "incomplete":
            _review_time(record["ended_at"])
        return record
    finally:
        os.close(directory_fd)


def selected_receipt_snapshot(path, name, identity):
    """Read only start/result from one named private record, with no backend observation."""
    validate_receipt_name(name)
    root = Path(path)
    if receipt_store_identity(root) != identity:
        raise ValueError("receipt store changed")
    with_fd = _open_receipt_store(root, identity)
    try:
        try:
            record = _bound_record(with_fd, name)
            result = (record["state"], record["snapshot"])
        except _ReceiptMissing:
            result = ("missing", None)
        except (OSError, ValueError, RecursionError):
            result = ("corrupt", None)
        if receipt_store_identity(root) != identity:
            raise ValueError("receipt store changed")
        return result
    finally:
        os.close(with_fd)


_RECEIPT_STATES = (*_CODES, "incomplete", "unknown")
_RECEIPT_CURSOR = re.compile(r"r1\.([1-9][0-9]{0,2})\.([0-9a-f]{64})")


def search_receipts(path, *, snapshot=None, state=None, limit=12, cursor=None, expected_store=None):
    """Page the fixed offline receipt projection; a cursor conveys no authority."""
    if snapshot is not None and (not isinstance(snapshot, str) or not _HEX.fullmatch(snapshot)):
        raise ValueError("choose an exact lowercase snapshot SHA-256")
    if state is not None and state not in _RECEIPT_STATES:
        raise ValueError("choose a recorded receipt state")
    if type(limit) is not int or not 1 <= limit <= _INDEX_ROW_LIMIT:
        raise ValueError(f"receipt search limit must be from 1 through {_INDEX_ROW_LIMIT}")
    if snapshot is not None and state == "unknown":
        raise ValueError("unknown receipts have no verified snapshot")
    parsed = _RECEIPT_CURSOR.fullmatch(cursor) if isinstance(cursor, str) else None
    if cursor is not None and (parsed is None or int(parsed[1]) >= _INDEX_SCAN_LIMIT
                               or int(parsed[1]) % limit):
        raise ValueError("invalid receipt search cursor; restart the search")
    offset = int(parsed[1]) if parsed else 0
    root = Path(path)
    identity = receipt_store_identity(root)
    if expected_store is not None and identity != expected_store:
        raise ValueError("receipt store changed; restart the search")
    fd = _open_receipt_store(root, identity)
    known, unknown = [], []
    try:
        before = _marker(os.fstat(fd))
        with os.scandir(fd) as entries:
            candidates = list(islice(entries, _INDEX_SCAN_LIMIT + 1))
        if len(candidates) > _INDEX_SCAN_LIMIT:
            raise ValueError("receipt store has more than 128 entries; select a smaller private store")
        for item in candidates:
            name = item.name
            if not _RECEIPT_NAME.fullmatch(name) or not item.is_dir(follow_symlinks=False):
                continue
            try:
                record = _bound_record(fd, name)
            except (ValueError, OSError, RecursionError):
                unknown.append({"receipt": name, "state": "unknown"})
                continue
            row = {"receipt": name, "started_at": record["started_at"], "state": record["state"]}
            if record["state"] != "incomplete":
                row.update(ended_at=record["ended_at"], exit_code=record["exit_code"])
            known.append((_review_time(row["started_at"]), name, row, record["snapshot"], record["run_id"]))
        if _marker(os.fstat(fd)) != before or receipt_store_identity(root) != identity:
            raise ValueError("receipt store changed; restart the search")
    finally:
        os.close(fd)
    known.sort(key=lambda item: item[1])
    known.sort(key=lambda item: item[0], reverse=True)
    unknown.sort(key=lambda row: row["receipt"])
    binding = [identity, snapshot, state, limit,
               [[row, saved, run] for _, _, row, saved, run in known], unknown]
    digest = sha256(json.dumps(binding, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    rows = [row for _, _, row, saved, _ in known
            if (snapshot is None or snapshot == saved) and state in (None, row["state"])]
    if snapshot is None and state in (None, "unknown"):
        rows.extend(unknown)
    if parsed and (parsed[2] != digest or offset >= len(rows)):
        raise ValueError("receipt history or search changed; restart without the cursor")
    end = offset + limit
    return {"source": "local_receipts_only", "unclassified": len(unknown),
            "matching": len(rows), "receipts": rows[offset:end],
            "next_cursor": f"r1.{end}.{digest}" if end < len(rows) else None}


def compare_receipts(path, before, after):
    """Compare two local records, not backend state or isolated test causation."""
    if before == after or not all(_RECEIPT_NAME.fullmatch(name) for name in (before, after)):
        raise ValueError("choose two distinct immediate receipt names")
    root = Path(path).absolute()
    _private_dir(root)

    def select(name):
        try:
            _, row, snapshot = _review_row(root, name)
            return row, snapshot
        except (OSError, ValueError, RecursionError):
            return {"receipt": name, "state": "unknown"}, None

    left, left_snapshot = select(before)
    right, right_snapshot = select(after)
    relation = "unknown"
    records = "unknown"
    outcome = "not_comparable"
    if left_snapshot is not None and right_snapshot is not None:
        relation = "same_snapshot" if left_snapshot == right_snapshot else "different_snapshot"
        if left["run_id"] == right["run_id"]:
            records = "same_run_id"
            if relation != "same_snapshot":
                relation = "conflicting_records"
        else:
            records = "different_run_ids"
            states = (left["state"], right["state"])
            if all(state in {"passed", "failed"} for state in states):
                outcome = "same_test_result" if states[0] == states[1] else "_to_".join(states)
    return {"source": "local_receipts_only", "before": left, "after": right, "run_relation": records,
            "snapshot_relation": relation, "outcome_comparison": outcome}


def review_receipts(path, limit=12):
    """Inventory a dedicated private receipt directory without asking Docker."""
    if type(limit) is not int or not 1 <= limit <= _INDEX_ROW_LIMIT:
        raise ValueError(f"receipt list limit must be from 1 through {_INDEX_ROW_LIMIT}")
    root = Path(path).absolute()
    _private_dir(root)
    with os.scandir(root) as entries:
        candidates = list(islice(entries, _INDEX_SCAN_LIMIT + 1))
    if len(candidates) > _INDEX_SCAN_LIMIT:
        raise ValueError("receipt store has more than 128 entries; select a smaller private store")
    known, unknown = [], []
    counts = dict.fromkeys((*_CODES, "incomplete", "unknown"), 0)
    for item in candidates:
        if not _RECEIPT_NAME.fullmatch(item.name):
            continue
        try:
            if not item.is_dir(follow_symlinks=False):
                continue
            started, row, _ = _review_row(root, item.name)
            known.append((started, item.name, row))
            counts[row["state"]] += 1
        except (OSError, ValueError, RecursionError):
            unknown.append({"receipt": item.name, "state": "unknown"})
            counts["unknown"] += 1
    known.sort(key=lambda item: item[1])
    known.sort(key=lambda item: item[0], reverse=True)
    rows = [row for _, _, row in known]
    rows.extend(sorted(unknown, key=lambda row: row["receipt"]))
    return {"source": "local_receipts_only", "counts": counts, "receipts": rows[:limit],
            "truncated": len(rows) > limit}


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
