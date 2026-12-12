"""Forward Python import candidates under one explicitly selected local import root."""
import ast
from collections import deque
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import re
import stat

from .local_paths import _DIR, _file_stamp, _path, _root, _stamp

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}", re.ASCII)
_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)
_EXCLUDED = {"__pycache__", "node_modules", "venv", "site_packages", "build", "dist"}
_MAX_SOURCE = 65_536
_MAX_ROWS = 40
_MAX_DEPTH = 8
_MAX_PROBES = 256
_MAX_OUTPUT = 32_768
_WALK_NODES = 12
_WALK_EDGES = 96
_WALK_BYTES = 512 * 1024


def _name(value):
    return _NAME.fullmatch(value) is not None and value.casefold() not in _EXCLUDED


def _parts(value, *, root=False):
    if root and value == ".":
        return ()
    if not isinstance(value, str) or len(value) > 240:
        raise ValueError("select a bounded visible relative Python path")
    parts = tuple(value.split("/"))
    if not root:
        if not parts[-1].endswith(".py"):
            raise ValueError("select a Python source file")
        parts = (*parts[:-1], parts[-1][:-3])
    if not 1 <= len(parts) <= _MAX_DEPTH or not all(_name(x) for x in parts):
        raise ValueError("select a supported visible Python layout")
    return parts


@contextmanager
def _parent(rootfd, parts):
    fd = os.dup(rootfd)
    try:
        for part in parts:
            opened = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = opened
        yield fd
    finally:
        os.close(fd)


class _Layout:
    def __init__(self, fd, prefix, *, byte_limit=None):
        self.fd = fd
        self.prefix = prefix
        self.probes = {}
        self.files = {}
        self.byte_limit = byte_limit
        self.bytes_read = 0

    def _stat(self, parts):
        try:
            with _parent(self.fd, parts[:-1]) as parent:
                meta = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                stamp = _file_stamp(meta)
                if stat.S_ISDIR(meta.st_mode):
                    return "directory", stamp
                if stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_size <= _MAX_SOURCE:
                    return "regular", stamp
                return "blocked", stamp
        except FileNotFoundError:
            return "missing", None
        except OSError:
            return "blocked", None

    def kind(self, parts):
        if not parts:
            return "directory"
        if parts not in self.probes:
            if len(self.probes) >= _MAX_PROBES:
                raise ValueError("Python layout exceeds the exact probe budget")
            self.probes[parts] = self._stat(parts)
        return self.probes[parts][0]

    def read(self, parts):
        if self.kind(parts) != "regular":
            raise ValueError("select a bounded regular Python file")
        if parts not in self.files:
            limit = _MAX_SOURCE if self.byte_limit is None else self.byte_limit - self.bytes_read
            data = self._read_file(parts, limit)
            self.files[parts] = data
            self.bytes_read += len(data)
        return self.files[parts]

    def _read_file(self, parts, limit):
        expected = self.probes[parts][1]
        with _parent(self.fd, parts[:-1]) as parent:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(parts[-1], flags, dir_fd=parent), "rb") as stream:
                opened = os.fstat(stream.fileno())
                if _file_stamp(opened) != expected:
                    raise ValueError("Python layout changed during inspection")
                if opened.st_size > limit:
                    raise ValueError("Python dependency walk exceeds the aggregate byte budget")
                data = stream.read(_MAX_SOURCE + 1)
                if len(data) != opened.st_size or _file_stamp(os.fstat(stream.fileno())) != expected:
                    raise ValueError("Python layout changed during inspection")
        return data

    def unchanged(self):
        if any(self._stat(parts) != stamp for parts, stamp in self.probes.items()):
            raise ValueError("Python layout changed during inspection")

        # A same-length overwrite can share both timestamps on a coarse clock.
        for parts, original in self.files.items():
            if self._read_file(parts, len(original)) != original:
                raise ValueError("Python source changed during inspection")

    def candidate(self, parts, kind):
        raw = self.read(parts)
        return {"path": "/".join(parts), "kind": kind, "sha256": sha256(raw).hexdigest()}

    def module(self, parts):
        if len(parts) > _MAX_DEPTH or not all(_name(x) for x in parts):
            return {"state": "unsupported_spelling", "candidates": []}
        for length in range(1, len(parts) + 1):
            current = self.prefix + parts[:length]
            module = (*current[:-1], current[-1] + ".py")
            package = (*current, "__init__.py")
            mod_type, dir_type = self.kind(module), self.kind(current)
            if mod_type not in ("missing", "regular") or dir_type not in ("missing", "directory"):
                return {"state": "unsupported_path", "candidates": []}
            init_type = self.kind(package) if dir_type == "directory" else "missing"
            if init_type == "blocked" or init_type == "directory":
                return {"state": "unsupported_path", "candidates": []}
            if mod_type == "regular" and init_type == "regular":
                return {"state": "ambiguous_layout", "candidates": [
                    self.candidate(module, "module"), self.candidate(package, "package"),
                ]}
            if dir_type == "directory" and init_type != "regular":
                return {"state": "unsupported_namespace_layout", "candidates": []}
            if mod_type == "regular":
                state = "local_candidate" if length == len(parts) else "not_a_package"
                return {"state": state, "candidates": [self.candidate(module, "module")]}
            if init_type != "regular":
                return {"state": "external_or_unresolved" if length == 1 else "missing_in_local_package",
                        "candidates": []}
            if length == len(parts):
                return {"state": "local_candidate", "candidates": [self.candidate(package, "package")]}
        return {"state": "unsupported_spelling", "candidates": []}


def _dynamic(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return ((isinstance(f, ast.Name) and f.id in {"__import__", "import_module"})
            or (isinstance(f, ast.Attribute) and f.attr == "import_module"
                and isinstance(f.value, ast.Name) and f.value.id == "importlib"))


def _rows(tree, declaring_package, layout, *, include_members=True):
    sites = (n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) or _dynamic(n))
    count = 0
    for node in sorted(sites, key=lambda n: (n.lineno, n.col_offset)):
        location = {"line": node.lineno, "column_utf8": node.col_offset + 1}
        if _dynamic(node):
            count += 1
            yield location | {"kind": "dynamic_spelling", "state": "not_resolved", "candidates": []}
        else:
            for alias in node.names:
                count += 1
                if count > _MAX_ROWS:
                    raise ValueError("Python source exceeds the exact import row budget")
                if len(alias.name) > 128 or (alias.asname is not None and len(alias.asname) > 64):
                    raise ValueError("Python import spelling exceeds output bounds")
                row = location | {"kind": "import" if isinstance(node, ast.Import) else "from",
                                  "name": alias.name, "alias": alias.asname}
                if isinstance(node, ast.Import):
                    yield row | layout.module(tuple(alias.name.split(".")))
                    continue
                spelling = node.module or ""
                if len(spelling) > 128:
                    raise ValueError("Python import spelling exceeds output bounds")
                row["from"] = "." * node.level + spelling
                if node.level and node.level > len(declaring_package):
                    yield row | {"state": "relative_outside_layout", "candidates": []}
                    continue
                stem = declaring_package[:len(declaring_package) - node.level + 1] if node.level else ()
                target = stem + (tuple(spelling.split(".")) if spelling else ())
                base = layout.module(target)
                row.update(base)
                if (include_members and alias.name != "*" and _name(alias.name) and base["state"] == "local_candidate"
                        and base["candidates"][0]["kind"] == "package"):
                    member = layout.module(target + (alias.name,))
                    row["possible_submodule"] = member
                row["member_resolution"] = "not_established"
                yield row
        if count > _MAX_ROWS:
            raise ValueError("Python source exceeds the exact import row budget")


def _source_bytes(layout, path, prefix, pin, *, allow_standalone_test=False):
    file_parts = _parts(path)
    if file_parts[:len(prefix)] != prefix or len(file_parts) <= len(prefix):
        raise ValueError("source must be inside the selected import root")
    if not isinstance(pin, str) or not _PIN.fullmatch(pin):
        raise ValueError("provide the exact source SHA-256")
    module = file_parts[len(prefix):]
    if module == ("__init__",):
        raise ValueError("select a module or a package inside the import root")
    relative = (*file_parts[:-1], file_parts[-1] + ".py")
    raw = layout.read(relative)
    if sha256(raw).hexdigest() != pin:
        raise ValueError("source changed since review")
    declaring = module[:-1]
    for depth in range(1, len(declaring) + 1):
        node = layout.module(declaring[:depth])
        if (allow_standalone_test and not prefix and declaring == ("tests",)
                and module[-1].startswith("test_") and node["state"] == "unsupported_namespace_layout"):
            # unittest can discover a loose test at the start directory. Do
            # not infer a package context for relative imports from it.
            return raw, ()
        if node["state"] != "local_candidate" or node["candidates"][0]["kind"] != "package":
            raise ValueError("source package layout is unsupported or ambiguous")
    return raw, declaring


def _tree(raw):
    try:
        return ast.parse(raw.decode("utf-8"))
    except (UnicodeError, SyntaxError, RecursionError):
        raise ValueError("source is not supported UTF-8 Python syntax") from None


@contextmanager
def _snapshot(workspace, import_root, *, byte_limit=None, expected_workspace=None):
    prefix = _parts(import_root, root=True)
    root_path = _path(workspace.root)
    with _root(root_path) as fd:
        opened = os.fstat(fd)
        if expected_workspace is not None and workspace.identity_for_stat(opened) != expected_workspace:
            raise ValueError("workspace changed before inspection")
        original = _stamp(opened)
        layout = _Layout(fd, prefix, byte_limit=byte_limit)
        if layout.kind(prefix) != "directory":
            raise ValueError("choose an existing visible import root")
        yield layout, prefix
        with _root(root_path) as reopened:
            if _stamp(os.fstat(reopened)) != original:
                raise ValueError("workspace changed during inspection")
            layout.unchanged()


def _bounded_output(result):
    if len(json.dumps(result, ensure_ascii=True)) > _MAX_OUTPUT:
        raise ValueError("Python dependency view exceeds the exact output budget")
    return result


def dependencies(workspace, path, import_root, expected_sha256):
    with _snapshot(workspace, import_root) as (layout, prefix):
        raw, declaring = _source_bytes(layout, path, prefix, expected_sha256)
        result = {"source": path, "source_sha256": expected_sha256, "import_root": import_root,
                  "resolution": "static_local_candidates_only", "imports": list(_rows(_tree(raw), declaring, layout))}
    return _bounded_output(result)


def _cycle_edges(edges, nodes):
    # A repeated target can be a diamond, not a cycle. Confirm reachability
    # from target back to source over only fully inspected, admitted edges.
    parsed = {n["path"] for n in nodes if n["state"] == "inspected"}
    links = {path: set() for path in parsed}
    for edge in edges:
        target = edge.get("target", {}).get("path")
        if edge["disposition"] == "included" and target in parsed:
            links[edge["source"]].add(target)

    def reaches(start, goal):
        pending, seen = [start], set()
        while pending:
            item = pending.pop()
            if item == goal:
                return True
            if item not in seen:
                seen.add(item)
                pending.extend(links[item] - seen)
        return False

    for edge in edges:
        target = edge.get("target", {}).get("path")
        edge["observed_cycle"] = (edge["disposition"] == "included" and target in parsed
                                  and reaches(target, edge["source"]))


def dependency_walk(workspace, path, import_root, expected_sha256, depth, *, allow_standalone_test=False,
                    expected_workspace=None):
    """Breadth-first walk of only clear local base candidates, never runtime imports."""
    if type(depth) is not int or not 1 <= depth <= 3:
        raise ValueError("select a dependency depth from 1 to 3")
    with _snapshot(workspace, import_root, byte_limit=_WALK_BYTES,
                   expected_workspace=expected_workspace) as (layout, prefix):
        pending = deque([(path, expected_sha256, 0)])
        selected = {path: expected_sha256}
        nodes, edges = [], []
        while pending:
            name, pin, distance = pending.popleft()
            raw, declaring = _source_bytes(layout, name, prefix, pin,
                                           allow_standalone_test=allow_standalone_test and not distance)
            state = "inspected"
            try:
                tree = _tree(raw)
            except ValueError:
                if not distance:
                    raise
                state, tree = "unsupported_source_syntax", None
            nodes.append({"path": name, "sha256": pin, "depth": distance, "state": state})
            if tree is None:
                continue
            for row in _rows(tree, declaring, layout, include_members=False):
                if len(edges) >= _WALK_EDGES:
                    raise ValueError("Python dependency walk exceeds the exact edge budget")
                edge = {"source": name, **row, "disposition": "not_followed"}
                if row["state"] == "local_candidate" and len(row["candidates"]) == 1:
                    target = row["candidates"][0]
                    to, digest = target["path"], target["sha256"]
                    edge["target"] = target
                    if to in selected:
                        if selected[to] != digest:
                            raise ValueError("Python dependency target changed during inspection")
                        edge["disposition"] = "included"
                    elif distance == depth:
                        edge["disposition"] = "depth_frontier"
                    elif len(selected) >= _WALK_NODES:
                        edge["disposition"] = "node_frontier"
                    else:
                        selected[to] = digest
                        pending.append((to, digest, distance + 1))
                        edge["disposition"] = "included"
                edges.append(edge)
        _cycle_edges(edges, nodes)
    return _bounded_output({"source": path, "source_sha256": expected_sha256, "import_root": import_root,
                            "resolution": "bounded_static_local_walk", "depth_limit": depth, "nodes": nodes,
                            "frontier": sum(edge["disposition"].endswith("_frontier") for edge in edges),
                            "imports": edges})
