"""Operator-only static TypeScript checking on an exact, bounded file selection."""
from hashlib import sha256
import hmac
import json
import re

from .typescript_image import TYPECHECK_SHA256, enrollment_path, verify_enrollment
from .js_syntax import isolated_request
from .source_discovery import _visible
from .workspace import workspace_path_parts

_PATH = re.compile(r"(?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,63}/){0,7}[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,63}\.ts", re.ASCII)
_PIN = re.compile(r"[0-9a-f]{64}", re.ASCII)
_LIMIT = 16 * 1024
_TOTAL = 48 * 1024
_WIRE = 72 * 1024
_MODE = "typescript_strict_no_emit_es2022_v1"


def capture(workspace, paths):
    if not 1 <= len(paths) <= 8 or len(set(path.casefold() for path in paths)) != len(paths):
        raise ValueError("select one to eight distinct TypeScript files")
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("select a real workspace without aliases")
    identity = workspace.identity()
    summaries, content, total = [], [], 0
    for path in sorted(paths):
        if (len(path) > 200 or not _PATH.fullmatch(path) or path.endswith(".d.ts") or
                not all(_visible(p) and not p.endswith(".") and p.lower() not in {"node_modules", "node-modules"}
                        for p in workspace_path_parts(path))):
            raise ValueError("select regular relative .ts files without declaration inputs or package trees")
        text = workspace.read_text(path)
        raw = text.encode("utf-8")
        total += len(raw)
        if "\0" in text or len(raw) > _LIMIT or total > _TOTAL:
            raise ValueError("TypeScript source exceeds the private snapshot limit")
        summaries.append({"path": path, "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
        content.append({"path": path, "text": text})
    if workspace.identity() != identity:
        raise ValueError("TypeScript workspace changed during capture")
    payload = json.dumps({"files": content}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > _WIRE:
        raise ValueError("encoded TypeScript snapshot exceeds the transport limit")
    view = {"mode": _MODE, "compiler": "typescript@5.9.3", "files": summaries}
    pin = sha256(json.dumps(view | {"workspace": identity, "checker": TYPECHECK_SHA256},
                            sort_keys=True).encode()).hexdigest()
    return view | {"review_sha256": pin}, payload


def _validate(result, paths):
    if (type(result) is not dict or set(result) != {"status", "diagnostics", "truncated"}
            or type(result["status"]) is not str or type(result["diagnostics"]) is not list
            or type(result["truncated"]) is not bool):
        raise ValueError("invalid isolated TypeScript result")
    rows, status, truncated = result["diagnostics"], result["status"], result["truncated"]
    if status in {"clean", "unsupported_diagnostic"} and not rows and not truncated:
        return result
    if status != "type_errors" or not 1 <= len(rows) <= 12 or (truncated and len(rows) != 12):
        raise ValueError("invalid isolated TypeScript result")
    last = None
    for row in rows:
        if (type(row) is not dict or set(row) != {"path", "code", "line", "column_utf16"}
                or type(row["path"]) is not str or row["path"] not in paths
                or any(type(row[k]) is not int or not 1 <= row[k] <= n
                       for k, n in (("line", _LIMIT + 1), ("column_utf16", _LIMIT + 1), ("code", 99999)))):
            raise ValueError("invalid isolated TypeScript diagnostic")
        order = (row["path"], row["line"], row["column_utf16"], row["code"])
        if last is not None and order <= last:
            raise ValueError("invalid isolated TypeScript diagnostic order")
        last = order
    return result


async def check(workspace, paths, *, expect=None, enrollment=None):
    if (expect is None) != (enrollment is None) or (expect is not None and not _PIN.fullmatch(expect)):
        raise ValueError("checking requires an exact review SHA-256 and a private type-checker enrollment")
    view, payload = capture(workspace, paths)
    if expect is None:
        return view | {"status": "preview_no_docker"}
    if not hmac.compare_digest(expect, view["review_sha256"]):
        raise ValueError("TypeScript snapshot changed since review")
    target = enrollment_path(enrollment)
    root = workspace.root
    if target.is_relative_to(root) or root.is_relative_to(target.parent):
        raise ValueError("keep the type-checker enrollment directory separate from the workspace")
    backend = verify_enrollment(target)
    report = await isolated_request(target, backend, payload, typecheck=True)
    report = _validate(report, set(paths))
    if capture(workspace, paths) != (view, payload):
        raise ValueError("TypeScript snapshot changed during checking")
    return view | report
