"""Validate one existing read-only MCP call against same-session schema evidence."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock

try:
    import httpx
    from mcp import types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from xenteck.mcp_http import HttpReadPeer, OperatorBearer
    from xenteck.mcp_local import LocalPeer, approved_call
    from xenteck.mcp_tool_review import inspect_tool
    from xenteck.workspace import Workspace
except ImportError:
    Server = None


_NAME = "read_text"
_DATA = "confined pinned MCP fixture"
_SCHEMA = {"type": "object", "properties": {"path": {"type": "string", "maxLength": 24}},
           "required": ["path"], "additionalProperties": False}
_TOKEN = "synthetic-tool-pin-session-token-only"


def fixture(root, observe, variant):
    server = Server("disposable-pinned-read-fixture")

    @server.list_tools()
    async def listing(req: types.ListToolsRequest) -> types.ListToolsResult:
        cursor = req.params.cursor if req.params else None
        observe(["list", cursor])
        schema = _SCHEMA | ({"title": "Changed contract"} if variant == "drift" else {})
        selected = types.Tool(name=_NAME, inputSchema=schema)
        if cursor is None:
            rows = [selected] if variant == "duplicate" else [types.Tool(name="other", inputSchema=_SCHEMA)]
            return types.ListToolsResult(tools=rows, nextCursor="page-two")
        return types.ListToolsResult(tools=[selected],
                                     nextCursor="page-two" if variant == "repeat" else None)

    @server.call_tool()
    async def read(name, arguments):
        observe(["call", name, arguments])
        if name != _NAME:
            raise ValueError("not a fixture read")
        return [types.TextContent(type="text", text=await Workspace(root).read(arguments["path"]))]

    return server


async def stdio(root, log, variant):
    def observe(row):
        with Path(log).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row) + "\n")

    server = fixture(root, observe, variant)
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


@unittest.skipIf(Server is None, "requires optional MCP SDK")
class PinnedMcpCall(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.work = self.base / "fixture"
        self.work.mkdir()
        (self.work / "note.txt").write_bytes(_DATA.encode())
        self.log = self.base / "requests.jsonl"
        self.arguments = {"path": "note.txt"}

    def peer(self, variant="valid", allowed=frozenset({_NAME})):
        return LocalPeer(sys.executable, (str(Path(__file__).resolve()), str(self.work),
                         str(self.log), variant), allowed)

    async def pin(self):
        peer = Mock(initialize=AsyncMock(), list_tools=AsyncMock(return_value=types.ListToolsResult(
            tools=[types.Tool(name=_NAME, inputSchema=_SCHEMA)])))
        return (await inspect_tool(peer, _NAME, None, verify=False))["input_schema_sha256"]

    def transcript(self):
        return [json.loads(row) for row in self.log.read_text().splitlines()] if self.log.exists() else []

    async def test_real_stdio_matches_pin_follows_pages_and_reads_once(self):
        pin = await self.pin()
        result = await self.peer().call(_NAME, self.arguments, expected_input_schema_sha256=pin)
        self.assertEqual([item.text for item in result.content], [_DATA])
        self.assertEqual(self.transcript(),
                         [["list", None], ["list", "page-two"], ["call", _NAME, self.arguments]])
        self.assertEqual((self.work / "note.txt").read_bytes(), _DATA.encode())
        print("Real MCP stdio dispatched one confined read after checking the pinned input schema")

    async def test_real_stdio_never_calls_on_pin_drift_duplicate_incomplete_or_invalid_input(self):
        pin = await self.pin()
        for variant in ("drift", "duplicate", "repeat"):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                await self.peer(variant).call(_NAME, self.arguments, expected_input_schema_sha256=pin)
        with self.assertRaises(ValueError):
            await self.peer().call(_NAME, {"path": "x" * 25}, expected_input_schema_sha256=pin)
        expected = [["list", None], ["list", "page-two"]] * 4
        self.assertEqual(self.transcript(), expected)
        for args in ({"path": "../note.txt"}, {"path": ".env"}, {"path": 1},
                     {"path": "note.txt", "extra": "value"}):
            with self.subTest(arguments=args), self.assertRaises(ValueError):
                await self.peer().call(_NAME, args, expected_input_schema_sha256=pin)
        with self.assertRaises(ValueError):
            await self.peer().call(_NAME, self.arguments, expected_input_schema_sha256="not-a-pin")
        with self.assertRaises(PermissionError):
            await self.peer(allowed=frozenset()).call(_NAME, self.arguments, expected_input_schema_sha256=pin)
        self.assertEqual(self.transcript(), expected)

    async def test_authenticated_streamable_http_checks_pin_and_retains_unpinned_read(self):
        pin = await self.pin()
        events = []
        manager = StreamableHTTPSessionManager(app=fixture(self.work, events.append, "valid"),
                                               json_response=True, stateless=True)
        transport = httpx.ASGITransport(app=OperatorBearer(manager.handle_request, _TOKEN))
        peer = HttpReadPeer("http://127.0.0.1:8877/mcp", _TOKEN)
        async with manager.run():
            with self.assertRaises(ValueError):
                await peer.call(_NAME, self.arguments, expected_input_schema_sha256="0" * 64,
                                transport=transport)
            self.assertEqual(events, [["list", None], ["list", "page-two"]])
            for choice in (pin, None):
                result = await peer.call(_NAME, self.arguments, expected_input_schema_sha256=choice,
                                         transport=transport)
                self.assertEqual([item.text for item in result.content], [_DATA])
        self.assertEqual(events, [["list", None], ["list", "page-two"]] +
                         [["list", None], ["list", "page-two"], ["call", _NAME, self.arguments]] * 2)

    async def test_approved_dispatch_uses_local_snapshot_not_mutated_arguments(self):
        pin = await self.pin()
        changed = dict(self.arguments)

        async def list_tools():
            changed["path"] = "different.txt"
            return types.ListToolsResult(tools=[types.Tool(name=_NAME, inputSchema=_SCHEMA)])

        def result():
            return types.CallToolResult(content=[types.TextContent(type="text", text=_DATA)])

        session = Mock(initialize=AsyncMock(), list_tools=AsyncMock(side_effect=list_tools),
                       call_tool=AsyncMock(return_value=result()))
        error, observed = await approved_call(session, _NAME, changed, expected_input_schema_sha256=pin)
        self.assertIsNone(error)
        self.assertEqual(observed.content[0].text, _DATA)
        session.call_tool.assert_awaited_once_with(_NAME, self.arguments)


if __name__ == "__main__":
    asyncio.run(stdio(*sys.argv[1:]))
