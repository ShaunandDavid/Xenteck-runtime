"""Read one explicitly selected task audit in the foreground, without a worker."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic, sleep

from .ledger import AUDIT_MAX_CURSOR, Ledger, TERMINAL
from .local_paths import _path, _root, _stamp

_IDLE = TERMINAL | {"WAITING_APPROVAL", "NEW"}
_MAX_PAGES = 8
_POLL_INTERVAL = .2
_TASK = re.compile(r"[a-f0-9]{32}", re.ASCII)


def directory_stamp(root, *, private=False):
    with _root(root) as fd:
        info = os.fstat(fd)
        if private and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError("select a private operator-owned SQLite directory")
        return _stamp(info)


def file_stamp(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
            or info.st_mode & 0o077 or path.resolve(strict=True) != path):
        raise ValueError("select a private regular SQLite file without links")
    return _stamp(info)


def sqlite_reader(path, root):
    path = _path(path)
    if path.is_relative_to(root):
        raise ValueError("the private audit store must sit outside the workspace")
    parent = directory_stamp(path.parent, private=True)
    marker = file_stamp(path)

    def check():
        if directory_stamp(path.parent, private=True) != parent or file_stamp(path) != marker:
            raise ValueError("the selected SQLite store changed during inspection")
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                file_stamp(path.with_name(path.name + suffix))
            except FileNotFoundError:
                pass

    def read(task_id, workspace, after):
        check()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            result = Ledger.read_audit_page(db, task_id, workspace, after)
        check()
        return result

    return read


def postgres_reader():
    try:
        import psycopg
        from psycopg.rows import dict_row
        from .postgres import PostgresConnection, SCHEMA_VERSION, validated_conninfo
    except ImportError:
        raise ValueError("install the optional PostgreSQL support for this store") from None
    try:
        config = validated_conninfo(os.environ.get("XENTECK_POSTGRES_DSN", ""))
    except (ValueError, psycopg.Error):
        raise ValueError("configure an existing local PostgreSQL Unix-socket store") from None
    if (not config.get("host", "").startswith("/") or "hostaddr" in config
            or os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE")):
        raise ValueError("configure an existing local PostgreSQL Unix-socket store")

    def read(task_id, workspace, after):
        try:
            with closing(PostgresConnection(psycopg.connect(
                    **config, row_factory=dict_row, autocommit=True, connect_timeout=3, sslmode="disable",
                    options="-csearch_path=xenteck_runtime,pg_catalog -cstatement_timeout=2000 "
                            "-cdefault_transaction_read_only=on"))) as db:
                if db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] != "on":
                    raise ValueError("PostgreSQL did not honor read-only audit access")
                version = db.execute("SELECT version FROM schema_version WHERE singleton=1").fetchone()
                if version is None or version["version"] != SCHEMA_VERSION:
                    raise ValueError("use an existing compatible PostgreSQL schema")
                return Ledger.read_audit_page(db, task_id, workspace, after)
        except psycopg.Error:
            raise ValueError("cannot read the existing local PostgreSQL audit store") from None

    return read


def read_events(read, task_id, root, after, follow_seconds, emit):
    marker = directory_stamp(root)
    workspace = f"{root}:{marker[0]}:{marker[1]}"
    cutoff = monotonic() + follow_seconds
    delivered = pages = reads = 0
    while True:
        if directory_stamp(root) != marker:
            raise ValueError("the selected workspace changed during inspection")
        observed, events, more = read(task_id, workspace, after)
        if directory_stamp(root) != marker:
            raise ValueError("the selected workspace changed during inspection")
        for event in events:
            emit({"type": "audit", **event})
            after = event["seq"]
            delivered += 1
        reads += 1
        pages += bool(events)
        if not more and observed in _IDLE:
            reason = "observed_drained"
            break
        remaining = cutoff - monotonic()
        if not follow_seconds:
            reason = "page_budget" if more else "caught_up"
            break
        if pages >= _MAX_PAGES:
            reason = "page_budget"
            break
        if remaining <= 0:
            reason = "window_elapsed"
            break
        if not more:
            sleep(min(remaining, _POLL_INTERVAL))
            if monotonic() >= cutoff:
                reason = "window_elapsed"
                break
    emit({"type": "audit_end", "after": after, "observed_state": observed,
          "reason": reason, "delivered": delivered, "pages": pages, "reads": reads})


def cursor(raw):
    if not re.fullmatch(r"[0-9]{1,11}", raw, re.ASCII) or int(raw) > AUDIT_MAX_CURSOR:
        raise argparse.ArgumentTypeError("use a decimal audit cursor of up to 11 digits")
    return int(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck task-audit", description=__doc__)
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db", type=Path, help="Existing private SQLite ledger")
    backend.add_argument("--postgres", action="store_true", help="Existing local Unix-socket PostgreSQL ledger")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("task_id")
    parser.add_argument("--after", type=cursor, default=0)
    parser.add_argument("--follow-seconds", type=int, choices=range(31), default=0,
                        help="Optional finite foreground follow window (0 reads one page)")
    args = parser.parse_args(argv)
    if not _TASK.fullmatch(args.task_id):
        parser.error("select an exact task ID")
    try:
        root = _path(args.workspace)
        # Refuse missing or linked roots before any store access.
        directory_stamp(root)
        read = postgres_reader() if args.postgres else sqlite_reader(args.db, root)
        read_events(read, args.task_id, root, args.after, args.follow_seconds,
                    lambda event: print(json.dumps(event, ensure_ascii=True, allow_nan=False), flush=True))
    except KeyError:
        parser.exit(2, "task is not available in the selected workspace\n")
    except (OSError, sqlite3.Error):
        parser.exit(2, "the selected local audit workspace or store is unavailable\n")
    except ValueError as exc:
        # Stored payload decode failures can carry private bytes. Keep details
        # out of diagnostics; validation errors were already explicit above.
        if isinstance(exc, json.JSONDecodeError):
            parser.exit(2, "the stored audit page is invalid\n")
        parser.exit(2, f"{exc}\n")
    return 0
