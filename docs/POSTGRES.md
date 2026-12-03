# Optional local PostgreSQL backend

The PostgreSQL backend stores task state, audit events, approvals, lexical memory and the leased job queue in the `xenteck_runtime` schema of an operator-managed local database. The application will not create a server or database; use a dedicated database. Use a private Unix socket or explicit loopback address. Provide the operator connection string in the environment, not as a command-line argument or in Git.

With the `postgres` extra installed and `XENTECK_POSTGRES_DSN` exported:

```bash
uv run --locked --extra postgres xenteck --postgres migrate
uv run --locked --extra postgres xenteck --postgres list
uv run --locked --extra api --extra postgres python -m xenteck.api --postgres --workspace /path/to/dedicated/workspace
```

The migration account needs schema creation rights. Keep credentials in a private launch environment. Use PostgreSQL-native backup; the SQLite `backup` command intentionally rejects PostgreSQL targets. No automatic SQLite data migration, pgvector similarity, multi-host file tool isolation or managed deployment is included here. Start with disposable fixture data.

Testing: the PostgreSQL CI job starts a temporary socket-only server, covers migration/reopen, approval recovery, concurrent claims and exclusion of a second worker. Ordinary local tests skip that job unless `XENTECK_RUN_POSTGRES_TESTS=1` is set.
