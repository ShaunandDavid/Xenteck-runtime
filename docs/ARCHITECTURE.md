# Architecture

Operator entry points (CLI and loopback API) create tasks with fixed profile, workspace identity, turn budget and scopes. The engine reads the next persisted state, calls a registered provider, validates one tool call per turn and records the policy decision before invocation. Approval is bound to the task, persisted turn, tool, exact arguments and policy version. Worker transitions are revision-checked. A filesystem lock prevents two local workers from running one task at the same time. A started operation without a recorded outcome is stopped for reconciliation rather than replayed.

SQLite/WAL is a runnable single-host reference store. PostgreSQL, migration tooling and pgvector remain release requirements. The leased reference queue and scoped memory are operator CLI functions, not yet agent-owned scheduling or semantic retrieval. The stdio MCP fixture does not have model-controlled process launch or automatic registry integration.
