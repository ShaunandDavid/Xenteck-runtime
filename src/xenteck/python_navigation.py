"""Read-only Python declaration and import navigation; source is never executed."""
import ast
from contextlib import closing

from .source_discovery import _MAX_DEPTH, _MAX_FILES, _Scan, _directory, _walk_files


def _parse(text):
    if "\x00" in text:
        return None
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return None


def _definitions(tree):
    # An explicit stack avoids Python recursion through source-controlled nesting.
    pending = [(tree, "", 0)]
    while pending:
        node, prefix, depth = pending.pop()
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            full_name = prefix + node.name
            kind = "class" if isinstance(node, ast.ClassDef) else (
                "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
            yield node.name, full_name, kind, node.lineno
            prefix, depth = full_name + ".", depth + 1
        if depth < _MAX_DEPTH:
            pending.extend((child, prefix, depth) for child in reversed(list(ast.iter_child_nodes(node))))


async def python_symbols(workspace, directory, name):
    if not name or len(name) > 100 or not all(part.isidentifier() for part in name.split(".")):
        raise ValueError("supply an exact Python identifier or dotted declaration name")
    scan = _Scan("definitions", unparsed_files=0, declaration_depth_limit=_MAX_DEPTH)
    remaining = _MAX_FILES
    with _directory(workspace, directory) as (fd, base), closing(_walk_files(scan, fd, base)) as paths:
        for parent, filename, path in paths:
            if not filename.endswith((".py", ".pyi")):
                continue
            if not remaining:
                scan.truncated = True
                break
            remaining -= 1
            try:
                tree = _parse(workspace._read(parent, filename))
            except (OSError, ValueError):
                tree = None
            if tree is None:
                scan.extra["unparsed_files"] += 1
                continue
            for short, qualified, kind, line in _definitions(tree):
                if name not in {short, qualified}:
                    continue
                if not scan.push({"path": path, "name": qualified, "kind": kind, "line": line}):
                    return scan.report()
    return scan.report()


async def python_imports(workspace, path):
    if not path.endswith((".py", ".pyi")):
        raise ValueError("select a Python source or stub file")
    tree = _parse(await workspace.read(path))
    if tree is None:
        raise ValueError("source is not parseable as Python")
    scan = _Scan("imports")
    statements = sorted((node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))),
                        key=lambda node: (node.lineno, node.col_offset))
    for node in statements:
        for item in node.names:
            entry = {"line": node.lineno, "name": item.name}
            if isinstance(node, ast.ImportFrom):
                entry["from"] = "." * node.level + (node.module or "")
            if item.asname:
                entry["as"] = item.asname
            if not scan.push(entry):
                return scan.report()
    return scan.report()
