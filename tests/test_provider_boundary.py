import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.ollama import OllamaProvider
from xenteck.policy import Broker
from xenteck.workspace import Workspace


_END = ModelEvent("done")
_CALL = ToolCall("file.write", {"path": "result.txt", "text": "reviewed bytes"})


def _script(*events):
    return ScriptedProvider({0: events, 1: (ModelEvent("text", "fixture finished"), _END)})


def _adapter(frames):
    def fixture(body):
        if body["messages"][-1]["role"] == "tool":
            return [b'{"done":true,"message":{"content":"fixture finished","thinking":"private"}}']
        (tool,) = [t["function"]["name"] for t in body["tools"]
                   if t["function"]["name"] == "xt_" + b"file.write".hex()]
        return [line.replace("TOOL", tool) for line in frames]

    return OllamaProvider("synthetic-label", transport=fixture)


class ProviderBoundary(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.result = self.work / "result.txt"
        self.db = self.root / "state.sqlite"
        self.workspace = Workspace(self.work)
        self.identity = self.workspace.identity()

    def create(self):
        return Ledger(self.db).create("Use the disposable fixture", scopes=("files:write",),
                                      workspace=self.identity)

    async def run_task(self, task, provider):
        ledger = Ledger(self.db)
        engine = Engine(ledger, ProviderRegistry({"fixture": provider}),
                        Broker(self.workspace.specs()), workspace=self.identity)
        return await engine.run(task), ledger.events(task)

    def no_dispatch(self, events):
        forbidden = {"assistant", "tool_pending", "tool_started", "tool_result", "approval", "tool_denied"}
        self.assertFalse({e["kind"] for e in events} & forbidden)
        self.assertFalse(self.result.exists())

    async def test_invalid_normalized_generation_is_atomic_before_policy_or_dispatch(self):
        tool = ModelEvent("tool", call=_CALL)
        deep = None
        for _ in range(12):
            deep = [deep]
        malformed = (
            (tool, tool, _END),
            (tool,),
            (tool, _END, ModelEvent("text", "after end")),
            (tool, _END, _END),
            (tool, ModelEvent("done", text="concealed data")),
            (tool, ModelEvent("done", call=_CALL)),
            (ModelEvent("text", "hidden", _CALL), _END),
            (ModelEvent("tool", "hidden", _CALL), _END),
            (ModelEvent("text", "\ud800"), tool, _END),
            (ModelEvent("text", "λ" * 1001), tool, _END),
            (ModelEvent("tool", call=ToolCall([], _CALL.arguments)), _END),
            (ModelEvent("tool", call=ToolCall("file.write", [("path", "result.txt")])), _END),
            (ModelEvent("tool", call=ToolCall("file.write", {"text": float("nan")})), _END),
            (ModelEvent("tool", call=ToolCall("file.write", {"text": deep})), _END),
            (ModelEvent("tool", call=ToolCall("file.write", {"text": [None] * 4096})), _END),
            (ModelEvent("tool", call=ToolCall("file.write", {"text": "λ" * 524289})), _END),
        )
        for i, events in enumerate(malformed):
            with self.subTest(case=i):
                task = self.create()
                row, observed = await self.run_task(task, _script(*events))
                self.assertEqual(row["state"], "FAILED")
                self.no_dispatch(observed)
                again, after = await self.run_task(task, _script(tool, _END))
                self.assertEqual(again["state"], "FAILED")
                self.assertEqual(observed, after)

    async def test_invalid_wire_generation_never_dispatches_the_valid_prefix(self):
        valid_prefix = '{"done":false,"message":{"tool_calls":[{"function":{"name":"TOOL","arguments":{"path":"result.txt","text":"reviewed bytes"}}}]}}'
        malformed = (
            '{"done":false,"done":true}',
            '{"done":true,"message":{"content":false}}',
            '{"done":true,"message":{"tool_calls":null}}',
            '{"done":true,"message":{"tool_calls":[{"function":{"name":"TOOL","arguments":{"path":"a","path":"result.txt"}}}]}}',
            '{"done":true,"message":{"tool_calls":[{"function":{"name":"TOOL","arguments":{"path":NaN}}}]}}',
            '{"done":true,"ignored":1e999}',
            '{"done":true,"message":[]}',
            '{"done":true,"message":{"tool_calls":[{"function":{"name":[],"arguments":{}}}]}}',
            '{"done":true,"error":""}',
            valid_prefix,
        )
        for i, suffix in enumerate(malformed):
            with self.subTest(case=i):
                row, events = await self.run_task(self.create(), _adapter([valid_prefix, suffix]))
                self.assertEqual(row["state"], "FAILED")
                self.no_dispatch(events)

    async def test_mutating_provider_arguments_after_yield_cannot_change_the_proposal(self):
        class ReusesObject:
            async def generate(self, *_):
                arguments = dict(_CALL.arguments)
                yield ModelEvent("tool", call=ToolCall(_CALL.name, arguments))
                arguments["path"] = "different.txt"
                arguments["text"] = "different bytes"
                yield _END

        row, events = await self.run_task(self.create(), ReusesObject())
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        (proposal,) = [e["payload"] for e in events if e["kind"] == "tool_pending"]
        self.assertEqual(proposal["arguments"], _CALL.arguments)
        self.assertFalse(self.result.exists())
        self.assertFalse((self.work / "different.txt").exists())

    async def test_normalized_and_wire_fixtures_share_exact_approval_reopen_and_do_not_replay(self):
        wire = json.dumps({"done": True, "message": {"content": "ready", "thinking": "private",
                          "tool_calls": [{"function": {"name": "TOOL", "arguments": _CALL.arguments}}]}})
        fixtures = (_script(ModelEvent("text", "ready"), ModelEvent("tool", call=_CALL), _END),
                    _adapter([wire]))
        for provider in fixtures:
            task = self.create()
            row, events = await self.run_task(task, provider)
            self.assertEqual(row["state"], "WAITING_APPROVAL")
            self.assertFalse(self.result.exists())
            (pending,) = [e["payload"] for e in events if e["kind"] == "tool_pending"]
            self.assertEqual(pending["arguments"], _CALL.arguments)
            self.assertNotIn("private", json.dumps(events))
            parked, again = await self.run_task(task, provider)
            self.assertEqual(parked["state"], "WAITING_APPROVAL")
            self.assertEqual(events, again)
            Ledger(self.db).approve(task, pending["operation"], "allow", "synthetic operator")
            self.assertFalse(self.result.exists())
            row, completed = await self.run_task(task, provider)
            self.assertEqual(row["state"], "COMPLETE")
            self.assertEqual(self.result.read_bytes(), b"reviewed bytes")
            self.assertEqual(sum(e["kind"] == "tool_started" for e in completed), 1)
            after, reopened = await self.run_task(task, provider)
            self.assertEqual(after["state"], "COMPLETE")
            self.assertEqual(completed, reopened)
            self.result.unlink()
        print("Real SQLite provider boundary matched synthetic wire and direct approval and resume")
