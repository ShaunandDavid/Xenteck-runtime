# Navigate a codebase and review a fix

A task with the existing `files:read` scope can now explore without already knowing paths:

- `file.list` takes `directory` (use `.` for the root) and returns immediate file/directory names.
- `file.grep` takes `directory` and `term` and returns literal, case-sensitive source hits with path, line, column and a short excerpt. It accepts plain text, not a regular expression or a command.
- A `truncated` result means narrow the search to a smaller directory; it is not evidence that remaining files contain no hits. Hidden and common generated/vendor directories, links and unsupported file contents are not searched. No indexing service is required.

For a change across files, create a [commit-bound task copy](REPOSITORY.md), launch the runtime in the copy, and approve the individual edits as needed. Run selected tests through the [operator's isolated test runner](SANDBOX.md), then export one review bundle for the entire change without modifying the original checkout. This does not apply a multi-file edit to the source branch or commit it automatically.

The deterministic cross-file fixture starts with two failing pricing cases, exercises directory listing, two-file search, a test read, two exact approvals across ledger reopens, and a review bundle. The pinned-container variant runs all three regression tests before and after the edits. The fixture demonstrates working tools and verifies outcomes; it does not measure a real model's reasoning skill.

```bash
uv run --locked --all-extras python -m unittest discover -s tests -p test_source_discovery.py -v
```

## Run a complete rehearsal without a model

```bash
uv run --locked python -m xenteck.rehearsal
uv run --locked python -m xenteck.rehearsal --case shipping --output ./shipping-evidence
```

The rehearsal creates a disposable Git baseline, discovers source and tests, and uses the real runtime to make each exact two-file change. It runs a second control that changes only the first file and makes the same success claim. The byte-level oracle checks both results, including the unchanged files, and independently verifies the review against the baseline. Nothing is applied to your own checkout. Available cases are `pricing` and `shipping`; no credentials, model or network service are needed. The first command runs both. Use `--json` for the full machine-readable report.

Pass `--image IMAGE@sha256:DIGEST` with a preloaded trusted Python image to also run the actual three-test suites in the existing isolated Docker runner. No image is pulled by the rehearsal. This verifies baseline and incomplete repairs fail while complete repairs pass. If you request Docker testing and it cannot run, the command fails rather than falling back. Without the option, the report explicitly records that container tests were not run.

When you give it a new output directory, it saves the JSON report and review for each complete repair, plus a Git bundle of each exact synthetic baseline. Clone a baseline bundle with `git clone -b fixture shipping-evidence/shipping-baseline.bundle shipping-baseline`, then use `verify-bundle` from [repository review](REPOSITORY.md) with the reported checksum. The CI sandbox job publishes the same evidence as the `coding-rehearsal` artifact. This is an operator exercise with predefined responses, not a comparison of models.

To use a verified review without the original task directory, [rebuild a separate candidate](REPOSITORY.md#rebuild-the-approved-candidate-in-a-separate-folder) and run the operator test runner on its selected files. The rehearsal now verifies the rebuilt bytes and runs its optional container checks on the reconstructed candidates.

## Navigate Python declarations and imports without a model

```bash
uv run --locked xenteck source --workspace ./scratch-project symbols Calculator.price
uv run --locked xenteck source --workspace ./scratch-project symbols price --directory src
uv run --locked xenteck source --workspace ./scratch-project imports src/calc.py
```

The CLI needs no database. Agents with `files:read` get the same operations as `python.symbols` (`directory`, `name`) and `python.imports` (`path`). Symbol search locates exact function, async function and class declarations (including qualified names) in visible `.py`/`.pyi` files. Imports show static statements, relative module prefixes and aliases. These commands parse but never execute the source, load its dependencies, infer control flow, or resolve import targets. Columns and references are not part of this contract.

Both results are bounded. Narrow the directory if results are truncated. `unparsed_files` counts inspected files that could not be parsed; hidden files, hardlinks, symlinks, and directories skipped by the scanner are outside the search. Declarations nested beyond the reported lexical depth limit are not indexed; even an empty result is not proof of absence.

For files above the normal whole-file read limit, use `uv run --locked xenteck source --workspace ./scratch-project page logs/output.txt`, then supply the returned `next_cursor` with `--cursor` until it is null. Agents use `file.page` with `path` and `cursor` (empty string for the first page). Offsets count UTF-8 bytes. This supports regular UTF-8 files up to 16 MiB, preserves line endings and Unicode when recombining pages, and rejects a continuation after the file changes. Pages can split a line. A cursor is neither authorization nor a content digest; it helps detect stale reads.

## Review project guidance for one task

Preview `AGENTS.md` from the workspace root through one explicitly selected existing directory. Only that ancestry is read, in root-to-directory order; sibling guidance does not apply. The preview returns relative paths, exact content hashes, the text, and a fingerprint for the whole selection.

```bash
uv run --locked xenteck source --workspace ./scratch-project guidance --directory src/billing
uv run --locked xenteck --db /private/state.sqlite --workspace ./scratch-project \
  start 'Review the billing calculation' --project-guidance src/billing \
  --guidance-sha256 REVIEWED_SHA256 --queue-only
```

Review the text before supplying the fingerprint. New tasks reject a stale fingerprint and tasks without both options do not load project guidance. An accepted snapshot is stored in the private task ledger, so restarting or resuming uses the same text even if files change. Start a new task to review new guidance. Do not opt in to files containing secrets: reviewed text appears in the task audit and is sent to the task's configured inference provider. The guide is context, not a system instruction, an authorization, or an approval. This version supports bounded UTF-8 `AGENTS.md` documents only; it does not interpret override files or switch dynamically when a task explores a sibling directory.

## Find related source by several terms

```bash
uv run --locked xenteck source --workspace ./scratch-project rank 'HTTP2 timeout' --directory src
uv run --locked xenteck source --workspace ./scratch-project rank 'load invoice' --directory src --language typescript
```

Use `file.rank` with `directory` and `query` in a task that has `files:read`. Unlike literal grep, lexical rank matches distinct words regardless of their order. It splits snake case, common camel-case or acronym transitions, and letters next to numbers. It prefers locations matching more requested terms across the line and path, then locations matching more terms on the line. It returns at most one match per supported source/text file; path-only hits show no line. Line and column are one-based and each excerpt is short.

This search uses only local workspace bytes, not synonyms, semantic embeddings, execution or a persistent index. It skips hidden/generated directories and linked files. A truncated result means narrow the directory or query; unsupported, unreadable or unscanned files are not proof of no match.

In mixed repositories, add `--language` to the CLI or use `file.rank_language` with `directory`, `query` and `language`. Accepted names are `javascript`, `typescript`, `python`, `go`, `rust`, `shell` and `powershell`. Filename suffixes are case-insensitive; for example TypeScript includes TS, TSX, MTS and CTS. Filtering happens before the file-read limit, but not the directory traversal limit. Files without a matching suffix are not searched. This does not parse declarations or resolve imports in those languages, detect language from contents, or run code.

## Page exact literal occurrences

Use this when the same name or text appears repeatedly, including
more than once on a line. This operator CLI reports locations and
source hashes, not excerpts:

```sh
xenteck source --workspace /absolute/project matches 'parse_response' \
  --directory src --language python --limit 12
```

Use the returned `next_after` and `snapshot_sha256` for the next page
with the same directory, literal, and language. Example:

```sh
xenteck source --workspace /absolute/project matches 'parse_response' \
  --directory src --language python --limit 12 \
  --after NEXT_AFTER --expect SNAPSHOT_SHA256
```

Matching is case-sensitive, literal, and non-overlapping. Line and
column start at one; columns count Unicode code points, not bytes or
display cells. Open any reported site with `source line` and that
file's SHA-256 (below). If a later scan differs, restart rather than
using a shifted page offset. The search is bounded to 96 eligible
files, existing depth/entry limits and 4096 observed sites. Check
`incomplete_reasons` even when there is no further page: caps or
unavailable inputs can make an observation partial. Hidden, generated
and linked paths are not searched. A language filter selects suffixes,
not syntax. This is a local observation, not a checkout lock or index.

## Open an exact search hit

Ranked hits include the SHA-256 of the bounded UTF-8 file that was searched. For a result with a line number, copy its path, line and digest:

```bash
uv run --locked xenteck source --workspace ./scratch-project line src/Panel.tsx 42 --sha256 FULL_DIGEST
```

Use `file.line` with `path`, `line` (a decimal string), and `expected_sha256` under `files:read`. It returns one complete line without the line ending, preserving whitespace and characters. A stale digest returns no line: rerun the search. The same bounded small-file reader applies; use `source page` for long lines or large files. A path-only hit has no line to open. A digest verifies content, not authorization or file identity.

## Inspect one JavaScript or TypeScript file

Prepare the private parser enrollment from a [trusted runtime checkout](JS_PARSE_FIXTURE.md). Keep the enrollment in a dedicated mode-700 directory, separate from the workspace. Then inspect one visible, relative UTF-8 file:

```bash
uv run --locked xenteck source --workspace ./project syntax src/Panel.tsx --enrollment /private/parser/parser.json
```

The command reads at most 48 KiB of source and sends only the selected file's bytes, as JSON stdin, to the fixed parser in local isolated Docker. Supported suffixes include JS, JSX, MJS, CJS, TS, TSX, MTS and CTS. JSON results include the actual source SHA-256, top-level declarations and literal static module specifiers with one-based line and UTF-16 column positions. Invalid syntax returns `syntax_error` without a file excerpt. There is no host fallback, type checking, project config or module resolution, sibling-file read, code execution, agent tool or API endpoint.

## Rehearse mixed-language navigation

Use only the built-in disposable Python and TypeScript billing fixture:

```bash
PYTHONPATH=src uv run --offline --locked --no-sync python -m scripts.polyglot_rehearsal
```

The fixture ranks file matches in both languages, opens lines by exact digest, and verifies a Python declaration and import. A prepared parser enrollment, passed via `--enrollment /private/parser/parser.json`, also checks the TSX declaration and import in isolation. Without that option, the JSON explicitly marks the TS parser as not run. The rehearsal verifies stale drafts, linked files and hidden neighbors are denied without opening anything outside its own workspace.

For a real operator search, add `--sha256` to `source syntax` with the digest from the ranked hit. The CLI refuses a mismatch before starting the parser so a source edit cannot silently change which bytes a citation refers to.

## Find Python symbol uses

```bash
uv run --locked xenteck source --workspace ./project uses calculate --directory src
```

Search one Python identifier across visible Python files and stubs. Results list direct calls and other reads, separating bare names from attributes, with a relative path, one-based line, one-based UTF-8 byte column at the **start of the expression**, and the file SHA-256. The existing `source line` command can open that line using the digest; it refuses after the file changes.

These are unresolved candidates. Shadowed names and unrelated receiver objects can match the same identifier. The query does not follow aliases, evaluate strings or comments, resolve dynamic calls, inspect project settings, or execute source. Scanning is bounded; check `truncated` and `skipped_unparseable` before treating an empty result as meaningful. Narrow the directory if needed. This command is local and operator-only.

## Preview one file move

```bash
uv run --locked xenteck source --workspace ./project move-preview src/old.py src/new.py
uv run --locked xenteck source --workspace ./project move-preview src/old.py src/new.py --expect PREVIEW_SHA256
```

The first command returns only relative names, source length and hashes, and whether the destination was absent. Use the reported `preview_sha256` for the recheck, not the file content hash. The pin covers workspace and directory identity, metadata, exact source bytes and destination absence as observed; it does not reserve the destination or grant permission. Recheck after changes. Existing destination files, linked/protected paths, case-only changes, missing destination parents, cross-device moves and sources above 64 KiB are refused. Neither form moves, deletes, creates or executes a project file. Keep preview metadata private.

### Stage the reviewed destination in private

```bash
mkdir -m 700 ~/xenteck-candidates
uv run --locked xenteck source --workspace ./project move-stage src/old.py src/new.py \
  --expect PREVIEW_SHA256 --output "$HOME/xenteck-candidates/move-001"
```

The output directory must be new, inside a private directory separate from the project. The candidate holds only `workspace/src/new.py` and a sibling metadata file, `candidate.json`. The copied bytes are checked against the exact preview and saved without execute permissions. Neither original path changes. This is not a complete checkout, a file move, or an authorization to apply one. Keep the candidate private; it contains the selected file's contents.

### Perform or reverse the move in a disposable copy

Use `move-stage --before` to prepare the reviewed bytes at the original relative
path in a **new** private candidate rather than placing a static copy at the
final path. It creates only the selected file and the two needed parent paths.
The candidate file is normalized to mode 0600; nothing inherits executable
permissions from the project.

```bash
uv run --locked xenteck source --workspace ./project move-stage src/old.py src/new.py \
  --expect PREVIEW_SHA256 --output "$HOME/xenteck-candidates/move-002" --before
uv run --locked xenteck source --workspace ./project move-candidate "$HOME/xenteck-candidates/move-002" forward
# Use the candidate review_sha256 emitted by the previous command.
uv run --locked xenteck source --workspace ./project move-candidate "$HOME/xenteck-candidates/move-002" forward \
  --expect CANDIDATE_REVIEW_SHA256
```

To undo, review `reverse` for a fresh pin, then repeat `reverse --expect ...`.
The candidate and original workspace identities and the exact staged bytes
and mode are checked again. The original checkout is not modified or read for
file content during this operation. The candidate is not a full checkout.
Existing targets and unsupported filesystems fail without an overwrite fallback.

Linux must support atomic `renameat2(RENAME_NOREPLACE)` on the candidate's
filesystem. An advisory lock coordinates these operator commands; do not edit
the candidate concurrently outside them. The rename is a single namespace
operation, not a transaction with a separate audit database. If a late sync or
verification fails, inspect both candidate paths and get a fresh review rather
than replaying the old command. Keep private candidate contents off shared
surfaces.

## Rank explicit source sites with synthetic vectors

`xenteck source --workspace PROJECT vector-bind src/example.py 12` emits a
workspace fingerprint, relative path, line and whole-file SHA-256 without source
text. Add a `vector` array to each exact binding and supply JSON on stdin to
`xenteck source --workspace PROJECT vector-rank`:

```json
{
  "schema": "xenteck.fixture-code-vectors.v1",
  "query": [1, 0],
  "sites": [
    {
      "workspace_sha256": "REPLACE_WITH_WORKSPACE_FINGERPRINT",
      "path": "src/example.py",
      "line": 12,
      "sha256": "REPLACE_WITH_FILE_DIGEST",
      "vector": [2, 1]
    }
  ]
}
```

All 1–32 sites must validate before returning up to eight results. Vectors must
have a common dimension of 1–64, finite values no greater than one million in
magnitude, and a nonzero norm. Cosine scores are sorted descending; ties use
path and line. Rebind after a workspace or source change. A pin is an observation,
not authentication, a lock, or evidence that a vector describes the file.
Run on a stable checkout: per-file validation is not an atomic repository
snapshot. Nothing generates embeddings, updates an index, runs source, or
changes lexical ranking. Treat the input and output as private operator data.

### Inspect the source-to-test rehearsal evidence

For each built-in pricing or shipping control, `impact_sites` records the
observed static import, an explicitly **unresolved** candidate read, and the
fixture's known assignment, with exact whole-file digests. The rehearsal
reopens those sites before constructing the patch. With a pinned local image,
the independently rebuilt candidate must match the reviewed files at test
capture, and the real runner rechecks its own snapshot before Docker. The
existing baseline and incomplete fixture must fail; the complete one must pass.
No user checkout, general dependency graph, model, or host test fallback is used.

## Find candidate importers of a Python module

```bash
xenteck source --workspace ./project importers billing.rates --directory src
xenteck source --workspace ./project line src/orders.py 12 --sha256 SOURCE_SHA256
```

The search reports exact absolute `import billing.rates` and
`from billing.rates import ...` spellings, including imports inside functions
and conditionals. It labels `from billing import rates` separately as an
ambiguous member candidate: `rates` might be a name exported by the parent,
not a module. Direct import aliases are shown without tracking subsequent uses.
Source pins cover the whole UTF-8 file; byte columns are one-based. The second
command refuses stale files. Results contain no excerpts by default.

Relative, dynamic and transitive imports, runtime package resolution, and
submodule-prefix matches are not included. Check `truncated` and
`skipped_unparseable` before interpreting an empty result. Hidden and linked
paths are not searched. This does not import modules, inspect package
configuration, or execute source.

### Review imports in the terminal cockpit

Open the **Source** tab in the [terminal cockpit](TERMINAL.md). Enter a module and optional relative
directory, then choose **Find importers**. Select a hit and choose **Open exact
line**. The cockpit labels ambiguous parent exports and tells you when results
are limited or some files could not be parsed. A changed file clears the stale
selection and asks you to search again. Tab activation and F5 do not read
source. The view is local, read-only, and separate from task approvals.

### Find source words in the terminal cockpit

In **Source**, change **Python importers** to **Ranked source text**, enter
words and an optional workspace-relative directory, then choose **Find
matches**. The language filter selects by filename extension. Results show
locations only; **Open exact line** verifies the file bytes before displaying
an escaped line of source. A filename-only hit has no line to open. Changes
to the mode, query, directory or filter clear the old selection. This is a
bounded lexical search, not language parsing, semantic retrieval or a
background project index.

For repeated spellings, choose **Exact literal sites**, enter the exact text
(case and spaces matter), and select **Find exact sites**. Results show
path, line and one-based character column, not excerpts. **Next sites**
rechecks the same bounded scan before replacing the current page. The
display distinguishes partial scans from a complete observation of the
selected scope. **Open exact line** rechecks the selected file independently.
A changed query, filter, directory or mode clears the page; leaving Source
discards it. If source changes during paging, start a new search. **F5**
and opening the tab do not search.

### Trace a pinned Python file's forward dependencies

```sh
xenteck source --workspace /absolute/project dependencies src/pkg/job.py \
  --import-root src --sha256 SOURCE_DIGEST
```

Pick one visible import root explicitly, using `.` when modules are
located directly under the workspace root. The command parses the selected
UTF-8 source without importing it. It reports import spellings and aliases
with one-based lines and UTF-8 byte columns, and, for supported regular-file
layouts, local candidate paths with independent exact-byte digests.
Relative imports are bounded by the declaring package. For
`from package import member`, a possible submodule does not establish
whether Python would get a runtime package attribute instead.

Missing, external-or-unresolved, namespace layout, ambiguous, and directly
spelled dynamic calls are separate observations. This is not an executed
import graph: no sys.path, import hooks, generated modules, extension
modules or third-party environments are consulted. No repo-wide crawl
runs, nor are source snippets or dynamic argument values output.

To inspect a small transitive neighborhood instead of one import list:

```sh
xenteck source --workspace /absolute/project dependency-walk src/pkg/job.py \
  --import-root src --sha256 SOURCE_DIGEST --depth 2
```

Depth is required and limited to 1 through 3, with at most twelve nodes.
The deterministic breadth-first result keeps source locations and exact
candidate hashes. Depth and node frontiers mark edges that were observed
but not expanded. A cycle is reported only when the inspected static
edges lead back to the source, not when a target merely appears twice.
Member attributes, possible submodules of a `from` import, dynamic
imports and ambiguous or unsupported layout are not followed. The graph
does not predict runtime execution order. Excess edge, probe, byte or
output budgets fail without a partial success report.

### Find who imports a pinned Python file

Use this reverse view before editing a shared module. It searches one
visible subtree within a single explicitly selected import root. The
target can be elsewhere in that import root. Use the exact source digest
from source search, or calculate it on the file you intend to review:

```sh
xenteck source --workspace /absolute/project impact-python src/pkg/job.py \
  --import-root src --scan src/pkg --sha256 EXACT_SOURCE_SHA256 --depth 2
```

The result shows direct importers at distance 1 and indirect importers at
the shortest observed distance, followed by exact source paths, lines,
UTF-8 columns and digests. If a cycle is visible in the included edges,
the affected sites are marked. `beyond_depth` counts additional reachable
files in the **same** scan; it is not a count for the entire project.
Most `from package import name` statements establish only the base
package; a matching local member is shown separately as possible and is
never followed as a dependency. Ambiguous layouts, namespaces, invalid
syntax and recognized dynamic import spellings are not resolved. Look
at the omissions before interpreting an empty result.

Add `--expect REVIEW_SHA256` to recheck the exact review. The command
recaptures the selected subtree and refuses changed evidence, including
an otherwise unrelated inspected file or a copied workspace. It refuses
rather than silently truncating when strict scan, source-byte, import,
probe or output limits are exceeded. Start with a narrow subtree for a
large repository. This is static review for conventional project layout,
not an exhaustive call graph, package initializer trace, test selector
or runtime import resolver. It never imports project code, uses a package
manager or executes a suggested change.

#### Pin a few files in a large package

Replace `--scan` with up to sixteen `--file PATH SHA256` selections if
you already know which callers or tests you want to check. This does not
enumerate the directory. Include the intermediate caller if you want to
see a downstream test as an indirect importer. For example:

```sh
xenteck source --workspace /absolute/project impact-python src/pkg/job.py \
  --import-root src --sha256 TARGET_SHA256 \
  --file src/pkg/pipeline.py PIPELINE_SHA256 \
  --file tests/test_pipeline.py TEST_SHA256
```

Paths may include a test outside the import root but must still be inside
the workspace. Such a file gets no guessed package context. The command
considers its absolute imports against the selected root and does not
resolve its relative imports. It returns the canonical pinned selection.
An unreadable, stale, unparseable or ambiguous selected file fails the
whole review; no partial result is printed. A passing review is evidence
about the selected files only, not a test-coverage claim or an instruction
to run anything.

### Trace dependencies from a terminal search hit

In the terminal cockpit's **Source** tab, search **Python importers** or
**Ranked source text**. Choose a line-bearing `.py` result, enter its
workspace-relative **Python import root** (for example `src`, or `.`),
then activate **Trace dependencies**. This uses the exact file digest
from that result; a changed file requires a new search.

The view shows bounded paths, depths, import sites, and unexpanded
edges. It does not show source text, aliases, or dynamic import
arguments. The maximum depth is two; the view lists up to 16 edges.
Use the CLI above for configurable depth and the complete bounded
report. No trace starts on tab open, selection, or refresh. Changing
the fields, leaving the tab, opening a dialog, or refreshing clears
the trace. Nothing imports, runs, or changes project files.

## Compile selected Python files without running them

```bash
uv run --locked xenteck source --workspace /path/to/project compile-python src/core.py tests/test_core.py
```

This operator command uses the running CPython bytecode compiler, not just AST
parsing. It accepts up to sixteen explicitly selected visible UTF-8 Python
files and returns each file's digest and a bounded error location. It does not
import the files or dependencies, execute code, or write bytecode. Exit 0 means
all selected files compiled, 1 means at least one was rejected by the compiler
and a JSON report was printed, and 2 means the selection could not be checked.
It is not type checking, lint, dependency resolution, or a test run.

### Check one pinned Python file with Ruff

An operator can explicitly preload the official Linux/amd64 Ruff 0.17.6 image:

```sh
docker pull --platform linux/amd64 ghcr.io/astral-sh/ruff@sha256:490cc9769d2e70e18697032110766f8a2da4568efb307cc389dd3b0982f059c3
xenteck source --workspace /path/to/project compile-python src/core.py
xenteck source --workspace /path/to/project lint-python src/core.py --sha256 EXACT_SOURCE_SHA256
```

Use the literal digest from `compile-python` even when that command reports a
syntax error. The lint command never pulls images. It checks one visible
UTF-8 Python file of at most 48 KiB. The exact image and local container
policy are checked before source is sent on stdin, without mounting the
workspace. Classic Docker reports the pinned config digest; when the
containerd store reports the pinned manifest digest, its exact descriptor
is required as well. This fixed profile checks unused imports (F401) and undefined
names (F821), and distinguishes syntax errors. It ignores local Ruff
settings and inline `noqa`, turns off caching, and never applies fixes.
Output includes up to 32 rule codes and coordinates, not source, error
messages, or suggested edits. Exit 0 means clean for this profile only,
1 means findings or syntax rejection, and 2 means the check could not be
completed. If the source changed, get a fresh pin. No host fallback.

Ruff is MIT-licensed. XenTeck invokes the upstream image, not copied code.
See the [0.17.6 license](https://github.com/astral-sh/ruff/blob/0.17.6/LICENSE)
and [official CLI configuration](https://docs.astral.sh/ruff/configuration/).
This is not type checking, general build execution, or a model tool.

### Check formatting without editing

Use the same preloaded pinned Ruff image and a fresh source hash:

```sh
xenteck source --workspace /path/to/project format-python src/core.py --sha256 EXACT_SOURCE_SHA256
```

The check reports `formatted` (exit 0), `would_change` or
`syntax_error` (exit 1), or an unavailable/unrecognized check (exit 2).
A recognized parser error includes its line and column only. The
formatter uses the fixed Ruff defaults for Python 3.12 and does not read
project settings. It does not show or apply a diff, emit formatted
source, run the file, or change the original checkout. The same exact
source and local image checks apply as for lint.

### Preflight a Python file set

```sh
xenteck source --workspace /path/to/project preflight-python src/core.py tests/test_core.py
xenteck source --workspace /path/to/project preflight-python src/core.py tests/test_core.py --expect EXACT_PREFLIGHT_SHA256
```

Choose one to four relative Python files, at most 48 KiB per file and
128 KiB total. The first call previews the snapshot without Docker.
Copy its `snapshot_sha256` into the second call to check the same file
set. The pin covers the workspace, source bytes, and check profile.
Paths are sorted consistently. A change to any selected file during
the checks invalidates the whole report.

The second call compiles without importing, then checks lint and format
in the same preloaded Ruff image on the same local Docker endpoint.
A file that fails to compile does not reach Ruff. If Ruff cannot complete
a check, that check is marked unavailable, the remaining Ruff checks are
marked not checked, and compile findings still appear in the report.
Exit 0 means preview or clean, 1 means findings, and 2 means incomplete
or refused. A clean result covers only these selected files and checks.
No test execution, fixes, or edit authority.




## Review local JS/TS import candidates

```bash
xenteck source --workspace /absolute/project js-dependencies src/main.ts   --enrollment /private/parser.json --sha256 EXACT_SOURCE_SHA256
```

Use the digest from `source syntax` or a pinned source hit. This operator
command uses the same enrolled isolated parser to identify literal imports
and re-exports, then checks a bounded set of local relative file locations.
Explicit supported extensions are checked literally; an extensionless
specifier checks supported suffixes and `index` files. Nothing is chosen
when multiple files match. A blocked candidate is not counted as missing.
Package, alias, URL, and out-of-workspace specifiers are not followed.
Locations and digests are review aids, not TypeScript's resolved module
graph. Config files and project code are not loaded or executed.

### Follow a bounded local JS/TS trail

```bash
xenteck source --workspace /absolute/project js-dependency-trail src/main.ts   --enrollment /private/parser.json --sha256 EXACT_SOURCE_SHA256 --depth 2 --max-files 4
```

The starting file counts toward the file budget. The command follows only
single unblocked candidates, breadth-first, and inspects a shared
dependency just once. It identifies cycle edges among the inspected
files. A graph stopped by either limit is marked truncated, with the
reason on each unvisited candidate. Inspect the per-file parse status
before using the graph: a syntax-error node has no known outgoing edges.
This is not the language runtime's resolution order or a complete graph.

## Enable Python use lookup for one CLI task

An operator can opt a CLI task into `python.uses` for one visible workspace
directory. The model supplies one exact identifier, not a path. For example,
create a queued task and launch a worker with the same directory selection:

```sh
uv run --locked xenteck --db "$private_db" --workspace "$workspace" \
  --python-uses-directory src start "Find where price is read or called" --queue-only
uv run --locked xenteck --db "$private_db" --workspace "$workspace" \
  --python-uses-directory src worker-once
```

This enables a tool for the selected provider; the standard demo provider's
responses are still fixed and do not use it automatically. The provider can
ask for unresolved Python name and attribute read/call candidates from
bounded `.py` and `.pyi` scans. Results contain paths, lines, byte columns
and source SHA-256 pins, not source text. A separate, already allowed
`file.line` call can open a line only if its source pin is still current.

The stored scope matches the same workspace and original directory identity.
A worker that omits the option, selects another directory, or finds a
same-path replacement does not silently inherit the tool. Directory links,
protected paths and linked source files are not inspected. The lookup does
not import, evaluate, or resolve names or aliases, and never inspects other
languages. The web and workflow broker catalogs are unchanged.

### Type-check an exact TypeScript selection

For trusted disposable sources, this checks one to eight named `.ts` files
using strict TypeScript 5.9.3 and its bundled ES2022 library subset. It uses
the [TypeScript Compiler API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API)
and [noEmit](https://www.typescriptlang.org/tsconfig/noEmit), with a virtual
compiler host. Select local imports explicitly: omitted files, packages,
ambient type packages and arbitrary external paths are not available. It
does not read `tsconfig.json`, find tests, run transpiled JavaScript, install
packages, write output or use a host compiler as a fallback.

Prepare a separate private local Docker enrollment from the trusted XenTeck
checkout (this setup may fetch the already pinned TypeScript archive and
base image). The operation itself uses the exact already enrolled image
with no network. Keep the enrollment outside the disposable workspace:

```bash
controls="$(mktemp -d)"
uv run --locked python -m scripts.prepare_js_parser --typecheck --output "$controls/checker.json"
check=(uv run --locked xenteck source --workspace "$disposable_workspace" typecheck-ts src/app.ts src/rates.ts)
"${check[@]}" # Preview local digests and the exact review_sha256 without contacting Docker.
"${check[@]}" --expect "$review_sha" --enrollment "$controls/checker.json"
```

Each file fits in 16 KiB; combined source fits in 48 KiB. Exit 0 means a
preview or no reported compiler errors under this fixed mode, 1 means
diagnostics, and 2 means the check could not be completed or was refused.
Results include selected paths, compiler diagnostic codes and one-based
line/UTF-16 columns (maximum 12 diagnostics, with truncation indicated).
The compiler's normal source-level type directives still apply. A clean
result is not a project build, a runtime test, or proof that omitted
dependencies are safe. JSX, framework configuration, external declarations
and project-wide resolution require other tooling.

### Find references to one reviewed TypeScript symbol

From the trusted runtime checkout, build the dedicated worker and keep
its enrollment in a private directory outside both checkouts:

```sh
PYTHONPATH=src python -m scripts.prepare_js_parser --references --output "$private/refs.json"

xenteck source --workspace "$project" references-ts rates.ts app.ts \
  --anchor rates.ts --line 1 --column 14

# Supply the exact review_sha256 from the preview.
xenteck source --workspace "$project" references-ts rates.ts app.ts \
  --anchor rates.ts --line 1 --column 14 \
  --expect "$reviewed_sha" --enrollment "$private/refs.json"
```

Select up to eight ordinary `.ts` files, including any local definitions
you need. The preview binds the exact files, workspace and one-based
UTF-16 anchor without running Docker. The lookup accepts a position
inside an identifier, resolves its selected declarations and follows
TypeScript import aliases. It returns at most 12 sorted locations with a
kind and a UTF-16 span, not identifier names or source text. Same-spelled
shadowed variables and strings are not semantic matches. A lookup on an
unselected declaration yields `no_selected_symbol`; syntax errors in
the selection yield `syntax_errors`, not an empty list of uses.

There is no file discovery, project config, package resolution, source
execution, modification or rename. Compiler resolution only sees the
selected virtual source set and the bundled ES2022 library. Suffix
coverage, property and dynamic-reference behavior, and indirect uses
are not a complete repository reference or rename analysis.
