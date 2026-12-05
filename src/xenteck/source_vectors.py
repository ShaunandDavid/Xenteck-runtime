"""Operator-only ranking of exact local source sites using supplied fixture vectors."""

from hashlib import sha256
import json
import math
from pathlib import PurePosixPath
import re

from .source_discovery import _visible
from .source_rank import _SUFFIXES

MAX_INPUT_BYTES = 96 * 1024
_MAX_DIMENSIONS = 64
_MAX_SITES = 32
_MAX_RESULTS = 8
_HASH = re.compile(r"[0-9a-f]{64}")


def _pin(workspace):
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("select the real workspace directory, not an alias")
    return sha256(workspace.identity().encode()).hexdigest()


def _check_site(path, line):
    if (not isinstance(path, str) or len(path) > 240
            or not all(_visible(part) for part in path.split("/"))
            or PurePosixPath(path).suffix.casefold() not in _SUFFIXES):
        raise ValueError("select a visible relative source path")
    if type(line) is not int or not 1 <= line <= 65_536:
        raise ValueError("select a positive one-based source line")


async def _snapshot(workspace, path, pin):
    # Use the existing bounded no-follow confined read, never a direct disk path.
    try:
        source = await workspace.read(path)
    except (OSError, ValueError):
        raise ValueError("a source site cannot be read safely") from None
    if _pin(workspace) != pin:
        raise ValueError("workspace changed during source validation")
    if "\x00" in source:
        raise ValueError("a source site contains binary data")
    return sha256(source.encode()).hexdigest(), len(source.splitlines())


async def bind(workspace, path, line):
    _check_site(path, line)
    pin = _pin(workspace)
    digest, lines = await _snapshot(workspace, path, pin)
    if line > lines:
        raise ValueError("source line does not exist")
    return {"workspace_sha256": pin, "path": path, "line": line, "sha256": digest}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("fixture input has duplicate JSON fields")
        result[key] = value
    return result


def _constant(_):
    raise ValueError("fixture vectors require finite numbers")


def _vector(value, dimensions=None):
    if (not isinstance(value, list) or not 1 <= len(value) <= _MAX_DIMENSIONS
            or (dimensions is not None and len(value) != dimensions)):
        raise ValueError("fixture vectors must share a dimension between 1 and 64")
    if any(type(v) not in (int, float) or not -1e6 <= v <= 1e6 for v in value):
        raise ValueError("fixture vectors require finite numbers with magnitude at most one million")
    scale = max(abs(v) for v in value)
    if not scale:
        raise ValueError("fixture vectors must not be zero")
    scaled = [v / scale for v in value]
    norm = math.hypot(*scaled)
    return [v / norm for v in scaled]


async def rank(workspace, raw):
    if not 0 < len(raw) <= MAX_INPUT_BYTES:
        raise ValueError("fixture JSON must be at most 96 KiB")
    try:
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                             parse_constant=_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("expected a bounded UTF-8 fixture JSON object") from None
    if not isinstance(request, dict) or set(request) != {"schema", "query", "sites"}:
        raise ValueError("expected fixture schema, query and sites")
    if request["schema"] != "xenteck.fixture-code-vectors.v1":
        raise ValueError("unrecognized fixture code vector schema")
    sites = request["sites"]
    if not isinstance(sites, list) or not 1 <= len(sites) <= _MAX_SITES:
        raise ValueError("select 1 to 32 explicit source sites")
    query = _vector(request["query"])
    pin = _pin(workspace)
    selections = []
    seen = set()
    for site in sites:
        if not isinstance(site, dict) or set(site) != {"workspace_sha256", "path", "line", "sha256", "vector"}:
            raise ValueError("expected a bound source site and fixture vector")
        if site["workspace_sha256"] != pin:
            raise ValueError("fixture site belongs to a different workspace")
        path, line, digest = site["path"], site["line"], site["sha256"]
        _check_site(path, line)
        if not isinstance(digest, str) or not _HASH.fullmatch(digest):
            raise ValueError("expected a lowercase SHA-256 source digest")
        if (path, line) in seen:
            raise ValueError("fixture input repeats a source site")
        seen.add((path, line))
        selections.append((path, line, digest, _vector(site["vector"], len(query))))
    matches, snapshots = [], {}
    for path, line, expected, vector in selections:
        if path not in snapshots:
            snapshots[path] = await _snapshot(workspace, path, pin)
        digest, lines = snapshots[path]
        if digest != expected or line > lines:
            raise ValueError("a fixture site is stale or missing; bind it again")
        score = max(-1.0, min(1.0, math.fsum(a * b for a, b in zip(query, vector))))
        matches.append(dict(path=path, line=line, sha256=digest, score=score))
    matches.sort(key=lambda m: (-m["score"], m["path"], m["line"]))
    return {"method": "fixture_cosine", "workspace_sha256": pin,
            "site_count": len(matches), "matches": matches[:_MAX_RESULTS],
            "truncated": len(matches) > _MAX_RESULTS}
