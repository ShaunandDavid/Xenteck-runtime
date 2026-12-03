# Threat model and current boundaries

Trusted: the local operating-system account, its launch configuration, trusted code/package set, a private database directory, explicitly configured MCP peers and the operator.
Untrusted: prompts, model replies, fixture/workspace text, tool replies and any future external content.

Implemented: fail-closed scopes and validation, operation-specific expiring single-use approvals, no assistant ability to modify approval records via tools, audit sequencing, conservative output/context budgets, no symlink or hardlink reads, no parent/absolute path access, denial of standard credential paths and no host shell tool. SQLite database and its backups must be outside the tool workspace and treated as sensitive plaintext. Tool results and proposed edits may appear in operator-only audit; secret scanning and redaction are not complete. The workspace must not be mutable by a hostile local process or shared with a concurrent shell. Filesystem confinement is not a sandbox for executing host code.

The HTTP operator endpoint is localhost-only. Do not expose it through a reverse proxy or tunnel on this checkpoint. A local MCP peer executable is trusted code under the caller's OS identity, not a sandbox. The local Ollama server must be separately configured for local-only inference with cloud mode disabled. Until process-group cancellation, egress restrictions, OS-level isolation and security review are verified, arbitrary commands, external mutations and untrusted plugins stay disabled.

The optional Docker-based syntax checker invokes only a fixed AST parser, offers no automatic model capability and refuses host fallback. See [sandbox limits](SANDBOX.md). PostgreSQL and pgvector state remains sensitive; limit the application to a dedicated local database and keep DSN values out of chat, code, and the tool workspace.
