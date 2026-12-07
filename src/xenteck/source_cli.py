"""Operator source navigation and isolated candidate operations without a model or ledger."""
import argparse
import asyncio
import json
import sys

from .move_preview import preview_move
from .source_rank import LANGUAGE_SUFFIXES
from .workspace import Workspace


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck source")
    parser.add_argument("--workspace", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    symbols = commands.add_parser("symbols", help="Find Python class/function declarations")
    symbols.add_argument("name")
    symbols.add_argument("--directory", default=".")
    uses = commands.add_parser("uses", help="Find unresolved Python name and attribute reads")
    uses.add_argument("name")
    uses.add_argument("--directory", default=".")
    move = commands.add_parser("move-preview", help="Preview or recheck a move without changing files")
    move.add_argument("source")
    move.add_argument("destination")
    move.add_argument("--expect", help="Recheck the exact earlier preview SHA-256")
    move_stage = commands.add_parser("move-stage", help="Stage reviewed move bytes in a new private candidate")
    move_stage.add_argument("source")
    move_stage.add_argument("destination")
    move_stage.add_argument("--expect", required=True, help="Exact earlier move preview SHA-256")
    move_stage.add_argument("--output", required=True, help="Absolute fresh private candidate directory")
    move_stage.add_argument("--before", action="store_true", help="Prepare an explicit reversible move candidate")
    move_candidate = commands.add_parser("move-candidate", help="Review or enact one private candidate transition")
    move_candidate.add_argument("candidate", help="Absolute prepared candidate directory")
    move_candidate.add_argument("direction", choices=("forward", "reverse"))
    move_candidate.add_argument("--expect", help="Enact only the exact candidate transition review SHA-256")
    build = commands.add_parser("compile-python", help="Compile explicit Python files without importing or executing")
    build.add_argument("paths", nargs="+", help="One to sixteen visible relative .py files")
    lint = commands.add_parser("lint-python", help="Check one pinned Python source file with isolated Ruff")
    lint.add_argument("path")
    lint.add_argument("--sha256", required=True, help="Exact source digest from compile-python or source discovery")
    formatter = commands.add_parser("format-python", help="Check pinned Python formatting without writing")
    formatter.add_argument("path")
    formatter.add_argument("--sha256", required=True, help="Exact source digest from compile-python or source discovery")
    preflight = commands.add_parser("preflight-python", help="Preview or check up to four exact Python files")
    preflight.add_argument("paths", nargs="+", help="One to four visible relative .py files")
    preflight.add_argument("--expect", help="Exact preflight SHA-256; omit to preview without Docker")
    imports = commands.add_parser("imports", help="List a Python file's static imports")
    imports.add_argument("path")
    forward = commands.add_parser("dependencies", help="Trace static local Python candidates from one pinned file")
    forward.add_argument("path")
    forward.add_argument("--import-root", required=True, help="Visible directory relative to workspace, or .")
    forward.add_argument("--sha256", required=True, help="Exact source digest")
    walk = commands.add_parser("dependency-walk", help="Walk a bounded pinned Python local dependency graph")
    walk.add_argument("path")
    walk.add_argument("--import-root", required=True)
    walk.add_argument("--sha256", required=True)
    walk.add_argument("--depth", type=int, choices=(1, 2, 3), required=True)
    impact = commands.add_parser("impact-python", help="Trace who imports one pinned Python file")
    impact.add_argument("path")
    impact.add_argument("--import-root", required=True)
    impact_scope = impact.add_mutually_exclusive_group(required=True)
    impact_scope.add_argument("--scan", help="Visible subtree under the import root, or .")
    impact_scope.add_argument("--file", action="append", nargs=2, metavar=("PATH", "SHA256"),
                              help="Exactly pinned workspace file; repeat up to sixteen times")
    impact.add_argument("--sha256", required=True, help="Exact target file digest")
    impact.add_argument("--depth", type=int, choices=(1, 2, 3), default=2)
    impact.add_argument("--expect", help="Recheck a previous exact impact review digest")
    importers = commands.add_parser("importers", help="Find unresolved absolute imports of a Python module")
    importers.add_argument("module")
    importers.add_argument("--directory", default=".")
    line = commands.add_parser("line", help="Read one complete line pinned to a source SHA-256")
    line.add_argument("path")
    line.add_argument("number")
    line.add_argument("--sha256", required=True)
    page = commands.add_parser("page", help="Read a bounded page from a large UTF-8 file")
    page.add_argument("path")
    page.add_argument("--cursor", default="")
    exact = commands.add_parser("matches", help="Page exact local literal occurrences with source pins")
    exact.add_argument("literal")
    exact.add_argument("--directory", default=".")
    exact.add_argument("--language", choices=sorted(LANGUAGE_SUFFIXES))
    exact.add_argument("--limit", type=int, default=12)
    exact.add_argument("--after", type=int, default=0, help="The last page's next_after")
    exact.add_argument("--expect", help="Exact initial snapshot SHA-256 required for a later page")
    ranked = commands.add_parser("rank", help="Rank files and source lines by lexical matches")
    ranked.add_argument("query")
    ranked.add_argument("--directory", default=".")
    ranked.add_argument("--language", choices=sorted(LANGUAGE_SUFFIXES),
                        help="Search only files with extensions in this language family")
    vector_bind = commands.add_parser("vector-bind", help="Bind one source line without showing its text")
    vector_bind.add_argument("path")
    vector_bind.add_argument("number", type=int)
    commands.add_parser("vector-rank", help="Rank bound source sites using synthetic vectors from stdin")
    syntax = commands.add_parser("syntax", help="Inspect a single JS/TS file using an enrolled local parser")
    syntax.add_argument("path")
    syntax.add_argument("--enrollment", required=True)
    syntax.add_argument("--sha256", help="Require the exact source digest from an earlier search")
    typecheck = commands.add_parser("typecheck-ts", help="Review or type-check up to eight selected TypeScript files")
    typecheck.add_argument("paths", nargs="+", help="Explicit relative .ts files, including selected local dependencies")
    typecheck.add_argument("--expect", help="Exact TypeScript snapshot SHA-256; omit to preview")
    typecheck.add_argument("--enrollment", help="Private separate no-emit type-checker enrollment")
    references = commands.add_parser("references-ts", help="Find selected TypeScript symbol locations")
    references.add_argument("paths", nargs="+", help="Explicit relative .ts files")
    references.add_argument("--anchor", required=True, help="Selected .ts path containing the identifier")
    references.add_argument("--line", required=True, type=int)
    references.add_argument("--column", required=True, type=int, help="One-based UTF-16 column")
    references.add_argument("--expect", help="Exact sources and anchor SHA-256; omit to preview")
    references.add_argument("--enrollment", help="Private separate TypeScript references image enrollment")
    js_deps = commands.add_parser("js-dependencies", help="Review exact local JS/TS import candidates without resolving packages")
    js_deps.add_argument("path")
    js_deps.add_argument("--enrollment", required=True)
    js_deps.add_argument("--sha256", required=True, help="Exact source digest")
    js_trail = commands.add_parser("js-dependency-trail", help="Trace a bounded trail of pinned local JS/TS candidates")
    js_trail.add_argument("path")
    js_trail.add_argument("--enrollment", required=True)
    js_trail.add_argument("--sha256", required=True, help="Exact starting source digest")
    js_trail.add_argument("--depth", type=int, choices=(1, 2, 3), required=True)
    js_trail.add_argument("--max-files", type=int, choices=range(1, 7), default=4)
    guidance = commands.add_parser("guidance", help="Preview the bounded AGENTS.md context for one directory")
    guidance.add_argument("--directory", default=".")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        if args.command == "symbols":
            result = asyncio.run(workspace.python_symbols(args.directory, args.name))
        elif args.command == "uses":
            result = asyncio.run(workspace.python_uses(args.directory, args.name))
        elif args.command == "move-preview":
            result = preview_move(workspace, args.source, args.destination, args.expect)
        elif args.command == "move-stage":
            from .move_candidate import stage_move
            result = stage_move(workspace, args.source, args.destination, args.expect, args.output, before=args.before)
        elif args.command == "move-candidate":
            from .move_transition import transition
            result = transition(workspace, args.candidate, args.direction, args.expect)
        elif args.command == "compile-python":
            from .python_compile import compile_selected
            result = compile_selected(workspace, args.paths)
        elif args.command == "lint-python":
            from .python_lint import lint_source
            result = asyncio.run(lint_source(workspace, args.path, args.sha256))
        elif args.command == "format-python":
            from .python_lint import format_source
            result = asyncio.run(format_source(workspace, args.path, args.sha256))
        elif args.command == "preflight-python":
            from .python_preflight import preflight
            result = asyncio.run(preflight(workspace, args.paths, args.expect))
        elif args.command == "imports":
            result = asyncio.run(workspace.python_imports(args.path))
        elif args.command == "dependencies":
            from .python_dependencies import dependencies
            result = dependencies(workspace, args.path, args.import_root, args.sha256)
        elif args.command == "dependency-walk":
            from .python_dependencies import dependency_walk
            result = dependency_walk(workspace, args.path, args.import_root, args.sha256, args.depth)
        elif args.command == "impact-python":
            from .python_impact import review_impact
            result = review_impact(workspace, args.path, args.import_root, args.scan, args.sha256,
                                   args.depth, expect=args.expect, selected=args.file)
        elif args.command == "importers":
            from .python_navigation import python_importers
            result = asyncio.run(python_importers(workspace, args.directory, args.module))
        elif args.command == "line":
            result = asyncio.run(workspace.source_line(args.path, args.number, args.sha256))
        elif args.command == "page":
            result = asyncio.run(workspace.text_page(args.path, args.cursor))
        elif args.command == "syntax":
            from .js_syntax import inspect_source
            result = asyncio.run(inspect_source(workspace, args.path, args.enrollment, args.sha256))
        elif args.command == "typecheck-ts":
            from .typescript_check import check
            result = asyncio.run(check(workspace, args.paths, expect=args.expect, enrollment=args.enrollment))
        elif args.command == "references-ts":
            from .typescript_references import references
            result = asyncio.run(references(workspace, args.paths, args.anchor, args.line, args.column,
                                            expect=args.expect, enrollment=args.enrollment))
        elif args.command == "js-dependencies":
            from .js_dependencies import dependencies
            result = asyncio.run(dependencies(workspace, args.path, args.enrollment, args.sha256))
        elif args.command == "js-dependency-trail":
            from .js_dependencies import dependency_trail
            result = asyncio.run(dependency_trail(workspace, args.path, args.enrollment, args.sha256,
                                                  args.depth, args.max_files))
        elif args.command == "vector-bind":
            from .source_vectors import bind
            result = asyncio.run(bind(workspace, args.path, args.number))
        elif args.command == "vector-rank":
            from .source_vectors import MAX_INPUT_BYTES, rank
            result = asyncio.run(rank(workspace, sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)))
        elif args.command == "matches":
            from .source_matches import matches
            result = matches(workspace, args.directory, args.literal, language=args.language,
                             limit=args.limit, after=args.after, expect=args.expect)
        elif args.command == "rank":
            result = asyncio.run(workspace.rank_source(args.directory, args.query, args.language))
        else:
            from .project_guidance import resolve
            result = resolve(workspace, args.directory)
        print(json.dumps(result, ensure_ascii=True))
        if args.command == "references-ts":
            return {"preview_no_docker": 0, "selected_symbol": 0, "no_selected_symbol": 1,
                    "syntax_errors": 2}[result["status"]]
        if args.command == "typecheck-ts":
            return {"preview_no_docker": 0, "clean": 0, "type_errors": 1, "unsupported_diagnostic": 2}[result["status"]]
        if args.command == "preflight-python":
            return {"preview": 0, "clean": 0, "findings": 1, "incomplete": 2}[result["state"]]
        if args.command == "format-python":
            return 0 if result["state"] == "formatted" else 1
        if args.command == "lint-python":
            return 0 if result["state"] == "clean" else 1
        return 1 if args.command == "compile-python" and result["state"] == "rejected" else 0
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
