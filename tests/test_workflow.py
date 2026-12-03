import asyncio
from pathlib import Path
import os
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.workflow import Node, Workflow
from xenteck.workspace import Workspace


def script():
    return {
        "fixture": ScriptedProvider({
            0: (ModelEvent("tool",call=ToolCall("file.write",{"path":"result.txt","text":"child evidence"})),
                ModelEvent("done")),
            1: (ModelEvent("text","child done"),ModelEvent("done"))}),
        "report": ScriptedProvider({
            0: (ModelEvent("tool",call=ToolCall("file.read",{"path":"inputs/cut.txt"})),ModelEvent("done")),
            1: (ModelEvent("tool",call=ToolCall("file.read",{"path":"inputs/measure.txt"})),ModelEvent("done")),
            2: (ModelEvent("text","both results read"),ModelEvent("done"))})
    }


class WorkflowContract:
    def build(self, profiles=None, **kwargs):
        root=Path(self.temp.name)/"files"
        root.mkdir(exist_ok=True)
        return Workflow(self.ledger,root,ProviderRegistry(profiles or script()),**kwargs)

    def test_graph_depends_on_two_approved_children_and_reopens(self):
        graph=self.build()
        children = tuple(Node(x,"write child result",scopes=("files:read","files:write"),output="result.txt")
                         for x in ("cut","measure"))
        key=graph.create(children+(Node("parent","read both inputs",depends_on=("cut","measure"),profile="report"),),parallel=2)
        for label in ("cut","measure"):
            self.assertEqual(asyncio.run(graph.run_once(key)),{"label":label,"status":"WAITING"})
        self.assertIsNone(asyncio.run(graph.run_once(key)))
        for node in graph.inspect(key)["nodes"]:
            if node["label"]!="parent":
                task=node["task_id"]
                pending=next(e["payload"] for e in self.ledger.events(task) if e["kind"]=="tool_pending")
                self.ledger.approve(task,pending["operation"],"allow","operator")
                graph.resume(key,node["label"])
        provider_profiles=script()
        graph=self.build(provider_profiles)
        self.assertEqual(asyncio.run(graph.run_once(key)),{"label":"cut","status":"COMPLETE"})
        self.assertFalse((graph.root/key/"measure"/"result.txt").exists())
        self.assertEqual(asyncio.run(graph.run_once(key)),{"label":"measure","status":"COMPLETE"})
        self.assertEqual(asyncio.run(graph.run_once(key)),{"label":"parent","status":"COMPLETE"})
        self.assertEqual((graph.root/key/"parent"/"inputs"/"cut.txt").read_text(),"child evidence")
        events=[self.ledger.events(n["task_id"]) for n in graph.inspect(key)["nodes"] if n["label"]=="parent"][0]
        self.assertEqual(sum(e["kind"]=="tool_result" for e in events),2)
        ws=Workspace(graph.root/key/"parent",readonly_prefixes={"inputs"})
        with self.assertRaises(ValueError):
            asyncio.run(ws.write("inputs/cut.txt","overwrite"))
        with self.assertRaises(ValueError):
            asyncio.run(ws.read("../measure/result.txt"))

    def test_delayed_claim_concurrency_expiry_and_cancel(self):
        now=[10]
        graph=self.build(clock=lambda:now[0])
        key=graph.create((Node("cut","first"),Node("measure","second")),parallel=1,due=11)
        self.assertIsNone(graph.claim(key))
        now[0]=11
        first=graph.claim(key)
        self.assertIsNone(graph.claim(key))
        now[0]=132
        second=graph.claim(key)
        self.assertEqual(first["label"],second["label"])
        self.assertNotEqual(first["lease"],second["lease"])
        with self.assertRaises(Conflict):
            graph.finish(first,"COMPLETE")
        graph.cancel(key)
        self.assertIsNone(graph.claim(key))
        self.assertTrue(all(n["status"]=="CANCELLED" for n in graph.inspect(key)["nodes"]))
        self.assertTrue(all(self.ledger.get(n["task_id"])["state"]=="CANCELLED" for n in graph.inspect(key)["nodes"]))

    def test_denies_invalid_graph_and_blocks_descendants(self):
        graph=self.build()
        with self.assertRaises(ValueError):
            graph.create((Node("a","one",depends_on=("b",)),Node("b","two",depends_on=("a",))))
        with self.assertRaises(ValueError):
            graph.create((Node("a","one",scopes=("network:open",)),))
        failed=ScriptedProvider({})
        graph=self.build({"fixture":failed})
        key=graph.create((Node("a","fails"),Node("b","blocked",depends_on=("a",)),Node("c","blocked",depends_on=("b",))))
        self.assertEqual(asyncio.run(graph.run_once(key))["status"],"FAILED")
        self.assertEqual([n["status"] for n in graph.inspect(key)["nodes"]],["FAILED","BLOCKED","BLOCKED"])


class SqliteWorkflowTests(WorkflowContract,unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ledger=Ledger(Path(self.temp.name)/"state.sqlite")


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS")=="1","requires the PostgreSQL fixture")
class PostgresWorkflowTests(WorkflowContract,unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        from xenteck.postgres import PostgresLedger
        folder=tempfile.TemporaryDirectory(prefix="xtwf-")
        cls.addClassCleanup(folder.cleanup)
        server=pgserver.get_server(Path(folder.name)/"db",cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.ledger=PostgresLedger(server.get_uri(database="postgres"),migrate=True)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_migration_reopens_without_losing_existing_tasks(self):
        # Construct an actual v1 PostgreSQL schema, insert a legacy ledger task, and upgrade it.
        import pgserver
        import psycopg
        from xenteck.postgres import MIGRATIONS, PostgresLedger
        with tempfile.TemporaryDirectory(prefix="xtv1-") as temp:
            with pgserver.get_server(Path(temp)/"db",cleanup_mode="stop") as server:
                dsn=server.get_uri(database="postgres")
                with psycopg.connect(dsn) as conn:
                    conn.execute("CREATE SCHEMA xenteck_runtime")
                    conn.execute("SET search_path TO xenteck_runtime,pg_catalog")
                    conn.execute("CREATE TABLE schema_version(singleton INTEGER PRIMARY KEY,version INTEGER NOT NULL)")
                    conn.execute("INSERT INTO schema_version VALUES(1,1)")
                    conn.execute(MIGRATIONS[1])
                    conn.execute("""INSERT INTO task(id,state,profile,max_turns,prompt,workspace,scopes,created)
                                 VALUES('legacy','NEW','fixture',8,'migration sentinel','','[]',0)""")
                ledger=PostgresLedger(dsn,migrate=True)
                self.assertEqual(ledger.get("legacy")["prompt"],"migration sentinel")
                cohort=Path(temp)/"workflows"
                cohort.mkdir()
                graph=Workflow(ledger,cohort,ProviderRegistry(script()))
                self.assertEqual(graph.inspect(graph.create((Node("one","fixture"),)))["nodes"][0]["status"],"PENDING")


class WorkflowCliTests(unittest.TestCase):
    def test_workflow_operator_flow_across_processes(self):
        import json
        import subprocess
        import sys
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            files=root/"files"
            files.mkdir()
            base=[sys.executable,"-m","xenteck.workflow_cli","--db",str(root/"state.sqlite"),
                  "--workspaces",str(files),"--profiles",str(source/"examples/workflow-profiles.json")]

            def run(*args):
                return json.loads(subprocess.run([*base,*args],check=True,capture_output=True,
                                                 text=True,timeout=10).stdout)

            created=run("create",str(source/"examples/workflow-plan.json"))
            key=created["id"]
            self.assertEqual(run("run-once",key)["executed"]["status"],"WAITING")
            self.assertEqual(run("run-once",key)["executed"]["status"],"WAITING")
            for node in run("inspect",key)["nodes"]:
                if node["status"]=="WAITING":
                    run("approve",key,node["label"],node["task"]["approval"]["operation"],"allow")
            for _ in range(3):
                self.assertEqual(run("run-once",key)["executed"]["status"],"COMPLETE")
            self.assertEqual(run("inspect",key)["nodes"][-1]["task"]["answer"],"Read both child artifacts.")
