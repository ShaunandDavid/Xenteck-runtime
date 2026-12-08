"""Check local startup prerequisites without starting XenTeck or opening SQLite."""
import argparse
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
import json
import os
import re
import sqlite3
import stat
import sys

from .local_paths import _file_stamp, _path, _root, _stamp
from .workspace_profile import load as load_workspace

_SURFACES = {"cli": (), "terminal": ("textual",), "api": ("fastapi", "uvicorn")}
_SIDECARS = ("-wal", "-shm", "-journal")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,90}\.(?:db|sqlite|sqlite3)")
_MAGIC = b"SQLite format 3\0"
_ACTIONS = {
    "runtime": "Use Python 3.12 or newer on a supported Linux or WSL2 host.",
    "surface": "Use the locked environment with the selected surface's optional dependencies.",
    "workspace": "Choose an accessible real workspace folder or re-enroll the original workspace profile.",
    "state_selection": "Select a named local SQLite path outside the tool workspace.",
    "state_parent": "Choose a separate existing operator-owned state directory with mode 0700.",
    "state_file": "Select a new state filename or an original private regular SQLite file; do not overwrite it.",
    "state_neighborhood": "Check private SQLite sidecars and locks. If active, recheck when writers settle; do not remove them.",
    "selection_stable": "Recheck when the selected workspace and private state paths are stable.",
}


def _installed(name):
    try:
        return bool(version(name))
    except PackageNotFoundError:
        return False


def _metadata(fd, name):
    try:
        return os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _private(info, mode, kind):
    return info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == mode and kind(info.st_mode)


def _regular(info):
    return _private(info, 0o600, stat.S_ISREG) and info.st_nlink == 1


def _header(parent, name, snapshot):
    if not _regular(snapshot):
        return False
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent), "rb",
                   buffering=0) as stream:
        if _file_stamp(os.fstat(stream.fileno())) != _file_stamp(snapshot):
            return False
        header = stream.read(len(_MAGIC))
        return header == _MAGIC and _file_stamp(os.fstat(stream.fileno())) == _file_stamp(snapshot)


def _markers(parent, names):
    result = {}
    for name in names:
        info = _metadata(parent, name)
        result[name] = _file_stamp(info) if info is not None else None
    return result


@contextmanager
def _workspace_fd(root, profile):
    if profile is None:
        with _root(root) as fd:
            yield fd
    else:
        fd = profile.open_root()
        try:
            yield fd
        finally:
            os.close(fd)


def inspect(*, workspace=None, profile=None, database, surface="cli"):
    results = []

    def add(check, result, observed=None):
        row = {"check": check, "result": result}
        if observed is not None:
            row["observed"] = observed
        if result == "blocked":
            row["next"] = _ACTIONS[check]
        results.append(row)

    def report():
        return {"schema": 1, "surface": surface, "ready_to_attempt": all(row["result"] == "pass" for row in results),
                "checks": results, "boundaries": {"sqlite_connected": False, "database_health_verified": False,
                    "workspace_scanned": False, "state_changed": False, "credentials_read": False,
                    "subprocess_started": False, "network_used": False, "surface_launched": False}}

    runtime_ok = sys.platform == "linux" and sys.version_info >= (3, 12) and sqlite3.sqlite_version_info >= (3, 35)
    add("runtime", "pass" if runtime_ok else "blocked")
    absent = [name for name in _SURFACES[surface] if not _installed(name)]
    add("surface", "blocked" if absent else "pass", {"missing_distributions": absent} if absent else None)

    try:
        if (workspace is None) == (profile is None):
            raise ValueError
        reviewed = load_workspace(profile) if profile is not None else None
        root = reviewed.root if reviewed else _path(workspace)
        with _workspace_fd(root, reviewed) as wd:
            original_workspace = _stamp(os.fstat(wd))
            if not os.access(".", os.R_OK | os.X_OK, dir_fd=wd, effective_ids=True):
                raise ValueError
    except (OSError, ValueError, NotImplementedError):
        add("workspace", "blocked")
        return report()
    add("workspace", "pass", "profile" if reviewed else "directory")
    try:
        db = _path(database)
        if not _NAME.fullmatch(db.name) or db.is_relative_to(root):
            raise ValueError
    except (OSError, ValueError):
        add("state_selection", "blocked")
        return report()
    add("state_selection", "pass")

    try:
        with _root(db.parent) as parent:
            info = os.fstat(parent)
            if (not _private(info, 0o700, stat.S_ISDIR)
                    or not os.access(".", os.R_OK | os.W_OK | os.X_OK, dir_fd=parent, effective_ids=True)):
                add("state_parent", "blocked")
                return report()
            add("state_parent", "pass")
            files = [db.name + suffix for suffix in _SIDECARS]
            lock = db.name + ".locks"
            names = [db.name, *files, lock]
            snapshot = _markers(parent, names)
            current = _metadata(parent, db.name)
            try:
                if current is None:
                    add("state_file", "pass", "new")
                elif _header(parent, db.name, current):
                    add("state_file", "pass", "existing_sqlite_header")
                else:
                    add("state_file", "blocked")
            except OSError:
                add("state_file", "blocked")
            neighbors = [candidate for name in files if (candidate := _metadata(parent, name)) is not None]
            lock_meta = _metadata(parent, lock)
            clean = ((current is not None or not (neighbors or lock_meta))
                     and all(_regular(item) for item in neighbors)
                     and (lock_meta is None or _private(lock_meta, 0o700, stat.S_ISDIR)))
            add("state_neighborhood", "pass" if clean else "blocked")
            with _root(db.parent) as fresh_parent, _workspace_fd(root, reviewed) as fresh_root:
                stable = (_stamp(os.fstat(fresh_parent)) == _stamp(info)
                          and _private(os.fstat(fresh_parent), 0o700, stat.S_ISDIR)
                          and _stamp(os.fstat(fresh_root)) == original_workspace
                          and snapshot == _markers(fresh_parent, names))
            add("selection_stable", "pass" if stable else "blocked")
    except (OSError, ValueError, NotImplementedError):
        add("selection_stable" if any(row["check"] == "state_parent" for row in results) else "state_parent", "blocked")
    return report()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck doctor", description=__doc__, allow_abbrev=False)
    workspace = parser.add_mutually_exclusive_group(required=True)
    workspace.add_argument("--workspace")
    workspace.add_argument("--workspace-profile")
    parser.add_argument("--db", required=True)
    parser.add_argument("--surface", choices=list(_SURFACES), default="cli")
    args = parser.parse_args(argv)
    result = inspect(workspace=args.workspace, profile=args.workspace_profile, database=args.db, surface=args.surface)
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["ready_to_attempt"] else 2
