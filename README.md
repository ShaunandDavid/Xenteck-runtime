# XenTeck Independent Agent Runtime

Engineering checkpoint for the same integrated v1.0 specified in [the master plan](docs/MASTER_PLAN.md). This archive is not a release. Inference defaults to a scripted fixture; no inference key, model download, GPU or paid service is needed to reproduce the demonstrated path.

## Run it (Linux or Windows WSL2)

From the project directory:

```bash
uv sync --locked --all-extras
uv run --locked --all-extras python -m unittest discover -s tests -v
```

Try the local CLI in a fresh temporary workspace:

```bash
tmp="$(mktemp -d)"
mkdir "$tmp/work"
printf 'fixture input\n' > "$tmp/work/input.txt"
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" \
  start 'Read input.txt and write the fixture result' --allow-file-write
```

This prints a task ID and a scoped approval request, but does not write the file. Inspect the path and text, then substitute the returned IDs below. Each command is a separate process.

```bash
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" approve TASK_ID OPERATION_HASH allow
uv run --locked xenteck --db "$tmp/state.sqlite" --workspace "$tmp/work" resume TASK_ID
cat "$tmp/work/result.txt"
```

The fixed fixture exercises inference, confined file reads, authorization, durable stop/resume, writing and readback. It is not a general natural-language model. The SQLite database must remain outside the tool workspace. Do not put secrets or production data in the fixture directory.

For the private HTTP operator API, use `uv run --locked --extra api python -m xenteck.api --db PATH --workspace PATH` with a strong, random `XENTECK_OPERATOR_TOKEN` in the server environment. It listens only on IPv4 loopback. Use a bearer token for every API request. Endpoints: `GET /health`, `POST /tasks`, `GET /tasks/{id}`, `POST /tasks/{id}/resume`, `POST /tasks/{id}/approval`, `POST /tasks/{id}/cancel`, `GET /tasks/{id}/events`. Do not publish this endpoint externally.

See [handoff](state/HANDOFF.md), [work queue](state/TASKS.md) and [security notes](docs/SECURITY.md) before adding execution tools. Real inference is an outstanding acceptance check.

The local operator can [inspect tracked Git files, history and diffs](docs/REPOSITORY.md) without granting Git writes or a shell. Read-only agent access requires explicit opt-in.

For local task and approval controls in a terminal, see the [coding cockpit](docs/TERMINAL.md).

Use the [coding benchmark](docs/BENCHMARK.md) to verify actual edits and later compare an operator-selected local model.

For source navigation, cross-file repair, and isolated regression testing, see the [coding workflow](docs/CODING.md).

The [operator search CLI](docs/SEARCH.md) returns numbered source links from offline examples or an explicitly configured local search provider.

Use the [headless preview inspector](docs/PREVIEW.md) to read a trusted local app from the terminal.
Save and verify reusable operator profiles with the [connector CLI](docs/CONNECTORS.md).
Run the [bundled tool and recovery qualification](docs/QUALIFICATION.md) without a real model or an account.
Inspect a local PNG or WAV without a model using [media intake](docs/MEDIA.md).
