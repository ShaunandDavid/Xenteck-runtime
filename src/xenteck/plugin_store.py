"""Private local installation and exact selection of data-only workflow plugins."""
import argparse
from contextlib import contextmanager
import fcntl
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
import stat
import tomllib
from uuid import uuid4

from .extensions import CatalogPin, LABEL, parse_catalog
from .local_paths import _file_stamp, _path, _root, _stamp

_TAG = re.compile(rf"({LABEL})@([1-9][0-9]{{0,6}})")
_PIN = re.compile(r"[a-f0-9]{64}")
_MAX_REVISION = 1_000_000
_MAX_BYTES = 65_536
_MAX_ENTRIES = 128
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _tag(value):
    match = _TAG.fullmatch(value)
    if not match or int(match[2]) > _MAX_REVISION:
        raise ValueError("select an exact NAME@REVISION plugin version")
    return match[1], int(match[2])


def _observe(fd, filename, *, private=False):
    before = os.stat(filename, dir_fd=fd, follow_symlinks=False)
    allowed_mode = stat.S_IMODE(before.st_mode) == 0o600 if private else not before.st_mode & 0o022
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_uid != os.geteuid()
            or not allowed_mode or before.st_size > _MAX_BYTES
            or before.st_dev != os.fstat(fd).st_dev):
        raise ValueError("plugin needs a bounded regular owner-controlled file without links")
    with os.fdopen(os.open(filename, _FILE, dir_fd=fd), "rb") as stream:
        stamp = _file_stamp(before)
        if _file_stamp(os.fstat(stream.fileno())) != stamp:
            raise ValueError("plugin file changed before read")
        data = stream.read(_MAX_BYTES + 1)
        if (len(data) != before.st_size or len(data) > _MAX_BYTES
                or _file_stamp(os.fstat(stream.fileno())) != stamp
                or _file_stamp(os.stat(filename, dir_fd=fd, follow_symlinks=False)) != stamp):
            raise ValueError("plugin file changed during read")
    return data


def _unlink_owned(fd, filename, identity):
    try:
        if _stamp(os.stat(filename, dir_fd=fd, follow_symlinks=False)) == identity:
            os.unlink(filename, dir_fd=fd)
    except FileNotFoundError:
        pass


def _parse(data, expect=None):
    actual = sha256(data).hexdigest()
    if expect is not None and (not _PIN.fullmatch(expect) or not compare_digest(expect, actual)):
        raise ValueError("plugin fingerprint changed; review exact bytes before selecting")
    try:
        document = tomllib.loads(data.decode("utf-8"))
    except (RecursionError, ValueError):
        raise ValueError("plugin manifest must be valid UTF-8 TOML without duplicate keys") from None
    meta = document.pop("plugin", None)
    if not isinstance(meta, dict) or set(meta) != {"schema", "catalog_api", "name", "revision"}:
        raise ValueError("plugin manifest accepts only schema, catalog_api, name and revision")
    if any(type(meta[key]) is not int or meta[key] != 1 for key in ("schema", "catalog_api")):
        raise ValueError("incompatible plugin manifest schema or catalog API")
    name, revision = meta["name"], meta["revision"]
    if (not isinstance(name, str) or not re.fullmatch(LABEL, name)
            or type(revision) is not int or not 1 <= revision <= _MAX_REVISION):
        raise ValueError("invalid plugin name or revision")
    tag = f"{name}@{revision}"
    registry = parse_catalog(document, filename=tag + ".toml", pin=CatalogPin(f"plugin:{name}", revision, actual))
    if not registry.skills and not registry.notices and not registry.tool_notices:
        raise ValueError("plugin must contain at least one declarative skill or notice")
    return tag, registry


def _report(tag, registry):
    report = {"plugin": tag, **registry.pin.metadata(), "schema": 1, "catalog_api": 1,
              "skills": sorted(registry.skills), "notices": sorted(n.name for n in registry.notices)}
    if registry.tool_notices:
        report["tool_notices"] = sorted(n.name for n in registry.tool_notices)
    return report


def _changes(before, after, fields):
    """Report declaration changes without including hints, notices or hooks."""
    changed = []
    for name in sorted(before.keys() & after.keys()):
        parts = [key for key in fields if getattr(before[name], key) != getattr(after[name], key)]
        if not parts:
            continue
        row = {"name": name, "fields": parts}
        if "requires" in parts:
            row["scopes_added"] = sorted(after[name].requires - before[name].requires)
            row["scopes_removed"] = sorted(before[name].requires - after[name].requires)
        changed.append(row)
    return {"added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()), "changed": changed}


class PluginStore:
    def __init__(self, store, workspaces):
        self.store = _path(store)
        self.workspaces = _path(workspaces)
        if (self.store.is_relative_to(self.workspaces) or self.workspaces.is_relative_to(self.store)):
            raise ValueError("private plugin store must be separate from graph workspaces")
        with _root(self.workspaces):
            pass
        with _root(self.store) as fd:
            self.identity = _stamp(os.fstat(fd))
            self._check(fd)

    def _check(self, fd):
        meta = os.fstat(fd)
        if (_stamp(meta) != self.identity or meta.st_uid != os.geteuid()
                or stat.S_IMODE(meta.st_mode) != 0o700):
            raise ValueError("plugin store must be an unchanged owner-private 0700 directory")

    @contextmanager
    def _directory(self, *, writing=False):
        with _root(self.store) as fd:
            mode = fcntl.LOCK_EX if writing else fcntl.LOCK_SH
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("plugin store is busy; retry the operation") from None
            self._check(fd)
            yield fd

    def _source(self, source):
        path = _path(source)
        if path.is_relative_to(self.store) or path.is_relative_to(self.workspaces) or not path.name.endswith(".toml"):
            raise ValueError("select a TOML source outside the plugin store and graph workspaces")
        with _root(path.parent) as fd:
            data = _observe(fd, path.name)
            with _root(path.parent) as current:
                if _stamp(os.fstat(current)) != _stamp(os.fstat(fd)):
                    raise ValueError("plugin source parent changed during read")
            return data

    def review(self, source):
        return _report(*_parse(self._source(source)))

    def review_upgrade(self, baseline, baseline_sha256, source, candidate_sha256):
        base_name, base_revision = _tag(baseline)
        if not all(_PIN.fullmatch(pin) for pin in (baseline_sha256, candidate_sha256)):
            raise ValueError("supply exact lowercase SHA-256 pins for both plugin manifests")
        with self._directory() as fd:
            before = self._installed(fd, baseline, baseline_sha256)
            tag, after = _parse(self._source(source), candidate_sha256)
            candidate_name, revision = _tag(tag)
            if candidate_name != base_name or revision <= base_revision:
                raise ValueError("upgrade needs a newer revision of the same plugin")
            self._installed(fd, baseline, baseline_sha256)
            _parse(self._source(source), candidate_sha256)
            # Do not mistake a locally occupied revision for an available upgrade.
            # No directory enumeration or reading the occupant is required.
            try:
                os.stat(tag + ".toml", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise ValueError("candidate plugin revision is already occupied")
            self._confirm()
        return {
            "baseline": _report(baseline, before), "candidate": _report(tag, after),
            "changes": {
                "skills": _changes(before.skills, after.skills, ("hint", "requires")),
                "notices": _changes({n.name: n for n in before.notices},
                                    {n.name: n for n in after.notices}, ("state", "message")),
                "tool_notices": _changes({n.name: n for n in before.tool_notices},
                                         {n.name: n for n in after.tool_notices}, ("phase", "tool")),
            },
            "authorizes_install": False, "authorizes_workflow_rebinding": False,
        }

    @staticmethod
    def _entries(fd):
        names = []
        with os.scandir(fd) as entries:
            for entry in entries:
                names.append(entry.name)
                if len(names) > _MAX_ENTRIES:
                    raise ValueError("plugin store exceeds its inventory limit")
        return names

    @staticmethod
    def _installed(fd, tag, expect=None):
        _tag(tag)
        declared, registry = _parse(_observe(fd, tag + ".toml", private=True), expect)
        if tag != declared:
            raise ValueError("installed plugin version does not match its filename")
        return registry

    def _confirm(self):
        with _root(self.store) as current:
            self._check(current)

    def install(self, source, expect):
        if not _PIN.fullmatch(expect):
            raise ValueError("supply the exact lowercase plugin review SHA-256")
        data = self._source(source)
        tag, registry = _parse(data, expect)
        final = tag + ".toml"
        with self._directory(writing=True) as fd:
            entries = self._entries(fd)
            if final in entries:
                raise ValueError("plugin version already installed; overwrite is not allowed")
            if len(entries) == _MAX_ENTRIES:
                raise ValueError("plugin store has no remaining slots")
            pending = ".xenteck-plugin-" + uuid4().hex
            handle = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            identity = _stamp(os.fstat(handle))
            linked = False
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                self._confirm()
                try:
                    os.link(pending, final, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                    linked = True
                except FileExistsError:
                    raise ValueError("plugin version already installed; overwrite is not allowed") from None
                os.unlink(pending, dir_fd=fd)
                self._installed(fd, tag, expect)
                os.fsync(fd)
                self._confirm()
            except BaseException:
                if linked:
                    _unlink_owned(fd, final, identity)
                raise
            finally:
                _unlink_owned(fd, pending, identity)
        return _report(tag, registry)

    def list(self):
        with self._directory() as fd:
            rows = []
            for name in sorted(self._entries(fd)):
                if not name.endswith(".toml") or not _TAG.fullmatch(name[:-5]):
                    continue
                tag = name[:-5]
                try:
                    rows.append(_report(tag, self._installed(fd, tag)))
                except (OSError, ValueError):
                    rows.append({"plugin": tag, "status": "unavailable"})
            self._confirm()
            return {"plugins": rows}

    def select(self, tag, expect):
        if not _PIN.fullmatch(expect):
            raise ValueError("supply the exact lowercase plugin SHA-256")
        with self._directory() as fd:
            registry = self._installed(fd, tag, expect)
            self._confirm()
            return registry


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="xenteck plugins", description=__doc__)
    parser.add_argument("--workspaces", required=True)
    parser.add_argument("--store", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("review").add_argument("source")
    upgrade = commands.add_parser("review-upgrade")
    upgrade.add_argument("baseline")
    upgrade.add_argument("source")
    upgrade.add_argument("--baseline-sha256", required=True)
    upgrade.add_argument("--candidate-sha256", required=True)
    install = commands.add_parser("install")
    install.add_argument("source")
    install.add_argument("--expect", required=True)
    pin = commands.add_parser("pin")
    pin.add_argument("plugin")
    pin.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        store = PluginStore(args.store, args.workspaces)
        if args.command == "review":
            result = store.review(args.source)
        elif args.command == "review-upgrade":
            result = store.review_upgrade(args.baseline, args.baseline_sha256,
                                          args.source, args.candidate_sha256)
        elif args.command == "install":
            result = store.install(args.source, args.expect)
        elif args.command == "pin":
            result = _report(args.plugin, store.select(args.plugin, args.expect))
        else:
            result = store.list()
    except OSError:
        parser.exit(2, "Plugin source, private store or selected version is unavailable.\n")
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0
