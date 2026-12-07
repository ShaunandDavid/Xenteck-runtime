"""Read one flat local npm v3 lock, optionally verifying exact private archives."""
import argparse
from base64 import b64decode, b64encode
from hashlib import sha256, sha512
from hmac import compare_digest
import json
import os
import re
import stat

from .document_capture import StaleCapture, _read_at, _stable_root, _unchanged
from .local_paths import _file_stamp, _path, _root, _stamp
from .node_archive import _decode, _DIGEST, _PACKAGE, _VERSION, _ZIP_LIMIT
from .openapi_connector import _read_json
from .workspace import Workspace

_METADATA = 32_768
_FILES = ("package.json", "package-lock.json")
_LIMIT = 8
_SRI = re.compile(r"sha512-([A-Za-z0-9+/]{86}==)", re.ASCII)


class LockChanged(ValueError):
    """Selected metadata or artifact bytes differ from their reviewed pins."""


def _read_metadata(fd, name):
    before = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 0 < before.st_size <= _METADATA:
        raise ValueError("choose regular bounded npm metadata files")
    pin = _file_stamp(before)
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd), "rb") as stream:
        if _file_stamp(os.fstat(stream.fileno())) != pin:
            raise LockChanged()
        data = stream.read(_METADATA + 1)
        if len(data) != before.st_size or _file_stamp(os.fstat(stream.fileno())) != pin:
            raise LockChanged()
    _unchanged(fd, name, pin)
    return data, pin


def _decode_meta(data):
    try:
        return _read_json(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid npm metadata JSON") from exc


def _text(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _manifest(doc):
    required = {"name", "version", "dependencies"}
    if (type(doc) is not dict or set(doc) != required or not _text(_PACKAGE, doc["name"])
            or not _text(_VERSION, doc["version"]) or type(doc["dependencies"]) is not dict
            or not 1 <= len(doc["dependencies"]) <= _LIMIT):
        raise ValueError("use a minimal npm manifest with explicit local dependencies")
    return doc["dependencies"]


def _layout(manifest, lock):
    roots = _manifest(manifest)
    if (type(lock) is not dict or set(lock) != {"name", "version", "requires", "lockfileVersion", "packages"}
            or type(lock["lockfileVersion"]) is not int or lock["lockfileVersion"] != 3
            or lock["requires"] is not True or lock["name"] != manifest["name"]
            or lock["version"] != manifest["version"]):
        raise ValueError("use a matching npm v3 lock with a closed packages map")
    packages = lock["packages"]
    if (type(packages) is not dict or not 2 <= len(packages) <= _LIMIT + 1
            or packages.get("") != manifest):
        raise ValueError("npm lock root or package count does not match")
    selected = {}
    for key, row in packages.items():
        if key == "":
            continue
        name = key.removeprefix("node_modules/")
        if (key != "node_modules/" + name or not _text(_PACKAGE, name) or type(row) is not dict
                or set(row) - {"dependencies"} != {"version", "resolved", "integrity"}
                or not _text(_VERSION, row["version"])):
            raise ValueError("only flat, script-free, exact local package entries are supported")
        version = row["version"]
        if row["resolved"] not in (f"file:archives/{name}.tgz", f"file:archives/{name}-{version}.tgz"):
            raise ValueError("archive references must be canonical local file:archives names")
        integrity = _SRI.fullmatch(row["integrity"]) if isinstance(row["integrity"], str) else None
        if not integrity or b64encode(b64decode(integrity[1])).decode("ascii") != integrity[1]:
            raise ValueError("each archive needs one canonical SHA-512 integrity value")
        deps = row.get("dependencies", {})
        if (type(deps) is not dict or len(deps) > _LIMIT
                or any(not _text(_PACKAGE, dep) or not _text(_VERSION, pin) for dep, pin in deps.items())):
            raise ValueError("transitive dependencies must use exact versions")
        selected[name] = {"name": name, "version": version, "archive": row["resolved"][len("file:archives/"):],
                          "integrity": row["integrity"], "dependencies": deps}
    if len({r["archive"] for r in selected.values()}) != len(selected):
        raise ValueError("lock entries must not alias the same local archive")
    for root, ref in roots.items():
        if root not in selected or ref != "file:archives/" + selected[root]["archive"]:
            raise ValueError("direct dependency does not select its exact locked archive")

    seen, active = set(), set()

    def visit(name):
        if name in active:
            raise ValueError("cyclic offline closures are not supported")
        if name in seen:
            return
        active.add(name)
        for dep, version in selected[name]["dependencies"].items():
            if dep not in selected or selected[dep]["version"] != version:
                raise ValueError("a transitive lock entry is absent or mismatched")
            visit(dep)
        active.remove(name)
        seen.add(name)

    for root in sorted(roots):
        visit(root)
    if seen != selected.keys():
        raise ValueError("lock contains an entry outside the direct dependency closure")
    return sorted(roots), [selected[name] for name in sorted(selected)]


def _verified_archives(directory, workspace, packages, recheck):
    target = _path(directory)
    if target.is_relative_to(workspace) or workspace.is_relative_to(target):
        raise ValueError("select a separate private archive directory")
    stamps = {}
    with _root(target) as fd:
        _stable_root(fd, fd)
        for row in packages:
            raw, pin = _read_at(fd, row["archive"], _ZIP_LIMIT)
            stamps[row["archive"]] = pin
            observed = "sha512-" + b64encode(sha512(raw).digest()).decode("ascii")
            if not compare_digest(observed, row["integrity"]):
                raise LockChanged()
            digest = sha256(raw).hexdigest()
            package, _ = _decode(raw, digest, package_set=True)
            if any(package[key] != row[key] for key in ("name", "version", "dependencies")):
                raise ValueError("archive metadata does not match the reviewed lock entry")
            row.update(archive_sha256=digest, archive_bytes=len(raw))
        recheck()
        with _root(target) as fresh:
            _stable_root(fd, fresh)
        for name, pin in stamps.items():
            _unchanged(fd, name, pin)


def inspect(workspace, *, archives=None, expect_manifest=None, expect_lock=None):
    expected = expect_manifest, expect_lock
    if (any(pin is not None for pin in expected) or archives is not None) and not all(
            _text(_DIGEST, pin) for pin in expected):
        raise ValueError("supply both exact metadata SHA-256 pins to reopen or verify archives")
    root = _path(workspace)
    with _root(root) as fd:
        scope = _stamp(os.fstat(fd))
        (manifest, manifest_pin), (lock, lock_pin) = [_read_metadata(fd, name) for name in _FILES]
        observed = sha256(manifest).hexdigest(), sha256(lock).hexdigest()
        if expect_manifest is not None and not all(compare_digest(a, b) for a, b in zip(observed, expected)):
            raise LockChanged()
        roots, packages = _layout(_decode_meta(manifest), _decode_meta(lock))

        def recheck():
            with _root(root) as fresh:
                if _stamp(os.fstat(fresh)) != scope:
                    raise LockChanged()
            for name, pin in zip(_FILES, (manifest_pin, lock_pin)):
                _unchanged(fd, name, pin)

        if archives is not None:
            _verified_archives(archives, root, packages, recheck)
        else:
            recheck()
    return {"mode": "offline_npm_v3_review", "manifest_sha256": observed[0], "lock_sha256": observed[1],
            "status": "archives_verified" if archives is not None else "declarations_only",
            "roots": roots, "packages": packages, "execution_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck npm-lock-review", description=__doc__)
    parser.add_argument("--workspace", required=True, help="Existing directory containing package.json and package-lock.json")
    parser.add_argument("--archives", help="Explicit separate private directory of exact tarballs")
    parser.add_argument("--expect-manifest")
    parser.add_argument("--expect-lock")
    args = parser.parse_args(argv)
    try:
        report = inspect(Workspace(args.workspace).root, archives=args.archives,
                         expect_manifest=args.expect_manifest, expect_lock=args.expect_lock)
    except (LockChanged, StaleCapture):
        parser.exit(3, "npm metadata or selected archive changed; inspect the exact bytes again\n")
    except OSError:
        parser.exit(2, "npm metadata or selected private archive is unavailable\n")
    except (ValueError, RuntimeError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
