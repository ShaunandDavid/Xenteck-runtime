"""Review one pinned JS/TS file's local literal import candidates, not resolution."""
from collections import deque
from hashlib import sha256
import os
from pathlib import PurePosixPath
import re

from .js_syntax import _KINDS, _SOURCE_LIMIT, inspect_source
from .local_paths import _path, _root, _stamp
from .source_discovery import _visible

_COMPONENT = re.compile(r"[A-Za-z0-9_@-][A-Za-z0-9_.@-]{0,79}", re.ASCII)
_MAX_REFERENCES = 12
MAX_TRAIL_FILES = 6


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
        if b"\0" in data or len(data) > _SOURCE_LIMIT:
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


async def dependencies(workspace, source, enrollment, expected, *, check_backend=None):
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("provide the exact lowercase SHA-256 of the source snapshot")
    identity = _identity(workspace)
    parsed = await inspect_source(workspace, source, enrollment, expected, check_backend=check_backend)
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


def _cycles(files):
    graph = {file["source"]: set() for file in files}
    for file in files:
        for edge in file["imports"]:
            if edge["visit"] in {"selected", "already_selected"}:
                graph[file["source"]].add(edge["candidates"][0]["path"])

    def reaches(source, target):
        pending = [source]
        seen = set()
        while pending:
            node = pending.pop()
            if node == target:
                return True
            if node not in seen:
                seen.add(node)
                pending.extend(graph[node] - seen)
        return False

    return [{"from": source, "to": candidate} for source, edges in graph.items()
            for candidate in sorted(edges) if reaches(candidate, source)]


async def dependency_trail(workspace, source, enrollment, expected, depth, max_files):
    """Traverse only single confined candidates; retain no code or resolver state."""
    if type(depth) is not int or not 1 <= depth <= 3:
        raise ValueError("choose a JS/TS trail depth of 1 through 3")
    if type(max_files) is not int or not 1 <= max_files <= MAX_TRAIL_FILES:
        raise ValueError("choose a JS/TS trail budget of 1 through 6 files")
    identity = _identity(workspace)
    pending = deque([(source, 0)])
    selected = {source: expected}
    files = []
    truncated = False
    backend = None

    def pin_backend(observed):
        nonlocal backend
        if backend is None:
            backend = dict(observed)
        elif backend != observed:
            raise ValueError("enrolled parser changed during dependency trail")

    def check_workspace():
        if _identity(workspace) != identity:
            raise ValueError("workspace changed during dependency trail")

    while pending:
        path, distance = pending.popleft()
        check_workspace()
        report = await dependencies(workspace, path, enrollment, selected[path], check_backend=pin_backend)
        check_workspace()
        truncated |= report["truncated"]
        for edge in report["imports"]:
            edge["visit"] = "not_selected"
            if edge["status"] != "candidate":
                continue
            candidate, = edge["candidates"]
            child, digest = candidate["path"], candidate["sha256"]
            if child in selected:
                if selected[child] != digest:
                    raise ValueError("source changed during dependency trail")
                edge["visit"] = "already_selected"
            elif distance >= depth:
                truncated = True
                edge["visit"] = "depth_limit"
            elif len(selected) >= max_files:
                truncated = True
                edge["visit"] = "file_limit"
            else:
                selected[child] = digest
                pending.append((child, distance + 1))
                edge["visit"] = "selected"
        files.append(report | {"depth": distance})

    # A review cannot outlive a source already read earlier in the trail.
    check_workspace()
    for path, digest in selected.items():
        if sha256(workspace.read_text(path).encode()).hexdigest() != digest:
            raise ValueError("source changed during dependency trail")
    check_workspace()
    return {"source": source, "sha256": expected, "files": files,
            "cycle_edges": _cycles(files), "truncated": truncated}
