"""The hold document names every command-line entry that never mentions the hold.

Pass line: every command-line entry module of the runtime (a module in
src/xenteck with a ``__main__`` guard, or a module whose ``main`` the
``xenteck.cli.main`` dispatch hands its arguments to) whose own source never
mentions governance is named in the section "Standalone entry points with no
hold check" of docs/GOVERNANCE_HOLD.md, and every module that section names is
still a command-line entry module.

Why: until 2026-12-16 that section listed 16 modules "found by text search ...
not by reading each file". Reading every entry found 29 that start a process or
open a connection with no hold check, not 16; the search had missed entries
whose process or connection lives in a helper module (a PostgreSQL connection
in postgres_readonly, FFmpeg in speech, git in repository) and guards written
without spaces. This test cannot say what an entry does; that column is a
person's reading. It only keeps a new ungoverned entry from going unlisted.
"""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "xenteck"
HOLD_DOC = ROOT / "docs" / "GOVERNANCE_HOLD.md"
SECTION = "## Standalone entry points with no hold check"
GUARD = re.compile(r"""__name__\s*==\s*["']__main__["']""")


def sources() -> dict[str, str]:
    return {path.stem: path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py")}


def dispatched(cli_source: str) -> dict[str, str]:
    """Module -> subcommand for every ``from .module import main`` inside cli.main."""
    tree = ast.parse(cli_source)
    main = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "main")
    found = {}
    for node in ast.walk(main):
        if not isinstance(node, ast.If):
            continue
        command = None
        for part in ast.walk(node.test):
            if isinstance(part, ast.Compare) and isinstance(part.comparators[0], ast.Constant):
                command = part.comparators[0].value
        for statement in node.body:
            if (isinstance(statement, ast.ImportFrom) and statement.level == 1 and command
                    and any(alias.name == "main" for alias in statement.names)):
                found[statement.module] = command
    return found


def entries(modules: dict[str, str]) -> set[str]:
    guarded = {name for name, text in modules.items() if name != "__main__" and GUARD.search(text)}
    return guarded | set(dispatched(modules["cli"]))


def never_mention_governance(modules: dict[str, str]) -> set[str]:
    return {name for name in entries(modules) if "governance" not in modules[name].lower()}


def section(text: str) -> str:
    start = text.index(SECTION) + len(SECTION)
    end = text.find("\n## ", start)
    return text[start:] if end < 0 else text[start:end]


def named(text: str, modules: dict[str, str]) -> set[str]:
    return {token for token in re.findall(r"`([a-z_]+)`", section(text)) if token in modules}


def problems(doc_text: str, modules: dict[str, str]) -> list[str]:
    listed = named(doc_text, modules)
    found = []
    missing = sorted(never_mention_governance(modules) - listed)
    if missing:
        found.append("entries with no mention of governance that the section does not name: " + ", ".join(missing))
    stale = sorted(listed - entries(modules))
    if stale:
        found.append("modules the section names that are not command-line entries: " + ", ".join(stale))
    return found


class StandaloneEntryList(unittest.TestCase):
    def test_hold_document_names_every_entry_that_never_mentions_the_hold(self):
        modules = sources()
        self.assertEqual(problems(HOLD_DOC.read_text(encoding="utf-8"), modules), [])
        print("Every command-line entry that never mentions the hold is named in the hold document")

    def test_entry_scan_finds_both_kinds_of_entry(self):
        modules = sources()
        commands = dispatched(modules["cli"])
        # Reached only through `xenteck document-capture`; no guard of its own.
        self.assertEqual(commands.get("document_capture"), "document-capture")
        self.assertNotRegex(modules["document_capture"], GUARD)
        # Guard written without spaces, reached only as `python -m xenteck.mcp_http`.
        self.assertIn('if __name__=="__main__":', modules["mcp_http"])
        self.assertNotIn("mcp_http", commands)
        found = entries(modules)
        self.assertTrue({"document_capture", "mcp_http", "governance_control", "cli"} <= found)
        # A module with a main() that nothing runs as a command is not an entry.
        self.assertIn("def main(", modules["test_recipe"])
        self.assertNotIn("test_recipe", found)
        print("The entry scan found a dispatched-only entry and a guard written without spaces")

    def test_a_dropped_or_stale_name_is_reported(self):
        modules = sources()
        text = HOLD_DOC.read_text(encoding="utf-8")
        body = section(text)
        self.assertIn("audit_cli", named(text, modules))
        self.assertNotIn("workspace", entries(modules))
        dropped = text.replace(body, body.replace("`audit_cli`", "audit_cli"))
        self.assertIn("audit_cli", problems(dropped, modules)[0])
        stale = text.replace(body, body + "\n`workspace`\n")
        self.assertIn("workspace", problems(stale, modules)[-1])
        print("Dropping an entry from the hold document, or naming a module that is not an entry, was reported")


if __name__ == "__main__":
    unittest.main()
