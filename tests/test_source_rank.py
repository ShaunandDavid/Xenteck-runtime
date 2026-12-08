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

    def test_polyglot_cli_retrieves_expected_sites_without_loading_modules(self):
        expected = {
            "python": ("src/server.py", 2, 5, "# fixture\ndef loadInvoice(): pass\n"),
            "javascript": ("src/gateway.mjs", 3, 14,
                           'throw new Error("do not execute");\n\nexport const loadInvoice = 3;\n'),
            "typescript": ("src/Panel.TSX", 2, 14,
                           "import { Panel } from 'missing-module';\nexport const loadInvoice = () => <Panel/>;\n"),
            "powershell": ("src/Worker.PSM1", 1, 10, "function Load-Invoice {}\n"),
        }
        for _, (path, _, _, source) in expected.items():
            self.add(path, source)
        self.add("src/node_modules/generated.ts", "loadInvoice")
        self.add("src/.private.tsx", "loadInvoice")
        self.add("src/notes.md", "load invoice")
        unfiltered = json.loads(self.cli("load invoice", "--directory", "src").stdout)
        self.assertEqual({r["path"] for r in unfiltered["matches"]},
                         {"src/notes.md"} | {attrs[0] for attrs in expected.values()})
        for language, (path, line, column, _) in expected.items():
            with self.subTest(language=language):
                response = self.cli("load invoice", "--directory", "src", "--language", language)
                self.assertEqual(response.returncode, 0, response.stderr)
                result = json.loads(response.stdout)
                self.assertEqual(result["language"], language)
                self.assertFalse(result["truncated"])
                self.assertEqual([(r["path"], r["line"], r["column"]) for r in result["matches"]],
                                 [(path, line, column)])
        self.assertEqual(self.cli("load invoice", "--language", "../typescript").returncode, 2)

    async def test_language_filter_precedes_file_budget_without_widening_scope(self):
        for n in range(68):
            self.add(f"src/{n:02}.py", "load_invoice()")
        self.add("src/z.mts", 'export function loadInvoice() {}')
        self.add("src/z.cts", 'export function loadInvoice() {}')
        self.assertTrue((await self.ws.rank_source("src", "load invoice"))["truncated"])
        result = await self.ws.rank_source("src", "load invoice", "typescript")
        self.assertEqual([r["path"] for r in result["matches"]], ["src/z.cts", "src/z.mts"])
        self.assertFalse(result["truncated"])
        with self.assertRaisesRegex(ValueError, "select a source language"):
            await self.ws.rank_source("src", "load invoice", "tsx")
        ledger = Ledger(self.root / "state.sqlite")
        identity = self.ws.identity()
        fixture = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.rank_language",
                 {"directory": "src", "query": "load invoice", "language": "typescript"})), ModelEvent("done")),
            1: (ModelEvent("text", "Found source."), ModelEvent("done")),
        })
        engine = Engine(ledger, ProviderRegistry({"fixture": fixture}), Broker(self.ws.specs()), workspace=identity)
        ok = ledger.create("Filter source", workspace=identity, scopes=("files:read",))
        denied = ledger.create("Filter source", workspace=identity, scopes=("files:write",))
        await engine.run(ok)
        await engine.run(denied)
        events = ledger.events(ok)
        filtered = next(event["payload"] for event in events if event["kind"] == "tool_result")
        self.assertEqual(filtered["status"], "ok")
        self.assertEqual(json.loads(filtered["content"]), result)
        self.assertTrue(any(e["kind"] == "tool_denied" for e in ledger.events(denied)))
        self.assertFalse(any(e["kind"] == "tool_result" for e in ledger.events(denied)))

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
