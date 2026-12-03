"""Local operator-only native PostgreSQL backups and fresh-target restore."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

import psycopg

from .postgres import PostgresLedger, SCHEMA_VERSION, validated_conninfo

_MAX_ARCHIVE = 512 * 1024 * 1024
_MAGIC = b"PGDMP"
_DB_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
_DISALLOWED_DB = {"postgres", "template0", "template1"}
_CLIENT_PARAMS = {"host": "PGHOST", "hostaddr": "PGHOSTADDR", "port": "PGPORT",
                  "dbname": "PGDATABASE", "user": "PGUSER", "password": "PGPASSWORD"}


class BackupError(RuntimeError):
    pass


def _config(dsn):
    # The native subprocess gets a clean env; keep direct psycopg preflights
    # from inheriting service/hostaddr connection redirection as well.
    if os.environ.get("PGSERVICE") or os.environ.get("PGHOSTADDR"):
        raise ValueError("unset inherited PostgreSQL service and host address settings")
    config = validated_conninfo(dsn)
    if not _DB_NAME.fullmatch(config["dbname"]) or not config.get("user"):
        raise ValueError("configure an explicit user and simple database name")
    return config


def _client_env(config):
    return {"LC_ALL": "C", "PGCONNECT_TIMEOUT": "4", "PGSSLMODE": "disable",
            "PGPASSFILE": "/dev/null", "PGSERVICEFILE": "/dev/null",
            **{_CLIENT_PARAMS[key]: value for key, value in config.items()}}


def _run(executable, args, config, *, archive_in=None, archive_out=None):
    if not executable or not Path(executable).is_absolute():
        raise BackupError("configure an absolute path to the matching PostgreSQL client")
    env = _client_env(config)
    if archive_out is not None:
        env["PGOPTIONS"] = "-c default_transaction_read_only=on"
    try:
        subprocess.run([executable, *args], env=env, cwd="/",
                       stdin=archive_in if archive_in is not None else subprocess.DEVNULL,
                       stdout=archive_out if archive_out is not None else subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=120)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        raise BackupError("PostgreSQL client did not complete; check access, version and target status") from None


def _path(path):
    path = Path(path).absolute()
    parent = path.parent
    if parent.resolve() != parent:
        raise ValueError("use a real private archive directory, not a symbolic link")
    attrs = parent.stat()
    if not stat.S_ISDIR(attrs.st_mode) or attrs.st_uid != os.getuid() or attrs.st_mode & 0o077:
        raise ValueError("archive directory must be owned by this operator and private (0700)")
    return path


@contextmanager
def _private_archive(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid()
                or meta.st_mode & 0o077 or not len(_MAGIC) <= meta.st_size <= _MAX_ARCHIVE):
            raise BackupError("archive must be a bounded, private regular file")
        yield stream


def _copy_and_hash(source, target=None):
    header = source.read(len(_MAGIC))
    if header != _MAGIC:
        raise BackupError("expected a native PostgreSQL custom archive")
    digest = sha256(header)
    count = len(header)
    if target is not None:
        target.write(header)
    while chunk := source.read(65_536):
        count += len(chunk)
        if count > _MAX_ARCHIVE:
            raise BackupError("archive exceeds the 512 MiB limit")
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
    return {"sha256": digest.hexdigest(), "bytes": count}


def backup(dsn, destination, pg_dump):
    config = _config(dsn)
    with psycopg.connect(**config, connect_timeout=4, sslmode="disable",
                         options="-c default_transaction_read_only=on -c statement_timeout=5000") as conn:
        version = conn.execute("SELECT version FROM xenteck_runtime.schema_version WHERE singleton=1").fetchone()
        if version is None or version[0] != SCHEMA_VERSION:
            raise BackupError("source is not on the current XenTeck schema")
        vector = conn.execute(
            "SELECT e.extversion FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace "
            "WHERE e.extname='vector' AND n.nspname='xenteck_runtime'").fetchone()
    output = _path(destination)
    if os.path.lexists(output):
        raise FileExistsError()
    with tempfile.NamedTemporaryFile(prefix=".xenteck-backup-", dir=output.parent) as pending:
        _run(pg_dump, ["--format=custom", "--no-password", "--schema=xenteck_runtime",
                       "--no-privileges", "--no-publications", "--no-subscriptions",
                       *(["--extension=vector"] if vector else [])], config, archive_out=pending)
        pending.flush()
        os.fsync(pending.fileno())
        pending.seek(0)
        result = _copy_and_hash(pending)
        os.link(pending.name, output)  # Atomic no-clobber publication of the completed archive.
    folder = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
    return result | {"schema_version": version[0], "pgvector": vector[0] if vector else None}


def _empty_target(config, confirm_db):
    if config["dbname"] != confirm_db or confirm_db.casefold() in _DISALLOWED_DB:
        raise BackupError("confirm the exact dedicated destination database name")
    with psycopg.connect(**config, sslmode="disable", connect_timeout=4,
                         options="-c default_transaction_read_only=on -c statement_timeout=5000") as conn:
        empty = conn.execute("""
            SELECT current_database() = %s
            AND NOT EXISTS (SELECT FROM pg_namespace
                WHERE nspname NOT IN ('pg_catalog','information_schema','public')
                  AND nspname !~ '^pg_(toast|temp)')
            AND NOT EXISTS (SELECT FROM pg_extension WHERE extname <> 'plpgsql')
            AND NOT EXISTS (SELECT FROM pg_class WHERE relnamespace = 'public'::regnamespace)
            AND NOT EXISTS (SELECT FROM pg_proc WHERE pronamespace = 'public'::regnamespace)
            AND NOT EXISTS (SELECT FROM pg_type WHERE typnamespace = 'public'::regnamespace)
        """, (confirm_db,)).fetchone()[0]
        if not empty:
            raise BackupError("destination is not a fresh empty database; nothing was overwritten")


def restore(dsn, archive, confirm_db, approval, pg_restore):
    config = _config(dsn)
    if not re.fullmatch(r"[0-9a-f]{64}", approval):
        raise ValueError("supply the exact approved archive SHA-256")
    path = _path(archive)
    with _private_archive(path) as source, tempfile.TemporaryFile(dir=path.parent) as immutable_input:
        result = _copy_and_hash(source, immutable_input)
        if result["sha256"] != approval:
            raise BackupError("archive does not match its approved SHA-256")
        _empty_target(config, confirm_db)
        immutable_input.flush()
        immutable_input.seek(0)
        _run(pg_restore, ["--format=custom", "--no-password", f"--dbname={confirm_db}",
                          "--single-transaction", "--no-owner", "--no-privileges",
                          "--no-tablespaces", "--no-publications", "--no-subscriptions",
                          "--no-security-labels"], config, archive_in=immutable_input)
    # This is a post-commit verification. If it fails, do not claim rollback.
    PostgresLedger(dsn)
    return result | {"database": confirm_db, "verified_schema": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("backup")
    b.add_argument("path")
    b.add_argument("--pg-dump", default=shutil.which("pg_dump"))
    r = commands.add_parser("restore")
    r.add_argument("path")
    r.add_argument("--confirm-db", required=True)
    r.add_argument("--approve", required=True, metavar="ARCHIVE_SHA256")
    r.add_argument("--pg-restore", default=shutil.which("pg_restore"))
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            result = backup(os.environ.get("XENTECK_POSTGRES_DSN", ""), args.path, args.pg_dump)
        else:
            result = restore(os.environ.get("XENTECK_RESTORE_DSN", ""), args.path,
                             args.confirm_db, args.approve, args.pg_restore)
    except (psycopg.Error, OSError):
        parser.exit(2, "Database or archive access failed; verify private paths, access and destination status.\n")
    except (ValueError, BackupError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
