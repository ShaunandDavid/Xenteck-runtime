# XenTeck review branch handoff

This is the public engineering handoff for draft PR #1. Read [AGENTS](../AGENTS.md), the [plan](../docs/MASTER_PLAN.md), [capability matrix](../docs/CAPABILITY_MATRIX.md), [work queue](TASKS.md), [decisions](../docs/DECISIONS.md), [tests](../docs/TEST_MATRIX.md) and [security boundaries](../docs/SECURITY.md).

The working checkpoint includes scoped Python declaration lookup, static import inspection and large UTF-8 file paging in the CLI and agent broker. The navigation tests verify returned locations, grants and failure cases without importing a project module. Existing two-file review and same-workspace SQLite restart rehearsals remain intact. Local tests are not physical-device or production authorization acceptance.

The disposable Git rehearsal now verifies a reviewed linked-worktree commit against a generated bare remote and an independent clone, and checks fast-forward and divergence. Continue with isolated execution lifecycle and the remaining project Git and connector workflows. Keep general command execution off until isolation is validated, use synthetic data for service connectors, and keep live external privileges disabled. No protected branch merge, model selection or spending. The independent Vault and final operator acceptance remain required for the same release.
