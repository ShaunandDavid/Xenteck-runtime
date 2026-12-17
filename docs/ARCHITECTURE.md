# Architecture

Refreshed 2026-12-17 (run plan v7 item 16). Each part links to the document
that holds its rules and its test status; the status labels live in
[TEST_MATRIX.md](TEST_MATRIX.md).

## The picture

```
  BENCH (the operator's machine)                       ROOM (where the seat's programs run)
  ------------------------------                       ------------------------------------
  operator entry points: CLI, terminal cockpit,        light room: a throwaway Docker
    loopback web API and console                         container on the bench
  engine: one task, one turn at a time                 solid room: a separate Linux machine,
  model providers: scripted, Ollama,                     an ordinary account, reached over
    OpenAI-compatible                                    key-pinned SSH
  broker and policy: scopes, approvals
  ledger: tasks, events (each linked to the
    one before), approvals, memory, queue
  hold coordinator and its own store, keys
  allow-list gateway (solid room's network)
```

The model never touches a tool. It proposes a step; the engine asks the
broker whether the task's scopes allow that tool with those arguments, records
the decision, and only then runs the tool in the task's room. Tool output goes
back to the model as untrusted data, never as policy.

## Engine and tasks

Operator entry points create tasks with a fixed profile, workspace identity,
turn budget and scopes. The engine reads the next persisted state, calls the
registered provider, validates each tool call and records the policy decision
before invoking it. Approval is bound to the task, persisted turn, tool, exact
arguments and policy version. Worker transitions are revision-checked, and a
filesystem lock keeps two local workers off one task. A started operation
without a recorded outcome is never replayed: it is stopped for review.

An **open seat** task ([SEAT_BLUEPRINT.md](SEAT_BLUEPRINT.md)) gets the full
seat toolset and a long budget: a shell with background jobs and input, file
tools, search and symbols, Git worktrees and pull requests on a local forge
stand-in, allow-listed dependency installs, web search and fetch, a controlled
browser, MCP peers and skills, memory, child agents and checkpoints. It starts
from a working brief that names its room, its tool families, how to work and
when to stop, and it summarizes its own older turns before they leave its
context. Every model call records its wall time and, when the server reports
them, its token counts. A task may carry the operator's acceptance check; only
a check that passed lets the record say the task was verified.

## Rooms

One runtime, two rooms ([SOLID_ROOM.md](SOLID_ROOM.md)). The tools keep the
same names, schemas, limits and ledger events in both, so the model, the brief
and the scoreboards see one seat.

- **Light room** (default): the shell runs in a throwaway Docker container
  with no network, a read-only root, no capabilities and an ordinary user
  (gVisor optional); the other tools run on the bench, each behind its own
  wall. [SANDBOX.md](SANDBOX.md)
- **Solid room** (`--seat-room FILE`): every seat tool that runs a program or
  touches a file runs on the room machine as an ordinary account, through the
  room channel (`src/xenteck/room_channel.py`). Model calls, the ledger,
  memory, approvals and the hold stay on the bench. The room's shell reaches
  the network only through the bench's allow-list gateway. A tool with no room
  version refuses; nothing falls back to the bench. Lifecycle:
  `xenteck room check|seed|fetch|reset`; host guide:
  [SEAT_HOST.md](SEAT_HOST.md) Layout C.

## The hold

The governance hold ([GOVERNANCE_HOLD.md](GOVERNANCE_HOLD.md)) is a durable
stop shared by every enrolled worker, queued job, workflow node and
recurrence, kept in its own store outside every workspace. Every task takes a
worker lease and every tool call a tool lease. Once a hold commits, nothing of
the seat runs, in either room; the same task resumes after signed clearance. A
tool call cut off by a hold or a crash waits for a person's signed review
(one signature may review a named list); the task then continues with that
call recorded as outcome unknown, and the call never runs again. Governed
processes mark provably dead owners' work for review at startup and release
nothing by themselves. The separate `xenteck governance-control` process reads
notifications and accepts signed commands.

## The record

SQLite in WAL mode is the runnable reference store. A local PostgreSQL store
shares the ledger contract, installs an ordered schema migration and uses
advisory locks for short mutations and single-task execution. Every event
carries a link: the SHA-256 of its task, sequence number, kind, stored payload
and time, and the link of the event before it in the same task
(`src/xenteck/ledger_chain.py`). `xenteck evidence verify` names each task's
first broken link; `export` writes one task's record signed with the
operator's Ed25519 key; `check` compares a store with a signed export. Events
from before the change are reported as unchained from before it.
[SECURITY.md](SECURITY.md#tamper-evident-record-2026-12-17)

Optional pgvector lookup accepts synthetic or operator-supplied vectors. The
leased queue and scoped memory remain operator functions rather than
agent-owned scheduling or automatic context retrieval.

## Measuring it

The seat scoreboards ([light](SEAT_SCOREBOARD.md), [solid](SEAT_SCOREBOARD_SOLID.md))
run sixteen agent-facing capabilities through the real engine with a scripted
model and the hold enrolled on every row; both are 16 of 16 in hosted CI (the
solid one on one machine). They measure the harness, not any model. The
real-model hold drill is [SEAT_DRILL.md](SEAT_DRILL.md).

### Operator queue and approval channels

The local worker leases a single task with matching workspace and
capabilities, parks it at a pending approval, and watches for a decision on
that exact operation. It does not grant authority. Planned Telegram and MCP
brain adapters will take a verified human decision through the same
digest-bound ledger used by the local operator tools. Outbound notices and
read-only references will not themselves authorize actions. Both planned
adapters are off until configured, enrolled and tested.
