"""Run CPython's bytecode compiler on a bounded, operator-selected source batch."""
from hashlib import sha256
import os
import re
import warnings

from .local_paths import _path, _root, _stamp
from .python_dependencies import _Layout
from .source_discovery import _visible
from .workspace import workspace_path_parts

_MAX_FILES = 16
_MAX_BYTES = 384 * 1024
_COOKIE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", re.ASCII)
_COMMENT_OR_EMPTY = re.compile(r"^[ \t\f]*(?:[#\r\n]|$)")


def _selection(paths):
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= _MAX_FILES:
        raise ValueError("select one to sixteen explicit Python paths")
    selected = []
    for path in paths:
        if not isinstance(path, str) or len(path) > 240:
            raise ValueError("select a bounded visible Python file")
        parts = tuple(workspace_path_parts(path))
        if len(parts) > 8 or not all(_visible(part) for part in parts) or not parts[-1].endswith(".py"):
            raise ValueError("select a bounded visible Python file")
        selected.append((path, parts))
    if len({parts for _, parts in selected}) != len(selected):
        raise ValueError("select distinct Python paths")
    return selected


def _decode(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("only UTF-8 Python source is supported") from None
    # Mirror the cookie's two-line placement without loading supplied codecs.
    first, _, rest = text.replace("\r\n", "\n").replace("\r", "\n").partition("\n")
    second = rest.partition("\n")[0]
    cookie = _COOKIE.match(first)
    if cookie is None and _COMMENT_OR_EMPTY.match(first):
        cookie = _COOKIE.match(second)
    if cookie is not None and cookie[1].lower().replace("_", "-") != "utf-8":
        raise ValueError("only UTF-8 Python source is supported")
    return text


def _compile(text):
    with warnings.catch_warnings():
        # Do not echo source excerpts or allow caller warning flags to change
        # which source compiles. This operation reports compile errors, not lint.
        warnings.simplefilter("ignore", SyntaxWarning)
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            compile(text, "<selected Python source>", "exec", dont_inherit=True, optimize=0)
        except SyntaxError as error:
            return {"kind": type(error).__name__,
                    "line": error.lineno if isinstance(error.lineno, int) and error.lineno >= 1 else None,
                    "column": error.offset if isinstance(error.offset, int) and error.offset >= 1 else None}
        except (RecursionError, OverflowError):
            return {"kind": "CompilerLimit", "line": None, "column": None}
    return None


def compile_selected(workspace, paths):
    selected = _selection(paths)
    root = _path(workspace.root)
    with _root(root) as fd:
        original = _stamp(os.fstat(fd))
        layout = _Layout(fd, (), byte_limit=_MAX_BYTES)
        inputs = []
        for path, parts in selected:
            raw = layout.read(parts)
            inputs.append((path, raw, _decode(raw)))
        rows = []
        for path, raw, text in inputs:
            diagnostic = _compile(text)
            rows.append({"path": path, "sha256": sha256(raw).hexdigest(),
                         "state": "rejected" if diagnostic else "compiled", "diagnostic": diagnostic})
        layout.unchanged()
        with _root(root) as current:
            if _stamp(os.fstat(current)) != original:
                raise ValueError("original workspace changed during compilation")
    return {"basis": "cpython_compile_without_execution",
            "state": "rejected" if any(row["diagnostic"] for row in rows) else "compiled", "files": rows}
