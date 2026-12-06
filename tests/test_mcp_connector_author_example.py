"""Run the shipped author example against real SDK and raw stdio clients."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "mcp_connector"
BASE = "f48958d1c7e42229f6e81e4371974ea8699193f2b47ffea1f54eb6c88e284101"
MANUAL = "Fixture fitting: use the blue adapter."


def raw_peer(lines):
    feed = "".join(json.dumps(msg) + "\n" for msg in lines)
    return subprocess.run(["/usr/bin/env", "-i", sys.executable, "-I", "-S", "-X", "utf8",
                           str(EXAMPLE / "catalog_peer.py"), "baseline"], input=feed,
                          text=True, capture_output=True, timeout=12, check=True)


@unittest.skipUnless(Path("/usr/bin/env").is_file(), "requires Linux/WSL env")
class RawAuthorConnector(unittest.TestCase):
    def test_raw_peer_exposes_one_virtual_read_and_denies_unsupported_actions(self):
        def request(i, method, params=None):
            return {"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}

        result = raw_peer([
            request(1, "tools/list"),
            request(2, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                       "clientInfo": {"name": "raw-test", "version": "1"}}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request(3, "tools/list"),
            request(4, "tools/call", {"name": "read_text", "arguments": {"path": "starter.txt"}}),
            request(5, "tools/call", {"name": "remove_text", "arguments": {"path": "starter.txt"}}),
            request(6, "tools/call", {"name": "read_text", "arguments": {"path": "/etc/passwd"}}),
            request(7, "tools/call", {"name": "read_text",
                                      "arguments": {"path": "starter.txt", "mode": "write"}}),
            request(8, "resources/list"),
        ])
        rows = {r["id"]: r for r in map(json.loads, result.stdout.splitlines())}
        self.assertEqual(set(rows), set(range(1, 9)))
        self.assertEqual(rows[1]["error"]["code"], -32600)
        self.assertEqual(rows[2]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual([r["name"] for r in rows[3]["result"]["tools"]], ["read_text"])
        self.assertEqual(rows[4]["result"]["content"], [{"type": "text", "text": MANUAL}])
        self.assertEqual([rows[i]["error"]["code"] for i in (5, 6, 7, 8)], [-32602] * 3 + [-32601])
        self.assertEqual(result.stderr, "")


@unittest.skipUnless(importlib.util.find_spec("mcp") and Path("/usr/bin/env").is_file(),
                     "requires optional MCP SDK and Linux/WSL env")
class ConnectorAuthorExample(unittest.IsolatedAsyncioTestCase):
    def cli(self, *args, status=0):
        env = os.environ | {"HOME": "synthetic-home-sentinel", "LOGNAME": "synthetic-login-sentinel",
                            "XENTECK_MCP_TOKEN": "synthetic-token-sentinel"}
        result = subprocess.run([sys.executable, EXAMPLE / "exercise.py", *args], env=env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertEqual(result.stdout, "")
            return result.stderr
        return json.loads(result.stdout)

    def test_read_requires_review_and_starts_real_empty_environment_peer(self):
        contract = self.cli("review")
        self.assertEqual(contract["input_schema_sha256"], BASE)
        self.assertFalse(contract["execution_authorized"])
        self.assertTrue(contract["untrusted"])
        row = self.cli("read", "starter.txt", "--expect", BASE)
        self.assertEqual(row, {"tool": "read_text", "virtual_path": "starter.txt", "input_schema_sha256": BASE,
                               "text": MANUAL, "untrusted": True})
        self.cli("read", "starter.txt", status=2)
        self.cli("read", "../not-a-manual", "--expect", BASE, status=2)
        print("Shipped MCP author peer served an exact reviewed virtual manual without inheriting credentials")

    async def test_real_discovery_never_dispatches_before_review_or_after_schema_drift(self):
        from mcp import ClientSession

        spec = importlib.util.spec_from_file_location("connector_author_exercise", EXAMPLE / "exercise.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        calls = []
        original = ClientSession.call_tool

        async def call(session, name, args):
            calls.append((name, args))
            return await original(session, name, args)

        with patch.object(ClientSession, "call_tool", new=call):
            baseline = await module.exercise("review", "baseline")
            revised = await module.exercise("review", "revised")
            self.assertNotEqual(baseline["input_schema_sha256"], revised["input_schema_sha256"])
            self.assertEqual(revised["input_schema"]["fields"][0]["maxLength"], 48)
            with self.assertRaisesRegex(ValueError, "contract or input refused"):
                await module.exercise("read", "revised", "starter.txt", BASE)
            self.assertEqual(calls, [])
            row = await module.exercise("read", "baseline", "starter.txt", BASE)
            self.assertEqual(row["text"], MANUAL)
            self.assertEqual(calls, [("read_text", {"path": "starter.txt"})])
