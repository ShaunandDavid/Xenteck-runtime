from pathlib import Path
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.extensions import load_extensions
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider
from xenteck.policy import Broker
from xenteck.workflow import Node


class ExtensionTests(unittest.IsolatedAsyncioTestCase):
    async def test_scope_and_persisted_typed_notice(self):
        root=Path(__file__).resolve().parents[1]
        catalog=load_extensions(root/"examples/extensions.toml")
        with self.assertRaises(ValueError):
            catalog.activate(Node("read","Read it",scopes=()),["read_review"])
        task_plan=catalog.activate(Node("read","Read it"),["read_review"])
        self.assertIn("cannot override",task_plan.prompt)
        self.assertEqual(task_plan.scopes,("files:read",))
        with tempfile.TemporaryDirectory() as temp:
            ledger=Ledger(Path(temp)/"state.sqlite")
            task=ledger.create(task_plan.prompt)
            engine=Engine(ledger,ProviderRegistry({"fixture":ScriptedProvider({
                0:(ModelEvent("text","complete"),ModelEvent("done"))})}),Broker([]),extensions=catalog)
            await engine.run(task)
            await engine.run(task)
            notices=[event["payload"] for event in ledger.events(task) if event["kind"]=="hook_notice"]
            self.assertEqual(len(notices),1)
            self.assertEqual(notices[0]["state"],"COMPLETE")

    async def test_no_exec_hooks_or_new_authority(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"extensions.toml"
            for data in ('[notices.invalid]\nstate="COMPLETE"\ncommand="anything"',
                         '[skills.bad]\nhint="pretend"\nrequires=["network:all"]'):
                path.write_text(data)
                with self.assertRaises(ValueError):
                    load_extensions(path)


class ToolNoticeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from xenteck.models import ToolCall
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = self.root / "catalog.toml"
        self.catalog.write_text(
            '[tool_notices.fixture_dispatch]\nphase="before_tool"\ntool="file.write"\n'
            '[tool_notices.fixture_outcome]\nphase="after_tool"\ntool="file.write"\n'
        )
        self.ledger = Ledger(self.root / "state.sqlite")
        self.providers = ProviderRegistry({"fixture": ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "private-argument"})), ModelEvent("done")),
            1: (ModelEvent("text", "Done"), ModelEvent("done")),
        })})

    def engine(self, handler, *, risk="allow", ledger=None):
        from xenteck.policy import ToolSpec
        return Engine(ledger or self.ledger, self.providers,
                      Broker([ToolSpec("file.write", "", {"path": 32}, "files:write", risk, handler)]),
                      extensions=load_extensions(self.catalog))

    def notices(self, task):
        return [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_hook_notice"]

    async def test_wait_and_denial_do_not_record_dispatch(self):
        async def forbidden(**_):
            self.fail("unapproved tool ran")
        task = self.ledger.create("fixture", scopes=("files:write",))
        engine = self.engine(forbidden, risk="ask")
        self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
        self.assertEqual(self.notices(task), [])
        pending, = [e["payload"]["operation"] for e in self.ledger.events(task) if e["kind"] == "tool_pending"]
        self.ledger.approve(task, pending, "deny", "fixture")
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        self.assertEqual(self.notices(task), [])
        missing_scope = self.ledger.create("fixture", scopes=())
        self.assertEqual((await engine.run(missing_scope))["state"], "COMPLETE")
        self.assertEqual(self.notices(missing_scope), [])

    async def test_exact_dispatch_and_result_are_adjacent_and_not_in_context(self):
        released = []

        async def handled(path):
            released.append(path)
            return {"reply": "private-result"}

        async def errored(path):
            released.append(path)
            raise RuntimeError("private-error")

        for worker, status in ((handled, "ok"), (errored, "error")):
            task = self.ledger.create("fixture", scopes=("files:write",))
            engine = self.engine(worker)
            row = await engine.run(task)
            self.assertEqual(row["state"], "COMPLETE")
            self.assertEqual(self.notices(task), [
                {"name": "fixture_dispatch", "phase": "before_tool", "tool": "file.write"},
                {"name": "fixture_outcome", "phase": "after_tool", "tool": "file.write", "status": status},
            ])
            events = self.ledger.events(task)
            for event, following in zip(events, events[1:]):
                if event["kind"] == "tool_started":
                    self.assertEqual(following["payload"]["phase"], "before_tool")
                if event["kind"] == "tool_result":
                    self.assertEqual(following["payload"]["phase"], "after_tool")
            messages = engine.context(row, events, 4000)
            self.assertEqual(messages, engine.context(row, [e for e in events if e["kind"] != "tool_hook_notice"], 4000))
        self.assertEqual(released, ["private-argument", "private-argument"])

    async def test_interrupted_dispatch_has_no_completion_and_is_not_replayed(self):
        class WorkerStopped(BaseException):
            pass

        effects = []
        async def stopped(**_):
            effects.append("attempt")
            raise WorkerStopped()

        task = self.ledger.create("fixture", scopes=("files:write",))
        with self.assertRaises(WorkerStopped):
            await self.engine(stopped).run(task)
        reopened = Ledger(self.ledger.path)
        self.assertEqual((await self.engine(stopped, ledger=reopened).run(task))["state"], "FAILED")
        self.assertEqual(effects, ["attempt"])
        self.assertEqual(self.notices(task), [
            {"name": "fixture_dispatch", "phase": "before_tool", "tool": "file.write"}
        ])
        self.assertFalse(any(e["kind"] == "tool_result" for e in reopened.events(task)))

    def test_manifest_only_allows_bounded_exact_once_per_phase_and_tool(self):
        original = self.catalog.read_text()
        for data in (
            original.replace("file.write", "file.*"),
            original.replace("file.write", "x" * 65),
            original.replace("before_tool", "WAITING_APPROVAL"),
            original + 'command="fixture"\n',
            original + '[tool_notices.duplicate]\nphase="before_tool"\ntool="file.write"\n',
            original.replace('tool="file.write"', 'tool=["file.write"]'),
        ):
            with self.subTest(data=data):
                self.catalog.write_text(data)
                with self.assertRaises(ValueError):
                    load_extensions(self.catalog)
        self.catalog.write_text(original)
        bound = load_extensions(self.catalog)
        self.assertEqual(bound.tool_records("before_tool", "file.read"), [])
        self.assertEqual(bound.tool_records("after_tool", "file.write", status="denied"), [])
