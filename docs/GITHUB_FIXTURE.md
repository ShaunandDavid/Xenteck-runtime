# Offline GitHub review metadata

This operator-only command reads two **synthetic** GitHub REST-style response bodies from a private local directory. It is not a live GitHub integration, a CI approval, or a branch-protection evaluator. The field shapes follow the official [Get a pull request](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request) and [List workflow runs for a repository](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-repository) references.

Run the built-in exercising fixture without any network or credentials:

```bash
uv run --locked python -m scripts.github_metadata_rehearsal
```

For individually prepared synthetic bodies, store `pull.json` and `runs.json` as private mode-600 regular files in an operator-owned mode-700 directory:

```bash
uv run --locked xenteck github-fixture /private/github-fixture --repository fixture-lab/billing-demo --pull 1 --branch review/billing --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
```

The PR must match the selected number and head exactly, with both head and base repositories the selected repository. Each captured workflow run must match the same repository, head repository, branch and full commit SHA. Forks and unmatched rows are not accepted by this fixture. Up to 20 workflow runs and 64 KiB per body are accepted. Only basic PR state, numeric run identifiers and status/conclusion are projected; narrative, URLs and logs are not read into the report. The report includes both local body digests.

A complete *recorded response* with only successful observed runs reports `observed_runs_succeeded`. This does not prove all required checks were present, that those results remain current, or that a PR is safe to merge. Empty, partial, pending and non-success captures have distinct statuses. There are no HTTP requests, auth adapters, mutations, or model/API access.

## Rehearse the transport on localhost

```bash
uv run --locked python -m scripts.github_http_rehearsal
```

This separate rehearsal opens a disposable server on `127.0.0.1` with an automatically selected port. No endpoint, repository, path, or credential can be supplied. The runner uses two fixed GET routes for the synthetic PR and head, applies the same validation as the offline command, and checks error status, redirects, invalid encoding, oversized responses and wrong-repository/ref controls. It passes no auth headers, uses no proxies, and publishes only synthetic results. It still does not contact GitHub or configure any live connector.

## Tie synthetic checks to a real local reviewed commit

```bash
uv run --locked python -m scripts.git_metadata_correlation
```

This generates a disposable bare remote, a reviewed linked-worktree commit and a later local Git commit. It ties simulated checks to those actual commit IDs: an older success does not apply to a newer pending snapshot and a newer success does not apply to an older review. It also rejects mixed PR/workflow heads and a divergent commit that never reached the disposable remote. No live GitHub call, project repository, merge decision or branch-policy evaluation is involved.

## Inspect an exact non-success job

To inspect one synthetic job, select all four job flags in addition to
the ordinary repository, PR, branch and head. The command still reads
only private local files and refuses a different recorded attempt or a
changed body.

```sh
uv run --locked xenteck github-fixture /private/github-fixture \
  --repository fixture-lab/billing-demo --pull 1 --branch review/billing \
  --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
  --run 100 --attempt 1 --job 200 --job-sha256 "$REVIEWED_JOB_SHA256"
```

The optional `job.json` fixture uses schema marker
`xenteck-ci-job-v1`. See the [synthetic producer](../scripts/github_metadata_rehearsal.py)
for the record shape. It must agree with the selected repo, PR, head,
branch, run and attempt, and both job and run must be completed
non-success records. Review and pin the private job bytes separately.
The three reported digests identify the local evidence, not GitHub
authenticity. Default mode never opens `job.json`.

The projection exposes at most 32 ordered step observations, using only
the closed fixture names for checkout, setup, build, test, and artifacts.
Unrecognized names become `unknown`. Incomplete run and step captures
are distinguished; a job can fail with no failed step in the capture.
The output does not expose step names, raw logs, commands or job text,
establish a cause, query GitHub, or trigger a retry.
