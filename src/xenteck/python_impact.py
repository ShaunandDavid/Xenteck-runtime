"""Operator-only reverse static Python dependency review for one bounded subtree."""
from collections import Counter, defaultdict, deque
from hashlib import sha256
import hmac
import json
import os
import stat

from .local_paths import _file_stamp
from .python_dependencies import (
    _MAX_DEPTH, _PIN, _WALK_BYTES, _bounded_output, _cycle_edges, _name, _parent, _parts,
    _rows, _snapshot, _source_bytes, _tree,
)

_FILE_LIMIT = 36
_PICK_LIMIT = 16
_ENTRY_LIMIT = 128
_SITE_LIMIT = 256
_REVIEW = "bounded_static_local_python_impact_v1"


def _directory_stamp(layout, parts):
    with _parent(layout.fd, parts) as fd:
        return _file_stamp(os.fstat(fd))


def _inventory(layout, scan):
    pending = [scan]
    snapshots, files = {}, []
    ignored = Counter()
    entries = 0
    while pending:
        directory = pending.pop()
        with _parent(layout.fd, directory) as fd:
            snapshots[directory] = _file_stamp(os.fstat(fd))
            with os.scandir(fd) as listing:
                for entry in listing:
                    entries += 1
                    if entries > _ENTRY_LIMIT:
                        raise ValueError("Python impact scan exceeds the exact directory entry budget")
                    name = entry.name
                    if name.startswith("."):
                        ignored["hidden_or_excluded_entries"] += 1
                        continue
                    parts = (*directory, name)
                    info = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode):
                        if len(parts) >= _MAX_DEPTH or not _name(name):
                            ignored["hidden_or_excluded_entries"] += 1
                        else:
                            pending.append(parts)
                        continue
                    if not name.endswith(".py"):
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not _name(name[:-3]):
                        ignored["unsupported_source_entries"] += 1
                        continue
                    if len(files) == _FILE_LIMIT:
                        raise ValueError("Python impact scan exceeds the exact source file budget")
                    files.append(parts)
            if _file_stamp(os.fstat(fd)) != snapshots[directory]:
                raise ValueError("Python impact inventory changed during listing")
    return sorted(files), snapshots, ignored


def _module_path(parts, prefix):
    relative = parts[len(prefix):]
    file = relative[-1]
    return relative[:-1] if file == "__init__.py" else (*relative[:-1], file[:-3])


def _layout_path(layout, parts, prefix):
    target = layout.module(_module_path(parts, prefix))
    return (target["state"] == "local_candidate" and
            target["candidates"][0]["path"] == "/".join(parts))


def _site_rows(rows, source, digest, omissions):
    for row in rows:
        if row["state"] != "local_candidate":
            omissions[row["state"]] += 1
            continue
        location = {"source": source, "source_sha256": digest, "line": row["line"],
                    "column_utf8": row["column_utf8"]}
        yield location | {"target": row["candidates"][0], "disposition": "included"}
        member = row.get("possible_submodule")
        if member and member["state"] == "local_candidate":
            yield location | {"target": member["candidates"][0], "disposition": "possible_from_member"}
        elif member and member["state"] == "ambiguous_layout":
            omissions["ambiguous_from_member"] += 1


def _impact_view(path, candidate_edges, depth, files):
    reverse = defaultdict(set)
    for edge in candidate_edges:
        if edge["disposition"] == "included":
            reverse[edge["target"]["path"]].add(edge["source"])
    distances = {path: 0}
    queue = deque([path])
    while queue:
        current = queue.popleft()
        for caller in sorted(reverse[current]):
            if caller not in distances:
                distances[caller] = distances[current] + 1
                queue.append(caller)
    included = {name for name, d in distances.items() if d <= depth}
    nodes = [{"path": name, "sha256": files[name], "distance": d, "state": "inspected"}
             for name, d in sorted(distances.items(), key=lambda item: (item[1], item[0])) if name in included]
    imports = [edge.copy() for edge in candidate_edges if edge["disposition"] == "included"
               and edge["source"] in included and edge["target"]["path"] in included]
    _cycle_edges(imports, nodes)
    possible = [edge for edge in candidate_edges if edge["disposition"] == "possible_from_member"
                and edge["target"]["path"] in included and distances[edge["target"]["path"]] < depth]
    return {"importers": [node for node in nodes if node["distance"]], "import_sites": imports,
            "possible_from_member_sites": possible,
            "beyond_depth": len(distances) - len(included)}


def _file_parts(path):
    parts = _parts(path)
    return (*parts[:-1], parts[-1] + ".py")


def _selections(selected):
    if not isinstance(selected, (list, tuple)) or not 1 <= len(selected) <= _PICK_LIMIT:
        raise ValueError("choose between one and sixteen exact Python files")
    picked = {}
    for item in selected:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ValueError("supply a path and digest for each Python file")
        path, pin = item
        parts = _file_parts(path)
        if parts in picked:
            raise ValueError("do not repeat an exact Python file")
        if not isinstance(pin, str) or not _PIN.fullmatch(pin):
            raise ValueError("provide an exact SHA-256 for every selected Python file")
        picked[parts] = pin
    return dict(sorted(picked.items()))


def _read_selected(layout, parts, prefix):
    if parts[:len(prefix)] != prefix:
        # An operator may pin a script or test anywhere in the same
        # workspace. An external-to-root script has no inferred package.
        return layout.read(parts), ()
    if not _layout_path(layout, parts, prefix):
        raise ValueError("selected Python source has ambiguous or unsupported package layout")
    return layout.read(parts), parts[len(prefix):-1]


def review_impact(workspace, path, import_root, scan, expected_sha256, depth, *, expect=None, selected=None):
    if type(depth) is not int or not 1 <= depth <= 3:
        raise ValueError("select a Python impact depth from 1 to 3")
    if expect is not None and (not isinstance(expect, str) or not _PIN.fullmatch(expect)):
        raise ValueError("provide an exact Python impact review SHA-256")
    if (scan is None) == (selected is None):
        raise ValueError("choose an impact subtree or exact files, not both")
    picked = _selections(selected) if selected is not None else None
    scan_parts = _parts(scan, root=True) if scan is not None else None
    with _snapshot(workspace, import_root, byte_limit=_WALK_BYTES) as (layout, prefix):
        if scan_parts is not None and scan_parts[:len(prefix)] != prefix:
            raise ValueError("impact scan must stay inside the selected import root")
        target_parts = _file_parts(path)
        raw, _ = _source_bytes(layout, path, prefix, expected_sha256)
        if not _layout_path(layout, target_parts, prefix):
            raise ValueError("selected Python target is ambiguous or unsupported")
        # Confirm the target parses even if it is not in the selected scan.
        _tree(raw)
        if picked is None:
            seen, directories, omissions = _inventory(layout, scan_parts)
        else:
            seen, directories, omissions = picked, {}, Counter()
            for candidate, expected in picked.items():
                # Validate the complete exact selection before graph construction.
                if not hmac.compare_digest(sha256(layout.read(candidate)).hexdigest(), expected):
                    raise ValueError("selected Python source changed since review")
        sources = {path: expected_sha256}
        edges = []
        sites = 0
        for parts in seen:
            name = "/".join(parts)
            if picked is not None:
                raw, declaring = _read_selected(layout, parts, prefix)
                digest = picked[parts]
            else:
                kind = layout.kind(parts)
                if kind == "blocked":
                    omissions["unsupported_source_entries"] += 1
                    continue
                if kind != "regular":
                    raise ValueError("Python impact inventory changed before inspection")
                if not _layout_path(layout, parts, prefix):
                    omissions["namespace_or_ambiguous_source"] += 1
                    continue
                digest = sha256(layout.read(parts)).hexdigest()
                raw, declaring = _source_bytes(layout, name, prefix, digest)
            try:
                tree = _tree(raw)
            except ValueError:
                if picked is not None:
                    raise
                omissions["unsupported_source_syntax"] += 1
                continue
            sources[name] = digest
            rows = tuple(_rows(tree, declaring, layout))
            sites += len(rows)
            if sites > _SITE_LIMIT:
                raise ValueError("Python impact scan exceeds the exact import site budget")
            edges.extend(_site_rows(rows, name, digest, omissions))
        if any(_directory_stamp(layout, directory) != stamp for directory, stamp in directories.items()):
            raise ValueError("Python impact inventory changed during inspection")
        result = {"target": path, "source_sha256": expected_sha256, "import_root": import_root,
                  "scan": scan, "depth": depth, "resolution": _REVIEW, "inspected_files": len(sources),
                  "omitted_or_unresolved": dict(sorted(omissions.items())),
                  **_impact_view(path, edges, depth, sources)}
        if picked is not None:
            result["selection"] = [{"path": "/".join(parts), "sha256": digest} for parts, digest in picked.items()]
        # Recheck the whole parsed selection, including files with no matching
        # import site: a later reread must not claim the same review if they changed.
        binding = {"report": result, "edges": edges,
                   "workspace": workspace.identity_for_stat(os.fstat(layout.fd)),
                   "sources": {"/".join(parts): sha256(raw).hexdigest() for parts, raw in layout.files.items()}}
        pin = sha256(json.dumps(binding, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
        if expect is not None and not hmac.compare_digest(expect, pin):
            raise ValueError("Python impact review changed since inspection")
    return _bounded_output(result | {"review_sha256": pin})
