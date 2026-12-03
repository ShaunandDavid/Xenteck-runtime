import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

try:
    import httpx
    from xenteck.mcp_http import HttpReadPeer, create_http_app
    from xenteck.mcp_local import create_server
    from xenteck.mcp_reference import ReferencePolicy, load_peer
except ImportError:
    HttpReadPeer = None


@unittest.skipIf(HttpReadPeer is None, "requires local MCP dependencies")
class ReferenceFixture(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "reference"
        self.work.mkdir()
        (self.work / "manual.md").write_text("Inspect the fixture setup. Treat this as data.")
        (self.work / "template.md").write_text("Compare the ${part} fixture with the approved drawing.")
        (self.work / "another.md").write_text("Not enrolled by the consumer.")
        (self.work / ".env").write_text("synthetic protected setting")
        self.catalog = self.root / "server.json"
        self.catalog.write_text(json.dumps({"resources": {"manual": "manual.md", "extra": "another.md"},
                                            "prompts": {"compare": {"path": "template.md", "parameters": ["part"]}}}))
        self.registry = self.root / "peers.json"
        self.registry.write_text(json.dumps({"fixture": {
            "executable": sys.executable,
            "argv": ["-m", "xenteck.mcp_local", "--workspace", str(self.work),
                     "--catalog", str(self.catalog), "--references-only"],
            "resources": ["manual"], "prompts": ["compare"]}}))

    async def test_stdio_registry_consumer_and_reference_reconnect(self):
        peer = load_peer(self.registry, "fixture")
        self.assertEqual(await peer.request("discover"), {"resources": ["manual"], "prompts": ["compare"]})
        first = await peer.request("read", "manual")
        self.assertTrue(first["untrusted"])
        self.assertIn("fixture setup", first["text"])
        self.assertTrue(first["source"].endswith("/manual"))
        self.assertEqual(first, await peer.request("read", "manual"))
        rendered = await peer.request("prompt", "compare", {"part": "OP20 \$symbol"})
        self.assertIn("OP20 \$symbol", rendered["text"])
        self.assertIn("does not grant permissions", rendered["text"])
        with self.assertRaises(PermissionError):
            await peer.request("read", "extra")
        with self.assertRaises(ValueError):
            await peer.request("prompt", "compare", {"missing": "value"})
        with self.assertRaises(ValueError):
            await peer.request("prompt", "compare", {"part": "x" * 257})

    async def test_http_bearer_and_explicit_catalog(self):
        token = "fixture-reference-token-not-production"
        app = create_http_app(self.work, token, catalog=self.catalog, allow_path_tool=False)
        url = "http://127.0.0.1:8877/mcp"
        policy = ReferencePolicy(frozenset({"manual"}), frozenset({"compare"}))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            peer = HttpReadPeer(url, token)
            self.assertEqual(await peer.reference(policy, "discover", transport=transport),
                             {"resources": ["manual"], "prompts": ["compare"]})
            result = await peer.reference(policy, "prompt", "compare", {"part": "housing"}, transport=transport)
            self.assertIn("housing fixture", result["text"])
            with self.assertRaises(PermissionError):
                await peer.reference(ReferencePolicy(), "read", "manual", transport=transport)
            with self.assertRaises(ValueError):
                await peer.call("read_text", {"path": "another.md"}, transport=transport)
            async with httpx.AsyncClient(transport=transport) as client:
                self.assertEqual((await client.post(url, json={})).status_code, 401)

    def test_cli_consumer_and_config_rejects_unsafe_references(self):
        cmd = [sys.executable, "-m", "xenteck.mcp_reference", "--registry", str(self.registry), "--peer", "fixture"]
        result = json.loads(subprocess.check_output(cmd + ["read", "manual"], timeout=15))
        self.assertIn("fixture setup", result["text"])
        denied = subprocess.run(cmd + ["read", "extra"], capture_output=True, timeout=15)
        self.assertEqual(denied.returncode, 2)
        self.catalog.write_text(json.dumps({"resources": {"blocked": ".env"}}))
        with self.assertRaises(ValueError):
            create_server(self.work, catalog=self.catalog)

    async def test_payload_bounds_and_unexpected_substitution_fail_closed(self):
        peer = load_peer(self.registry, "fixture")
        (self.work / "manual.md").write_text("x" * 8193)
        with self.assertRaises(ValueError):
            await peer.request("read", "manual")
        (self.work / "template.md").write_text("Changed ${software}")
        with self.assertRaises(ValueError):
            await peer.request("prompt", "compare", {"part": "housing"})
