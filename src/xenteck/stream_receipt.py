"""Match a private captured project-test stream to a completed local receipt."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from .execution_receipt import _private_dir, read_receipt

_MAX_FILE = 1_048_576
_MAX_LINE = 4096
_RESULT_STATES = {"passed", "failed", "no_tests"}


def _unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate transcript fields")
    return obj


def verify_stream(receipt_directory, transcript, *, max_output):
    """Check an ordered UTF-8 transcript, not run identity or live Docker state."""
    saved = read_receipt(receipt_directory)
    if saved["state"] not in _RESULT_STATES:
        raise ValueError("stream verification requires a completed test result receipt")
    path = Path(transcript).absolute()
    _private_dir(path.parent)
    output = sha256()
    count = consumed = 0
    terminal = False
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise ValueError("transcript must be a private operator-owned regular file")
        if not 0 < info.st_size <= _MAX_FILE:
            raise ValueError("transcript size is outside supported bounds")
        while line := stream.readline(_MAX_LINE + 1):
            consumed += len(line)
            if consumed > _MAX_FILE or len(line) > _MAX_LINE or not line.endswith(b"\n") or terminal:
                raise ValueError("truncated, oversized, or trailing transcript record")
            try:
                row = json.loads(line.decode("ascii"), object_pairs_hook=_unique_fields)
            except (ValueError, RecursionError):
                raise ValueError("invalid transcript JSONL record") from None
            if isinstance(row, dict) and set(row) == {"type", "text"} and row["type"] == "output":
                text = row["text"]
                if not isinstance(text, str) or not 1 <= len(text) <= 240:
                    raise ValueError("invalid transcript output record")
                try:
                    data = text.encode("utf-8")
                except UnicodeEncodeError:
                    raise ValueError("invalid transcript UTF-8 output") from None
                count += len(data)
                if count > 3 * max_output:
                    raise ValueError("transcript decoded output exceeded its limit")
                output.update(data)
            elif (isinstance(row, dict) and set(row) == {"type", "snapshot", "exit_code"}
                  and row["type"] == "result" and type(row["exit_code"]) is int
                  and row["exit_code"] == saved["exit_code"] and row["snapshot"] == saved["snapshot"]):
                terminal = True
            else:
                raise ValueError("transcript record does not match the completed receipt")
        after = os.fstat(stream.fileno())
        if (consumed != info.st_size or after.st_size != info.st_size
                or (after.st_mtime_ns, after.st_ctime_ns) != (info.st_mtime_ns, info.st_ctime_ns)):
            raise ValueError("transcript changed while reading")
    if not terminal:
        raise ValueError("transcript is missing its final test result")
    if count != saved["observed_utf8_bytes"] or output.hexdigest() != saved["observed_utf8_sha256"]:
        raise ValueError("transcript output does not match the saved receipt")
    return {"status": "stream_matches_receipt", "receipt_state": saved["state"],
            "exit_code": saved["exit_code"], "observed_utf8_bytes": count,
            "independent_run_identity_verified": False}
