# Durable local workflows

An operator declares a bounded dependency DAG and provider profiles. Each node gets a separate workspace and permissions, and has its own task ledger. A dependent node becomes runnable only after all prerequisites finish successfully. Configured child artifacts are copied by the coordinator into that node's read-only `inputs/` directory, with digests recorded in the graph. Artifact content is untrusted data, not instructions. Nodes do not share write directories. A failed dependency blocks downstream work; cancellation propagates to tasks in the graph.

Try the deterministic fixture only from a private scratch space:

```bash
state="$(mktemp -d)"
mkdir "$state/nodes"
wf=(uv run --locked python -m xenteck.workflow_cli --db "$state/workflow.sqlite" \
    --workspaces "$state/nodes" --profiles examples/workflow-profiles.json)
"${wf[@]}" create examples/workflow-plan.json
"${wf[@]}" run-once YOUR_WORKFLOW_ID
"${wf[@]}" inspect YOUR_WORKFLOW_ID
```

Use the exact approved operation returned by `inspect` in `approve WORKFLOW_ID LABEL OPERATION_HASH allow`. Each `run-once` takes at most one due node. It may pause for approval; restart the CLI as desired. For PostgreSQL, run the versioned migration first and use `--postgres` with an operator-supplied local DSN in the launch environment. Keep operator config and state outside the workers' paths.

Limits for the current runner: up to 20 planned nodes, up to four simultaneously leased, one output artifact per node (up to 16 KiB UTF-8), and bounded local provider turns. This is not a daemon or model-driven child-spawn mechanism. Git worktrees/merge, inbound inbox and background process supervision remain separate gates.

## Run an explicit foreground batch

For built-in fixture profiles, run up to four currently ready nodes of one
workflow from the same private CLI:

```sh
"${wf[@]}" run-batch YOUR_WORKFLOW_ID --limit 2
```

The operator-selected limit and the graph's available lease slots both apply.
The coordinator reserves the whole batch in one ledger transaction before
any node starts, then allows those nodes to overlap in the foreground.
Prerequisites that finish during the batch do not add new members. This
does not claim nodes in another graph, run a daemon, reclaim expired leases,
or enable live inference. Use the existing single-node recovery path for
expired leases.

Each node retains its original workspace, provider, scopes and approval
requirements. A pending approval still takes a separate decision and resume.
A failed prerequisite still blocks descendants. If a dispatch is
interrupted unexpectedly, the batch reports **INTERRUPTED** for that node
and keeps completed sibling outcomes; reconcile the original task and lease
before retrying. This reports actual asynchronous overlap, not CPU parallelism
or additional OS isolation.

## Review a candidate before admitting tasks

`workflow-intake` takes model-neutral JSON from a deterministic planner or a
person. It does not run a planner or call a model. A candidate declares up to
eight tasks using three simulated roles (`inspect`, `review`, `summarize`)
and an explicit acyclic dependency list. Objectives are private advisory data
in the local ledger. Labels appear in the operator's metadata. No candidate
field can choose a provider, executable, tool, approval, deadline, credential,
extension, filesystem scope or output path.

Save the [synthetic example](../examples/workflow-candidate.json) in private
storage. Review the JSON itself, then use its projected graph and review pin:

```bash
operator="$(mktemp -d)"
graph="$(mktemp -d)"
install -m 600 examples/workflow-candidate.json "$operator/candidate.json"
intake=(uv run --locked xenteck workflow-intake --db "$operator/workflow.sqlite" --workspaces "$graph")
"${intake[@]}" preview "$operator/candidate.json"
# Set review to the exact review_sha256 from preview.
"${intake[@]}" admit "$operator/candidate.json" --approve "$review"
# Set workflow to the ID returned by admit. Run only an explicit ready batch.
"${intake[@]}" run-batch "$operator/candidate.json" "$workflow" --expect "$review" --limit 2
"${intake[@]}" run-batch "$operator/candidate.json" "$workflow" --expect "$review" --limit 2
```

Preview does not initialize SQLite or create workspaces. The review pin binds
exact candidate bytes, the fixed simulated response set, and the selected
graph root and SQLite destination. Admission writes the graph and creates
one workspace per task; it does not start any tasks. Each worker call
reopens the same reviewed candidate and uses the same persisted binding.
Only the chosen ready tasks run. Dependency order is enforced, but there is
no data handoff through this intake because all tasks are scope-free and
have no artifacts. Results are simulated state changes, not real inspection.
Use the existing exact workflow progress command to inspect the saved graph.

This is a local operator action, not authenticated or single-use approval.
Admitting the same candidate again intentionally creates a separate graph.
The digest neither authorizes another action nor protects against someone
who can modify the private ledger. Live planning, privileged execution and
unattended or automatically retried runs are separate.

## Declarative extensions

Pass `--extensions examples/extensions.toml` and select a catalog entry inside a node's `"skills"` array. A skill requirement must already be granted to the node; selecting one cannot add permissions. The hint is stored as optional reference text in the task. Notices for known state transitions are appended to the same durable event transaction. Config does not load executable code, invoke tools, run commands, send external messages or add connector privileges.

### Enroll and pin a named catalog
Put a reviewed catalog and registry in an operator-controlled directory outside graph workspaces. Inspect the catalog's exact digest and declared names:

```bash
uv run --locked python -m xenteck.extension_profiles fingerprint examples/extensions.toml
uv run --locked python -m xenteck.extension_profiles check examples/extension-registry.toml review
```

The example registry uses schema version 1. Each profile names one neighboring TOML filename, a positive revision, and a SHA-256 fingerprint. After reviewing changes, increment the revision and enter the new digest when you want new workflows to use them. Keep old catalog/registry revisions available in private storage while their workflows are active; there is no automatic migration or repinning.

Pass `--extension-registry examples/extension-registry.toml --extension-profile review` before `create` and each `run-once`. Refer to a skill by name in the plan's `skills` array as before. `inspect` shows the persisted profile, revision and fingerprint without requiring the catalog. An operator can inspect, approve/deny, or cancel without the catalog, but a resumed node cannot run unless the original configuration matches. If you use direct `--extensions`, its bytes are also pinned at creation. Workflows created before catalog pins were introduced have no recorded binding and cannot adopt a catalog retroactively. For PostgreSQL, migrate before using this workflow version.

Only the catalog's skill hints and local typed notices are supported. The registry adds no commands, hooks that execute code, remote delivery, agent capabilities or connectors. A fingerprint detects change; it does not certify the catalog's origin.

### Install a reviewed local declarative plugin

The example [plugin bundle](../examples/review-plugin.toml) is one bounded TOML
file. The `[plugin]` table declares schema 1, catalog API 1, a name, and an
explicit positive integer revision. The rest uses the same skills and notices
schema as direct catalogs. Review the TOML itself first; the CLI only summarizes
the declared names and reports the digest of the exact file.

```bash
# All three paths must be real, absolute paths. Keep the store outside the graph root.
mkdir -m 700 "$private_plugins"
plugins=(uv run --locked xenteck plugins --workspaces "$graph_root" --store "$private_plugins")
"${plugins[@]}" review "$bundle"
# Set sha to the exact reviewed SHA-256 from the previous step.
"${plugins[@]}" install "$bundle" --expect "$sha"
"${plugins[@]}" list
"${plugins[@]}" pin patch-review@1 --expect "$sha"
```

An installation publishes one complete owner-private file and never replaces
one already present. Different revisions can coexist. `pin` verifies an
installed version and prints metadata without saving a default or changing any
workflow. To select the version for an actual workflow, supply
`--plugin-store "$private_plugins" --plugin patch-review@1 --plugin-sha256 "$sha"`
before both `create` and `run-once`. Existing workflows still require their
stored exact catalog binding; a different version is not a migration.

Before installing a newer revision, compare it against one exact installed
baseline. Review and pin both manifests independently first:

```bash
"${plugins[@]}" review-upgrade patch-review@1 "$candidate_bundle" \
  --baseline-sha256 "$baseline_sha" --candidate-sha256 "$candidate_sha"
```

The report distinguishes added, removed and changed skill, state-notice and
tool-notice declarations. For a changed skill requirement it shows the added
and removed existing scopes. It reports changed field names without printing
hint text, messages or hook destinations. Formatting-only changes still change
the digest, but do not appear as declaration changes. The candidate must be a
newer revision of the same plugin, with its version slot unoccupied. This
offline check neither installs a candidate nor guarantees a later installation
will succeed. It makes no claim about compatibility with any particular workflow.

A package cannot name a shell command, entry point, runtime dependency or a
new permission. A node can only select hints compatible with its existing
scopes. Installation does not activate anything. Store directories must be
operator-owned mode 0700, installed files mode 0600. The local filesystem must
support a private advisory directory lock and atomic same-directory hardlink
publication. No network package manager or executable plugin backend is used.

## Preview a dependency plan offline

Review a plan before creating any graph or queue state:

```sh
uv run --locked xenteck workflow-preview examples/workflow-plan.json \
  --profiles examples/workflow-profiles.json --parallel 2
```

The command checks the selected JSON plan and simulated profile declarations
without starting a provider or requiring a database. It lists dependency
layers, node labels, declared scopes, artifact names and turn limits. Labels
within each layer are sorted for a stable report. A layer describes dependency
depth, not a scheduling barrier or a guarantee of simultaneous execution.
An optional `--due` is a Unix timestamp; if omitted, the preview leaves it
unspecified and the separate creation command keeps its normal default.

For a direct declarative catalog use the existing `--extensions` option.
The preview checks skill eligibility but does not show prompts, skill hints or
profile events. It does not resolve a plugin store or enrolled extension
registry, run tools or confer approval. The existing `create` command is still
separate and required to queue anything.

## Explain what a saved workflow is waiting for

Use the exact workflow ID from creation and its original workspace root. No
profile file or extension selection is needed just to observe this metadata.

```sh
uv run --locked xenteck workflow-progress "$workflow_id" \
  --db "$private_db" --workspaces "$graph_root"
```

For an existing migrated local PostgreSQL store, replace `--db "$private_db"`
with `--postgres` and use the configured local `XENTECK_POSTGRES_DSN`.
The JSON report separates recorded node status from a derived reason. It shows
prerequisites' recorded statuses, the workflow's Unix due time, the configured
parallel cap and observed active nodes. `waiting_approval_state` indicates the
underlying task is in that state, not that a challenge is currently usable.
`eligible_on_next_valid_tick` means the observed graph shows no local scheduling
blocker for that node, not that a worker will choose it or that its original
extension, tool policy or approval checks will pass.

The observer doesn't claim, resume, approve or run anything. It doesn't
print task identifiers, prompts, leases, failure messages or artifacts. Use
an existing operator-owned store and directory; SQLite opens read-only and
may use normal WAL shared-memory bookkeeping.

### Keep an approval tied to its original predecessor inputs

Before a node runs or resumes, the coordinator checks that `inputs/` contains
only exact bytes recorded for its direct completed predecessors in this graph.
It checks again after approval and before the node can perform a write. If
an initial publication stopped between files, the next worker can complete it
without overwriting any already-matching file. After staging completes, a
missing, changed, linked or unexpected entry fails the node and blocks its
dependents. Nothing is silently copied from another graph or deleted to make
the check pass. Use a new reviewed workflow after inspecting a failed stage.

Keep these files private, and do not edit a worker's directories while it
runs. This check detects stale inputs at the worker boundary; it does not
protect against concurrent tampering by the owner of the machine or ledger.
Handoff artifacts remain ordinary untrusted text, not prompts or privileges.

### Record tool lifecycle notices

Select a private pinned catalog (or a pinned declarative local plugin)
with one declaration per exact tool and phase:

```toml
[tool_notices.write_dispatch]
phase = "before_tool"
tool = "file.write"

[tool_notices.write_result]
phase = "after_tool"
tool = "file.write"
```

There are at most 16 declarations and no wildcard, custom message,
callback, command or environment setting. A `tool_hook_notice` audit
event contains only its declaration name, phase, exact tool, and, for
`after_tool`, `ok` or `error`. It is not extra model context.

`before_tool` is committed alongside the existing dispatch marker only
after scope and any required approval checks succeed. It identifies a
committed attempt, not proof the handler entered or completed.
`after_tool` commits with the actual recorded result. Waiting, denial
and unresolved recovery cannot produce a false completion. The
ordinary no-replay policy and exact workflow catalog checks still apply.

For an explicitly selected task, the web console's **View task audit**
panel has a **Tool activity only** filter. It renders validated markers
from the already loaded audit window with labels for committed dispatch,
recorded success, or recorded error. It makes no additional request,
doesn't display declaration names or raw details, and doesn't pair
markers or guess the missing outcome of a dispatch. An empty view
doesn't establish that no tools ran. **Continue audit** remains the
deliberate way to read newer events. Opening a fresh audit, switching
tasks, or locking the console clears the filter.

### Inspect a workflow input handoff

For an existing PostgreSQL deployment, use `--postgres` in place of
`--db` and configure the existing server’s Unix-socket directory and
database through `XENTECK_POSTGRES_DSN`. This command excludes TCP and
does not start, migrate, lock or authorize a worker. It observes the
same scoped rows twice under read-only, read-committed access and
rechecks the pinned socket and workspace. A mismatch is a refusal, not
a repair. The same backend can be selected from the opt-in terminal
Workflow inputs view.

```sh
xenteck workflow-handoff WORKFLOW_ID NODE_LABEL \
  --db /private/workflow.sqlite --workspaces /private/workflows
```

Run this against the original absolute workflow root and existing
private SQLite store. The command reports the direct predecessors’
recorded states, whether the receiving node has a saved staging
record, and each expected input’s name, size, digest and observed
presence. An absent input may be normal before the first worker
stages it; a missing input after staging is recorded fails the check.
Changed, linked, unexpected, or replaced inputs are refused.

This is a point-in-time comparison, not live worker status or
permission to run. It does not return artifact text, seed files,
change the workflow, approve anything or contact a remote service. Do
not use the check as a lock against concurrent writers.

## Pin a simulated agent identity to a standalone task

Use a private directory outside the workspace. Save one operator-owned
mode-0600 manifest such as:

```json
{
  "version": 1,
  "agent_id": "patch-reviewer",
  "revision": 1,
  "role": "review",
  "advice": "Explain what you noticed in the proposed change."
}
```

The fixture roles are `inspect`, `review` and `summarize`. Preview
reports the identity ID, revision and role plus its workspace-bound
digest. Read the manifest itself before choosing the exact pin.

```sh
xenteck agent-profile --workspace "$project" "$private/identity.json"
xenteck --db "$private/state.sqlite" --workspace "$project" start "Review this case" \
  --agent-manifest "$private/identity.json" --agent-sha256 "$reviewed_sha" --queue-only
xenteck --db "$private/state.sqlite" --workspace "$project" resume "$task_id"
```

The task stores the original reviewed revision in the ledger. Editing
or removing the file does not change already-admitted tasks; a future
task must separately review the new bytes. The deterministic fixture
uses the pinned role for its fixed response. It treats advice as data
and is offered no tools, memory or external provider. The profile is
not available to general workflow nodes and is not an authenticated
identity, a release of principal credentials or an approval.

Normal task history and audit views redact the private identity
payload. The private backing database and backups still contain it.

## Select simulated agent identities per candidate node

Use the same private `workflow-intake preview`, `admit --approve`, and
`run-batch --expect` commands shown above. In a `workflow-candidate-v2`
plan, at least one node must have an `identity` object:

```json
{
  "schema": "workflow-candidate-v2",
  "parallel": 2,
  "tasks": [
    {"label": "inspect", "role": "inspect", "objective": "Inspect the example", "after": []},
    {
      "label": "review",
      "role": "review",
      "objective": "Review the example",
      "after": ["inspect"],
      "identity": {
        "version": 1,
        "agent_id": "day-crew",
        "revision": 3,
        "role": "review",
        "advice": "Summarize uncertainties."
      }
    }
  ]
}
```

The identity role must match the node role. Review shows the ID and
revision, not the advisory text. Admission stores each selected identity
in the same transaction as its task and binds it to that task's isolated
workspace. Batches still require the exact original candidate bytes and
review fingerprint; no separate identity file is read. A changed or
crossed saved identity refuses the batch before any node is leased.
Nodes without an identity still use their original scoped-off role
fixtures, and version 1 is unchanged. These fixtures cannot call tools,
grant scopes, exchange credentials, or run through a general worker.
