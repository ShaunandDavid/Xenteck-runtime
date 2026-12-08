"""Read-only TypeScript symbol references within one exact virtual source selection."""
from hashlib import sha256
import hmac
import json
import re

from .js_syntax import isolated_request
from .typescript_check import capture
from .typescript_reference_image import REFERENCES_SHA256, enrollment_path, verify_enrollment

_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)
_LINES = re.compile(r"\r\n|[\r\n\u2028\u2029]")
_MODE = "typescript_selected_references_es2022_v1"


def _request(workspace, paths, anchor, line, column):
    view, original = capture(workspace, paths)
    if (anchor not in paths or any(type(x) is not int or not 1 <= x <= 16385 for x in (line, column))):
        raise ValueError("select an included source path and one-based UTF-16 line and column")
    point = {"path": anchor, "line": line, "column_utf16": column}
    data = json.loads(original)
    payload = json.dumps(data | {"anchor": point}, ensure_ascii=False, separators=(",", ":")).encode()
    if len(payload) > 72 * 1024:
        raise ValueError("encoded reference request exceeds the transport limit")
    summary = {"mode": _MODE, "compiler": view["compiler"], "files": view["files"], "anchor": point}
    digest = sha256(json.dumps(summary | {"snapshot": view["review_sha256"], "worker": REFERENCES_SHA256},
                               sort_keys=True).encode()).hexdigest()
    return summary | {"review_sha256": digest}, payload


def _validate(result, payload):
    fields = {"status", "references", "truncated"}
    if (type(result) is not dict or set(result) != fields or type(result["status"]) is not str
            or type(result["references"]) is not list or type(result["truncated"]) is not bool):
        raise ValueError("invalid isolated TypeScript reference result")
    rows, status, truncated = (result[k] for k in ("references", "status", "truncated"))
    if status in {"no_selected_symbol", "syntax_errors"} and not rows and not truncated:
        return result
    if status != "selected_symbol" or not 1 <= len(rows) <= 12 or (truncated and len(rows) != 12):
        raise ValueError("invalid isolated TypeScript reference result")
    lines = {f["path"]: _LINES.split(f["text"]) for f in json.loads(payload)["files"]}
    last = None
    for row in rows:
        if (type(row) is not dict or set(row) != {"path", "line", "column_utf16", "length_utf16", "kind"}
                or type(row["path"]) is not str or row["path"] not in lines or type(row["kind"]) is not str
                or row["kind"] not in {"declaration", "alias", "reference"}
                or not all(type(row[k]) is int and 1 <= row[k] <= 16385
                           for k in ("line", "column_utf16", "length_utf16"))):
            raise ValueError("invalid isolated TypeScript reference location")
        p, n, col, length = (row[k] for k in ("path", "line", "column_utf16", "length_utf16"))
        if n > len(lines[p]) or col - 1 + length > len(lines[p][n-1].encode("utf-16-le")) // 2:
            raise ValueError("TypeScript reference is outside the exact source snapshot")
        order = (p, n, col)
        if last is not None and order <= last:
            raise ValueError("invalid isolated TypeScript reference ordering")
        last = order
    return result


async def references(workspace, paths, anchor, line, column, *, expect=None, enrollment=None):
    if (expect is None) != (enrollment is None) or (expect is not None and not _PIN.fullmatch(expect)):
        raise ValueError("reference lookup requires an exact review SHA-256 and private references enrollment")
    view, payload = _request(workspace, paths, anchor, line, column)
    if expect is None:
        return view | {"status": "preview_no_docker"}
    if not hmac.compare_digest(expect, view["review_sha256"]):
        raise ValueError("TypeScript reference snapshot changed since review")
    target = enrollment_path(enrollment)
    root = workspace.root
    if target.is_relative_to(root) or root.is_relative_to(target.parent):
        raise ValueError("keep the references enrollment directory separate from the workspace")
    selected = verify_enrollment(target)
    result = _validate(await isolated_request(target, selected, payload, references=True), payload)
    if _request(workspace, paths, anchor, line, column) != (view, payload):
        raise ValueError("TypeScript snapshot changed during reference lookup")
    return view | result
