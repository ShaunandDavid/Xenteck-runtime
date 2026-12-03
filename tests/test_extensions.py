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
