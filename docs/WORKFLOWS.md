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
