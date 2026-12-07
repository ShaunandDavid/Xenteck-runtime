# Inspect a trusted Git checkout

From the installed Linux/WSL operator environment, explicitly select a local checkout:

```bash
uv run --locked python -m xenteck.repository --workspace /path/to/checkout tracked
uv run --locked python -m xenteck.repository --workspace /path/to/checkout history
uv run --locked python -m xenteck.repository --workspace /path/to/checkout branches
uv run --locked python -m xenteck.repository --workspace /path/to/checkout conflicts
uv run --locked python -m xenteck.repository --workspace /path/to/checkout inspect src/example.py
```

- `tracked` lists indexed paths, excluding protected names such as `.env`, with a 64-path display limit.
- `history` shows the last eight commit IDs and timestamps without reading messages or identities into results.
- `branches` lists exact commit IDs for up to 64 local branch tips, including packed refs, and reports whether HEAD is attached or detached. Detached HEAD reports its own commit, even with no local branches. Unborn HEAD, symbolic branch aliases, malformed data and oversized listings fail without partial output. This operator-only view does not display remote-tracking refs, tags, reflogs or commit messages.
- `inspect` compares one tracked UTF-8 file across HEAD, index, and the live working copy. It distinguishes staged changes and unstaged content changes. Diffs are bounded previews; an executable-bit-only change is not an unstaged content change. No whole-worktree status or untracked file scan.
- `conflicts` lists unresolved index paths with their available stage numbers (1 base, 2 ours, 3 theirs), modes and object IDs. A missing stage is valid. This is an operator-only metadata view. It never opens file contents, runs status, or writes anything. Protected or non-UTF-8 paths are counted but not shown. `no_unmerged_entries` is not proof that the worktree is clean or no merge is in progress. More than 64 conflicted paths or 64 KiB of Git listing output fails without a partial result.

Use a dedicated ordinary checkout you control, with a committed HEAD, regular local Git metadata, and no concurrent checkout writers. Do not point it at an untrusted repository, a bare/shared/linked worktree, or a partial clone. Git uses a fixed, inspected read-only command set, a minimal environment, no optional locks, no pager, no credential helpers, and no Git transports. Repository-local config outside a small allowlist is refused. Unexpected objects, non-UTF-8 content and oversized results fail closed.

The CLI has an optional agent read scope. Pass `--git-read` before `start` to load the three read-only Git views for a new explicitly bound task. The launch flag is also required when resuming that task or running a queued job. Adding the flag at resume does not grant a previously unscoped task new rights. The API/Compose deployment does not enable Git. An already configured local model is optional and not necessary for the standalone Git viewer.

The read scope does not expose Git credentials, commit, switch branches, modify the index, push, or apply a patch. Use the separate workspace approval path for reversible edits. Repository data and output may include sensitive source, including staged or previously committed content; grant read scope only in a trusted project and do not publish a diff without review.

## Compare two local branch tips

Run `branches` first and copy the full commit ID for each local branch. Then
pass the two names and both pins:

```bash
uv run --locked python -m xenteck.repository --workspace /path/to/checkout \
  compare-branches main review/pricing --left-tip "$LEFT_OID" --right-tip "$RIGHT_OID"
```

The result includes the exact pinned tips and the commit count unique to
each side. The relation is `same_tip`, `left_ancestor`, `right_ancestor`,
or `neither_is_ancestor`. The last result includes unrelated histories;
it does not prove that a merge will work. Counts are about commit ancestry,
not patch equivalence or uncommitted files.

The operator-only comparison uses the same bounded local branch inventory
and checks both pins before and after the walk. It refuses shallow checkouts,
stale pins, and results above 512 unique commits combined rather than
returning partial counts. It never fetches, switches branches, or writes.

## Preview changed paths between pinned tips

Use the same two branch names and full pins with `changed-paths`:

```bash
uv run --locked python -m xenteck.repository --workspace /path/to/checkout \
  changed-paths main review/pricing --left-tip "$LEFT_OID" --right-tip "$RIGHT_OID"
```

This compares the two committed trees directly, not changes since a merge
base or changes in your working copy. It lists added, deleted, modified and
type-changed paths from left to right. A mode-only edit is modified. No rename
detection runs, so a rename appears as a deletion and an addition.

Protected and unrepresentable paths are counted but not shown. The command
checks both pins before and after reading, and refuses more than 128 path
records (including omissions), Git diagnostics, or over 64 KiB of output
without showing a partial list. It does not read out file contents or change
the checkout. An empty visible list with omissions is not an unchanged tree. The [opt-in terminal Repository tab](TERMINAL.md#review-local-git-paths) uses the same reader.

## Preview one committed text file

Choose one repository-relative path after listing its metadata. Use the same
two local branch names and their full pins:

```bash
uv run --locked python -m xenteck.repository --workspace /path/to/checkout \
  branch-file main review/pricing --left-tip "$LEFT_OID" --right-tip "$RIGHT_OID" -- src/prices.py
```

The JSON result distinguishes added, deleted, modified, mode-only and unchanged
files. It previews only committed text on the two selected tips, not staged
or unstaged bytes. A missing path on just one side can be an addition or
deletion; directories, links, protected paths and unsupported text are refused.
Only ordinary UTF-8 text with LF lines, up to 32 KiB and 800 lines per side, is
accepted. Preview rows are capped at 12 KiB of UTF-8 text before JSON escaping;
`truncated` marks a partial preview. It is private review output, never an
applyable patch or an instruction, and does not extend agent Git tools.

## Trace one file on a pinned branch

Use `branches` to find the current full commit ID for a local branch.
Then ask for at most 16 committed changes to exactly one literal path:

```sh
uv run --offline --locked python -m xenteck.repository --workspace /projects/my-project \
  path-history main --tip "$TIP_OID" --limit 8 -- src/prices.py
```

This lists commit IDs, commit times and path change statuses along the
selected branch's [first-parent history](https://git-scm.com/docs/git-log#_history_simplification).
A merge can appear when it brought a change to that branch. Individual
side-branch commits are not listed. Following renames is
deliberately disabled, so the old spelling reports a deletion and the
new spelling an addition. A path can be absent at the tip but still
have history. The result says when the requested limit omitted rows.

The standalone command rechecks the branch pin and checkout identity,
refuses shallow clones, and returns no patch, file text, author or
commit message. It does not consult the working copy or switch branches.

## Separate staged and unstaged edits

Copy the full local HEAD commit from `branches` and select one tracked path:

```sh
python -m xenteck.repository --workspace /absolute/checkout \
  worktree-file --head HEAD_COMMIT -- src/example.py
```

The JSON shows two separate, bounded previews: HEAD to the Git index
(staged), and index to the exact bytes on disk (unstaged). It reports the
base commit, actual index blob, on-disk digest and executable bits, and
distinguishes a staged empty file from an intent-to-add placeholder.
Raw CRLF and missing final newlines are retained in the comparisons;
there is no line-ending conversion, filter or text-conversion driver.
A clipped preview is not an applicable patch.

This is an explicit, read-only comparison for one ordinary trusted local
checkout. It refuses stale HEAD, detected index or worktree drift,
unmerged entries, protected paths, unsafe file types and unsupported
text. It never stages, writes, commits, executes source or adds agent
tool authority. Still do not run it concurrently with checkout writers.

## Work on a separate task copy

Use an exact commit ID from the source checkout's current HEAD and list the selected files:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example prepare --commit COMMIT_ID src/example.py
```

The destination must not exist, must be outside the source, and must have an existing trusted parent. This copies only selected regular UTF-8 blobs, not the current working copy, Git metadata, executable bits, hooks, or filters. Run the existing task CLI with the returned `workspace` subdirectory and a database **outside** it. A task bound to the copy cannot resume against the source through the task engine. The manifest is outside the model's workspace.

After editing and testing, review the changes without changing the source:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example propose
```

The proposal reports the base commit, before/after hashes, bounded diffs, and a reproducible proposal hash. It refuses changed source HEAD, staged or unstaged content changes to selected source files, altered manifest identities, new or missing task files, and symlinks. Do not run simultaneous external writers during prepare or review. The fingerprint is review evidence, not a credential or permission to act without the operator. This is a content snapshot, not a registered Git worktree.

For a proposal that changes exactly one file, the operator can inspect the complete candidate (the printed preview may be truncated) and explicitly approve its fingerprint:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example apply --approve PROPOSAL_SHA256 src/example.py
```

This writes only the source working copy, with an atomic old-content check. It does not stage, commit, merge, or push. Multiple-file apply, native Git worktrees, and Git mutation remain unavailable through this path. Do not run parallel Git or OS writers during reconciliation.

## Prepare a committed baseline from a dirty checkout

Use the exact current full HEAD commit you intend to test. Select only the
committed text files needed, including the tests:

```sh
python -m xenteck.repository --workspace /absolute/project snapshot-files \
  --head FULL_HEAD_OID -- src/calc.py tests/test_calc.py

python -m xenteck.repository --workspace /absolute/project snapshot-files \
  --head FULL_HEAD_OID --expect REVIEW_SHA256 --output /private/candidates/baseline \
  -- src/calc.py tests/test_calc.py
```

The first command reports exact object IDs, hashes, sizes and modes without
printing source. The second repeats that review, then atomically stages
the raw committed bytes in a new `workspace/` with a separate
`snapshot.json` receipt. The destination parent must be owned and mode
0700, outside the original checkout. Snapshot files are mode 0600 even if
the original is marked executable. No Git configuration, object database,
unselected file, staged edit or unstaged edit is copied. A changed HEAD,
copied checkout, existing destination, protected name or nonregular
Git entry is refused. Up to 16 files, 32 KiB and 800 lines each, and 256 KiB
total are supported. Use Linux or WSL2 on a filesystem that supports an
atomic no-overwrite rename.

This is useful when a failing dirty checkout needs to be compared against
a known committed baseline. It does not register a worktree or launch
tests. Point [the existing isolated runner](SANDBOX.md#run-actual-python-unit-tests)
at `/private/candidates/baseline/workspace`. Approve the runner's own
fresh snapshot separately; the Git materialization fingerprint does not
authorize execution.

## Create a disposable Git workspace

For a trusted ordinary local checkout on Linux, review an exact committed
file selection, then build a **new standalone Git repository** from it. Use
the full current commit ID and repeat the same file selection in both
commands. The output parent must already be operator-owned and mode 0700.

```bash
python -m xenteck.repository --workspace /absolute/project snapshot-files \
  --with-git --head COMMIT_ID -- src/example.py tests/test_example.py
python -m xenteck.repository --workspace /absolute/project snapshot-files \
  --with-git --head COMMIT_ID --output /absolute/private-parent/experiment \
  --expect REVIEW_SHA256 -- src/example.py tests/test_example.py
git -C /absolute/private-parent/experiment/workspace status
```

Read the exact SHA-256 from the preview's `review_sha256` field. The new
`xenteck-review` branch starts at a single parentless commit; its ID and
tree are returned separately from the original source commit. Selected files
start as nonexecutable data, even if the source marked them executable.
The manifest stays beside the repository, not in it. This uses Git's
[documented index staging format](https://git-scm.com/docs/git-update-index)
to seed the selected blob objects without a checkout or filters.

Make ordinary local edits or commits inside the disposable workspace.
There is no source history, linked worktree, remote, hook, alternates,
or authority to apply anything back to the source. Plain text-only
snapshot pins cannot be used for a Git workspace, or vice versa.

## Share a multi-file review without touching the source

Export the selected changes as a single content-addressed review artifact:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/checkout \
  --destination /path/to/private-tasks/example bundle /path/to/private-reviews/candidate.json
```

Use a new filename in an existing operator-controlled directory outside both the source and task copy. Export returns a SHA-256 fingerprint and changed paths. The private JSON includes the source commit, hashes for **all** selected base files, and exact candidate text, before/after hashes, and full diffs for changed files. It accepts up to 64 already tracked, regular UTF-8 paths, 64 KiB per file, and 1 MiB each across baseline and candidate files. It does not include file creations, deletions, renames or mode changes. Large line counts produce a full replacement hunk instead of a clipped diff.

Transfer the artifact privately and communicate its expected fingerprint through an independently trusted channel. A reviewer can verify it in their own clean checkout at the same commit without the original task copy:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/reviewer-checkout \
  verify-bundle /path/to/private-reviews/candidate.json --expect BUNDLE_SHA256
```

Verification reconstructs the full report against that checkout's HEAD, index and selected working files. It returns JSON for review and refuses a stale checkout, altered fingerprint, or inconsistent report. The artifact can contain private source. A fingerprint is not a signature, author identity, or permission to apply. These are review diffs, not executable Git patches. Export and verification do not write the source or index. The existing explicitly approved single-file apply is unchanged; there is no multi-file apply to the original checkout. Do not run concurrent checkout or task writers during verification.

## Rebuild the approved candidate in a separate folder

After reviewing the bundle and verifying it against a trusted checkout, use the same exact fingerprint as the operator approval:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/reviewer-checkout \
  --destination /path/to/private-candidates/approved materialize \
  /path/to/private-reviews/candidate.json --approve BUNDLE_SHA256
```

The command is read-only toward Git and the original working copy. It publishes a new `workspace/` containing only the selected files: exact candidate bytes for changed files and exact baseline bytes for unchanged files. `candidate.json` sits outside that workspace and records the commit, review fingerprint, changed and unchanged paths, and every resulting file hash. It does not copy Git metadata, credentials, unselected content, or executable bits. It's a testable snapshot, not a new Git branch or worktree.

Use its `workspace` with the [isolated Python test runner](SANDBOX.md). Include its selected test files and source files in the runner's snapshot; approve that fresh snapshot separately. The materialization itself does not run code.

Choose a new destination in an existing private operator directory. A running command stages the files privately, then publishes the `workspace/` in one rename; no existing destination is reused. A handled failure removes the incomplete directory. If the process or host stops uncleanly before publication, discard the unused directory manually or retry with another new path. Do not use an output without a completed `workspace/` and `candidate.json`, or claim crash-durable writes from the rename alone.

## Transfer selected review history as a private Git bundle

Use an already reviewed canonical JSON artifact and its exact SHA-256, with
the same trusted original checkout still at its reviewed state. Choose a new
absolute `.bundle` path in an existing operator-owned mode 0700 directory,
outside the original checkout and any agent workspace:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/reviewer-checkout \
  --destination /path/to/private-reviews/selected.bundle export-git-bundle \
  /path/to/private-reviews/approved.json --expect REVIEW_SHA256
```

The command produces a mode 0600, self-contained bundle with one ref,
`refs/heads/review-snapshot`, and two synthetic commits: the selected baseline
followed by its reviewed replacement. Unchanged selected files appear in
both versions; unselected files, original history, original refs and Git
configuration are not copied. Git reopens the bundle in a separate empty
store; the command checks every packed object belongs to the snapshot
history and verifies both file trees and exact selected bytes before
publishing. It refuses stale reviews, unportable paths, Git control files
and existing output. It does not run hooks, check out files, or use remotes.

To inspect, verify the output's reported SHA-256 separately and fetch only
the snapshot ref into a fresh private Git repository. Its two-commit diff
is a review handoff, **not** a branch to merge, a ready-to-apply patch, a
signature, or permission to execute the source. Export does not read
unselected content or alter the original checkout, index or refs.
Normal failure removes temporary stores; interrupted processes may leave
them in the private parent for operator inspection and cleanup.

## Rehearse a real Git review against a disposable remote

```bash
uv run --locked xenteck git-rehearsal
uv run --locked xenteck git-rehearsal --json
```

The command builds the existing two-file pricing fixture and independently verifies its exact approved review bundle against a fresh clone. It initializes a local bare remote, clones two independent checkouts, creates a linked worktree, commits and pushes only the reviewed files, and verifies the remote tree and a peer's fetched checkout. The peer pushes an additional change and the reviewer pulls it with `--ff-only`. Both a divergent push and a divergent pull must then fail while the baseline, accepted remote tip, and unshared peer edit remain unchanged.

All repositories, working copies and fixture state are newly generated under a temporary directory. The tool takes no workspace or remote argument. It does not invoke project code, use credentials, access GitHub, or grant Git mutation to agents. The JSON output contains only synthetic evidence. The CI test job exports it as `fixture-git-rehearsal`.

## Rehearse a Git conflict

From this trusted runtime checkout, run:

```sh
uv run --locked --all-extras python -m scripts.git_conflict_rehearsal
```

The command accepts no repo, ref, or remote arguments. It creates a single synthetic
text conflict in a linked worktree. It inspects the base, ours, and theirs directly
from the unmerged index, aborts to the exact prior bytes and tip, then replays the
same conflict and resolves only the digest-bound file. Git independently checks the
resolved tree, both parents, all fixture refs, and unchanged baseline checkout. A
dirty start and a stale preview are refused without modifying the witness state. The
JSON report contains only fixture hashes and observations. It is not an operator
merge tool and cannot authorize or verify a live PR.

## Rehearse an exact move and reversal

```bash
uv run --locked --all-extras python -m scripts.git_move_rehearsal
```

This creates a disposable repository and linked worktree. It reviews a fixed move against the baseline commit, source bytes, worktree identity, absent destination and exact Git patch. It checks and applies the patch to the index and worktree, verifies Git's 100% rename and the moved data, then records a reverse commit with the original tree. It refuses stale source, mismatched review or patch, occupied and linked paths, and rollback over unrelated edits. The original checkout and witness file remain unchanged. No operator repository, filename, external remote or model authority is accepted.

### Receive a trusted XenTeck Git bundle without the source checkout

Use this only with an export you made from trusted disposable project files.
Transfer the SHA-256, base and tip from the original export report separately
from the private bundle bytes. Keep the bundle owner-only (0600) in a private
directory. Select a new bare repository name in an existing 0700 directory
outside any Git project. The original checkout is not required.

```bash
receive=(uv run --locked xenteck git-bundle-receive "$bundle" \
  --bundle-sha256 "$bundle_sha" --base "$base" --tip "$tip" --destination "$new_bare_repo")
"${receive[@]}"
# Set receive_sha to the exact review_sha256 returned above.
"${receive[@]}" --approve "$receive_sha"
git --git-dir="$new_bare_repo" log --oneline refs/heads/review-snapshot
```

Preview reads the exact pinned pack and fixed header; it does not start Git
or create state. The approved local import uses trusted Git in private
staging, verifies both canonical selected-text commits, rejects extra
objects or mismatched paths, and publishes an independently readable bare
repository without replacing an existing destination. It does not check out
files, install hooks, add remotes, merge or claim the synthetic branch
represents original project history. This is not an arbitrary bundle
validator or an authorization to execute the contents. A digest matches
bytes, not their origin.

### Check a materialized candidate after reopening it

```bash
uv run --locked python -m xenteck.checkout --source /path/to/reviewer-checkout \
  --destination /path/to/private-candidates/approved check-candidate \
  /path/to/private-reviews/candidate.json --expect BUNDLE_SHA256
```

This re-verifies the original review against current HEAD, index and selected
working files, reconstructs the expected manifest, and then checks the
separate candidate's exact layout and bytes. It returns file names, byte
counts, digests and a distinction between reviewed replacements and unchanged
selected baseline files. It returns no source text, diff or absolute path.
Changed, missing, extra, linked or nonprivate candidate files fail closed.
Unselected checkout files are not inspected. This is a fresh read, not a
filesystem lock, Git apply, or permission to run tests. Approve the isolated
runner snapshot separately and keep other writers off both directories.

### Preview isolated Python tests against a verified candidate

Select the exact Python files already in that candidate, including at least
one `tests/test_*.py` file:

```bash
uv run --locked python -m xenteck.checkout --source /path/to/reviewer-checkout \
  --destination /path/to/private-candidates/approved candidate-test-preview \
  --expect BUNDLE_SHA256 --image IMAGE@sha256:DIGEST \
  /path/to/private-reviews/candidate.json src/example.py tests/test_example.py
```

This rechecks the original review and exact candidate, then asks the existing
isolated runner to capture a test snapshot without Docker. It refuses the
preview if the captured bytes or workspace differ. The reported pin also
binds the selected file list, image and timeout. It does not show source,
certify the image is available, approve tests or run anything. Review it
separately before using the existing runner with the same private workspace,
exact file selection, image and timeout. Leave `--timeout` omitted in both
commands or specify it in both.

The Linux Docker CI witness generates a disposable Git repo with one ordinary
unit test and a reviewed one-line repair. A fresh preview process emits the
snapshot, and a separate, explicit runner invocation verifies it and runs the
test in the pinned local image. The witness also checks that unchanged bytes
reach backend preflight while a changed file is refused before backend access.
No developer repo or credential is involved.

### Combine two reviewed edit sets

Use this when two reviewed bundles replace different files from the
same trusted checkout commit. First run `check-candidate` with the
primary review and its already materialized candidate. Save its
`candidate_anchor`, which selects that candidate at its current path.
It is not portable and grants no authority.

```sh
python -m xenteck.checkout --source /trusted/checkout \
  --destination /private/reviews/combined.json compose-reviews /private/reviews/primary.json \
  --expect "$PRIMARY_SHA256" --candidate /private/candidates/primary \
  --candidate-anchor "$CANDIDATE_ANCHOR" --additional /private/reviews/additional.json \
  --additional-sha256 "$ADDITIONAL_SHA256"
```

The command verifies both exact private reviews, clean index and worktree
bytes for their selected file union, and the unchanged primary candidate
identity, manifest and contents. Being selected but unchanged in one
review doesn't overwrite the other's edit. By default any file changed
by both reviews is refused.

When both reviews replace distinct baseline lines in the same file,
add `--line-merge path/to/file.py` to the command explicitly, once
for each shared changed path. The selection must match all files both
reviews changed. For those files, composition compares each LF-based
line by its position against the exact committed baseline and preserves
the number of lines and each line's ending (including CRLF and no final
newline). If both reviews change the same baseline line, even to the
same text, it stops without publishing. There is no fuzzy hunk alignment,
insert/delete reconciliation, or guarantee that the two changes work
together. Review the combined result separately before testing it.

Output is one complete new owner-private review bundle, not a patch
applied to either candidate or to Git. Close other writers before
composing; these are checked snapshots, not a cross-directory lock.
Keep the new bundle private: it contains reviewed file text. Use
`verify-bundle` and deliberate `materialize --approve COMBINED_SHA256`
into a new candidate to open or test the combined view separately.
The anchor and output digest do not authorize execution or deployment.

### Test the combined review

After deliberately materializing the combined digest into a new private
candidate, run `candidate-test-preview` with that bundle, exact digest,
selected Python files and the pinned local test image. The preview
checks source bytes, review bytes and candidate identity and returns a
snapshot, but does not run anything. Review that snapshot before using
the separate `project-tests --approve` command for the same files,
candidate, image and timeout.

The synthetic [composition test](../tests/test_candidate_test_preview.py)
uses two small independently reviewed files and one unchanged test
module. One candidate fixes subtotal only, one fixes tax only, and the
combined candidate fixes both. Its Docker qualification uses one exact
snapshot per candidate and verifies cleanup and unchanged inputs. The
non-Docker case verifies three distinct pins and refuses borrowing a
single-review approval for the combined candidate.

### Import a reviewed Git text patch

If a developer or an offline tool hands you a standard Git diff for
tracked text, convert it to the same private review format without
applying it to the original repository:

```sh
python -m xenteck.checkout --source /trusted/checkout \
  --destination /private/reviews/imported.json import-patch /private/reviews/change.patch \
  --expect "$PATCH_SHA256" --commit "$BASE_COMMIT" src/first.py src/second.py tests/test_both.py
```

Save the patch from a disposable worktree and review its noncolored,
nonbinary bytes first. Use a private mode 0600 input in an existing
operator-private directory. The output must be a new `.json` in a
private directory. Select up to 16 tracked baseline files explicitly;
unchanged selections can travel with the review. The patch is at most
256 KiB and 8,192 lines. Old and new hunk positions, context and
removed lines must fit exactly; present Git blob pins are checked.
There is no fuzzy match, offset adjustment, pathname quoting, binary
patch, external diff or text converter, new file, deletion, rename, or
mode change. An ordinary `git diff --no-ext-diff --no-textconv --no-color
--full-index -- PATH ...` supplies supported tracked regular-file edits.

The command makes no Git changes and performs no tool or project
execution. Its only write is a private review artifact. Use
`verify-bundle --expect BUNDLE_SHA256` to inspect the complete review,
then `materialize --approve BUNDLE_SHA256` in a new private candidate
for testing. The review contains source text and grants no permission
to change a live checkout. Keep other writers closed during review.

## Create a linked worktree in a disposable snapshot

```sh
python -m xenteck.repository --workspace "$project" snapshot-files \
  --head "$HEAD_OID" --with-worktree -- src/file.py tests/test_file.py
python -m xenteck.repository --workspace "$project" snapshot-files \
  --head "$HEAD_OID" --with-worktree --output "$private/new-review" \
  --expect "$WORKTREE_REVIEW_SHA256" -- src/file.py tests/test_file.py
```

The first command previews the exact committed file selection. The second
makes a new private snapshot bundle with primary `workspace/` on
`xenteck-review` and a linked `candidate/` worktree on
`xenteck-candidate`. The two local branches share only the new snapshot's
Git storage, initially on the same synthetic root commit. They do not
share history, config, remotes, hooks or Git storage with the original
project, and source staged and unstaged changes are not copied. A commit
made manually in the candidate advances only the candidate branch.

Relative worktree links survive atomic publication of the entire bundle.
Keep the two directories together. This option requires trusted Git with
`worktree add --relative-paths` support. Use a fresh destination in an
operator-owned 0700 directory. The Git worktree mode has its own review
digest, separate from `--with-git`; do not reuse the standalone digest.
Before publication, a failure removes only the new unpublished scratch.
If final reopening fails after publication, inspect the saved path rather
than rerunning or deleting it automatically. This does not manage source
worktrees, run tests, or apply or publish changes.
