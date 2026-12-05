"""Real SDK stdio schema review, without executing an advertised tool."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, Mock

try:
    from mcp import types
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    from xenteck.mcp_tool_review import inspect_tool
except ImportError:
    Server = None


_SELECTED = "read_text"
_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"path": {"type": "string", "maxLength": 64,
                            "description": "hidden-input-description-fixture"}},
    "required": ["path"], "title": "hidden-input-title-fixture",
}


def row(name=_SELECTED, **changes):
    return types.Tool(name=name, inputSchema=(_SCHEMA | changes),
                      description="hidden tool metadata fixture")


def page(*rows, cursor=None):
    return types.ListToolsResult(tools=list(rows), nextCursor=cursor)


async def fixture(log, variant):
    server = Server("disposable-tool-contract-fixture")

    def record(data):
        with Path(log).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(data) + "\n")

    @server.list_tools()
    async def tools(request: types.ListToolsRequest) -> types.ListToolsResult:
        cursor = request.params.cursor if request.params else None
        record(["tools/list", cursor])
        print("hidden-other-peer-stderr-fixture", file=sys.stderr)
        if cursor is None:
            return page(row("other_private_tool"), cursor="hidden-cursor-two")
        if cursor == "hidden-cursor-two":
            schema = {} if variant == "normal" else {"required": []}
            return page(row(**schema), cursor="hidden-cursor-three")
        return page(row("other_final_tool"))

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        record(["tools/call", name])
        raise RuntimeError("fixture must not be invoked")

    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


@unittest.skipIf(Server is None, "requires optional MCP SDK")
class ToolContractReview(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.registry = self.folder / "peers.json"
        self.log = self.folder / "requests.jsonl"

    def configure(self, pin=None, variant="normal"):
        config = {"fixture": {"executable": sys.executable,
                              "argv": [str(Path(__file__).resolve()), str(self.log), variant],
                              "tools": {_SELECTED: pin}}}
        self.registry.write_text(json.dumps(config), encoding="utf-8")
        self.registry.chmod(0o600)

    def cli(self, operation, name=_SELECTED, path=None):
        return subprocess.run([sys.executable, "-m", "xenteck.mcp_reference", "--registry",
                               str(path if path is not None else self.registry), "--peer", "fixture",
                               operation, name], capture_output=True, text=True, timeout=10)

    def no_report(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(str(self.folder), result.stderr)
        self.assertNotIn("hidden", result.stderr)

    def expected_pages(self, count):
        expected = [["tools/list", None], ["tools/list", "hidden-cursor-two"],
                    ["tools/list", "hidden-cursor-three"]]
        self.assertEqual([json.loads(line) for line in self.log.read_text().splitlines()],
                         expected * count)

    async def test_real_stdio_cli_previews_verifies_and_refuses_drift_without_calls(self):
        self.configure()
        initial = self.registry.read_bytes()
        preview = await asyncio.to_thread(self.cli, "tool-preview")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        expected_digest = sha256(json.dumps({"version": 1, "tool": _SELECTED, "inputSchema": _SCHEMA},
                                   sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(json.loads(preview.stdout), {
            "version": 1, "tool": "read_text", "input_schema": {"additional_properties": False,
                "fields": [{"name": "path", "type": "string", "required": True, "maxLength": 64}]},
            "input_schema_sha256": expected_digest, "pin_status": "not_pinned",
            "untrusted": True, "execution_authorized": False,
        })
        self.assertEqual(self.registry.read_bytes(), initial)
        self.assertEqual(preview.stderr, "")
        self.configure(expected_digest)
        verified = await asyncio.to_thread(self.cli, "tool-verify")
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertEqual(json.loads(verified.stdout)["pin_status"], "match")
        self.configure(expected_digest, "drift")
        self.no_report(await asyncio.to_thread(self.cli, "tool-verify"))
        changed = await asyncio.to_thread(self.cli, "tool-preview")
        self.assertEqual(changed.returncode, 0, changed.stderr)
        self.assertEqual(json.loads(changed.stdout)["pin_status"], "changed")
        self.assertNotEqual(json.loads(changed.stdout)["input_schema_sha256"], expected_digest)
        self.expected_pages(4)
        print("Real MCP stdio reviewed a pinned advertised tool without unlisted output or tool calls")

    async def test_unenrolled_unpinned_or_unsafe_registry_never_launches_peer(self):
        self.configure()
        self.no_report(await asyncio.to_thread(self.cli, "tool-preview", "other_private_tool"))
        self.no_report(await asyncio.to_thread(self.cli, "tool-verify"))
        self.registry.chmod(0o644)
        self.no_report(await asyncio.to_thread(self.cli, "tool-preview"))
        self.registry.chmod(0o600)
        alias = self.folder / "alias.json"
        alias.symlink_to(self.registry)
        self.no_report(await asyncio.to_thread(self.cli, "tool-preview", _SELECTED, alias))
        raw = self.registry.read_bytes()
        self.registry.write_bytes(raw.replace(b'"read_text": null', b'"read_text": null,"read_text": null'))
        self.no_report(await asyncio.to_thread(self.cli, "tool-preview"))
        self.assertFalse(self.log.exists())

    async def test_duplicate_unsupported_missing_and_incomplete_selected_listings_fail(self):
        alternatives = (
            ([page(row(), row())], "more than once"),
            ([page(row(), cursor="next"), page(row())], "more than once"),
            ([page(row(), cursor="repeat"), page(cursor="repeat")], "invalid peer tool pagination"),
            ([page(row(), cursor="\n")], "invalid peer tool pagination"),
            ([page(row(), cursor="α" * 257)], "invalid peer tool pagination"),
            ([page(row(), cursor="0"), *[page(cursor=str(i)) for i in range(1, 8)]], "did not terminate"),
            ([page(row("different"))], "not found"),
            ([page(row(properties={"path": {"type": "integer"}}))], "unsupported peer tool input field"),
            ([page(row(required=["path", "path"]))], "unsupported peer tool input fields"),
            ([page(row(**{"$ref": "#/definitions/unsafe"}))], "unsupported peer tool input schema"),
            ([page(*(row("other") for _ in range(129)))], "listing exceeds limit"),
            ([page(types.Tool(name="other", inputSchema={}, description="X" * 32768))], "listing exceeds limit"),
        )
        for i, (frames, error) in enumerate(alternatives):
            with self.subTest(case=i):
                session = Mock(initialize=AsyncMock(), list_tools=AsyncMock(side_effect=frames), call_tool=AsyncMock())
                with self.assertRaisesRegex(ValueError, error):
                    await inspect_tool(session, _SELECTED, None, verify=False)
                session.initialize.assert_awaited_once()
                session.call_tool.assert_not_awaited()


if __name__ == "__main__":
    asyncio.run(fixture(*sys.argv[1:]))
