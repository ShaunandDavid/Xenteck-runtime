# Optional local PostgreSQL backend

The PostgreSQL backend stores task state, audit events, approvals, lexical memory and the leased job queue in the `xenteck_runtime` schema of an operator-managed local database. The application will not create a server or database; use a dedicated database. Use a private Unix socket or explicit loopback address. Provide the operator connection string in the environment, not as a command-line argument or in Git.

With the `postgres` extra installed and `XENTECK_POSTGRES_DSN` exported:

```bash
uv run --locked --extra postgres xenteck --postgres migrate
uv run --locked --extra postgres xenteck --postgres list
uv run --locked --extra api --extra postgres python -m xenteck.api --postgres --workspace /path/to/dedicated/workspace
```

The migration account needs schema creation rights. Keep credentials in a private launch environment. Use the PostgreSQL-native command below; the SQLite `backup` command intentionally rejects PostgreSQL targets. No automatic SQLite data migration, multi-host file tool isolation or managed deployment is included here. Start with disposable fixture data.

Testing: the PostgreSQL CI job starts a temporary socket-only server, covers migration/reopen, approval recovery, concurrent claims and exclusion of a second worker. Ordinary local tests skip that job unless `XENTECK_RUN_POSTGRES_TESTS=1` is set.

The additive v8 schema adds a private table for the [simulated review
reminder](HUMAN_REVIEW.md#private-fixture-reminders). It does not rewrite
existing tasks, approvals, audit events, worker leases or memory. Use
the explicit migration command on a backed-up test store. No notification
transport, agent route or external account is enabled by the migration.

The additive v10 schema adds the event link of the [tamper-evident
record](SECURITY.md#tamper-evident-record-2026-12-17) (`event.chain`). It does
not rewrite any existing event: events written before it keep no link and are
reported by `xenteck evidence verify --postgres` as unchained from before the
change. A runtime at v10 refuses a v9 store until the explicit migration runs.

## Optional vector memory

With pgvector available on the disposable local server, use `xenteck --postgres vector-init` under the migration account. The extension must be in the `xenteck_runtime` schema. Use `remember` to create a note, then `vector-attach SCOPE MEMORY_ID PROFILE '[1,0]'` and `vector-recall SCOPE PROFILE '[1,0]'` with the same backend flags. Synthetic vectors test similarity without a model. Retrieval is scoped by workspace identity, memory scope, profile and dimensionality, excludes expired entries, and returns provenance. Deleting the memory deletes its embedding. Embedding generation, semantic context injection and ANN indexing are not enabled.

## Operator backup and recovery drill

Use matching PostgreSQL 16+ client/server tools on a trusted local machine. Export a local `XENTECK_POSTGRES_DSN` (loopback or Unix socket, explicit user and database), then:

```bash
mkdir -m 700 /path/to/private-backups
uv run --locked --extra postgres python -m xenteck.postgres_backup backup /path/to/private-backups/runtime.dump
```

This writes a native compressed archive of the current XenTeck schema, including vector memory when installed. It will not replace an existing archive. Files are private to the operator, not encrypted, and must not be sent in chat or committed. Backup returns the SHA-256 and size; preserve that fingerprint separately from the archive. The current operator limit is 512 MiB. Use an encrypted/backed-up destination outside all agent workspaces.

For a restore drill, quiesce workers and create a **separate fresh empty database** on a compatible local server. If the backup includes vectors, provision the compatible pgvector extension files on the server, but do not create the extension or initialize XenTeck in the empty database. Use only archives from an operator-trusted source. Export `XENTECK_RESTORE_DSN` for the dedicated target and use the exact target name and saved fingerprint:

```bash
uv run --locked --extra postgres python -m xenteck.postgres_backup restore \
  /path/to/private-backups/runtime.dump --confirm-db xt_recovery --approve SAVED_ARCHIVE_SHA256
```

The command verifies the private input and checksum before contacting the target. It refuses the default maintenance databases and non-empty targets. It does not create, drop or clean databases. The restore runs in one transaction using PostgreSQL's native client, then independently opens the runtime schema. Do not point an active worker at the recovered database until you have reviewed jobs, outstanding approvals, and possible in-flight effects. If the post-restore check fails, verify whether the transaction committed before retrying; use a fresh rehearsal target.

A database dump is **not** a complete project/workspace backup. Preserve bound workspaces, artifact storage and private launch configuration separately while workers are quiesced. The verified drill relies on the original workspace identity remaining available. If a host or workspace is lost, the runtime will not automatically remap an old task to a new inode/path or replay an uncertain action. Production failover, key retention, automatic rebinding and cross-version restore are separate gates.
