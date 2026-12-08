"""Check source navigation through the operator CLI and the actual agent broker."""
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

SRC = """import math as arithmetic, sys
from .settings import LIMIT as size
if False:
    from .. import optional
class Calculator:
    async def price(self):
        return arithmetic.pi
# def price(): invalid noise
raise RuntimeError("This source is never executed")
"""


class Navigation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        (self.work / "calc.py").write_text(SRC, encoding="utf-8")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.work),
                               *args], capture_output=True, text=True, timeout=8, check=False)

    def test_cli_locates_qualified_definition_and_static_imports(self):
        result = self.cli("symbols", "Calculator.price")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["definitions"], [
            {"path": "calc.py", "name": "Calculator.price", "kind": "async_function", "line": 6}])
        result = self.cli("imports", "calc.py")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["imports"], [
            {"line": 1, "name": "math", "as": "arithmetic"}, {"line": 1, "name": "sys"},
            {"line": 2, "from": ".settings", "name": "LIMIT", "as": "size"},
            {"line": 4, "from": "..", "name": "optional"},
        ])
        self.assertEqual((self.work / "calc.py").read_text(), SRC)
        self.assertEqual(sorted(self.work.iterdir()), [self.work / "calc.py"])

    async def test_bounds_malformed_sources_and_links(self):
        (self.work / "broken.py").write_text("def price(")
        (self.work / ".hidden.py").write_text("def price(): pass")
        (self.root / "external.py").write_text("def price(): pass")
        (self.work / "linked.py").symlink_to(self.root / "external.py")
        (self.work / "hard.py").hardlink_to(self.root / "external.py")
        actual = await self.ws.python_symbols(".", "price")
        self.assertEqual([item["path"] for item in actual["definitions"]], ["calc.py"])
        self.assertEqual(actual["unparsed_files"], 1)
        self.assertFalse(actual["truncated"])
        for path in ("../external.py", "linked.py", "hard.py", "broken.py", "calc.txt"):
            result = self.cli("imports", path)
            self.assertEqual(result.returncode, 2, path)
            self.assertEqual(result.stdout, "")
        self.assertEqual(self.cli("symbols", ".*").returncode, 2)
        self.assertTrue((await self.ws.python_imports("calc.py"))["imports"])
        (self.work / "many.py").write_text("".join(f"import module_{n}\n" for n in range(150)))
        result = await self.ws.python_imports("many.py")
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(json.dumps(result)), 1800)
        for index in range(80):
            (self.work / f"extra{index}.pyi").write_text("def exported(): ...")
        self.assertTrue((await self.ws.python_symbols(".", "absent"))["truncated"])

    async def test_turn_runs_only_with_granted_read_scope(self):
        ledger = Ledger(self.root / "task.sqlite")
        script = {
            0: (ModelEvent("tool", call=ToolCall("python.symbols", {"directory": ".", "name": "price"})),
                ModelEvent("done")),
            1: (ModelEvent("tool", call=ToolCall("python.imports", {"path": "calc.py"})), ModelEvent("done")),
            2: (ModelEvent("text", "Fixture finished"), ModelEvent("done")),
        }
        broker = Broker(self.ws.specs())
        registry = ProviderRegistry({"fixture": ScriptedProvider(script)})
        expected_tools = {"python.symbols", "python.imports"}
        for scopes in (("files:read",), ("files:write",)):
            with self.subTest(scopes=scopes):
                read = scopes == ("files:read",)
                visible = {entry["name"] for entry in broker.catalog(scopes)}
                self.assertEqual(visible & expected_tools, expected_tools if read else set())
                task = ledger.create("Inspect example", workspace=self.ws.identity(), scopes=scopes)
                engine = Engine(ledger, registry, broker, workspace=self.ws.identity())
                await engine.run(task)
                outputs = [event["payload"] for event in ledger.events(task) if event["kind"] == "tool_result"]
                if read:
                    self.assertEqual([x["status"] for x in outputs], ["ok", "ok"])
                    self.assertEqual(json.loads(outputs[0]["content"])["definitions"][0]["line"], 6)
                    self.assertEqual(json.loads(outputs[1]["content"])["imports"][2]["from"], ".settings")
                else:
                    self.assertEqual(outputs, [])
                    denied = [event for event in ledger.events(task) if event["kind"] == "tool_denied"]
                    self.assertEqual(len(denied), 2)
