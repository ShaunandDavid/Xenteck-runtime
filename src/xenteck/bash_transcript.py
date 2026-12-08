"""Offline review and bounded paging for an exact completed Bash JSONL stream."""
from hmac import compare_digest
import os
import re

from . import bash_recipe
from .document_capture import _private, _read_at, _unchanged
from .local_paths import _path, _root
from .openapi_connector import _read_json

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,71}\.jsonl", re.ASCII)
_MAX_TRANSCRIPT = 1_048_576
_MAX_RECORD = 4096
_MAX_PAGE = 1024
_FIELDS = ("recipe_sha256", "recipe_run_sha256", "run_sha256", "exit_code", "container_removed", "image_id")


def _verified(raw, receipt_report, output_limit):
    receipt = receipt_report["receipt"]
    target = {key: receipt[key] for key in _FIELDS}
    target |= {"type": "result", "status": "bash_process_completed", "receipt_status": "saved",
               "receipt_sha256": receipt_report["receipt_sha256"]}
    parts, size = [], 0
    if not raw.endswith(b"\n"):
        raise ValueError("Bash transcript must end with a complete JSONL record")
    lines = raw[:-1].split(b"\n")
    if len(lines) > output_limit + 1:
        raise ValueError("Bash transcript has too many output records")
    for index, line in enumerate(lines):
        if not 1 <= len(line) < _MAX_RECORD:
            raise ValueError("Bash transcript has an invalid record length")
        try:
            event = _read_json(line.decode("ascii"))
        except (ValueError, RecursionError):
            raise ValueError("Bash transcript has an invalid JSONL record") from None
        if index == len(lines) - 1:
            if (type(event) is not dict or event != target or type(event["exit_code"]) is not int
                    or event["container_removed"] is not True):
                raise ValueError("Bash transcript does not end in this exact completed receipt")
        else:
            if (type(event) is not dict or set(event) != {"type", "text"} or event["type"] != "output"
                    or type(event["text"]) is not str or not 1 <= len(event["text"]) <= 240):
                raise ValueError("Bash transcript has a misplaced or invalid output record")
            try:
                part = event["text"].encode("utf-8")
            except UnicodeError:
                raise ValueError("Bash transcript has invalid decoded UTF-8 output") from None
            size += len(part)
            if size > 3 * output_limit:
                raise ValueError("Bash transcript decoded output exceeded its limit")
            parts.append(event["text"])
    text = "".join(parts)
    if size != receipt["output_text_bytes"] or not compare_digest(
            bash_recipe._hash(text.encode("utf-8")), receipt["output_text_sha256"]):
        raise ValueError("Bash transcript output does not match the saved receipt")
    return text


def inspect(workspace, receipt_path, transcript_path, receipt_pin, image_ids, output_limit,
            *, transcript_pin=None, offset=0, limit=512):
    if transcript_pin is not None and (not bash_recipe._pin(transcript_pin) or type(offset) is not int
                                       or type(limit) is not int or offset < 0 or not 1 <= limit <= _MAX_PAGE):
        raise ValueError("supply an exact transcript SHA-256 and a page size from 1 to 1024 characters")
    source = _path(transcript_path)
    if (not _NAME.fullmatch(source.name) or source.is_relative_to(workspace.root)
            or workspace.root.is_relative_to(source.parent)):
        raise ValueError("choose a private absolute .jsonl path separate from the workspace")
    report = bash_recipe.read_receipt(workspace, receipt_path, receipt_pin, image_ids, output_limit)
    identity = report["receipt"]["workspace_sha256"]
    with _root(source.parent) as directory:
        if not _private(os.fstat(directory)):
            raise ValueError("Bash transcript directory must be operator-private")
        raw, stamp = _read_at(directory, source.name, _MAX_TRANSCRIPT)
        observed = bash_recipe._hash(raw)
        if transcript_pin is not None and not compare_digest(observed, transcript_pin):
            raise bash_recipe.RecipeMismatch("Bash transcript SHA-256 differs from the reviewed file")
        output = _verified(raw, report, output_limit)
        if report != bash_recipe.read_receipt(workspace, receipt_path, receipt_pin, image_ids, output_limit):
            raise bash_recipe.RecipeMismatch("Bash receipt changed during transcript verification")
        bash_recipe._check(workspace, identity, source, directory)
        _unchanged(directory, source.name, stamp)
    view = {"status": "transcript_verified_offline", "receipt_sha256": receipt_pin, "transcript_sha256": observed,
            "output_text_bytes": report["receipt"]["output_text_bytes"], "output_codepoints": len(output),
            "exit_code": report["receipt"]["exit_code"], "execution_enabled": False,
            "independent_run_identity_verified": False}
    if transcript_pin is None:
        return view
    if offset > len(output):
        raise ValueError("Bash transcript offset exceeds verified output")
    end = min(offset + limit, len(output))
    return view | {"status": "transcript_page_offline", "offset": offset,
                   "next_offset": end if end < len(output) else None, "text": output[offset:end]}
