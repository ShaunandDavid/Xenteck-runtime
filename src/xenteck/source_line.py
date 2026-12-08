"""Read one complete source line from an exact bounded UTF-8 snapshot."""
from hashlib import sha256
import json
import re

from .source_discovery import _MAX_RESULT

_LINE = re.compile(r"[1-9][0-9]{0,4}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


async def source_line(workspace, path, line, expected_sha256):
    if _LINE.fullmatch(line) is None:
        raise ValueError("select a positive one-based source line")
    if _SHA256.fullmatch(expected_sha256) is None:
        raise ValueError("provide the lowercase SHA-256 of the source snapshot")
    source = await workspace.read(path)
    digest = sha256(source.encode("utf-8")).hexdigest()
    if digest != expected_sha256:
        raise ValueError("source changed since discovery; search again")
    if "\x00" in source:
        raise ValueError("source contains binary data")
    lines = source.splitlines()
    number = int(line)
    if number > len(lines):
        raise ValueError("requested line is not present in this source snapshot")
    result = {"path": path, "sha256": digest, "line": number, "text": lines[number - 1]}
    if len(json.dumps(result, ensure_ascii=True)) > _MAX_RESULT:
        raise ValueError("complete source line exceeds output limit; use text paging")
    return result
