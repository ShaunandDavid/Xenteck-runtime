"""Exercise ranked lexical search via the real CLI, confined reader and broker."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.workspace import Workspace


class RankedSource(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.add("backend.py", "# pricing fixture\nasync def resolveHTTP2Timeout(customer): return customer\n")
        self.add("timeout.py", "# timeout only\n")
        self.add("http2_timeout.md", "Configuration guide\n")
        self.add("readme.md", "An HTTP sample\n")

    def add(self, path, text):
        target = self.work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def cli(self, query, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.work),
                               "rank", query, *args], text=True, capture_output=True, timeout=8)

    def test_cli_ranks_identifier_hits_and_reports_exact_provenance(self):
        response = self.cli("HTTP2 timeout")
        self.assertEqual(response.returncode, 0, response.stderr)
        actual = json.loads(response.stdout)
        self.assertEqual(actual, json.loads(self.cli("timeout http 2").stdout))
        self.assertEqual(actual["terms"], ["2", "http", "timeout"])
        self.assertEqual([item["path"] for item in actual["matches"]],
                         ["backend.py", "http2_timeout.md", "readme.md", "timeout.py"])
        first = actual["matches"][0]
        self.assertEqual((first["line"], first["column"], first["matched"]), (2, 18, ["2", "http", "timeout"]))
        self.assertIn("resolveHTTP2Timeout", first["text"])
        self.assertIsNone(actual["matches"][1]["line"])  # Path-only result does not invent a line.
        self.assertEqual(self.cli("the").returncode, 2)
        self.assertEqual(self.cli("one two three four five six seven eight nine").returncode, 2)

    async def test_bounds_paths_and_unreadable_files(self):
        self.add("nested/calc.ts", "const value = matchNeedle\n")
        self.add("nested/.secret.py", "matchNeedle\n")
        self.add("nested/vendor/other.py", "matchNeedle\n")
        self.add("nested/no.pem", "matchNeedle\n")
        (self.work / "nested" / "bad.py").write_bytes(b"matchNeedle\0")
        outside = self.root / "outside.txt"
        outside.write_text("matchNeedle")
        (self.work / "nested" / "linked.py").symlink_to(outside)
        (self.work / "nested" / "hard.py").hardlink_to(outside)
        (self.work / "linked-dir").symlink_to(self.root, target_is_directory=True)
        for path in ("../", "nested/../", "linked-dir", "nested/vendor"):
            self.assertEqual(self.cli("needle", "--directory", path).returncode, 2)
        report = await self.ws.rank_source("nested", "match needle")
        self.assertEqual([item["path"] for item in report["matches"]], ["nested/calc.ts"])
        self.assertEqual(report["unreadable_files"], 1)
        for i in range(75):
            self.add(f"many/{i:03}.py", "🙂🐶" * 80 + " matchNeedle 🐶\n")
        bounded = await self.ws.rank_source("many", "needle")
        self.assertTrue(bounded["truncated"])
        self.assertTrue(bounded["matches"])
        self.assertLessEqual(len(bounded["matches"]), 8)
        self.assertLessEqual(len(json.dumps(bounded)), 1800)

    async def test_engine_uses_read_permission_only(self):
        ledger = Ledger(self.root / "state.sqlite")
        identity = self.ws.identity()
        fixture = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.rank", {"directory": ".", "query": "http timeout"})),
                ModelEvent("done")),
            1: (ModelEvent("text", "Read-only fixture done."), ModelEvent("done")),
        })
        broker = Broker(self.ws.specs())
        engine = Engine(ledger, ProviderRegistry({"fixture": fixture}), broker, workspace=identity)
        allowed = ledger.create("Find source", workspace=identity, scopes=("files:read",))
        denied = ledger.create("Find source", workspace=identity, scopes=("files:write",))
        await engine.run(allowed)
        await engine.run(denied)
        result = next(event["payload"] for event in ledger.events(allowed) if event["kind"] == "tool_result")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(json.loads(result["content"])["matches"][0]["path"], "backend.py")
        self.assertTrue(any(event["kind"] == "tool_denied" for event in ledger.events(denied)))
        self.assertFalse(any(event["kind"] == "tool_result" for event in ledger.events(denied)))
