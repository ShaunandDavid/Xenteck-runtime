"""Review private, script-free local npm-style archives without extracting them."""
import gzip
from hashlib import sha256
from io import BytesIO
import re
import tarfile
import zlib

from .document_capture import _read_at, _stable_root, _unchanged
from .local_paths import _path, _root
from .openapi_connector import _read_json

_ARCHIVE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\.tgz")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_PACKAGE = re.compile(r"[a-z][a-z0-9_-]{0,47}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
_MODULE = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_-]{0,39}/){0,4}[A-Za-z_][A-Za-z0-9_.-]{0,55}\.(?:js|mjs|cjs)")
_DIR = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_-]{0,39}/){0,3}[A-Za-z_][A-Za-z0-9_-]{0,39}")
_BLOCK = 512
_ZIP_LIMIT = 256 * 1024
_TAR_LIMIT = 512 * 1024
_MEMBER_LIMIT = 32
_FILE_LIMIT = 64 * 1024


class NodeArchiveMismatch(ValueError):
    """A selected archive no longer has the independently reviewed bytes."""


def _members(raw):
    """Interpret only small, ordinary ustar records, never filesystem extraction."""
    try:
        with gzip.GzipFile(fileobj=BytesIO(raw)) as compressed:
            data = compressed.read(_TAR_LIMIT + 1)
    except (EOFError, OSError, zlib.error) as exc:
        raise ValueError("expected a valid bounded gzip archive") from exc
    if not 2 * _BLOCK <= len(data) <= _TAR_LIMIT or len(data) % _BLOCK:
        raise ValueError("archive exceeds bounds or is not a complete ustar stream")

    count, pos = 0, 0
    files, dirs, names = {}, set(), set()
    zero = bytes(_BLOCK)
    while pos + _BLOCK <= len(data):
        block = data[pos:pos + _BLOCK]
        if block == zero:
            if len(data) - pos < 2 * _BLOCK or any(data[pos:]):
                raise ValueError("archive must end in clean ustar padding")
            break
        count += 1
        if count > _MEMBER_LIMIT or block[257:265] != b"ustar\x0000":
            raise ValueError("use at most 32 ordinary ustar members")
        try:
            member = tarfile.TarInfo.frombuf(block, "ascii", "strict")
        except (tarfile.HeaderError, UnicodeError, ValueError) as exc:
            raise ValueError("invalid ustar member header") from exc
        pos += _BLOCK
        if not 0 <= member.size <= _FILE_LIMIT or member.linkname or member.mode & 0o7000:
            raise ValueError("unsupported archive member metadata")
        readonly_types = {tarfile.REGTYPE, tarfile.AREGTYPE}
        directory = member.type == tarfile.DIRTYPE
        if member.type not in readonly_types and not directory:
            raise ValueError("archive accepts only regular files and directories")
        if directory and member.size:
            raise ValueError("archive directory must not carry bytes")
        name = member.name
        if name != "package" and not name.startswith("package/"):
            raise ValueError("archive members must have one package/ root")
        if name.casefold() in names:
            raise ValueError("duplicate or case-aliased archive member")
        names.add(name.casefold())
        rel = name[8:]
        if any(part.casefold() == "node_modules" for part in rel.split("/")):
            raise ValueError("nested node_modules is not supported")
        if directory:
            if name != "package" and not _DIR.fullmatch(rel):
                raise ValueError("unsupported archive directory")
            dirs.add(rel)
            continue
        if rel != "package.json" and not _MODULE.fullmatch(rel):
            raise ValueError("archive accepts only package.json and safe JavaScript module files")
        end = pos + member.size
        padded = pos + ((member.size + _BLOCK - 1) // _BLOCK) * _BLOCK
        if padded > len(data) or any(data[end:padded]):
            raise ValueError("incomplete archive member or invalid padding")
        body = data[pos:end]
        if b"\0" in body:
            raise ValueError("archive package members must be plain UTF-8")
        body.decode("utf-8")
        files[rel] = body
        pos = padded
    else:
        raise ValueError("archive has no terminating ustar padding")
    prefixes = set()
    for path in files:
        parts = path.split("/")
        for i in range(1, len(parts)):
            prefixes.add("/".join(parts[:i]))
    if dirs - ({""} | prefixes) or {name.casefold() for name in files} & {p.casefold() for p in prefixes}:
        raise ValueError("archive directories must match the admitted file tree")
    prefix_flavors = {}
    for name in sorted(prefixes):
        folded = name.casefold()
        if folded in prefix_flavors:
            raise ValueError("archive has case-aliased parent directories")
        prefix_flavors[folded] = name
    return files


def _decode(raw, actual, *, package_set=False):
    files = _members(raw)
    try:
        manifest = _read_json(files.get("package.json", b"").decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("archive needs one valid package.json") from exc
    required = {"name", "version", "type", "main"}
    if not package_set and (type(manifest) is not dict or set(manifest) != required
                            or any(type(value) is not str for value in manifest.values())):
        raise ValueError("package.json accepts only name, version, type and main; no scripts or dependencies")
    if package_set:
        if (type(manifest) is not dict or set(manifest) - {"dependencies"} != required
                or any(type(manifest[field]) is not str for field in required)):
            raise ValueError("package sets allow only name, version, type, main and exact dependencies")
        dependencies = manifest.get("dependencies", {})
        if (type(dependencies) is not dict or len(dependencies) > 3
                or any(not _PACKAGE.fullmatch(dep) or type(pin) is not str or not _VERSION.fullmatch(pin)
                       for dep, pin in dependencies.items())):
            raise ValueError("package-set dependencies require exact local package names and versions")
    name, version, kind = manifest["name"], manifest["version"], manifest["type"]
    main = manifest["main"].removeprefix("./")
    if (not _PACKAGE.fullmatch(name) or not _VERSION.fullmatch(version)
            or kind not in {"module", "commonjs"} or not _MODULE.fullmatch(main) or main not in files):
        raise ValueError("package name, version, module type or exact entry file is unsupported")
    report = {"name": name, "version": version, "type": kind, "main": main,
              "archive_sha256": actual, "format": "closed-ustar-js-v1",
              "files": [{"path": path, "bytes": len(data), "sha256": sha256(data).hexdigest()}
                        for path, data in sorted(files.items())]}
    if package_set:
        report["dependencies"] = dependencies
    return report, {f"node_modules/{name}/{path}": data for path, data in files.items()}


def _capture(path, expected, workspace_root, *, package_set=False):
    target = _path(path)
    if (not _ARCHIVE.fullmatch(target.name) or target.is_relative_to(workspace_root)
            or not isinstance(expected, str) or not _DIGEST.fullmatch(expected)):
        raise ValueError("select an absolute private .tgz outside the workspace and its exact SHA-256")
    with _root(target.parent) as fd:
        with _root(target.parent) as same:
            _stable_root(fd, same)
        raw, pin = _read_at(fd, target.name, _ZIP_LIMIT)
        actual = sha256(raw).hexdigest()
        if actual != expected:
            raise NodeArchiveMismatch("dependency archive differs; review exact bytes again")
        report, files = _decode(raw, actual, package_set=package_set)
        _unchanged(fd, target.name, pin)
        with _root(target.parent) as same:
            _stable_root(fd, same)
    return report, files



def capture(path, expected, workspace_root):
    return _capture(path, expected, workspace_root)


def capture_set(selections, roots, workspace_root):
    """Validate one exact, flat, closed package set before allowing a run review."""
    if (not 2 <= len(selections) <= 4 or not 1 <= len(roots) <= 4
            or any(type(root) is not str or not _PACKAGE.fullmatch(root) for root in roots)
            or len(set(roots)) != len(roots)):
        raise ValueError("choose two to four exact offline archives and distinct explicit package roots")

    packages, files, total = {}, {}, 0
    for path, pin in selections:
        report, members = _capture(path, pin, workspace_root, package_set=True)
        name = report["name"]
        if name in packages:
            raise ValueError("offline set cannot contain two archives for one package name")
        total += sum(map(len, members.values()))
        if total > 1024 * 1024:
            raise ValueError("offline package set exceeds its aggregate captured byte limit")
        packages[name] = report
        files.update(members)

    visited, visiting = set(), set()

    def visit(name):
        if name in visiting:
            raise ValueError("offline package set contains a dependency cycle")
        if name in visited:
            return
        if name not in packages:
            raise ValueError("offline package set is missing a selected root")
        visiting.add(name)
        for dep, version in packages[name]["dependencies"].items():
            if dep not in packages or packages[dep]["version"] != version:
                raise ValueError("offline package set is missing an exact declared dependency version")
            visit(dep)
        visiting.remove(name)
        visited.add(name)

    for root in roots:
        visit(root)
    if visited != packages.keys():
        raise ValueError("offline package set contains an archive outside the declared closure")
    return ({"format": "closed-node-package-set-v1", "roots": sorted(roots),
             "packages": [packages[name] for name in sorted(packages)]}, files)
