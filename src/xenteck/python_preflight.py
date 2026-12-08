"""Exact operator Python preflight: compile, lint, and format without applying edits."""
from hashlib import sha256
import json
import os
import re
import sys

from .local_paths import _path, _root, _stamp
from .python_compile import _compile, _decode, _selection
from .python_dependencies import _Layout
from . import python_lint as ruff

_MAX_FILES = 4
_MAX_BYTES = 128 * 1024
_PIN = re.compile("[0-9a-f]{64}")
_PROFILE = "python-preflight-v1"


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def preflight(workspace, paths, expected=None):
    """Preview an exact check set, or check that same immutable selection."""
    if sys.implementation.name != "cpython":
        raise ValueError("Python preflight requires CPython")
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= _MAX_FILES:
        raise ValueError("select one to four explicit Python source files")
    if expected is not None and (not isinstance(expected, str) or not _PIN.fullmatch(expected)):
        raise ValueError("provide the exact earlier preflight SHA-256")
    chosen = sorted(_selection(paths))
    root = _path(workspace.root)
    with _root(root) as root_fd:
        observed = _stamp(os.fstat(root_fd))
        layout = _Layout(root_fd, (), byte_limit=_MAX_BYTES)

        def unchanged():
            layout.unchanged()
            with _root(root) as current:
                if _stamp(os.fstat(current)) != observed:
                    raise ValueError("selected workspace changed during Python preflight")

        inputs = []
        for path, parts in chosen:
            source = layout.read(parts)
            if len(source) > ruff._SOURCE or b"\0" in source:
                raise ValueError("choose UTF-8 Python files of up to 48 KiB each")
            text = _decode(source)
            inputs.append((path, sha256(source).hexdigest(), source, text))
        unchanged()
        files = [{"path": p, "sha256": h, "bytes": len(s)} for p, h, s, _ in inputs]
        identity = [str(root), *observed]
        compiler = list(sys.version_info[:3])
        profile = {"id": _PROFILE, "compile": compiler, "ruff": ruff.IMAGE,
                   "rules": list(ruff._RULES), "format": "check-only-py312",
                   "ruff_options_sha256": _digest([ruff._ARGS, ruff._FORMAT_ARGS])}
        snapshot = _digest([identity, profile, files])
        base = {"profile": profile, "snapshot_sha256": snapshot}
        if expected is None:
            return base | {"state": "preview", "files": files}
        if snapshot != expected:
            raise ValueError("Python preflight selection or source changed; preview again")

        rows = []
        for (_, _, _, text), file in zip(inputs, files, strict=True):
            finding = _compile(text)
            compile_check = {"state": "rejected", "diagnostic": finding} if finding else {"state": "compiled"}
            rows.append(file | {"compile": compile_check})

        broken_backend = False
        endpoint = None
        for (_, _, source, _), row in zip(inputs, rows, strict=True):
            for mode in ("lint", "format"):
                if row["compile"]["state"] != "compiled":
                    row[mode] = {"state": "not_checked", "reason": "compile_rejected"}
                elif broken_backend:
                    row[mode] = {"state": "not_checked", "reason": "backend_unavailable"}
                else:
                    unchanged()
                    try:
                        if endpoint is None:
                            endpoint = ruff._endpoint()
                        code, output, errors = await ruff._run(source, mode=mode, expected_endpoint=endpoint)
                        row[mode] = ruff._project(code, output) if mode == "lint" else (
                            ruff._project_format(code, output, errors))
                    except (OSError, ValueError):
                        row[mode] = {"state": "unavailable"}
                        broken_backend = True
                    unchanged()
        unchanged()
        if broken_backend:
            state = "incomplete"
        elif any((row["compile"]["state"], row["lint"]["state"], row["format"]["state"]) != (
                "compiled", "clean", "formatted") for row in rows):
            state = "findings"
        else:
            state = "clean"
        return base | {"state": state, "files": rows}
