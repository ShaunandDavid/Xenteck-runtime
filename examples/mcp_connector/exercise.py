"""Review and deliberately call the trusted in-repository MCP author example."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent

from xenteck.governed_surface import check_connector, connector_operation
from xenteck.mcp_local import approved_call
from xenteck.mcp_tool_review import input_schema_pin, inspect_tool

# These choices belong to the operator's runner, never to server advertisements.
TOOL = "read_text"
VIRTUAL_PATHS = ("starter.txt", "maintenance.txt")
PEER = Path(__file__).resolve().with_name("catalog_peer.py")


@connector_operation
async def exercise(action, revision, name=None, pin=None):
    if action not in {"review", "read"} or revision not in {"baseline", "revised"}:
        raise ValueError("select a fixed demonstration action and revision")
    if action == "read" and (name not in VIRTUAL_PATHS or not input_schema_pin(pin)):
        raise ValueError("select an allowlisted manual and a reviewed input schema digest")
    with TemporaryDirectory(prefix="xenteck-mcp-demo-") as cwd:
        params = StdioServerParameters(
            command="/usr/bin/env", args=["-i", str(Path(sys.executable).absolute()),
                                          "-I", "-S", "-X", "utf8", str(PEER), revision],
            cwd=cwd)
        async with asyncio.timeout(8):
            check_connector()
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    if action == "review":
                        output = await inspect_tool(session, TOOL, None, verify=False)
                    else:
                        error, output = await approved_call(session, TOOL, {"path": name},
                                                            expected_input_schema_sha256=pin)
        if action == "review":
            return output
        if error or output.structuredContent is not None or len(output.content) != 1:
            raise ValueError(error or "unexpected fixture response")
        item = output.content[0]
        if not isinstance(item, TextContent) or not item.text.isprintable() or len(item.text) > 160:
            raise ValueError("unexpected fixture response")
        return {"tool": TOOL, "virtual_path": name, "input_schema_sha256": pin,
                "text": item.text, "untrusted": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", choices=("baseline", "revised"), default="baseline")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("review", help="List and fingerprint the contract without calling the peer tool")
    read = commands.add_parser("read", help="Read one fixed virtual manual against a separately reviewed digest")
    read.add_argument("name", choices=VIRTUAL_PATHS)
    read.add_argument("--expect", required=True)
    args = parser.parse_args()
    try:
        result = asyncio.run(exercise(args.action, args.revision, getattr(args, "name", None),
                                      getattr(args, "expect", None)))
    except (ValueError, OSError, TimeoutError) as exc:
        parser.exit(2, f"{exc}\n")
    except ExceptionGroup:
        parser.exit(2, "MCP fixture transport or contract unavailable\n")
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
