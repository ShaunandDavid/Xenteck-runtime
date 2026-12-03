from pathlib import Path
import sys
import tempfile
import unittest

try:
    from xenteck.mcp_local import LocalPeer
except ImportError:
    LocalPeer = None


@unittest.skipIf(LocalPeer is None, "optional MCP SDK not installed")
class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_discovery_call_and_local_denial(self):
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "sample.txt").write_text("mcp fixture")
            peer = LocalPeer(sys.executable, ("-m", "xenteck.mcp_local", "--workspace", str(workspace)),
                             frozenset({"read_text"}))
            with self.assertRaises(PermissionError):
                await peer.call("write_text", {"path": "sample.txt"})
            with self.assertRaises(ValueError):
                await peer.call("read_text", {"path": 1})
            with self.assertRaises(ValueError):
                await peer.call("read_text", {"path": "../outside"})
            result = await peer.call("read_text", {"path": "sample.txt"})
            self.assertIn("mcp fixture", result.model_dump_json())
