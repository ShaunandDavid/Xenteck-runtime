import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest

try:
    import httpx
    from xenteck.mcp_http import HttpReadPeer,create_http_app
    from xenteck.mcp_reference import ReferencePolicy
except ImportError:
    HttpReadPeer=None

TOKEN="synthetic-streamable-mcp-operator-token"
URL="http://127.0.0.1:8877/mcp"


@unittest.skipIf(HttpReadPeer is None,"optional MCP dependencies not installed")
class HttpMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_transport_protocol_reconnect_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"fixture.txt").write_text("mcp HTTP fixture")
            app=create_http_app(d,TOKEN)
            async with app.router.lifespan_context(app):
                transport=httpx.ASGITransport(app=app)
                peer=HttpReadPeer(URL,TOKEN)
                self.assertNotIn(TOKEN,repr(peer))
                with self.assertRaises(PermissionError):
                    await peer.call("write_text",{"path":"fixture.txt"},transport=transport)
                for _ in range(2):
                    result=await peer.call("read_text",{"path":"fixture.txt"},transport=transport)
                    self.assertIn("mcp HTTP fixture",result.model_dump_json())
                with self.assertRaises(ValueError):
                    await peer.call("read_text",{"path":"../no"},transport=transport)
                with self.assertRaises(ValueError):
                    await peer.call("read_text",{"path":123},transport=transport)
                async with httpx.AsyncClient(transport=transport) as client:
                    self.assertEqual((await client.post(URL,json={})).status_code,401)
                    headers={"Authorization":"Bearer "+TOKEN,"Origin":"https://untrusted.test"}
                    response=await client.post(URL,json={},headers=headers)
                    self.assertEqual(response.status_code,403)

    async def test_rejects_remote_proxyable_and_credential_embedded_urls(self):
        for endpoint in ("https://example.test/mcp","http://localhost:8877/mcp","http://127.0.0.1:8877/mcp?q=x",
                         "http://operator@127.0.0.1:8877/mcp"):
            with self.assertRaises(ValueError):
                HttpReadPeer(endpoint,TOKEN)


    @unittest.skipUnless(os.environ.get("XENTECK_MCP_SOCKET_TEST")=="1","requires an external loopback socket")
    async def test_live_loopback_request(self):
        import uvicorn
        with tempfile.TemporaryDirectory() as temp, socket.socket() as listener:
            root = Path(temp)
            workspace = root / "work"
            workspace.mkdir()
            (workspace/"fixture.txt").write_text("live local HTTP")
            catalog = root / "references.json"
            catalog.write_text(json.dumps({"resources": {"notes": "fixture.txt"}}))
            listener.bind(("127.0.0.1",0))
            port=listener.getsockname()[1]
            app=create_http_app(workspace,TOKEN,port=port,catalog=catalog)
            server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,access_log=False,log_level="warning"))
            child=asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if child.done():
                            child.result()
                            self.fail("MCP server exited before accepting requests")
                        await asyncio.sleep(.02)
                peer=HttpReadPeer(f"http://127.0.0.1:{port}/mcp",TOKEN)
                result=await peer.call("read_text",{"path":"fixture.txt"})
                self.assertIn("live local HTTP",result.model_dump_json())
                policy = ReferencePolicy(frozenset({"notes"}))
                first = await peer.reference(policy, "read", "notes")
                self.assertEqual(first["text"], "live local HTTP")
                self.assertTrue(first["untrusted"])
                self.assertEqual(await peer.reference(policy, "read", "notes"), first)
            finally:
                server.should_exit=True
                await asyncio.wait_for(child,5)
