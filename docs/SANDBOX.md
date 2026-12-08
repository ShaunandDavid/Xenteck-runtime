# Operator-only container syntax checker

The optional checker parses Python syntax; it never executes the workspace file. It is not an agent tool and does not provide shell, Git, package installation or network access. If Docker is unavailable, the image is not already present, or the isolation checks fail, there is no host fallback.

Use a trusted, locally preloaded image with `/usr/local/bin/python`. Supply an immutable digest from an operator-approved source and the explicit local Unix Docker socket (prefer a dedicated rootless daemon). The socket is used by the operator process and is not mounted in the container. An invocation stages exactly one UTF-8 workspace file in a read-only bind; it requests a non-root user, network isolation, a read-only root, no added privileges or capabilities, and bounded resources. The fixture probes for loopback-only networking, its expected UID and a denied root write.

```bash
uv run --locked python -m xenteck.sandbox --workspace /path/to/test/workspace \
  --image 'python@sha256:YOUR_APPROVED_DIGEST' example.py
```

This is not a security claim for arbitrary execution or a substitute for a container/VM and daemon review. Cancellation/cleanup, hostile workloads and backup/deployment still require separate release verification.

## Run actual Python unit tests

Use this operator-only WSL/Linux command with an approved, locally preloaded image and a dedicated local Docker daemon. First preview the exact input hashes and image:

```bash
uv run --locked python -m xenteck.project_tests --workspace ./example-project \
  --image 'python@sha256:YOUR_APPROVED_DIGEST' src/calc.py tests/test_calc.py
```

Repeat the same command with `--approve SNAPSHOT_SHA256` before the file arguments, substituting the preview's `snapshot` value. A changed workspace, image, timeout or selected file invalidates that fingerprint. This is local consent, not a remote authorization token or the agent approval ledger. Do not give another principal OS access to the Docker daemon. Only the explicitly named Python files are copied. Use stdlib tests with at least one `tests/test_*.py` entry. No dependency installation, whole-tree mount, host shell fallback, or model-provided command is supported.

The checkout is not mounted or modified; the staging copy and container root are read-only. The container starts as a non-root user with no network, no added privileges, CPU/memory/process/output/time limits and no access to the broker socket. Exit 0/1 indicates the test process passed/failed; exit 2 indicates a setup error or no tests. Output is bounded and JSON escaped, but still untrusted: project code can print arbitrary assertions or exit deliberately. Do not use that output as proof of adversarial model qualification.

On timeout, excessive output or cancellation, the CLI removes the named container and checks that it is gone. A lost daemon or abrupt host termination can prevent cleanup. Before more runs, the operator can inspect dedicated-daemon leftovers with `docker ps -a --filter label=org.xenteck.purpose=project-tests` and remove only confirmed orphaned test containers. No socket is made available to the agent or the Compose service. This is for reviewed projects only, not hostile code or a replacement for VM isolation.

### Run just the exact unittest methods you need

Use `--case MODULE.CLASS.METHOD` to select an individual authored
`unittest.TestCase` method rather than running discovery. Include the
matching test module file in the input list:

```sh
xenteck project-tests --workspace /absolute/project \
  --image 'python@sha256:YOUR_APPROVED_DIGEST' \
  --case test_calc.CalculatorTest.test_add src/calc.py tests/test_calc.py
```

Repeat with `--approve SNAPSHOT_SHA256` after reviewing the reported
case list and file hashes. Repeat `--case` up to sixteen times to run
several methods. The runner loads only named test modules itself and
does not invoke discovery or the `load_tests` hook. Ordinary imports
from those modules and code in their setup still run in the isolated
container. A missing method, unsupported method descriptor, malformed
module, or crossed approval yields an error without falling back to
discovery. A narrower result is not evidence that all project tests pass.

The approved snapshot binds each exact case as well as all selected input
bytes, workspace, immutable image and timeout. Changing the case list
requires a fresh approval. The default discovery path and its fingerprints
are unchanged; saved recipes without an exact case list still use discovery. Use reviewed projects
only, not a hostile-code harness.

### Stream an approved run

Use the same snapshot review with the top-level `xenteck project-tests` command, then add `--stream` to the approved invocation:

```bash
uv run --locked xenteck project-tests --workspace ./example-project \
  --image 'python@sha256:YOUR_APPROVED_DIGEST' --approve SNAPSHOT_SHA256 --stream \
  src/calc.py tests/test_calc.py
```

The command flushes newline-delimited JSON as output arrives, then emits a terminal `result`, `error`, or `cancelled` record if the consumer remains connected and responsive. Output records contain escaped text and may split lines. Docker combines stdout and stderr. Keep the transcript private and treat it as untrusted; don't write decoded control characters directly to a terminal. A stalled pipe does not suspend the run deadline. Ctrl+C cancels the attached run; cleanup must succeed before reporting cancellation. Dropping the output pipe is an error, not a success. The original one-JSON result remains the default.

This is one foreground test invocation, not an interactive or persistent shell. It uses the same selected files, digest-pinned image, networkless container, byte cap and cleanup policy. No arbitrary commands or new agent permissions are enabled.

### Inspect an approved run after the CLI exits

Create a private operator directory outside the project with `mkdir -m 700 ~/xenteck-runs`. Add the following flag to a normal approved test command (it also works with `--stream`):

```bash
--receipt-dir ~/xenteck-runs/run-001
```

The run directory must be new. Inspect its status from another invocation:

```bash
uv run --locked xenteck project-tests status ~/xenteck-runs/run-001
```

The receipt records a run ID, approved snapshot hash, timestamps, result, and a byte count and SHA-256 of the decoded UTF-8 output observed by the runner. It does not store the transcript, arguments, credentials, or project paths. Status `incomplete` means there is a start record but no terminal record; it does not indicate whether a runner or container is still active. There is no automatic replay, cross-process cancellation, or external attestation. A stale approval does not create a receipt.

To check whether an incomplete receipt's exact container can still be seen, explicitly pass `--observe-docker` and, when needed, the same local `--socket` and trusted `--docker` executable used for the run:

```bash
uv run --locked xenteck project-tests status ~/xenteck-runs/run-001 --observe-docker
```

This queries only the recorded full container ID after matching the original local socket identity. It confirms the returned container ID, run name, and test-purpose label before reporting a Docker state. Existing receipts from before binding, an interruption before Docker returned the ID, a replaced socket, an unavailable daemon, or a missing container cannot prove completion. The local receipt remains `incomplete`; the observation does not attach, retry, stop, or remove a container. A terminal receipt does not contact Docker.

### Save a project test recipe

A private recipe saves the workspace, pinned image, timeout, and explicitly selected Python files so you can preview and run the same test selection without repeating flags. It is not an approval. Create it once in a private directory outside the workspace:

```bash
mkdir -m 700 ~/xenteck-test-recipes
uv run --locked xenteck project-tests recipe create ~/xenteck-test-recipes/unit.json \
  --workspace ./example-project --image 'python@sha256:YOUR_APPROVED_DIGEST' \
  src/calc.py tests/test_calc.py
uv run --locked xenteck project-tests recipe preview ~/xenteck-test-recipes/unit.json
uv run --locked xenteck project-tests recipe run ~/xenteck-test-recipes/unit.json \
  --approve SNAPSHOT_SHA256 --stream
```

Create and preview do not start Docker. An edited source file needs a new preview and approval; a changed workspace identity needs a new recipe. Creation does not overwrite an existing recipe. Docker executable, socket, streaming, and receipts are explicit run options, not stored settings. No shell command, credentials, test code, or snapshot approval is stored in the recipe.

To save a focused recipe instead of discovery, add
`--case test_calc.CalculatorTest.test_add` to `recipe create` before the
file list. Repeat the flag for additional methods. The focused recipe stores
the exact canonical method list and no approval; the existing discovery
recipe format and existing fingerprints are unchanged. Reopening the
recipe displays the saved selection and computes a new current pin.
Changing only a method still requires new approval. Neither a receipt
nor a preview authorizes the current selection.

The [opt-in terminal preview](TERMINAL.md#preview-a-saved-test-recipe) displays the same snapshot without running the recipe.

## Verify a captured test stream

Capture stdout from your existing `--stream --receipt-dir` invocation in a new private file in a dedicated directory outside the workspace. Set `umask 077` before redirecting stdout. After it exits, check the capture against its receipt:

```bash
uv run --locked xenteck project-tests verify-stream ~/xenteck-runs/run-001 ~/xenteck-runs/run-001.jsonl
```

The verifier reads, but does not modify, either record. It checks the exact ordered decoded text, its byte count, the approved snapshot and terminal exit code. A failing test run can still have a matching stream; the command distinguishes those two results. Cancellation, errors, truncated streams, changed contents and missing terminal results are not verifiable. It never prints the captured output, asks Docker, or asserts that two identical streams came from the same invocation. Don't publish either record.

### Compare a saved recipe with a receipt

```sh
xenteck project-tests recipe compare-receipt /private/operator/xenteck-python.json \
  --workspace /path/to/original/workspace --store /private/operator/receipts --receipt run-001
```

Supply the original workspace and the absolute paths of the private recipe and
receipt store. Select one immediate receipt name. This offline command returns
only `receipt_state` and `snapshot_relation`. A different snapshot is
informational: it does not imply a failed run. An incomplete run, missing
selection, and corrupt or unreadable record are distinct. A matching snapshot
describes only the selected test inputs and options, not the rest of the
workspace or what has changed since the comparison. No approval, replay,
logs, or live status is available through this command.

### Review which local Python inputs a recipe may be missing

Choose one saved `tests/test_*.py` path and its exact SHA-256 from your original
workspace. Pick a visible relative import root (`.` for project-root imports)
and a depth from 1 to 3:

```sh
xenteck project-tests recipe review-inputs /private/operator/xenteck-python.json \
  --workspace /path/to/original/workspace --test tests/test_math.py \
  --sha256 "$TEST_SHA256" --import-root . --depth 2
```

The output lists inspected static local candidates that are selected or missing
from the recipe and counts frontiers, uncertain imports, and candidates that
could not be inspected. Loose test files can be checked at project root, but
their relative imports are not resolved. Rules for a separate `src` root,
dynamic imports, package initialization, and re-exports are not modeled as
runtime behavior. An empty missing list is not proof of complete inputs.
This does not read unrelated saved paths, change the recipe, run tests, or
grant approval. Review any suggested path yourself before changing a recipe.

## Review receipts offline

Keep individual receipt directories under a dedicated operator-owned directory with mode 700, outside the workspace. List them without contacting Docker:

```bash
uv run --locked xenteck project-tests receipts /private/test-receipts --limit 12
uv run --locked xenteck project-tests status /private/test-receipts/ONE_RECEIPT_NAME
```

Known receipts appear newest first by recorded start, then by name for ties, followed by unknown receipts. The summary counts cover the entire scanned store even when rows are truncated. A valid start without a result is `incomplete`; a visible child directory with a missing or invalid start, damaged result or invalid privacy settings is `unknown`. Neither means the process is still running. Failed tests and cancellation are recorded terminal outcomes, not missing evidence. Pass `--observe-docker` only to the existing single-receipt status command if you really want a separate read-only backend check.

The offline list accepts 1–24 rows, refuses stores with more than 128 direct entries instead of returning a misleading partial inventory, and reads only immediate, real directories with names matching letters/digits plus dots, underscores or hyphens (up to 64 characters, starting with a letter or digit). It skips symlink directories and unrelated files. The list never reads container bindings, prints output/transcripts, touches receipt bytes or exposes a model/API tool. Private receipt metadata is not independently authenticated and should not be published.

## Search saved test outcomes

```bash
xenteck project-tests search-receipts /private/test-receipts --state failed --limit 10
xenteck project-tests search-receipts /private/test-receipts --state failed --limit 10 --cursor CURSOR
```

Select one absolute private receipt store outside the project. Optionally
add `--snapshot EXACT_SHA256` from your reviewed snapshot in both calls.
Receipts are sorted by recorded start time, newest first, then by name.
`matching` counts filtered entries (copied receipts remain separate entries).
`next_cursor` is null at the end. Use the same store, filters and limit
for each page. A changed projected history invalidates the cursor; remove
it and start again. Pages are not a frozen database snapshot.

`incomplete` means there is a valid start record but no saved result.
`unknown` means a candidate receipt directory could not be validated,
and never matches an exact snapshot. `unclassified` counts unknown
candidate directories in the store even when filters exclude them.
The scan refuses stores over 128 immediate entries; pages contain at most
24 summaries. No logs, Docker queries, file writes, replay, or approvals.

## Compare two recorded test runs

```bash
uv run --locked xenteck project-tests compare-receipts /private/test-receipts baseline-run candidate-run
```

The [terminal Test runs tab](TERMINAL.md#compare-two-saved-test-outcomes) can also compare two receipts from its private inventory.

Supply two distinct immediate receipt names from a single private store. The results show each receipt's recorded outcome and whether the recorded snapshot is the same or different. Snapshot identity covers the selected file digests, workspace identity, fixed runner, pinned image and timeout. A different snapshot does not identify which input changed. The command reports pass/fail transitions only for two distinct recorded run IDs with actual pass/fail outcomes. Missing, invalid or linked receipts are unknown, incomplete runs have no saved result, and copied receipts with the same run ID are not a repeat. A conflicting snapshot for the same run ID is flagged separately. The order comes from your arguments, not inferred chronology.

A pass/fail change alone does not tell you what caused it. This is local receipt metadata, not reproducibility certification, backend state, approval or a retry. It reads only two selected receipt directories, displays no transcript or backend identifiers, and does not scan or modify the store.

## Qualify fixed JavaScript tests

From the trusted XenTeck checkout on a host with a trusted local Docker daemon:

```sh
PYTHONPATH=src python -m scripts.qualify_node_tests
```

The command accepts no workspace, executable, scenario or image arguments. It builds from the same digest-pinned Node base as the syntax parser using only three SHA-256-pinned fixture files. No package dependencies or project data are passed to the worker. Docker CI verifies the immutable image and exact container policy, then uses `node:test` to require two distinct outcomes: three baseline passes with exit 0; two passes and the named synthetic regression with exit 1. Both require the real worker's nonroot, loopback-only, capability and filesystem-permission checks. The JSON report contains counts and hashes, not TAP or file content. Compare it against the exact CI commit and `fixture-node-test` artifact. Local qualification needs Docker and has no host fallback. It is not a general JavaScript test runner or an agent tool.

## Preview a project's JavaScript test selection

```sh
xenteck node-tests --workspace ./project preview --test test/order.test.mjs --source src/order.mjs
xenteck node-tests --workspace ./project verify --expect SNAPSHOT_SHA256 --test test/order.test.mjs --source src/order.mjs
```

Install from the checkout or prefix the examples with `uv run --locked`. Select
explicit `.cjs` or `.mjs` files; tests must end in `.test.cjs` or `.test.mjs`.
Choose at least one test, up to 24 distinct UTF-8 files, 64 KiB per file and 256 KiB
total. There is no discovery, globbing, package or config evaluation, JavaScript
parsing, import resolution, Docker connection, or project execution. The manifest
shows relative paths, roles, sizes and SHA-256 hashes; the workspace identity is
hashed. Running `verify` with the original digest returns `matches_preview` only
for the same workspace, file selection and exact observed bytes. Exit 3 asks
for a fresh preview. Exit 2 means the arguments or the confined reads were
invalid. Keep workspace paths private; the manifest reveals names. Do not
modify selected files concurrently. This is a content check, not an approval,
frozen copy, complete dependency inventory, or execution feature.

## Rehearse Node candidate staging

```sh
uv run --locked python -m scripts.node_staging_rehearsal
```

The command accepts no operator paths or arguments. It generates two disposable
ESM modules with a relative import and one unselected file. After binding the
generated selection to a preview, it captures the bytes once for staging and
publishes a fresh private ZIP containing just the exact selected files and the
review manifest. It independently reopens the stored bytes and confirms the file
set, entry metadata and hashes. A source edit is refused on retry and does not
change the earlier archive. No extraction, import resolution or JavaScript runs.
The temporary candidate is removed; the JSON evidence contains no source or
workspace path. CI publishes it as `fixture-node-staging`. The archive is not an
execution grant and is not tamper-proof storage.

## Test the fixed staged ESM candidate

```sh
PYTHONPATH=src python -m scripts.node_staged_execution
```

This qualification command uses the same local pinned Node worker as the earlier
fixed `node:test` suite. It accepts no project or external artifact arguments.
It stages a synthetic ESM test and sibling module, independently verifies the
private archive, and copies only those exact files by fixed names into a closed
build context. No workspace is mounted and no package configuration is passed.

Before any build it refuses a stale preview. The two approved fixture contexts
then differ only in the value in the imported sibling, not the entrypoint, Node
test, or isolation harness. Docker CI requires a 3/3 baseline and a 2/3 intentional
regression, each with a successful in-container isolation assertion. Reports contain
checksums and counts, not TAP or source. The CI artifact is
`fixture-node-staged-execution`. Until the sandbox job is verified, local
preparation checks are not proof of actual Node execution. No host fallback,
operator project runner, or approval capability is added.

## Hand off an exact JavaScript selection

After previewing and reviewing the selected source, use a new filename in an
existing private directory you own, separate from the workspace:

```sh
xenteck node-tests --workspace ./project stage --expect SNAPSHOT_SHA256 \
  --test test/order.test.mjs --source src/order.mjs --destination /private/reviews/order.zip

xenteck node-tests inspect-candidate --archive /private/reviews/order.zip \
  --expect-archive ARCHIVE_SHA256 --expect-snapshot SNAPSHOT_SHA256
```

The stage command captures the same selected bytes once, refuses a stale digest,
and never overwrites a path. Inspection needs no source workspace and checks both
digests, the manifest, exact entry list, and every member's bytes without
extracting. It returns metadata only. The ZIP contains private project source;
do not commit or share it with unintended recipients. The checks confirm integrity
against independently reviewed digests, not identity, signed approval, or permission
to run. General project JavaScript execution is not enabled.

## Review a proposed JavaScript test run

```sh
xenteck node-tests review-run --archive /private/reviews/order.zip \
  --expect-archive ARCHIVE_SHA256 --expect-snapshot SNAPSHOT_SHA256 \
  --destination /private/reviews/order-run.json

xenteck node-tests inspect-run-review --archive /private/reviews/order.zip \
  --review /private/reviews/order-run.json --expect-review REVIEW_SHA256
```

The first command independently verifies the candidate and writes a new mode-600
review request. It binds the exact archive, snapshot and recorded workspace to a
unique request ID and fixed proposed workload. The second command takes the
independently recorded review digest and checks the private request, candidate and
current policy again. It refuses changed, expired or future-dated records. The
local review window is ten minutes; a changed or expired review returns exit 3.
The output lists selected paths and safeguards without printing source.

This is a proposed policy and a pinned Node base digest, not an enrolled launcher
or live daemon check. A successful inspection remains explicitly unauthorized.
There is no accept, sign, run, dependency install, or network operation here.

## Qualify the fixed Node backend identity

Use the trusted XenTeck checkout and local Docker. Choose a new file in an
existing private owner-controlled directory outside the checkout:

```sh
PYTHONPATH=src python -m scripts.node_backend_enrollment enroll --output /private/node/backend.json
PYTHONPATH=src python -m scripts.node_backend_enrollment verify \
  --enrollment /private/node/backend.json --expect ENROLLMENT_SHA256
```

Enrollment checks the pinned host runner, Docker bridge, image base and fixture
inputs. It runs the two fixed built-in Node scenarios using the proven
networkless, nonroot, mount-free worker, and records the immutable local image,
policy digest, local socket fingerprint and exact observations. Verification uses
an independently recorded enrollment digest, rechecks the image configuration
and socket, and starts no container. The record expires after 15 minutes.

This requires a trusted local daemon and trusted build. A socket inode fingerprint
is a change detector, not daemon authentication; the private record is not signed
attestation or authorization. No project or operator archive can be supplied.
The real CI job publishes only a sanitized report as `fixture-node-backend`,
not the private record. There is no host fallback.

## Rehearse the review and backend binding

With an existing current fixed-fixture enrollment and its independently recorded
checksum from the previous command:

```sh
PYTHONPATH=src python -m scripts.node_joint_binding \
  --enrollment /private/node/backend.json --expect ENROLLMENT_SHA256
```

This creates and independently stages a fixed two-file ESM selection, writes and
reopens its short-lived review, checks the enrolled image without starting a
container, and verifies a private joint record against all of those exact
observations. It refuses a moved candidate, stale review, changed pins, wrong
backend purpose or policy, and a forged authority flag even with a fresh
checksum. No caller candidate is accepted. It never launches Node, extracts
the archive, authorizes an operation, or claims candidate execution. CI uses
real Docker enrollment and publishes only the synthetic summary
`fixture-node-joint-binding`.

## Rehearse a single signed fixture receipt

```sh
uv run --locked --extra approval python -m scripts.node_signed_rehearsal \
  --enrollment /private/node/backend.json --expect ENROLLMENT_SHA256
```

The command accepts an existing fixed synthetic backend enrollment, not an archive
or workspace. It generates the candidate and review, creates a disposable SQLite
queue, and uses the existing local Ed25519 review protocol with a newly generated
in-memory key and synthetic actor. A checksum without that separate decision
cannot release the queue. Wrong scope, changed binding or backend, expiry and
replay are refused. After reopening the ledger, the worker rechecks the private
binding and publishes exactly one fixed local receipt. This is not authentication
of a live person, Telegram integration, Vault integration, or permission to run
a project. Node is never launched by this rehearsal. The CI report includes only
synthetic assertions and digests: `fixture-node-signed-receipt`.

### Rehearse an exact signed staged Node run

From the trusted checkout on a disposable Linux Docker runner, use `uv run --locked --extra approval python -m scripts.node_signed_staged`. No arguments or caller archives are accepted. The script builds the exact fixed ESM image before asking for a synthetic signature, rechecks its private run inputs in a separately reopened ledger worker, and attempts the bounded networkless test once. It requires three passing TAP tests and one [Docker start event](https://docs.docker.com/reference/cli/docker/system/events/) inside the approved execution window, with no observed early or replayed start. A distinct immutable staged image is used, not the separately enrolled receipt fixture. The short disposable-daemon event window is corroboration, not an attestation or production log. Operator project execution and live authority remain disabled.

## Qualify cancellation from a later client

Required sandbox CI runs a long-lived generated Python test in the existing networkless container. A separate process observes that exact bound container. A second client process writes a private request tied to the test run and snapshot, not a PID, container name, or arbitrary command. The owner handles cancellation, verifies removal through the existing runner, and records the result. A wrong snapshot causes no change, and a replay against the terminal receipt does nothing.

This is a Linux fixture, not a cancellation command for operator projects. The later client cannot signal or stop a container. A recorded request is not a completed cancellation; the terminal receipt and removal checks are separate. There is no detached or restarted owner, remote operator, or general shell access.

## Qualify a fixed Bash pseudo-terminal

On Linux or WSL with an explicitly trusted local Docker daemon and the
approved official Python image already pulled, provide its immutable
`python@sha256:…` repository digest:

```bash
uv run --locked python -m xenteck.pty_rehearsal --image "$reviewed_local_image"
```

This is an isolated fixture, not an interactive operator shell. It creates
a disposable Bash PTY per case, using a temporary empty Docker client
configuration. It checks the exact container and image before attaching:
non-root, read-only root, no network or IPC, no mounts, dropped capabilities,
no new privileges and bounded resources. It uses a bounded fixed protocol
and supplies only generated data, never command text. The Docker CLI is over
a local Unix socket; that socket never enters a container.

The first token is sent only after a Bash readiness record. The second is
sent only after the same process acknowledges the first. The result observes
both tokens in the same process, a separate EOF case, invalid-input refusal,
and an input wait deadline. Each disposable container is removed and its
absence checked. The report contains only outcome metadata, not raw terminal
bytes. Treat daemon loss or abrupt host termination as a cleanup failure, not
proof that containers stopped. General Bash, reconnectable operator sessions,
Windows and project dependency installation remain separate release gates.

### Observe the fixed Bash session from a second process

Run `python -m xenteck.pty_rehearsal --image IMAGE@sha256:DIGEST --observe-lifecycle`
with the already loaded Python fixture image. The owner keeps a temporary private
binding and starts fresh observer processes before start, after the first
acknowledged input, after verified exit, and after cleanup. Each
`--observe-session PRIVATE_DIR` invocation reports only a state word. It uses
the same local socket identity and verifies the full immutable container and
image identities and fixed isolation configuration. If inspection fails,
`not_listed` means neither exact ID nor expected name was listed; it does not
prove the session completed. A changed socket, replacement, malformed result
or failed query returns `unknown`. The observation file does not confer Docker
access. No attach, signal, command or live remote support is added.

### Continue one fixed Bash turn from another local client

The operator process keeps ownership of the attached PTY and holds
one fixed two-turn Bash session open after its first acknowledgement.
Use the same trusted, preloaded digest-pinned Python image as the
other rehearsals and a fresh directory under an existing private
operator folder:

```sh
python -m xenteck.pty_rehearsal --image PINNED_IMAGE \
  --handoff-directory /absolute/private/new-handoff
```

When it prints `waiting_for_fixture_continuation`, copy the
`continuation_sha256` to a second local terminal. Submit within
the reported 26-second window:

```sh
python -m xenteck.pty_rehearsal --continue-turn /absolute/private/new-handoff \
  --expect CONTINUATION_SHA256
```

The second client only submits one fixed request. It cannot start,
attach to, signal, or send commands to Docker. A submission is not a
successful outcome; check the original process for
`continuation_consumed` and `container_removed`. The owner rechecks
the same container before its second generated record and refuses
stale, conflicting, or expired continuations. The original process
must remain up; this is not session reattachment or recovery after a
crash. Keep the generated directory and pin private and use a new
directory for each run.

### Reopen private Bash fixture history offline

Use the same fixture with `--evidence-directory /private-parent/new-run`.
The parent must be a real private directory owned by the operator, and the
child must not exist. This option enables the independent observer. Each
verified phase is published once. After the normal two-turn protocol and
verified cleanup, the owner adds a separate terminal outcome. Reopening
with `--read-evidence /private-parent/new-run` needs no Docker and returns
only a historical state, the observed phase prefix, and a verified outcome
if the owner finished. An interrupted prefix stays incomplete even if its
last observation is `not_listed`. Reopening does not resume anything.

## Qualify a fixed offline Python wheel

Use the digest of an official Python image already present on the trusted
local Docker daemon. This command never pulls an image:

```bash
uv run --locked xenteck dependency-rehearsal --image "$local_python_digest"
```

The rehearsal reproduces one committed, inert pure-Python wheel and verifies
its fixed SHA-256 before contacting Docker. It accepts no package, project
path, dependency list, registry, or command. Each case creates and checks a
nonroot, networkless, read-only container with a single small `noexec` tmpfs
and no host mounts. pip has no index, dependency resolution, config files,
cache, build backend or access to the host. The [pip hash mode](https://pip.pypa.io/en/stable/topics/secure-installs/)
checks the exact wheel; [Docker's tmpfs options](https://docs.docker.com/engine/storage/tmpfs/)
restrict the installation to disposable scratch.

The good case independently checks import path, version, constant and
distribution metadata. Separate cases submit the wrong hash or omit the wheel;
both must leave the install target empty. The Docker run checks removal and
reports only the three fixed outcomes. Host installation, arbitrary wheel
installation, and package indexes remain outside this command.

## Preview Python dependency declarations

```bash
uv run --locked xenteck dependency-inventory --workspace ./project
# Recheck the same manifest bytes using the prior manifest_sha256.
uv run --locked xenteck dependency-inventory --workspace ./project --expect "$sha"
```

This reads only the selected workspace's regular root `pyproject.toml`. The
report separates runtime declarations, optional groups, dependency groups and
build prerequisites. It distinguishes exact pins, constraints, floating
requirements and unsupported inputs. It does not evaluate markers, expand
group includes, invoke a build backend or follow direct references. Dynamic
declarations and recognized but unexamined resolver settings are flagged. The
parser intentionally covers a bounded subset of the [Python dependency
specifier standard](https://packaging.python.org/en/latest/specifications/dependency-specifiers/);
paths, arbitrary/local version labels, raw URLs and marker text aren't printed.

The lock preview lists declared exact pins, not resolved versions. A name with
multiple declared versions may come from separate optional groups and isn't
necessarily a conflict. The preview reads no lockfile, verifies no artifact
hashes, and confers no install authority. The reported SHA anchors exact
manifest bytes. `--expect` refuses changed bytes without rendering a report.

## Compare runtime pins with a local Python lock

```bash
uv run --locked xenteck dependency-lock-review --workspace ./project
uv run --locked xenteck dependency-lock-review --workspace ./project \
  --expect-manifest "$manifest_sha" --expect-lock "$lock_sha"
```

The command reads the workspace's regular root `pyproject.toml` and
`pylock.toml`, rechecks the pair for changes, and returns both byte digests.
Supply both expected digests to require the same reviewed bytes. It compares
only declared exact runtime pins against a wheel-only subset of
[PyPA pylock 1.0](https://packaging.python.org/en/latest/specifications/pylock-toml/).
It supports one record per normalized name with bounded wheel descriptors and
SHA-256, SHA-384 or SHA-512 hash fields. Multiple records for one name, source
trees, source distributions and unsupported fields are refused rather than
silently resolved. This is a review tool, not a full pylock validator.

Matching is literal: `4` and `4.0` are reported as different text, not
different resolved versions. The report distinguishes absent records and
unclassified lock records; the latter could be transitive or optional. It
does not evaluate markers, choose groups, or check environment applicability.
A count of declared SHA-256 fields does not verify artifacts. The command
never reads, fetches or prints artifact locations, creates a lock, or
authorizes installation.

## Check one explicit local wheel

After reviewing both inputs with `dependency-lock-review`, select one wheel
by normalized package name, literal version and exact simple filename:

```bash
uv run --locked xenteck dependency-wheel-check --workspace ./project \
  --package "$package" --version "$version" --wheel "$basename" \
  --expect-manifest "$manifest_sha" --expect-lock "$lock_sha"
```

The verified lock pair must name a unique, unconditional wheel record with a
SHA-256 declaration. The command never derives a filename from an artifact
URL or path. It reads one regular file under the workspace's existing
`wheelhouse/`, at most 2 MiB. Links, aliases, changed metadata and changed
file identity are refused. It streams the bytes without opening the ZIP and
checks the declared size if present.

Exit 0 reports a match; exit 4 returns comparison metadata for a byte or size
mismatch. Exit 3 refuses stale reviewed metadata and exit 2 refuses invalid
or unsupported selections. A match verifies equality to the declared digest,
not the wheel's package identity, provenance, compatibility or permission to
install it. The standalone Docker install rehearsal still uses only its
separate fixed synthetic wheel.

## Rehearse a project test that needs the wheel

```bash
uv run --locked xenteck dependency-rehearsal --image "$local_python_digest" \
  --fixture-project-test
```

This separate fixture starts by creating a disposable synthetic metadata pair
and verifying its pinned manifest, lock, wheel and source hashes without Docker.
The same inspected wheel worker then runs one fixed unit test in three fresh
interpreter processes: the expected import is absent (exit 2); installing the
exact offline wheel makes the test pass (exit 0); and a deliberately incorrect
implementation fails by assertion despite the dependency being present (exit 1).
A passing report requires all three typed outcomes and verified container removal.

The fixture changes no project or host packages, opens no registry, and takes
no caller program, project path or wheel input. Its JSON records the observed
child statuses and the fixed input hashes, not raw test or pip output.

## Rehearse a transitive Python dependency chain

```bash
uv run --locked xenteck dependency-rehearsal --image "$local_python_digest" \
  --fixture-project-closure
```

This separate fixed project declares one direct wheel. That wheel has
a real pinned dependency on a second local wheel. Project metadata,
lock bytes, both wheel archives, and all test source bytes must match
before Docker is contacted. The original single-wheel fixture is
unchanged.

The pinned networkless worker runs pip with dependency checking
enabled, only local binary wheels, and required hashes. A scratch
install missing the transitive wheel must fail before populating its
target. In a separate target both exact wheels must install; fresh
interpreters must then identify both modules in that target, pass one
fixed test, and report a real assertion failure for a deliberately
changed project implementation. The report contains the three outcomes
and input hashes, not pip logs. XenTeck also verifies exit and removal
by exact container ID and name. There is no caller package, registry,
source input, or host install.

## Rehearse two isolated Bash sessions at once

```bash
PYTHONPATH=src python -m xenteck.pty_rehearsal --image "$local_python_digest" --paired-sessions
```

The pair uses the same fixed no-network, no-mount Bash script and pinned local
Docker policy. Both members must acknowledge their own first input and be
independently inspected as running before either receives its second input.
One must return its original state and complete; the other must refuse the
deliberate invalid input. Both exit codes and absence by name and ID must
be observed before success. The JSON reports only these synthetic outcomes.
It does not expose a shell, accept terminal text, or attach to user processes.

## Run an exact reviewed Node project selection

Use a trusted, disposable Linux project with explicit `.mjs` or `.cjs`
source files and explicitly selected `.test.mjs` or `.test.cjs` test files.
No dependency installation, workspace mounts, test discovery or host Node
fallback are available. A trusted local Docker daemon must have the exact
published Node image already loaded; the runner never pulls it.

```sh
xenteck node-tests --workspace "$project" project-preview \
  --source src/sum.mjs --test test/sum.test.mjs
# Review the selected files, image and run policy before copying run_sha256.
xenteck node-tests --workspace "$project" project-run \
  --source src/sum.mjs --test test/sum.test.mjs --approve "$run_sha256"
```

The new run digest covers the workspace-bound input snapshot, exact test
arguments, published image, container policy and timeout. It is distinct
from a legacy preview digest or the offline review of a ZIP candidate. The
operator supplies it separately; it is not live Vault authorization. A stale
pin exits 3 before Docker. A completed command returns 0 or 1 using the
observed test process exit and reports bounded private output. Exit 2
indicates invalid inputs or an unconfirmed backend result, not a test failure.

Only captured files reach a read-only staging mount. XenTeck verifies the
fresh nonroot, networkless container before starting it, rechecks its
configuration and completed state afterwards, and confirms removal. The
[Node 24 CLI permission and test flags](https://nodejs.org/download/release/v24.12.0/docs/api/cli.html)
keep the selected tests in one process without granting child-process access.
Use trusted test code only. Process output and exit status are observations,
not attestation of the assertions or proof of safety for hostile programs.

### Add one exact offline Node package

For trusted disposable tests, select one already obtained, owner-private
`.tgz` outside the workspace. Its parent must also be owner-private. Review
the exact archive externally and save its SHA-256. Supply both flags to
preview and run. For example:

```sh
xenteck node-tests --workspace "$project" project-preview \
  --test sum.test.mjs --dependency-archive "$archive" --dependency-sha256 "$archive_sha256"
xenteck node-tests --workspace "$project" project-run \
  --test sum.test.mjs --dependency-archive "$archive" --dependency-sha256 "$archive_sha256" \
  --approve "$run_sha256"
```

The archive is a deliberately narrow subset of the
[npm tarball layout](https://docs.npmjs.com/cli/install/): one `package/` root,
ordinary USTAR members, UTF-8 JavaScript, and one `package.json` declaring only
`name`, `version`, `type`, and an exact `main` file. Unscoped names and numeric
major.minor.patch versions are supported. Scripts, dependencies, extra
metadata, links, extensions, nested `node_modules` and non-JavaScript files
are refused. Limits: 256 KiB archive, 512 KiB decompressed, 32 members.
There is no npm subprocess, registry access, archive extraction to the host
workspace, or transitive resolution. Only the validated package bytes reach
a new `node_modules/<name>/` under the existing read-only container mount.

The archive hash and validated package file hashes are part of the run
digest. Changing either requires a fresh preview, not a regenerated approval
from the archive itself. No-package Node run pins remain unchanged. Review
the package code as carefully as the project tests; script-free packaging
does not imply that imported modules cannot execute in the container.

## Run an exact reviewed Bash job

An operator can explicitly review one UTF-8 LF-only `.sh` file and up to
15 other UTF-8 input files in a trusted disposable workspace. The preview
reports file hashes, the exact Linux amd64 Docker image and run policy.
It does not start Docker or render the source.

```sh
xenteck bash-job --workspace "$project" preview --script run.sh --input input.txt
xenteck bash-job --workspace "$project" run --script run.sh --input input.txt \
  --approve "$run_sha256" --stream
```

Review the actual files before supplying the run digest. A stale digest
returns 3 before Docker. A completed shell exit is reported exactly in
the JSON result; the CLI returns 0 for shell exit zero and 1 for any
observed nonzero shell exit. Backend failures and timeouts return 2.
Without `--stream`, output is included in one JSON result. With it, output
arrives as JSONL before a completion record. A partial stream has no result
record and is not proof of completion. The bounded combined output is private.

The exact preloaded image is used only on the local Unix Docker socket.
The job has no network, privileged mode, checkout mount, host fallback,
interactive stdin or credential configuration. Reviewed files appear under
`/reviewed` read-only. `/scratch` is the working directory and is the only
provided writable scratch space, backed by a small
[Docker tmpfs mount](https://docs.docker.com/engine/storage/tmpfs/). Scratch
files do not return to the project. The command verifies the created
container's policy, checks the final state, then confirms removal. This is
a bounded batch, not a reconnectable terminal, general host command runner,
or a claim of isolation for hostile scripts.

### Run a closed offline Node package set

For tests that need interdependent packages, select two to four private
`.tgz` archives outside the workspace and supply each exact SHA-256.
Name at least one package that your selected project tests import.
The example assumes `example-calc` declares exactly the included version
of `example-number` in its package manifest.

```sh
inputs=(
  --test tests/calc.test.mjs
  --dependency-root example-calc
  --offline-package /private/example-calc.tgz "$CALC_SHA256"
  --offline-package /private/example-number.tgz "$NUMBER_SHA256"
)
xenteck node-tests --workspace /absolute/project project-preview "${inputs[@]}"
xenteck node-tests --workspace /absolute/project project-run "${inputs[@]}" \
  --approve "$REVIEWED_RUN_SHA256"
```

Use the preview's exact `run_sha256` for a run. All archives must be
reachable from the named roots. The closed set has exactly one version
per name, only exact numeric dependency versions, no cycles, and
at most 1 MiB of combined admitted package bytes. The runner stages
only the individually validated package manifests and JavaScript modules
in one read-only flat `node_modules` tree. Node uses its
[ordinary package module and entry-point rules](https://nodejs.org/download/release/v24.22.3/docs/api/packages.html);
the declared graph is a completeness check, not a per-package import
permission boundary or static analysis of actual imports.

No npm process, registry, lifecycle script, compiler add-on, nested
`node_modules`, credential, or checkout mount is used. Package source
still runs during the explicitly reviewed test, so review the bytes and
use the pinned disposable runner. The old single-archive and no-archive
run formats remain unchanged.

### Reuse a reviewed Bash selection

Keep the selected paths and timeout in a private reusable descriptor.
Select a directory outside the workspace, accessible only to the operator.
Creation reads the selected script and files but does not run them.

```sh
xenteck bash-job --workspace "$project" recipe-create "$private/job.json" \
  --script run.sh --input input.txt --timeout 15
xenteck bash-job --workspace "$project" recipe-preview "$private/job.json"
xenteck bash-job --workspace "$project" recipe-run "$private/job.json" \
  --approve "$REVIEWED_RECIPE_RUN_SHA256" --stream --receipt "$private/completed.json"
xenteck bash-job --workspace "$project" receipt-show "$private/completed.json" \
  --expect "$REPORTED_RECEIPT_SHA256"
```

Use the preview's `recipe_run_sha256`, not the standalone Bash run pin.
Preview and run independently recapture current selected bytes. Editing
a selected file changes the next review pin; replacing the workspace
requires creating a new descriptor. The saved descriptor never carries
approved source bytes, an approval, or an ambient shell command.

To check the same recipe in the terminal cockpit, retain the
`recipe_sha256` printed by **recipe-create** and opt in:

```sh
xenteck tui --workspace "$project" --db "$private/ledger.sqlite" \
  --bash-recipe "$private/job.json" "$RECIPE_SHA256"
```

Open **Bash recipe** (or **F2**, `/bash-recipe`) and choose **Preview**.
The terminal verifies the saved recipe before reading selected workspace
files. It shows relative file paths, byte counts and hashes, the runner
image, timeout, and the freshly derived `recipe_run_sha256`, never file
contents. Changing an input changes the preview pin; replacing the recipe
requires an explicit new selection. There is no run or approve button.
Leaving the view, moving focus away or refreshing clears the report.

A receipt is optional, private and never overwritten. A completed
nonzero process can have a receipt; a timeout cannot. The record contains
the observed exit, reviewed digests, image ID and the final decoded
output's SHA-256 and byte length, not output text. An offline reopen
requires its exact independently retained receipt digest and original
workspace binding. This is recorded local evidence, not a signature,
live Docker observation, or replay authority. If the run result says
`unconfirmed_after_exit`, the process completed and cleanup was observed,
but saving its receipt was not confirmed. Inspect the chosen directory
before retrying instead of automatically running the script again.

### Reopen a captured Bash stream

A saved Bash recipe's receipt has no output text. If you intentionally
capture `recipe-run --stream` yourself, the private JSONL can be checked
against that receipt and read in bounded pages later. Keep both files in
operator-private storage outside the workspace. Captured output can contain
sensitive text. Do not commit, upload or print it into shared logs.

```bash
# From an already reviewed recipe plan. No overwrite; only save when you need it.
(umask 077; set -C
 xenteck bash-job --workspace "$project" recipe-run "$private/job.json" \
   --approve "$recipe_run_sha" --receipt "$private/completed.json" --stream \
   > "$private/captured.jsonl")
# Use the exact receipt_sha256 from the terminal JSONL result.
xenteck bash-job --workspace "$project" transcript-check \
  "$private/completed.json" "$private/captured.jsonl" --expect-receipt "$receipt_sha"
# Use the transcript_sha256 from transcript-check.
xenteck bash-job --workspace "$project" transcript-page \
  "$private/completed.json" "$private/captured.jsonl" --expect-receipt "$receipt_sha" \
  --expect-transcript "$transcript_sha" --offset 0 --limit 512
```

Check prints metadata only. Each page independently revalidates both exact
files, including the final result, exit code and decoded output hash and
length. Pass `next_offset` for the next page; offsets count Unicode code
points. A nonzero but completed job can be read; a timeout, cut-off
stream, missing receipt or changed bytes cannot. Pages are escaped JSON,
not raw terminal playback. Neither command calls Docker, attaches to a
running job or can rerun the job. Matching bytes do not independently prove
which invocation or writer produced a capture.

### Run one reviewed PowerShell Core script

`powershell-job` runs one trusted disposable `.ps1` and up to eight
explicit `.txt`, `.json`, `.csv` or `.xml` inputs, without mounting the
project itself. Put these files in an isolated disposable project with
no private credentials. First check the reported paths, file digests,
fixed invocation, and isolation contract:

```sh
xenteck powershell-job --workspace "$project" preview \
  --script report.ps1 --input input.csv --timeout 25

# After reviewing the preview and script itself, use its exact run_sha256.
xenteck powershell-job --workspace "$project" run \
  --script report.ps1 --input input.csv --timeout 25 --approve "$reviewed_run_sha"
```

The preview is offline and does not read a daemon or print file contents.
The run recaptures the same selection and refuses stale bytes or a changed
selection (exit 3) before Docker. The local daemon must already have the
[exact Linux PowerShell fixture image](../README.md#qualify-the-bundled-powershell-core-fixture).
There is no automatic pull, profile, interactive input, or host fallback.
The disposable container runs PowerShell Core 7.6.10 as UID 65534 with
networking disabled, a read-only image and selected input mount, an
ephemeral writable `/tmp`, a 2–60 second deadline, and bounded output.
The program reads its inputs relative to `$PSScriptRoot` or
`/reviewed`; its current directory is `/tmp`.

The command returns one escaped JSON result after a distinct recorded
exit and verified container removal. A completed nonzero exit is preserved
in JSON, with CLI status 1. Invalid, unavailable, or timed-out work returns
CLI status 2 without a completion result. Output is not saved by default
and should be treated as untrusted data. This is not source validation,
Windows integration, a model tool, or an interactive shell.

## Qualify an offline npm lock

```sh
xenteck npm-rehearsal --check-fixture
xenteck npm-rehearsal
```

The first command checks the committed fixture byte pins offline without
contacting Docker or running npm. The second requires the preloaded pinned
Linux amd64 Node image used by the reviewed Node tests. It runs real
`npm ci --offline --ignore-scripts` in three separate networkless,
non-root, read-only containers with bounded disposable scratch. The
synthetic root declares one local package, and the version-3 lock binds
both that package and its transitive dependency to local tarballs using
SHA-512 integrity. The worker distinguishes the absent archive, a valid
but differently hashed archive, and successful import of both exact
versions. Benign failing postinstall hooks prove scripts did not run in
the complete case. Only fixed status markers are returned, and each
container's removal is verified. No project files, registry, config,
generic installer or host fallback are accepted.

## Review a local npm lock without installing

```sh
xenteck npm-lock-review --workspace "$project"
xenteck npm-lock-review --workspace "$project" --archives "$private_archives" \
  --expect-manifest "$MANIFEST_SHA256" --expect-lock "$LOCK_SHA256"
```

The first command prints the exact metadata digests and a dependency
summary, labeled **declarations only**. The second checks both metadata
pins before opening any archive from the separately selected private
folder. It verifies canonical SHA-512 integrity, plus the actual package
name, version, dependency declarations and script-free bounded source
shape inside each archive. It reports digests and sizes, not source text
or private locations. Replace neither a stale lock nor an archive
automatically.

Supported inputs are a minimal `package.json` (name, version and
dependencies), a matching v3 lock with at most eight flat unscoped package
entries, exact transitive versions, and canonical `file:archives/NAME.tgz`
or `file:archives/NAME-VERSION.tgz` references. The selected private folder
provides those basenames; no path from metadata is followed. Registry,
nested, cyclic, optional, script-enabled, or otherwise unsupported inputs
are refused. This is a read-only subset, not a general npm lock validator,
security certification, install plan, package manager, or authorization.
