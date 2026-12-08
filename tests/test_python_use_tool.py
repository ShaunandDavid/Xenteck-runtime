"""The model-facing parse-only lookup has its own operator directory binding."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck.cli import build_runtime
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.python_use_tool import NAME, selected_use_spec
from xenteck.workspace import Workspace


class PythonUseTool(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.work = self.root/"work"
        self.examples = self.work/"selected"
        self.examples.mkdir(parents=True)
        self.other = self.work/"other"
        self.other.mkdir()
        self.marker = self.root/"must-not-exist"
        self.source = "def call_it():\n    return price()\n"
        (self.examples/"calls.py").write_text(self.source)
        (self.examples/"reads.pyi").write_text("from private_stubs import stub\nvalue = stub.price\n")
        (self.examples/"bad.py").write_text("if:\n")
        (self.examples/"ignored.txt").write_text("price()")
        (self.examples/".env").mkdir()
        (self.examples/".env"/"secret.py").write_text("price()")
        (self.other/"different.py").write_text("price()")
        external = self.root/"external.py"
        external.write_text(f"open({str(self.marker)!r}, 'w').write('not allowed')\nprice()\n")
        (self.examples/"symlink.py").symlink_to(external)
        os.link(external, self.examples/"hardlink.py")
        (self.work/"alias").symlink_to(self.examples, target_is_directory=True)
        self.workspace = Workspace(self.work)
        self.database = self.root/"state.sqlite"
        self.ledger = Ledger(self.database)
        self.spec = selected_use_spec(self.workspace, "selected")

    async def turn(self, call, spec, scopes):
        broker = Broker([*self.workspace.specs(),*([spec] if spec else [])])
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=call), ModelEvent("done")),
            1: (ModelEvent("text", "Inspected the synthetic reference"), ModelEvent("done")),
        })
        engine = Engine(self.ledger, ProviderRegistry({"fixture":provider}), broker,
                        workspace=self.workspace.identity())
        task = self.ledger.create("Read fixture locations", scopes=scopes, workspace=self.workspace.identity())
        result = await engine.run(task)
        self.assertEqual(result["state"], "COMPLETE")
        events = self.ledger.events(task)
        self.assertFalse(any(event["kind"] in {"approval","approval_requested","file_written"} for event in events))
        return broker, [event["payload"] for event in events if event["kind"]=="tool_result"], [
            event["payload"] for event in events if event["kind"]=="tool_denied"]

    async def test_scripted_provider_gets_only_bounded_pinned_locations_from_selected_directory(self):
        scopes = ("files:read", self.spec.scope)
        broker, results, denied = await self.turn(ToolCall(NAME,{"name":"price"}),self.spec,scopes)
        self.assertEqual([spec["name"] for spec in broker.catalog(scopes)].count(NAME),1)
        self.assertEqual(denied,[])
        self.assertEqual(len(results),1)
        payload = json.loads(results[0]["content"])
        self.assertEqual(payload["analysis"],"unresolved_ast_uses")
        self.assertTrue(payload["skipped_unparseable"])
        self.assertFalse(payload["truncated"])
        self.assertEqual([(c["path"],c["kind"],c["role"]) for c in payload["candidates"]], [
            ("selected/calls.py","name","call"),("selected/reads.pyi","attribute","read"),
        ])
        candidate = payload["candidates"][0]
        pin = sha256(self.source.encode()).hexdigest()
        self.assertEqual(candidate["sha256"],pin)
        self.assertNotIn("private_stubs",results[0]["content"])
        self.assertLessEqual(len(results[0]["content"]),1800)
        self.assertFalse(self.marker.exists())
        line = ToolCall("file.line",{"path":candidate["path"],"line":str(candidate["line"]),"expected_sha256":pin})
        _, fresh, _ = await self.turn(line,None,("files:read",))
        self.assertEqual(fresh[0]["status"],"ok")
        self.assertIn("return price()",json.loads(fresh[0]["content"])["text"])
        (self.examples/"calls.py").write_text("value = 'STALE_FILE_CONTENT'\n")
        _, stale, _ = await self.turn(line,None,("files:read",))
        self.assertEqual(stale[0]["status"],"error")
        self.assertNotIn("STALE_FILE_CONTENT",json.dumps(stale))
        print("Scripted coding task found confined Python use candidates and refused a stale pinned line")

    async def test_missing_opt_in_wrong_catalog_or_injected_path_deny_without_scanning(self):
        alternate = selected_use_spec(self.workspace,"other")
        self.assertNotEqual(alternate.scope,self.spec.scope)
        for spec, scopes, arguments in (
            (self.spec,("files:read",),{"name":"price"}),
            (None,("files:read",self.spec.scope),{"name":"price"}),
            (alternate,("files:read",self.spec.scope),{"name":"price"}),
            (self.spec,("files:read",self.spec.scope),{"name":"price","directory":"other"}),
        ):
            with patch("xenteck.python_use_tool.python_uses",new_callable=AsyncMock) as search:
                _, results, denied = await self.turn(ToolCall(NAME,arguments),spec,scopes)
                search.assert_not_called()
            self.assertEqual(results,[])
            self.assertEqual(len(denied),1)

    async def test_same_path_replacement_invalidates_catalog_and_never_reaches_parser(self):
        retained = self.work/"retained"
        self.examples.rename(retained)
        self.examples.mkdir()
        (self.examples/"replacement.py").write_text("price()")
        renewed = selected_use_spec(self.workspace,"selected")
        self.assertNotEqual(renewed.scope,self.spec.scope)
        self.assertFalse(Broker([renewed]).catalog(("files:read",self.spec.scope)))
        with patch("xenteck.python_use_tool.python_uses",new_callable=AsyncMock) as search:
            _, results, denied = await self.turn(ToolCall(NAME,{"name":"price"}),self.spec,("files:read",self.spec.scope))
            search.assert_not_called()
        self.assertEqual(denied,[])
        self.assertEqual(results[0]["status"],"error")
        self.assertNotIn("replacement.py",json.dumps(results))

    async def test_directory_drift_during_scanning_never_publishes_locations(self):
        from xenteck.python_navigation import _parse, python_uses
        for stage in ("before_parser","after_parser"):
            with self.subTest(stage=stage):
                spec = selected_use_spec(self.workspace,"selected")
                held = self.work/"held"
                def replace():
                    self.examples.rename(held)
                    self.examples.mkdir()
                    (self.examples/"replacement.py").write_text("price()")
                async def drifting(*args, **kwargs):
                    if stage=="before_parser":
                        replace()
                    result = await python_uses(*args, **kwargs)
                    if stage=="after_parser":
                        replace()
                    return result
                with (patch("xenteck.python_use_tool.python_uses",side_effect=drifting),
                      patch("xenteck.python_navigation._parse",wraps=_parse) as parse):
                    _, results, _ = await self.turn(ToolCall(NAME,{"name":"price"}),spec,("files:read",spec.scope))
                self.assertEqual(parse.called,stage=="after_parser")
                self.assertEqual(results[0]["status"],"error")
                self.assertNotIn("content",results[0])
                self.assertNotIn("replacement.py",json.dumps(results))
                (self.examples/"replacement.py").unlink()
                self.examples.rmdir()
                held.rename(self.examples)

    async def test_invalid_selection_or_identifier_cannot_expose_source(self):
        for directory in ("../external","/selected","alias","selected/.env","missing","selected/"):
            with self.assertRaises(ValueError):
                selected_use_spec(self.workspace,directory)
        for invalid in ("price()","import","x.y"):
            _, results, _ = await self.turn(ToolCall(NAME,{"name":invalid}),self.spec,("files:read",self.spec.scope))
            self.assertEqual(results[0]["status"],"error")
        self.assertFalse(self.marker.exists())

    async def test_reopen_cli_persists_grant_and_worker_must_enroll_same_directory(self):
        args = [sys.executable,"-m","xenteck.cli","--db",str(self.database),"--workspace",str(self.work)]
        def cli(*extra):
            return subprocess.run([*args,*extra],capture_output=True,text=True,timeout=10)
        ordinary = cli("start","ordinary fixture","--queue-only")
        selected = cli("--python-uses-directory","selected","start","scoped fixture","--queue-only")
        self.assertEqual(ordinary.returncode,0,ordinary.stderr)
        self.assertEqual(selected.returncode,0,selected.stderr)
        plain_id, scoped_id = (json.loads(run.stdout)["id"] for run in (ordinary,selected))
        plain, scoped = (json.loads(self.ledger.get(key)["scopes"]) for key in (plain_id,scoped_id))
        self.assertEqual(plain,["files:read"])
        self.assertEqual(scoped,["files:read",self.spec.scope])
        _, default = build_runtime(self.database,self.workspace)
        _, enrolled = build_runtime(self.database,self.workspace,python_uses_directory="selected")
        _, wrong = build_runtime(self.database,self.workspace,python_uses_directory="other")
        self.assertNotIn(NAME,default.broker.specs)
        self.assertIn(NAME,[spec["name"] for spec in enrolled.broker.catalog(scoped)])
        self.assertNotIn(NAME,[spec["name"] for spec in enrolled.broker.catalog(plain)])
        self.assertNotIn(NAME,[spec["name"] for spec in wrong.broker.catalog(scoped)])
        self.assertNotEqual(cli("--python-uses-directory","alias","start","refusal","--queue-only").returncode,0)
