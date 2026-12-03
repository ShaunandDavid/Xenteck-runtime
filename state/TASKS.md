# Single-release work queue

| ID | Current evidence and open gate |
| -- | -- |
| X01 | Canonical plan, package lock, CI workflow, threat model and reproducible local tests. Baseline GitHub CI passed; founder review remains. |
| X02 | Deterministic streams and local Ollama protocol fixture. Live model choice/download and end-to-end model gate deferred. |
| X03 | SQLite persisted lifecycle, audit, turn budget and restart through approval tested. Real PostgreSQL fixture passed migration, locking, approval recovery and leased claims. Full production retry reconciliation remains. |
| X04 | Scoped broker, single-use approval, path guards and audit tested. Operator-only container syntax fixture passed non-root, no-network, read-only checks. Arbitrary execution, secret broker and security review still open. |
| X05 | Bounded read/search, diff preview, approved stale-safe patch and reverse patch work locally; Git, general sandboxed tests and shell open. |
| X06 | Read-only MCP stdio server and restricted client. Streamable HTTP, connector credentials, reconnect policy and broader schema validation open. |
| X07 | Draft review branch receives tested code via the build connector. Runtime GitHub/browser connectors remain open; main untouched. |
| X08 | Lexical source-linked scoped reference memory, expiration, delete, and bounded context. Optional synthetic vector lookup implemented; live fixture CI pending. Embedding generation, context injection, ANN indexing, export and UI open. |
| X09 | Leased durable queue works with the reference database. Task DAG, isolated worktree, children and inbox open. |
| X10 | Skills, hooks, extension lifecycle and config registry open. |
| X11 | CLI and operator REST/SSE flow verified. TUI, React web UI and device verification open. |
| X12 | Voice/image and authenticated webhooks open. |
| X13 | Deterministic tests present; full eval fixtures, telemetry and approval-bound improvement work open. |
| X14 | SQLite backup/restore drill tested. PostgreSQL state integration verified; Compose, TLS, PostgreSQL-native backup drill and clean deployment open. |
| X15 | Not releasable; remaining verification and founder approval required. |
