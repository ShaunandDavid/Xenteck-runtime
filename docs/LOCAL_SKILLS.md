# Find and review local Markdown skills

XenTeck can list a project's skill notes and a private collection maintained
by the operator. Neither is loaded automatically. This is separate from
the declarative [workflow catalog](WORKFLOWS.md).

Each skill is one `SKILL.md` inside a lowercase, hyphenated name directory.
The project location is `WORKSPACE/skills/NAME/SKILL.md`. An optional global
root is explicit, owner-private (mode 0700), and separate from the workspace.
For example, save this in `skills/review-notes/SKILL.md`:

```markdown
---
name: review-notes
description: Questions to ask before reviewing a patch
---

- Compare the proposed change to the original scope.
- Check that the tests exercise the behavior under review.
```

The front matter accepts only the two single-line fields above, not arbitrary YAML,
tool names, dependency lists, or permission declarations. The Markdown body is
advisory data and can include inert snippets. Linked files and directories, hardlinked
files, oversize content, and ambiguous unqualified names are not followed. The newest
directory is not preferred over an existing skill with the same name.

```sh
uv run --locked xenteck skills --workspace /path/to/project --global-root /private/skills list
# Set reviewed_sha to the reported review_sha256 of the exact chosen entry.
uv run --locked xenteck skills --workspace /path/to/project --global-root /private/skills \
  show project:review-notes --expect "$reviewed_sha"
```

A list reports origin, description, size and fingerprints only. Collisions are
identified, with `project:NAME` and `global:NAME` always selected explicitly.
`show` rechecks the local origin and exact bytes, and then returns Markdown as
untrusted JSON data. A file, workspace, or root change can require a fresh review.
Paths, text and screenshots should not be placed on shared surfaces just because
a local tool can read them. Discovery and preview do not install code, change tools or load content into a task. The content and review digests do not authenticate an author.

## Attach one reviewed skill to a simulated task

After inspecting the exact text with `skills show`, use the same qualified ID and
review fingerprint to create a simulated task. For a global note on this command,
also pass `--global-skill-root /private/skills`.

```sh
uv run --locked xenteck --db /private/runtime.sqlite --workspace /path/to/project \
  start "Review this patch" --queue-only --skill project:review-notes --skill-sha256 "$reviewed_sha"
uv run --locked xenteck --db /private/runtime.sqlite --workspace /path/to/project resume TASK_ID
```

This path uses a dedicated scripted provider and grants no tools, memory, or
other reference context. The recorded simulation does not review an actual patch.
The file must still match at creation; a single snapshot of at most 4,096 bytes
of canonical JSON is stored atomically with the task. After reopening, the same
workspace gets the stored text, not fresh text from the file. The normal prompt
budget also applies. The Markdown is appended to user context, not to the system
instructions. Ordinary event views emit only a private placeholder; raw snapshots
are still present in the operator's database and backups. Keep those private.
