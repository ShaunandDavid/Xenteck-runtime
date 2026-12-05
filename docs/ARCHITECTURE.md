# Architecture

Operator entry points (CLI and loopback API) create tasks with fixed profile, workspace identity, turn budget and scopes. The engine reads the next persisted state, calls a registered provider, validates one tool call per turn and records the policy decision before invocation. Approval is bound to the task, persisted turn, tool, exact arguments and policy version. Worker transitions are revision-checked. A filesystem lock prevents two local workers from running one task at the same time. A started operation without a recorded outcome is stopped for reconciliation rather than replayed.

SQLite/WAL is a runnable reference store. A local PostgreSQL implementation shares the ledger contract, installs an ordered schema migration and uses database advisory locks for short mutations and single-task execution. Optional pgvector lookup accepts synthetic or operator-supplied vectors. The leased queue and scoped memory remain operator functions rather than agent-owned scheduling or automatic context retrieval. The stdio MCP fixture does not have model-controlled process launch or automatic registry integration.

### Operator queue and approval channels

The local worker leases a single task with matching workspace and capabilities, parks it at a pending approval, and watches for a decision on that exact operation. It does not grant authority. Planned Telegram and MCP brain adapters will take a verified human decision through the same digest-bound ledger used by the local operator tools. Outbound notices and read-only references will not themselves authorize actions. Both planned adapters are off until configured, enrolled and tested.
