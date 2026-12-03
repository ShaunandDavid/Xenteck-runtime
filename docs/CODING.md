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
