"""MCP stdio for operator-configured peers and a read-only workspace server."""
import asyncio
from dataclasses import dataclass
import hmac
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from . import governed_surface
from .governed_surface import check_connector, connector_operation, peer_enrollment_field, peer_operation
from .mcp_tool_review import input_contract, input_schema_pin, select_listed_tool
from .workspace import Workspace, workspace_path_parts


@dataclass(frozen=True)
class LocalPeer:
    """Construction is operator-only. Never use a command from model or tool content."""
    command: str
    args: tuple[str, ...]
    allowed_tools: frozenset[str]
    timeout: float = 8.0
    # Working directory of the peer process. Leave it outside any task workspace: a
    # "python -m" peer imports modules from its working directory.
    cwd: str | None = None
    _enrollment: tuple | None = peer_enrollment_field()

    def __post_init__(self):
        if not Path(self.command).is_absolute() or not 0 < self.timeout <= 30:
            raise ValueError("configure an absolute operator-supplied executable and bounded timeout")
        if self.cwd is not None and not Path(self.cwd).is_absolute():
            raise ValueError("configure an absolute peer working directory")

    @peer_operation
    async def call(self, name, arguments, *, expected_input_schema_sha256=None, before_call=None):
        if name not in self.allowed_tools:
            raise PermissionError("MCP tool not approved by operator")
        arguments = checked_call_input(name, arguments, expected_input_schema_sha256)
        params = StdioServerParameters(command=self.command, args=list(self.args), cwd=self.cwd)
        failure, result = None, None
        async with asyncio.timeout(self.timeout):
            check_connector()
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    failure, result = await approved_call(session, name, arguments,
                                                          expected_input_schema_sha256=expected_input_schema_sha256,
                                                          before_call=before_call)
        if failure:
            raise ValueError(failure)
        return result


def checked_call_input(name, arguments, pin):
    # A pin may name any enrolled tool: the seat pins every MCP tool it offers.
    if pin is not None and not input_schema_pin(pin):
        raise ValueError("invalid input schema pin")
    if (type(arguments) is not dict or len(arguments) > 16 or any(
            type(key) is not str or type(value) is not str or len(value) > 1024
            or len(value.encode("utf-8")) > 1024 for key, value in arguments.items())):
        raise ValueError("tool arguments outside supported schema")
    if name == "read_text":
        if set(arguments) != {"path"}:
            raise ValueError("read_text requires one path")
        workspace_path_parts(arguments["path"])
    return arguments.copy()


@connector_operation
async def approved_call(session, name, arguments, *, expected_input_schema_sha256=None, before_call=None):
    """Contract checks for a caller's pre-authorized tool, never a scope grant.

    before_call, when given, runs after every check and immediately before the call is
    sent, so a caller can refuse at the last moment (the seat checks for a governance hold).
    """
    pin = expected_input_schema_sha256
    try:
        arguments = checked_call_input(name, arguments, pin)
        found = await select_listed_tool(session, name)
        schema = found.inputSchema
        properties, required = schema.get("properties", {}), schema.get("required", [])
        if (type(properties) is not dict or type(required) is not list or
                any(type(key) is not str for key in required) or len(set(required)) != len(required)
                or set(arguments) != set(required) or any(
                    type(properties.get(key)) is not dict or properties[key].get("type") != "string"
                    for key in arguments)):
            raise ValueError("tool arguments outside supported schema")
        if pin is not None:
            contract, actual = input_contract(name, schema)
            if not hmac.compare_digest(pin, actual):
                raise ValueError("peer input schema pin changed")
            for field in contract["fields"]:
                if field["name"] in arguments:
                    size = len(arguments[field["name"]])
                    if not field.get("minLength", 0) <= size <= field.get("maxLength", 4096):
                        raise ValueError("tool argument outside pinned length bounds")
    except (OSError, ValueError):
        return "MCP tool contract or input refused", None
    if before_call is not None:
        before_call()
    check_connector()
    result = await session.call_tool(name, arguments)
    if result.isError:
        return "MCP tool reported an error", None
    if len(result.model_dump_json().encode()) > 80_000:
        return "MCP output exceeds limit", None
    return None, result


def create_server(workspace, *, catalog=None, allow_path_tool=True, **options):
    from .mcp_reference import register

    root = Workspace(workspace)
    gate = governed_surface.selected_gate(None, outside=root.root)
    peer = FastMCP("XenTeck workspace",**options)

    async def read_text(path: str) -> str:
        """Read UTF-8 text from the workspace configured by the operator."""
        try:
            check_connector()
            return await root.read(path)
        except (ValueError, OSError):
            raise ValueError("file unavailable under workspace policy") from None

    if allow_path_tool:
        peer.tool()(governed_surface.connector_handler(gate, read_text))
    register(peer, root, catalog, gate=gate)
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
