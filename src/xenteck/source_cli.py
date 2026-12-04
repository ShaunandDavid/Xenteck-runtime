"""Direct operator access to read-only source navigation without a model or ledger."""
import argparse
import asyncio
import json

from .workspace import Workspace


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck source")
    parser.add_argument("--workspace", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    symbols = commands.add_parser("symbols", help="Find Python class/function declarations")
    symbols.add_argument("name")
    symbols.add_argument("--directory", default=".")
    imports = commands.add_parser("imports", help="List a Python file's static imports")
    imports.add_argument("path")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        if args.command == "symbols":
            result = asyncio.run(workspace.python_symbols(args.directory, args.name))
        else:
            result = asyncio.run(workspace.python_imports(args.path))
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
