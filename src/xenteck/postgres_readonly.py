"""Pin one existing PostgreSQL Unix endpoint for explicitly read-only operator observations."""
from contextlib import closing, contextmanager
import os
import re
import stat

from .local_paths import _path, _root, _stamp


def bound_local_postgres(dsn, workspace_root):
    """Bind an existing local Unix socket; never open a ledger or migrate."""
    try:
        import psycopg
        from psycopg.rows import dict_row
        from .postgres import PostgresConnection, SCHEMA_VERSION, validated_conninfo
    except ImportError:
        raise ValueError("PostgreSQL support is not installed") from None

    def check_environment():
        if any(os.environ.get(name) for name in ("PGHOSTADDR", "PGSERVICE")):
            raise ValueError("ambient PostgreSQL address or service is not accepted")

    check_environment()
    try:
        config = validated_conninfo(dsn)
    except (ValueError, psycopg.Error):
        raise ValueError("select the existing local PostgreSQL Unix socket") from None
    if not config["host"].startswith("/") or "hostaddr" in config:
        raise ValueError("select the existing local PostgreSQL Unix socket")
    root = _path(config["host"])
    if root.is_relative_to(workspace_root):
        raise ValueError("PostgreSQL socket must be outside the workspace root")
    port = config.get("port", "5432")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise ValueError("select the exact PostgreSQL socket port")
    config.update(host=str(root), port=port)
    name = ".s.PGSQL." + port

    def marker():
        check_environment()
        with _root(root) as directory:
            socket = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISSOCK(socket.st_mode) or socket.st_nlink != 1:
                raise ValueError("selected PostgreSQL path is not one Unix socket")
            return _stamp(os.fstat(directory)), _stamp(socket), socket.st_ctime_ns

    initial = marker()

    def check():
        if marker() != initial:
            raise ValueError("configured PostgreSQL socket changed")

    @contextmanager
    def reader():
        check()
        try:
            with closing(PostgresConnection(psycopg.connect(
                    **config, row_factory=dict_row, autocommit=True, connect_timeout=3,
                    sslmode="disable", gssencmode="disable",
                    options="-csearch_path=pg_catalog -cstatement_timeout=2000 "
                            "-clock_timeout=1500 -cdefault_transaction_read_only=on"))) as db:
                check()
                version = db.execute("SELECT version FROM xenteck_runtime.schema_version WHERE singleton=1").fetchone()
                if version is None or version["version"] != SCHEMA_VERSION:
                    raise ValueError("use an existing compatible PostgreSQL schema")

                with db.connection.transaction():
                    db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
                    mode = db.execute("SHOW transaction_read_only").fetchone()
                    if not mode or mode["transaction_read_only"] != "on":
                        raise ValueError("PostgreSQL did not honor read-only observation")
                    yield db
                check()
        except psycopg.Error:
            raise ValueError("cannot read the existing local PostgreSQL store") from None

    return reader
