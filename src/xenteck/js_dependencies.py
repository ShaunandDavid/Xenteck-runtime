"""Review one pinned JS/TS file's local literal import candidates, not resolution."""
from hashlib import sha256
import os
from pathlib import PurePosixPath
import re

from .js_syntax import _KINDS, inspect_source
from .local_paths import _path, _root, _stamp
from .source_discovery import _visible

_COMPONENT = re.compile(r"[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,79}", re.ASCII)
_MAX_REFERENCES = 12


def _target(source, spelling):
    if not spelling.startswith(("./", "../")):
        return "not_relative", None
    parts = source.split("/")[:-1]
    for part in spelling.split("/"):
        if part == ".":
            continue
        if part == "..":
            if not parts:
                return "outside_workspace", None
            parts.pop()
        elif _COMPONENT.fullmatch(part) and _visible(part):
            parts.append(part)
        else:
            return "unsupported_path", None
    if not parts or spelling.endswith(("/", "/.", "/..")):
        return "unsupported_path", None
    path = "/".join(parts)
    if not all(_COMPONENT.fullmatch(part) and _visible(part) for part in parts):
        return "unsupported_path", None
    suffix = PurePosixPath(path).suffix
    if suffix and suffix[1:] not in _KINDS:
        return "unsupported_extension", None
    return "local", path


def _probe(workspace, path):
    try:
        # Workspace opens every component without following links and rejects
        # special or multiply-linked leaves, binary and oversized text.
        text = workspace.read_text(path)
        data = text.encode("utf-8")
        if b"\0" in data:
            return "blocked", None
    except FileNotFoundError:
        return "absent", None
    except (OSError, ValueError):
        return "blocked", None
    return "present", {"path": path, "sha256": sha256(data).hexdigest()}


def _locations(path):
    if PurePosixPath(path).suffix:
        return [path]
    return [f"{prefix}.{extension}" for prefix in (path, path + "/index") for extension in _KINDS]


def _identity(workspace):
    with _root(_path(workspace.root)) as fd:
        return _stamp(os.fstat(fd))


async def dependencies(workspace, source, enrollment, expected):
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("provide the exact lowercase SHA-256 of the source snapshot")
    identity = _identity(workspace)
    parsed = await inspect_source(workspace, source, enrollment, expected)
    if _identity(workspace) != identity or sha256(workspace.read_text(source).encode()).hexdigest() != expected:
        raise ValueError("workspace or source changed during import review")
    if parsed["status"] != "ok":
        return {"source": source, "sha256": expected, "status": parsed["status"], "imports": [], "truncated": False}
    findings = []
    cache = {}
    for observation in parsed["imports"][:_MAX_REFERENCES]:
        classification, target = _target(source, observation["text"])
        found = []
        blocked = 0
        if target:
            for path in _locations(target):
                if path not in cache:
                    cache[path] = _probe(workspace, path)
                state, candidate = cache[path]
                blocked += state == "blocked"
                if candidate:
                    found.append(candidate)
            if blocked:
                classification = "blocked_candidates"
            elif len(found) > 1:
                classification = "ambiguous"
            else:
                classification = "candidate" if found else "absent"
        findings.append({key: observation[key] for key in ("kind", "line", "column_utf16")} |
                        {"status": classification, "candidates": found, "blocked_count": blocked})
    if _identity(workspace) != identity or sha256(workspace.read_text(source).encode()).hexdigest() != expected:
        raise ValueError("workspace or source changed during import review")
    return {"source": source, "sha256": expected, "status": "ok", "imports": findings,
            "truncated": parsed["truncated"] or len(parsed["imports"]) > _MAX_REFERENCES}
