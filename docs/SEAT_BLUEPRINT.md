# Sanhedrin seat harness: blueprint and handoff

Status: **proposed**. Directed by DJ Carriveau (COO) on 2026-12-10. Shaun's
ratification is not recorded. Copies of the plan are stored in both shared
brains under "SANHEDRIN SEAT HARNESS - MASTER BLUEPRINT (2026-12-10)".

## The order

Build the best harness available. Where Claude Code and Codex rest today is
the starting block, no less. Whoever takes the seat (Joseph, Adam, a local
open-weights model, anyone) sits here, and the occupant may change mid-work,
so the harness must stay model-neutral and free-flowing. The same runtime
should lift cleanly into a new repository for other projects. Parity first,
then bells and whistles. New security build-out is **deferred** by DJ's
direction; the protections that already exist stay as they are.

## The design rule

Boundaries are enforced by the machine at the edge of the workspace, never by
approvals or rule lists inside it. Inside its bound workspace the seat works
freely. Anything that leaves the workspace keeps its existing gate. The
governance hold is the stop cord and already works on an open seat.

## Measured handcuffs at this commit

| # | Handcuff | Where | State |
| --- | --- | --- | --- |
| 1 | Every file write or patch stopped for approval | `workspace.py` specs, risk `ask` | **Lifted for an open seat** (`--open-seat`), Fixture-tested |
| 2 | No command or shell tool in the seat's catalog | `sandbox.py` is "not registered as a model tool"; Bash exists only in rehearsal fixtures | Lifted 2026-12-10: `shell.run` (`shell_tool.py`) runs Bash in a disposable networkless container over the workspace, auto-allowed on an open seat. Fixture-tested; real Docker runs in the CI sandbox job. No network yet Background jobs added 2026-12-10: `shell.start`, `shell.output` and `shell.stop` run the same container while the seat keeps working, and every job stops when the run ends. |
| 3 | One tool call per model turn; a second call in a turn fails the task as "invalid model event" | `engine.py` stream loop | **Lifted in an open seat**: up to 16 calls per turn, run strictly in order (`MAX_CALLS_PER_TURN`); other tasks keep one call per turn. Fixture-tested; local-model wire Fixture-tested with a fake transport |
| 4 | Turn budget: default 8, hard cap 100 | `ledger.py` `create_in`, `cli.py` `--max-turns`, PostgreSQL `CHECK(max_turns BETWEEN 1 AND 100)` | **Lifted 2026-12-10**: cap 10,000 turns (`MAX_TURNS`), PostgreSQL migration 9 moves the database check to match; an open seat defaults to 1,000 turns, other tasks keep 8. Fixture-tested; PostgreSQL check tested against a real server |
| 5 | Whole run capped at 30 s by default; each tool at 3 s | `Engine(wall_seconds=30)`, `ToolSpec.timeout` | **Lifted for the run**: `--wall-seconds` (1 to 86,400) and 3,600 s under `--seat-budget open`. Per-tool timeouts unchanged |
| 6 | Tool results cut to 2,048 bytes (max 65,536); context default 8,000 bytes; output 2,000 units | `models.py` `ProfileLimits`, `Settings` | **Lifted for a local model**: `--seat-budget open` gives 262,144 context bytes, 65,536 output and tool-result bytes, a 65,536-character history preview, 300 s per model call; Ollama token windows grow to match (about 109k context, 16k output tokens) and the reply is requested whole instead of streamed, because the 4,096-frame and 1 MiB stream caps would otherwise cut output near 16 KB. Defaults unchanged |
| 7 | Tool arguments are strings only and every field is required | `policy.py` `ToolSpec.schema` | **Lifted 2026-12-10**: `ToolSpec` takes `types` (integer, boolean) and `optional` fields; all-string tools validate exactly as before. First user: `shell.run`'s optional integer `timeout`. Fixture-tested |
| 8 | The model profile is fixed when a task is created; no mid-task seat change | `ledger.py` task row, `engine.py` `providers.resolve(row["profile"])` | **Lifted**: `xenteck reseat TASK PROFILE` hands an unfinished task to another registered model between runs. Fixture-tested with two scripted models |
| 9 | No seat-callable subagent, web fetch or general MCP tool | `cli.py` catalog | **Partly lifted 2026-12-10**: `agent.run` (`seat_agents.py`) lets an open seat hand work to a fresh child task in the same workspace and read its answer; children cannot start children, run one at a time inside the parent's call, and stop with the parent's governance hold or cancel. Fixture-tested. `agent.start` and `agent.wait` (2026-12-15) run up to four children at the same time in the background, and `agent.message` and `agent.inbox` let a parent, its children and their siblings message each other while they work; background children stop when the parent's run ends. Fixture-tested. `file.find` gives glob search by file name and path (`seat_find.py`). With `--checkpoint-dir`, the seat saves and restores whole-workspace checkpoints and the operator can rewind a task to its start (`seat_checkpoints.py`, 2026-12-11). With `--seat-mcp`, the seat calls operator-approved, schema-pinned tools on local MCP peers, each call approved by the operator unless the file marks it `allow` (`seat_mcp.py`, 2026-12-11). With `--web-fetch`, the seat fetches public https pages as text, each fetch approved by the operator (`seat_web.py`, 2026-12-11). With `--seat-review`, a fresh read-only reviewer on the same model must pass the seat's finished work before it is accepted (`seat_review.py`). |
| 10 | No recorded run of a real local model | `ollama.py` exists behind `--local-model` | **Recorded 2026-12-15** (`docs/SEAT_DRILL.md`): qwen3:4b through Ollama on Shaun's laptop (WSL2, CPU only, 8192-token window) took the seat in the hold drill, `scripts/hold_drill.py` at 083b214. The signed hold stopped it mid model call 0.04 s after the trigger; after signed clearance the same task resumed and finished COMPLETE in two turns, the model writing both files. Integration-tested by hand, once; hosted CI cannot repeat it (it runs the same drill against a scripted model). An earlier run that morning, with the first drill, never held because the model called no tool in its first turn. |

## Phases

0. **Land what is in flight.** Closed 2026-12-11: DJ retired the Codex
   branch from this project. Its uncommitted fence work was reviewed and not
   ported, because seat MCP runs on the engine's own tool lane.
   `claude/runtime-build` is the one runtime branch.
1. **Open room.** Rows 1 to 7 above. Done: a seat finishes a multi-step
   coding task, including running commands, with no approval inside its
   workspace.
2. **Parity with Claude Code and Codex.** `docs/CAPABILITY_MATRIX.md` already
   has a column for each and is the scoreboard. Subagents and model-chosen
   teams, compaction, resume, memory, skills, hooks, plan and task list,
   background jobs, scheduler, worktrees, checkpoints and rewind, headless
   mode. Done: every row has a general path, not only a fixture.
3. **Seat handover and tryouts.** Row 8, then one fixed task suite run by
   every candidate model in the same workspace. Report raw results only. The
   Sanhedrin sets the bar; the harness invents no thresholds.
4. **Bells and whistles.** Paper seat and disposable branch seats from save
   points, a council of seats with a signed record, long-lived identity and
   memory, beats.
5. **Harden the outside.** Effect gateway, credential broker, independent
   Vault qualification. Deferred, not dropped. Nothing merges to `main`
   before independent Vault acceptance.

Rented GPU host: expected long term. The seat flips by flags, the same on
the CLI, terminal UI and web API; see `docs/SEAT_HOST.md`. Layout A (all on
the rented host) also brings Docker for the shell tool.

Template extraction runs alongside: keep `src/xenteck` free of
project-specific code so a new project is this repository plus configuration.

## Next steps, in the order I recommend

1. Open-seat budgets (rows 4 to 6): small, testable without Docker.
2. Several tool calls per turn (row 3): engine change, testable with the
   scripted provider.
3. `shell.run` inside the existing container backend (row 2). Needs Docker,
   which hosted CI has and local WSL does not until Docker Desktop's WSL
   integration is enabled for Ubuntu. Do not substitute a host shell.
4. Seat handover (row 8): prove it with two scripted providers swapping
   mid-task.
5. First real local model run (row 10): done on the laptop's CPU on
   2026-12-15 (row 10 above). The hardware answer for longer runs, a rented
   GPU host, is still open and is a spending decision.

## Standing constraints

No merge to `main`. No force-push. Do not modify `dot/runtime-build` or
Codex's worktree. No paid APIs or purchases without approval. No production
credentials in tests. No invented scoring thresholds or voting procedures.
No claim of absolute security. Record real results with the seven labels.
Windows checkouts turn files into CRLF (`core.autocrlf=true`); check
`git ls-files --eol` before trusting a WSL run.
