# Local Compose fixture

The Compose package builds the operator console and runtime from locked npm/Python packages. The default development image uses a simulated provider and persistent SQLite so it needs no model weights, GPU, hosted inference or database setup. PostgreSQL remains separately supported for operators who configure it; this Compose fixture does not install a PostgreSQL server.

On a local Linux host (or a configured Docker-backed WSL2 environment), put a dedicated token file in a private host directory that the container cannot browse. Keep the directory mode 0700, and make the single token file readable by UID 10001 inside the explicitly mounted file (mode 0444 inside a private parent is a portable test fixture).

```bash
private="$(mktemp -d)"
export XENTECK_TOKEN_FILE="$private/operator-token"
python -c 'import secrets; print(secrets.token_urlsafe(48))' > "$XENTECK_TOKEN_FILE"
chmod 0444 "$XENTECK_TOKEN_FILE"
docker compose -f infra/compose/compose.yaml up -d --build --wait
```

The console is local at `http://127.0.0.1:8765/console/`. Supply the token in the console; do not put it in the URL, environment committed to Git, or a chat. The runtime container runs as UID 10001 with a read-only root, no added capabilities and only an internal network. A separate non-root, fixed-upstream Nginx gateway publishes the host loopback-only port and never receives the token file mount. Three named volumes preserve the task database, standalone workspaces and isolated workflow workspaces across recreation. Keep the volumes together for backup and restore. Do not run `docker compose down -v` against data you want to keep.

The CI smoke fixture uses a disposable project and tests boot, auth, console serving and an approval-paused simulated task completing after a container is recreated. A fresh workspace volume is seeded with a harmless fixture input; existing volumes are not reset. Test off-host backups, optional PostgreSQL deployment, private remote access/TLS and disaster recovery separately before a release.

## Verify the Compose image pins

The Dockerfile pins the Node and Python base image indexes, and the
gateway pins Nginx. [The lock](../infra/compose/image-lock.json) records
each reviewed Docker Official Image index, its Linux amd64 and arm64
manifest and config digests, and the ordered root filesystem layer hashes.
Docker [uses digests to address immutable image content](https://docs.docker.com/learn/content/prove-where-your-image-came-from/).

Check the declarations without Docker or network access:

```sh
python scripts/compose_image_pins.py --platform linux/amd64
```

The smoke drill also pulls the three pinned images against the local
Docker daemon and checks the actual selected platform and ordered layers.
It verifies the gateway matches the pinned release and that the exact
locally built runtime and gateway image IDs survive recreation and control
state recovery. Replacing a pin requires updating its lock record and the
deployment declaration together, then repeating the smoke run. Hosted
tests exercise amd64 unless recorded otherwise. These checks identify
content; they do not establish a signature, vulnerability-free build,
independent arm64 acceptance or production deployment approval.

## Rehearse checkpoint recovery into a fresh Compose state volume

On a dedicated test host with a trusted local Docker and Compose, run from
this checkout:

```sh
bash scripts/compose_smoke.sh
```

The smoke run creates a randomly named, disposable Compose project on
loopback port 18876 and reserves a separate fresh recovery volume. It
pauses a generated task, captures a SQLite online backup, and adds a
later marker only to the original ledger. The offline loader refuses a
damaged copy, then stages the exact SHA-256-pinned backup while the source
service is stopped. The restored service runs against the **same workspace
and workflow volumes**; the recovery changes only the control-state volume.
See [Docker's named-volume behavior](https://docs.docker.com/engine/storage/volumes/).

The loopback client checks the exact pending card, proves the late marker
is absent from the restored ledger, and approves and resumes the generated
edit once. It verifies the result bytes and consumed approval, then reopens
the original ledger without resuming it. The source still shows the
pending card and late marker. The drill checks removal of all four fixture
volumes. It accepts no production backup, prints no backup bytes or token,
and is not a procedure for copying a workspace, recovering an entire
host, or reinstating a production approval. Do not run it against a daemon
that handles live deployment state.

## Check a disposable rehearsal host before running the browser

From a trusted XenTeck checkout, in Linux or inside WSL2, run:

```sh
scratch="$(mktemp -d)"
uv run --offline --locked --no-sync --all-extras xenteck host-preflight --scratch "$scratch"
rmdir "$scratch"
```

Use an already synced locked Python environment. The report checks Python/API availability, Node and uv, fixture files, a private scratch location, installed Playwright versions, built console assets, the exact Chromium shell for this checkout, and availability of the two loopback fixture ports. It exits nonzero and names each blocker. It invokes Playwright's [read-only install dry run](https://playwright.dev/docs/test-cli#install-browsers) to identify the exact shell, not to install or start it. Temporary port binds are released immediately; it does not listen, connect, start services, look for credential values, or print local paths.

If the report is clear, follow the [two-file browser commands](OPERATOR_CONSOLE.md#rehearse-the-two-file-approval-path). If using a custom scratch location for the actual browser run, set `TMPDIR` to that private directory for the test processes. A clear report means ready to attempt the local rehearsal, not that browser libraries, private TLS/routing, or physical devices have been validated. Keep Android/Windows and off-network checks separate; do not expose the test fixture beyond loopback.

## Inspect and stage a private SQLite checkpoint

Start with trusted output from `xenteck ... backup`, not a raw copy of
a running database or a download. Keep the backup (0600) and both
operator-owned directories (0700) outside the original workspace. The
input must be a single SQLite file at most 16 MiB, with no WAL, SHM,
or journal beside it. Keep a separate private staging directory.

```sh
xenteck sqlite-checkpoint inspect /private/backups/checkpoint.db \
  --workspace /projects/my-project

xenteck sqlite-checkpoint stage /private/backups/checkpoint.db \
  --workspace /projects/my-project --expect SHA_FROM_INSPECTION \
  --destination /private/rehearsal/candidate.db
```

Inspection verifies a disposable captured copy via SQLite's
[read-only immutable URI](https://sqlite.org/uri.html#uriimmutable)
and checks database and foreign-key integrity. It prints a fingerprint
and saved task/job counts only for the original workspace. A saved
running row does not mean a worker is still alive.

Staging requires an exact fingerprint and at least one row bound to the
selected workspace. It copies the full database byte for byte to a new
0600 file, including any other workspaces it records, so keep it
private. It never overwrites a database or adopts its sidecars. This is
not a restore into a running service. It does not select a new active
database, rebind tasks, grant approval, start workers, or establish that
an uncertain action is safe to retry. If staging reports a failure,
check the destination before trying again.

## Compare two exact recovery points for one task

Inspect each trusted offline backup separately and retain its exact SHA-256.
Compare a known reference with a candidate before choosing which recovery
point to stage. Use a previously recorded task ID and the original workspace
directory:

```sh
xenteck sqlite-checkpoint compare-task /private/backups/reference.db /private/backups/candidate.db \
  --workspace /projects/my-project --task EXACT_TASK_ID \
  --reference-sha256 REFERENCE_HASH --candidate-sha256 CANDIDATE_HASH
```

The report says whether the task is saved in both, only one, or neither.
For a task saved in both, it distinguishes identical, strictly extended,
strictly shorter and divergent event histories. It also reports whether
the saved task, approval and job records separately match. For example,
identical events with different job records are not interchangeable recovery
evidence. A shorter or divergent candidate warrants checking which backup
you selected. Missing and cross-workspace tasks are not distinguishable.

The command returns only digests, presence, a history relationship and
equality flags, not event text, task IDs, prompts, actors, operations, paths
or leases. An exit code of 0 means the comparison ran, not that the two
records match. Compare only trusted protected backups. Equal task evidence
does not compare files, workspace state, memory, other tasks or the entire
database, prove which backup was taken later, establish whether a side
effect occurred, or grant permission to approve or resume anything.

## Rehearse local database restore at a pending review

From the repository root with the locked API/test extras already synced:

```sh
uv run --offline --locked --no-sync --all-extras python -m scripts.restart_rehearsal
```

The drill generates a disposable pricing workspace and a private SQLite ledger, pauses at an exact review, and stops the original service. It transfers the exact snapshot through a separate private temporary directory; the trusted size and SHA-256 pin stay with the fixture process, not with the transferred bytes. A damaged copy and a valid but older snapshot both fail before a destination database is published. No snapshot bytes enter the JSON report.

Two independently launched loopback services reopen copies of the valid snapshot against a second pricing workspace and a byte-identical replacement directory at the original path. Neither can find, approve or resume the pending task. Two more services reopen the restored ledger with the original workspace identity and finish the exercise with two exact approvals, two edits and one completion. The original ledger and unrelated workspace files stay unchanged. CI uploads only the bounded report under `fixture-review-restart`. This is a synthetic qualification, not an operator command for importing backups, encrypting them, relocating a workspace or migrating its approvals.

The drill does not move or recreate the workspace directory; its identity is part of authorization. A copied workspace is verified to receive no access to the original pending task. A complete host/volume restore, migration across machines, reopening on actual Android/Windows, and private remote access are separate gates. This script never accepts user project files or a production database.

## Inspect a disposable Compose project

On a trusted local Linux or WSL2 host, launch the above disposable fixture
with an explicit project such as `-p xenteck-fixture-demo`. Use the same
name when inspecting it:

```sh
uv run --offline --locked --no-sync xenteck compose-status \
  --project xenteck-fixture-demo --docker /usr/bin/docker --socket /var/run/docker.sock
```

Use the absolute path to your trusted local Docker binary and its Unix socket.
The observer lists only the two known services in that exact named project
with this fixture's deployment label. It can distinguish absence, duplicates,
starting, unhealthy, and unknown state from healthy. Exit 0 means Docker
reported a healthy runtime and a running gateway. A gateway marked
`running_no_probe` has no Docker health check; run the existing console or
HTTP rehearsal separately to establish reachability. Incomplete results or
other states return exit 2. An older unlabeled deployment is not discovered.

The default command does not launch or change services, inspect other projects,
collect logs, read credentials or prove network readiness. Observations are
point-in-time metadata from the operator's trusted local daemon, not a
production attestation.


## Check the exact gateway without a token

For the same trusted disposable Compose project, supply its expected host
port explicitly:

```sh
uv run --offline --locked --no-sync xenteck compose-status \
  --project xenteck-fixture-demo --docker /usr/bin/docker --socket /var/run/docker.sock \
  --probe-port 8765
```

The observer first checks the exact project labels, healthy runtime and running
gateway, and requires one published `127.0.0.1:PORT` binding for gateway port
8080. Only then does it send one anonymous GET to the fixed `/health` path, and
recognizes `401` with the expected Bearer challenge and no-store header. It
then checks both service identities, lifetimes and the port binding again.
The command sends no token, follows no redirect, reads no body or log, and
does not change the app's authentication. It exits 0 only for
`auth_boundary_observed`; Docker-healthy but unreachable and wrong responses
remain distinct. An unexpectedly changed service or daemon invalidates the
observation.

This is a point-in-time transport and authentication-boundary observation plus
separate Docker health evidence. It does not authenticate the endpoint, prove
the authenticated route works, or qualify production deployment.

## Verify the base installation without starting services

Run the [first-run command](../README.md#try-it-locally-linux-or-windows-wsl2)
with an absolute trusted, private scratch parent. The command opens a random
private child there and removes it after either a normal result or a detected
failure. It creates no persistent operator state or credentials. Install the
base dependencies first; the command itself needs neither a connection nor
a local Git, Docker or browser service.

The allow control reviews two exact simulated patches and verifies the actual
two-file result, the untouched baseline files and one completion. The deny
control restores a separate pending review, refuses the proposed write, and
verifies the unchanged files. Its task can finish without permission to apply
anything; the observed absence of a write, not the completion status, is the
denial evidence. Both controls preserve their pending source ledgers and check
that running an already finished task does not replay a write. This is an
in-process SQLite restore check, not the separate three-service-process API
rehearsal or physical device acceptance.

## Qualify the exact offline wheel

Run this from the trusted checkout on Linux/WSL2 with Python 3.12+
and the pinned uv used by CI. Put the official
[setuptools 84.2.1 wheel](https://pypi.org/project/setuptools/84.2.1/#files),
[wheel 0.48.0 wheel](https://pypi.org/project/wheel/0.48.0/#files), and
[packaging 26.0 wheel](https://pypi.org/project/packaging/26.0/#files)
in an existing local directory. The rehearsal verifies the exact filenames
and SHA-256 digests before giving those files to the build frontend.

```sh
python -m scripts.wheel_rehearsal --build-wheels /private/build-wheels
```

Starting with an empty cache and no registry access, the rehearsal builds
two separate copies of the same source. It compares the wheel bytes,
independently verifies the [wheel RECORD](https://packaging.python.org/en/latest/specifications/binary-distribution-format/),
and checks that all packaged source and data match the input. The wrong
wheel digest must fail with nothing installed. With the exact digest, a
fresh environment must contain only XenTeck, and the installed command
must pass the real first-run fixture from an unrelated directory.
The same installed entry point then starts a separate disposable task.
It backs up the pending review and opens it in a new CLI process.
A second workspace cannot see, approve or resume the task. A mismatched
operation is refused; an exact approval does not write the file until
resume. The rehearsal checks the actual file bytes, confirms a duplicate
approval is refused and a completed resume does not replay, and verifies
that the original ledger still shows the pending review. No real state is
restored or migrated.

Only an evidence report is printed; the wheels and environment are
temporary. Reproducibility is checked on the current machine and Python
version, not asserted across machines. No package, release or model is
published, and no actual project or production service is opened.

## Rehearse SSH locally before considering a remote host

From a trusted Linux checkout with the system OpenSSH client:

```sh
uv run --locked --extra test-ssh xenteck ssh-rehearsal
```

The optional fixture starts a temporary **IPv4 loopback-only** AsyncSSH
listener, generates synthetic Ed25519 host/client keys, and runs the system
OpenSSH client without ambient SSH config, agent identities, or an external
target. It allows only a fixed inert status response, with no shell or
forwarding. Its negative cases exercise a mismatched pinned host key, the
wrong client key, another request, an interactive shell request and forwarding.
The fixture verifies listener closure, discards its private key directory,
and prints only outcome flags.

AsyncSSH 2.24.2 is an optional test dependency (EPL-2.0 or GPL-2.0-or-later,
per its distribution metadata); base runtime dependencies are unchanged.
Its import can emit a DSA deprecation warning from Cryptography even though
this fixture generates and selects Ed25519 keys only. See the
[AsyncSSH server documentation](https://asyncssh.readthedocs.io/en/stable/#server-examples)
for the test peer's API. No system SSH configuration or daemon is changed.
This validates a local SSH contract, not production human authentication,
a vault, a remote shell or any DigitalOcean deployment.

## Inspect a named simulated Vercel deployment

The [local Vercel fixture](CONNECTORS.md#observe-one-simulated-vercel-deployment)
runs the named enrollment-to-observation flow on a private loopback
socket with a pinned synthetic team, project and deployment. It reports
only a bounded status projection. It does not inspect any live deployment,
prove application health or act on a cloud account.

## Check local CLI, terminal or API startup prerequisites

From the locked XenTeck environment on Linux or WSL2, select an existing
workspace and a separate existing private state directory:

```sh
xenteck doctor --workspace /home/operator/project \
  --db /home/operator/private-state/runtime.sqlite --surface terminal
```

Use `--surface cli` (the default), `terminal`, or `api` to check
the relevant installed Python distributions. The workspace may instead
be selected with `--workspace-profile ABS_FILE`. The summary identifies
whether the named file is absent or has a SQLite header, checks state and
sidecar ownership and permission metadata, and rejects unsafe links or
a changed selection. The chosen state directory must be mode 0700 and
outside the workspace; existing SQLite files and data sidecars must
be owner-private regular files with one hard link. The doctor doesn't
read contents from sidecars or lock directories.

Exit 0 means the checks passed and you can try startup; exit 2 reports
what to fix. It does not validate the SQLite schema, start an app,
import the optional surface packages, scan workspaces, inspect
credentials, perform network checks, or write state. If you're testing
the full browser rehearsal, use the separate `host-preflight` command.
Do not delete SQLite sidecars to make the doctor pass.
