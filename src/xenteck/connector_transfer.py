"""Offline, exact-byte transfer for one closed, private connector profile."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from .connectors import _NAME, _LIMIT, profile
from .local_paths import _file_stamp, _folder_at, _path, _root, _stamp

_KIND = "xenteck-connector-profile"
_BUNDLE_LIMIT = _LIMIT + 256
_DIGEST = re.compile(r"[0-9a-f]{64}")
_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY


def _raw(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _json(data):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("invalid connector transfer JSON") from None


def _private_dir(info):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("use a private operator-owned 0700 directory")
    return _stamp(info)


@contextmanager
def _directory(path, create=False):
    with ExitStack() as stack:
        if create:
            parent = stack.enter_context(_root(path.parent))
            parent_marker = _stamp(os.fstat(parent))
            try:
                os.mkdir(path.name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
            directory = stack.enter_context(_folder_at(parent, path.name))
        else:
            directory = stack.enter_context(_root(path))
        marker = _private_dir(os.fstat(directory))

        def check():
            if create:
                with _root(path.parent) as current_parent:
                    if _stamp(os.fstat(current_parent)) != parent_marker:
                        raise ValueError("connector store parent changed during transfer")
            with _root(path) as latest:
                if _private_dir(os.fstat(latest)) != marker:
                    raise ValueError("private connector directory changed during transfer")

        check()
        yield directory, check


def _read_bytes(directory, name, limit):
    if not hasattr(os, "O_PATH"):
        raise ValueError("connector transfer requires Linux or WSL2")
    entry = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
    try:
        before = os.fstat(entry)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1
                or stat.S_IMODE(before.st_mode) != 0o600 or not 0 < before.st_size <= limit):
            raise ValueError("use a private 0600 connector file within the transfer size limit")
        with os.fdopen(os.open(f"/proc/self/fd/{entry}", _FLAGS), "rb") as stream:
            marker = _file_stamp(before)
            if _file_stamp(os.fstat(stream.fileno())) != marker:
                raise ValueError("connector file changed before transfer")
            data = stream.read(limit + 1)
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if len(data) != before.st_size or any(_file_stamp(meta) != marker for meta in (
                    current, os.fstat(stream.fileno()))):
                raise ValueError("connector file changed during transfer")
    finally:
        os.close(entry)
    return data


def _publish(directory, name, data, before_link, check_dest):
    temp = ".xenteck-transfer-" + uuid4().hex
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            before_link()
            os.link(temp, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
    except FileExistsError:
        raise ValueError("transfer destination already exists; choose a new name") from None
    finally:
        os.unlink(temp, dir_fd=directory)
    os.fsync(directory)
    check_dest()


def _locations(store, bundle=None):
    folder = _path(Path(store).expanduser().absolute()) if store is not None else None
    package = _path(bundle) if bundle is not None else None
    if package is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}\.xtconnector\.json", package.name):
        raise ValueError("choose an absolute private file ending in .xtconnector.json")
    if folder is not None and package is not None and package.is_relative_to(folder):
        raise ValueError("keep connector transfers outside the profiles directory")
    return folder, package


def _name(value):
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError("choose an exact lowercase connector profile name")
    return value


def _report(body, digest, details=False):
    result = {"mode": _KIND, "source_name": body["source_name"], "kind": body["profile"]["kind"],
              "bundle_sha256": digest, "contacted": False, "authorizes_use": False}
    if details:
        result["configuration"] = body["profile"]
    return result


def export_profile(store, name, bundle):
    folder, package = _locations(store, bundle)
    name = _name(name)
    with _directory(folder) as (source, check_source), _directory(package.parent) as (dest, check_dest):
        source_bytes = _read_bytes(source, name + ".json", _LIMIT)
        body = {"format": _KIND, "version": 1, "source_name": name, "profile": profile(_json(source_bytes))}
        data = _raw(body)
        if len(data) > _BUNDLE_LIMIT:
            raise ValueError("connector bundle exceeds its byte limit")

        def check():
            check_source()
            if _read_bytes(source, name + ".json", _LIMIT) != source_bytes:
                raise ValueError("connector profile changed during export")
            check_dest()

        _publish(dest, package.name, data, check, check_dest)
    return _report(body, sha256(data).hexdigest())


def _validate_bundle(data, expected=None):
    digest = sha256(data).hexdigest()
    if expected is not None and expected != digest:
        raise ValueError("connector bundle does not match the reviewed SHA-256")
    body = _json(data)
    if (not isinstance(body, dict) or set(body) != {"format", "version", "source_name", "profile"}
            or body["format"] != _KIND or type(body["version"]) is not int or body["version"] != 1):
        raise ValueError("invalid connector transfer format")
    _name(body["source_name"])
    profile(body["profile"])
    if data != _raw(body):
        raise ValueError("connector transfer encoding does not match the canonical format")
    return body, digest


def review_profile(bundle):
    _, package = _locations(None, bundle)
    with _directory(package.parent) as (directory, check):
        data = _read_bytes(directory, package.name, _BUNDLE_LIMIT)
        body, digest = _validate_bundle(data)
        check()
    return _report(body, digest, details=True)


def import_profile(store, name, bundle, expected):
    folder, package = _locations(store, bundle)
    name = _name(name)
    if not isinstance(expected, str) or not _DIGEST.fullmatch(expected):
        raise ValueError("provide the full reviewed lowercase SHA-256")
    with _directory(package.parent) as (source, check_source):
        data = _read_bytes(source, package.name, _BUNDLE_LIMIT)
        body, digest = _validate_bundle(data, expected)
        check_source()
        with _directory(folder, create=True) as (dest, check_dest):

            def check():
                check_source()
                if _read_bytes(source, package.name, _BUNDLE_LIMIT) != data:
                    raise ValueError("connector bundle changed during import")
                check_dest()

            _publish(dest, name + ".json", _raw(body["profile"]), check, check_dest)
    return {**_report(body, digest), "name": name, "state": "imported"}
