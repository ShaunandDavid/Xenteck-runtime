"""Read one private captured CI step log without exporting its contents."""

import argparse
from hashlib import sha256
import json
import os
import re
import stat

from .local_paths import _file_stamp, _path, _root

MAX_BYTES = 1_048_576
MAX_LINES = 12_000
MAX_LINE = 8_192
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\.log", re.ASCII)
_PIN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_STAMP = re.compile(rb"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z (.*)")
_COUNT = re.compile(rb"Ran (0|[1-9][0-9]{0,5}) (test|tests) in (?:0|[1-9][0-9]{0,5})\.[0-9]{3}s")
_RESULT = re.compile(rb"(OK|FAILED)(?: \(([a-z=0-9 ,]{1,160})\))?")
_GROUPS = (b"failures", b"errors", b"skipped", b"expected failures", b"unexpected successes")
_EXIT = re.compile(rb"##\[error\]Process completed with exit code ([1-9][0-9]{0,2})\.")
_RULE = b"-" * 70


class StaleLog(ValueError):
    pass


def _private(info):
    return info.st_uid == os.geteuid() and not info.st_mode & 0o077


def _dir_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid)


def _capture(evidence, name):
    path = _path(evidence)
    with _root(path) as fd:
        directory = os.fstat(fd)
        if not _private(directory):
            raise ValueError("evidence directory must be private")
        before = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not _private(before)
                or not 0 < before.st_size <= MAX_BYTES):
            raise ValueError("capture must be one bounded private regular file")
        stamp = _file_stamp(before)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as file:
            if _file_stamp(os.fstat(file.fileno())) != stamp:
                raise StaleLog
            data = file.read(MAX_BYTES + 1)
            if len(data) != before.st_size or _file_stamp(os.fstat(file.fileno())) != stamp:
                raise StaleLog
        with _root(path) as now:
            if (_dir_stamp(os.fstat(now)) != _dir_stamp(directory)
                    or _file_stamp(os.stat(name, dir_fd=now, follow_symlinks=False)) != stamp):
                raise StaleLog
    return data


def _footer(rows, summary, result):
    count = _COUNT.fullmatch(rows[summary])
    if (not count or summary == 0 or rows[summary - 1] != _RULE
            or result != summary + 2 or rows[summary + 1] != b""):
        return None
    total = int(count[1])
    if (count[2] == b"test") != (total == 1):
        return None
    groups = {key: 0 for key in _GROUPS}
    line = rows[result]
    if line == b"NO TESTS RAN":
        outcome = "no_tests"
        if total:
            return None
    else:
        match = _RESULT.fullmatch(line)
        if not match or not total:
            return None
        prior = -1
        fields = match[2].split(b", ") if match[2] else ()
        for item in fields:
            key, _, value = item.partition(b"=")
            if key not in groups or not re.fullmatch(rb"[1-9][0-9]{0,5}", value):
                return None
            index = _GROUPS.index(key)
            if index <= prior:
                return None
            prior = index
            groups[key] = int(value)
        failed = bool(groups[b"failures"] + groups[b"errors"] + groups[b"unexpected successes"])
        if (match[1] == b"FAILED") != failed or sum(groups.values()) > total:
            return None
        outcome = "failed" if failed else "no_tests" if groups[b"skipped"] == total else "passed"
    return {"outcome": outcome, "counts": {"ran": total, **{
        key.decode("ascii").replace(" ", "_"): value for key, value in groups.items()}},
        "summary_line": summary + 1, "result_line": result + 1}


def _observe(data, dialect):
    def unknown(reason):
        return {"category": "unknown", "reason": reason, "unittest": None, "nonzero_exit": None}

    lines = data.split(b"\n")
    if lines.pop():
        return unknown("missing_final_newline")
    if (len(lines) > MAX_LINES or any(len(line) > MAX_LINE for line in lines)
            or b"\x00" in data):
        return unknown("unsupported_capture")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return unknown("unsupported_capture")
    rows = []
    for raw in lines:
        line = raw.removesuffix(b"\r")
        if dialect == "actions-step":
            prefix = _STAMP.fullmatch(line)
            if not prefix:
                return unknown("unsupported_capture")
            line = prefix[1]
        if b"\r" in line:
            return unknown("unsupported_capture")
        rows.append(line)

    summaries = [i for i, x in enumerate(rows) if x.startswith(b"Ran ")]
    results = [i for i, x in enumerate(rows) if x in (b"OK", b"FAILED", b"NO TESTS RAN")
               or x.startswith((b"OK (", b"FAILED (", b"NO TESTS RAN "))]
    markers = [i for i, x in enumerate(rows) if x.startswith(b"##[error]Process completed with exit code")]
    if len(summaries) > 1 or len(results) > 1 or len(markers) > 1:
        return unknown("multiple_terminal_records")
    end = len(rows)
    while end and rows[end - 1] == b"":
        end -= 1
    marker = None
    if markers:
        i = markers[0]
        match = _EXIT.fullmatch(rows[i])
        if dialect != "actions-step" or not match or not 1 <= int(match[1]) <= 255 or i != end - 1:
            return unknown("invalid_exit_marker")
        marker = {"code": int(match[1]), "line": i + 1}
        end = i
        while end and rows[end - 1] == b"":
            end -= 1
    if not summaries and not results and marker:
        return {"category": "nonzero_exit_only", "unittest": None, "nonzero_exit": marker}
    if not summaries or not results or results[0] != end - 1:
        return unknown("no_complete_terminal_summary")
    evidence = _footer(rows, summaries[0], results[0])
    if not evidence:
        return unknown("unsupported_terminal_summary")
    category = "unittest_" + evidence["outcome"]
    if marker:
        category = "nonzero_exit_with_" + category
    return {"category": category, "unittest": evidence, "nonzero_exit": marker}


def diagnose(evidence, name, dialect, *, expected_sha256=None):
    """Classify captured text, not authenticated runner state or root cause."""
    if (not _NAME.fullmatch(name) or dialect not in ("unittest", "actions-step")
            or (expected_sha256 is not None and not _PIN.fullmatch(expected_sha256))):
        raise ValueError("invalid evidence selection")
    data = _capture(evidence, name)
    digest = sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise StaleLog
    return {"format": dialect, "capture_sha256": digest, **_observe(data, dialect)}


class _QuietParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default diagnostic echoes unknown arguments and values.
        self.exit(2, '{"category":"capture_refused"}\n')


def main(argv=None):
    parser = _QuietParser(prog="xenteck ci-log-diagnose", description=__doc__, allow_abbrev=False)
    parser.add_argument("--evidence-root", required=True)
    parser.add_argument("--log", required=True, help="one .log basename within the private directory")
    parser.add_argument("--format", required=True, choices=("unittest", "actions-step"))
    parser.add_argument("--expect-sha256")
    args = parser.parse_args(argv)
    try:
        result = diagnose(args.evidence_root, args.log, args.format, expected_sha256=args.expect_sha256)
    except StaleLog:
        print('{"category":"stale_capture"}')
        return 3
    except (ValueError, OSError, NotImplementedError):
        print('{"category":"capture_refused"}')
        return 2
    print(json.dumps(result, sort_keys=True))
    return 4 if result["category"] == "unknown" else 0
