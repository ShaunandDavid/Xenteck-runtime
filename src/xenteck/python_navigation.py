"""Read-only Python declaration and import navigation; source is never executed."""
import ast
from contextlib import closing
from hashlib import sha256
from keyword import iskeyword
import os
from unicodedata import normalize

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


def _use_sites(tree, name):
    """Yield visible AST read candidates, without resolving imports or bindings."""
    pending = [(tree, None)]
    sites = []
    while pending:
        node, parent = pending.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id == name:
            kind = "name"
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr == name:
            kind = "attribute"
        else:
            kind = None
        if kind:
            role = "call" if isinstance(parent, ast.Call) and parent.func is node else "read"
            sites.append((node.lineno, node.col_offset + 1, kind, role))
        pending.extend((child, node) for child in ast.iter_child_nodes(node))
    return sorted(sites)


def _directory_identity(fd):
    meta = os.fstat(fd)
    return meta.st_dev, meta.st_ino


async def python_uses(workspace, directory, name, *, expected_directory=None):
    if not isinstance(name, str) or len(name) > 100 or not name.isidentifier():
        raise ValueError("supply one Python identifier")
    name = normalize("NFKC", name)
    if len(name) > 100 or iskeyword(name):
        raise ValueError("supply one non-keyword Python identifier")
    scan = _Scan("candidates", analysis="unresolved_ast_uses", skipped_unparseable=False)
    remaining = _MAX_FILES
    with _directory(workspace, directory) as (fd, base), closing(_walk_files(scan, fd, base)) as paths:
        if expected_directory is not None and _directory_identity(fd) != expected_directory:
            raise ValueError("selected Python directory changed")
        for parent, filename, path in paths:
            if not filename.endswith((".py", ".pyi")):
                continue
            if not remaining:
                scan.truncated = True
                break
            remaining -= 1
            try:
                text = workspace._read(parent, filename)
            except (OSError, ValueError):
                scan.extra["skipped_unparseable"] = True
                continue
            tree = _parse(text)
            if tree is None:
                scan.extra["skipped_unparseable"] = True
                continue
            uses = _use_sites(tree, name)
            if not uses:
                continue
            pin = sha256(text.encode("utf-8")).hexdigest()
            for line, column, kind, role in uses:
                if not scan.push({"path": path, "line": line, "expression_byte_column": column,
                                  "kind": kind, "role": role, "sha256": pin}):
                    return scan.report()
    return scan.report()


def _import_sites(tree, target):
    parent, _, member = target.rpartition(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == target:
                    yield alias.lineno, alias.col_offset, "import", alias.asname
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module == target:
                yield node.lineno, node.col_offset, "from_module", None
            elif parent and node.module == parent:
                for alias in node.names:
                    # The member may be an attribute exported by the parent.
                    if alias.name == member:
                        yield alias.lineno, alias.col_offset, "from_parent_member_candidate", alias.asname


async def python_importers(workspace, directory, target):
    """Find exact absolute import spellings, without resolving Python modules."""
    if not isinstance(target, str) or len(target) > 120:
        raise ValueError("supply a dotted Python module name")
    target = normalize("NFKC", target)
    if len(target) > 120 or not all(p.isidentifier() and not iskeyword(p) for p in target.split(".")):
        raise ValueError("supply a dotted Python module name")
    scan = _Scan("candidates", analysis="unresolved_absolute_imports", module=target, skipped_unparseable=False)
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
                text = workspace._read(parent, filename)
            except (OSError, ValueError):
                scan.extra["skipped_unparseable"] = True
                continue
            tree = _parse(text)
            if tree is None:
                scan.extra["skipped_unparseable"] = True
                continue
            sites = sorted(_import_sites(tree, target), key=lambda site: site[:3])
            if not sites:
                continue
            pin = sha256(text.encode()).hexdigest()
            for line, column, kind, alias in sites:
                candidate = {"path": path, "line": line, "byte_column": column + 1,
                             "kind": kind, "sha256": pin}
                if alias:
                    candidate["alias"] = alias
                if not scan.push(candidate):
                    return scan.report()
    return scan.report()
