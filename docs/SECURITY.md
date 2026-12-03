# Threat model and current boundaries

Trusted: the local operating-system account, its launch configuration, trusted code/package set, a private database directory, explicitly configured MCP peers and the operator.
Untrusted: prompts, model replies, fixture/workspace text, tool replies and any future external content.

Implemented: fail-closed scopes and validation, operation-specific expiring single-use approvals, no assistant ability to modify approval records via tools, audit sequencing, conservative output/context budgets, no symlink or hardlink reads, no parent/absolute path access, denial of standard credential paths and no host shell tool. SQLite database and its backups must be outside the tool workspace and treated as sensitive plaintext. Tool results and proposed edits may appear in operator-only audit; secret scanning and redaction are not complete. The workspace must not be mutable by a hostile local process or shared with a concurrent shell. Filesystem confinement is not a sandbox for executing host code.

The HTTP operator endpoint is localhost-only. Do not expose it through a reverse proxy or tunnel on this checkpoint. A local MCP peer executable is trusted code under the caller's OS identity, not a sandbox. The local Ollama server must be separately configured for local-only inference with cloud mode disabled. Until process-group cancellation, egress restrictions, OS-level isolation and security review are verified, arbitrary commands, external mutations and untrusted plugins stay disabled.

The optional Docker-based syntax checker invokes only a fixed AST parser, offers no automatic model capability and refuses host fallback. See [sandbox limits](SANDBOX.md). PostgreSQL and pgvector state remains sensitive; limit the application to a dedicated local database and keep DSN values out of chat, code, and the tool workspace.

The operator project-test CLI executes explicitly approved source snapshots with a fixed unittest entry point in a digest-pinned, networkless container. The broker stages selected files only; no checkout mount, remote inputs, dependency install, or agent/API access. Approval is a local snapshot fingerprint, not a cross-user credential. Container and daemon isolation are not robust against all hostile code, and test output and process success can be forged by the submitted code. Host crash reconciliation and an independent trusted evaluation oracle remain release gates.

The local Git view accepts an explicitly trusted, ordinary local checkout. It does not parse worktree-controlled external diff drivers or invoke Git's worktree diff; bounded previews use regular Git blobs and guarded UTF-8 workspace reads. Repository config, metadata links, alternate/remotely fetched objects and broad pathspecs are rejected before inspection. Defense in depth here is not an OS sandbox for untrusted Git objects or concurrent metadata mutation.

Local CLI tasks may explicitly opt into the separate `git:read` scope. The worker also has to load that catalog. The API does not load Git tools and there are no Git write handlers. Check indexed or historical source for sensitive content before granting Git read access.

The commit-bound task copy writes only to a new private destination. Git metadata and provenance stay outside model reach, and the task ledger binds the worker to the copy's workspace identity. Proposal generation independently verifies the source Git entries, base hashes and destination identity and does not write the original. This assumes the operator controls both directories, and is not containment for concurrent operating-system processes.

Optional operator apply recomputes the approved proposal, checks the selected candidate and Git baseline again, and atomically replaces one original file only if its expected bytes still match. The approval fingerprint is not a credential and this command is not an agent tool. Applying never writes Git metadata.
