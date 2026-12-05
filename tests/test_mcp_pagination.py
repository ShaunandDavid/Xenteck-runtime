"""Validate bounded MCP listing with typed pages and a disposable SDK peer."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock, Mock, call

try:
    import httpx
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server
    from mcp import types
    from xenteck.mcp_reference import LocalReferences, ReferencePolicy, reference_request
except ImportError:
    Server = None

_ROOT = "xenteck-reference://workspace/"
_HOST = "http://127.0.0.1:8877/mcp"
_TOKEN = "fixture-reference-token-not-production"


def resource(name, *, prefix=_ROOT):
    return types.Resource(uri=prefix + name, name=name)


def page(*names, cursor=None):
    return types.ListResourcesResult(resources=[resource(name) for name in names], nextCursor=cursor)


def register_fixture(server, observed=None):
    @server.list_resources()
    async def list_resources(request: types.ListResourcesRequest) -> types.ListResourcesResult:
        cursor = request.params.cursor if request.params else None
        if observed is not None:
            observed.append(("resources", cursor))
        return {
            None: page("unlisted-one", cursor="resources-next"),
            "resources-next": page("manual", cursor="resources-end"),
            "resources-end": page("divider"),
        }[cursor]

    @server.list_prompts()
    async def list_prompts(request: types.ListPromptsRequest) -> types.ListPromptsResult:
        cursor = request.params.cursor if request.params else None
        if observed is not None:
            observed.append(("prompts", cursor))
        return {
            None: types.ListPromptsResult(prompts=[types.Prompt(name="unlisted-prompt")], nextCursor="prompts-next"),
            "prompts-next": types.ListPromptsResult(prompts=[types.Prompt(name="compare")]),
        }[cursor]


async def serve_stdio():
    server = Server("disposable-paged-reference-fixture")
    register_fixture(server)
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


@unittest.skipIf(Server is None, "requires the optional MCP dependencies")
class ReferencePagination(unittest.IsolatedAsyncioTestCase):
    async def test_multiple_pages_exact_uri_filter_and_early_stop(self):
        session = Mock(initialize=AsyncMock(), list_prompts=AsyncMock(), list_resources=AsyncMock(side_effect=[
            types.ListResourcesResult(resources=[resource("manual", prefix="https://example.invalid/")],
                                      nextCursor="α-opaque"),
            page("manual", "not-enrolled", cursor="not-needed"),
        ]))
        result = await reference_request(session, ReferencePolicy(frozenset({"manual"})), "discover")
        self.assertEqual(result, {"resources": ["manual"], "prompts": []})
        session.initialize.assert_awaited_once()
        session.list_prompts.assert_not_awaited()
        self.assertEqual(session.list_resources.await_args_list, [
            call(), call(params=types.PaginatedRequestParams(cursor="α-opaque")),
        ])

    async def test_invalid_and_repeated_cursors_never_return_partial_discovery(self):
        for cursors in ([""], ["invalid\nnext"], ["α" * 257], ["opaque-private", "opaque-private"]):
            with self.subTest(cursors=cursors):
                session = Mock(initialize=AsyncMock(), list_resources=AsyncMock(side_effect=[
                    page("manual", cursor=cursor) for cursor in cursors
                ]))
                with self.assertRaisesRegex(ValueError, "^invalid peer reference pagination cursor$"):
                    await reference_request(session, ReferencePolicy(frozenset({"manual", "absent"})), "discover")
                self.assertEqual(session.list_resources.await_count, len(cursors))

    async def test_page_budget_and_payload_bounds_fail_closed(self):
        from xenteck.mcp_reference import _MAX_DISCOVERY_PAGES
        session = Mock(initialize=AsyncMock(), list_resources=AsyncMock(side_effect=[
            page("manual", cursor=f"page-{i}") for i in range(_MAX_DISCOVERY_PAGES + 1)
        ]))
        with self.assertRaisesRegex(ValueError, "exceeded its page limit"):
            await reference_request(session, ReferencePolicy(frozenset({"manual", "not-found"})), "discover")
        self.assertEqual(session.list_resources.await_count, _MAX_DISCOVERY_PAGES)
        oversized = types.Resource(uri=_ROOT + "manual", name="manual", description="z" * 32768)
        session = Mock(initialize=AsyncMock(), list_resources=AsyncMock(side_effect=[
            page(cursor="later"), types.ListResourcesResult(resources=[oversized])
        ]))
        with self.assertRaisesRegex(ValueError, "response exceeds limit"):
            await reference_request(session, ReferencePolicy(frozenset({"manual"})), "discover")

    async def test_real_stdio_peer_finds_late_resources_and_prompts_and_proves_absence(self):
        peer = LocalReferences(sys.executable, (str(Path(__file__).resolve()),),
                               ReferencePolicy(frozenset({"manual", "absent"}), frozenset({"compare"})))
        self.assertEqual(await peer.request("discover"), {"resources": ["manual"], "prompts": ["compare"]})
        with self.assertRaises(PermissionError):
            await peer.request("read", "unlisted-one")
        print("Real MCP stdio followed enrolled resource and prompt pages without gaining read authority")

    async def test_authenticated_streamable_http_discovers_only_enrolled_names(self):
        from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
        from xenteck.mcp_http import HttpReadPeer, OperatorBearer

        server = Server("disposable-http-paged-fixture")
        observed = []
        register_fixture(server, observed)
        manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
        transport = httpx.ASGITransport(app=OperatorBearer(manager.handle_request, _TOKEN))
        async with manager.run():
            peer = HttpReadPeer(_HOST, _TOKEN)
            scope = ReferencePolicy(frozenset({"manual", "absent"}), frozenset({"compare"}))
            self.assertEqual(await peer.reference(scope, "discover", transport=transport),
                             {"resources": ["manual"], "prompts": ["compare"]})
            async with httpx.AsyncClient(transport=transport) as unauthenticated:
                self.assertEqual((await unauthenticated.post(_HOST, json={})).status_code, 401)
        self.assertEqual(observed, [
            ("resources", None), ("resources", "resources-next"), ("resources", "resources-end"),
            ("prompts", None), ("prompts", "prompts-next"),
        ])


if __name__ == "__main__":
    asyncio.run(serve_stdio())
