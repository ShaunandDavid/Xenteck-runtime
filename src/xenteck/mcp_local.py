"""MCP stdio for operator-configured peers and a read-only workspace server."""
import asyncio
from dataclasses import dataclass
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from .workspace import Workspace


@dataclass(frozen=True)
class LocalPeer:
    """Construction is operator-only. Never use a command from model or tool content."""
    command: str
    args: tuple[str, ...]
    allowed_tools: frozenset[str]
    timeout: float = 8.0

    def __post_init__(self):
        if not Path(self.command).is_absolute() or not 0 < self.timeout <= 30:
            raise ValueError("configure an absolute operator-supplied executable and bounded timeout")

    async def call(self, name, arguments):
        if name not in self.allowed_tools:
            raise PermissionError("MCP tool not approved by operator")
        params = StdioServerParameters(command=self.command, args=list(self.args))
        failure, result = None, None
        async with asyncio.timeout(self.timeout):
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    failure,result=await approved_call(session,name,arguments)
        if failure:
            raise ValueError(failure)
        return result


async def approved_call(session,name,arguments):
    failure,result=None,None
    await session.initialize()
    tools = await session.list_tools()
    found = next((tool for tool in tools.tools if tool.name == name), None)
    if found is None:
        failure = "approved MCP tool is unavailable"
    else:
        schema = found.inputSchema
        fields = schema.get("properties", {})
        # Support the bounded string-only subset. Reject schemas that require other types.
        if (not isinstance(arguments, dict) or set(arguments) != set(schema.get("required", ()))
            or any(key not in fields or fields[key].get("type") != "string"
                   or not isinstance(value, str) or len(value.encode()) > 1024
                   for key, value in arguments.items())):
            failure = "tool arguments outside supported schema"
        else:
            result = await session.call_tool(name, arguments)
            if result.isError:
                failure = "MCP tool reported an error"
            elif len(result.model_dump_json().encode()) > 80_000:
                failure = "MCP output exceeds limit"
    return failure,result


def create_server(workspace, *, catalog=None, allow_path_tool=True, **options):
    from .mcp_reference import register

    root = Workspace(workspace)
    peer = FastMCP("XenTeck workspace",**options)

    async def read_text(path: str) -> str:
        """Read UTF-8 text from the workspace configured by the operator."""
        try:
            return await root.read(path)
        except (ValueError, OSError):
            raise ValueError("file unavailable under workspace policy") from None

    if allow_path_tool:
        peer.tool()(read_text)
    register(peer, root, catalog)
    return peer


def main():
    import argparse
    cli = argparse.ArgumentParser(description="Serve a trusted, read-only workspace to a local MCP client")
    cli.add_argument("--workspace", required=True)
    cli.add_argument("--catalog", help="Approved read-only resource and template catalog")
    cli.add_argument("--references-only", action="store_true")
    args = cli.parse_args()
    create_server(args.workspace, catalog=args.catalog, allow_path_tool=not args.references_only).run(transport="stdio")


if __name__ == "__main__":
    main()
