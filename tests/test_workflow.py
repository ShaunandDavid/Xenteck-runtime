import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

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

    def progress_cli(self, graph, key, *, root=None, prefix=None, db=None):
        backend = ["--postgres"] if self.progress_dsn else ["--db", str(db or self.ledger.path)]
        env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}
        if self.progress_dsn:
            env["XENTECK_POSTGRES_DSN"] = self.progress_dsn
        return subprocess.run([
            *(prefix or [sys.executable, "-m", "xenteck.cli"]), "workflow-progress",
            key, "--workspaces", str(root or graph.root), *backend,
        ], timeout=12, env=env, text=True, capture_output=True)

    def observation(self, graph, key, **kwargs):
        run = self.progress_cli(graph, key, **kwargs)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        result = json.loads(run.stdout)
        self.assertEqual(result["mode"], "workflow_progress")
        self.assertIs(result["authorizes_execution"], False)
        for forbidden in ("PRIVATE", str(graph.root), "task_id", '"lease"', '"failure"',
                          '"artifact"', '"operation"', "result.txt"):
            self.assertNotIn(forbidden, run.stdout)
        return result, {n["label"]: n for n in result["nodes"]}

    def test_operator_batch_proves_overlap_and_preserves_capacity_approvals_and_isolation(self):
        def writer(text):
            return ScriptedProvider({
                0: (ModelEvent("tool",call=ToolCall("file.write",{"path":"result.txt","text":text})),
                    ModelEvent("done")),
                1: (ModelEvent("text","Reviewed fixture completed"),ModelEvent("done")),
            })
        a, b = writer("only a"), writer("only b")
        quiet = ScriptedProvider({0:(ModelEvent("text","Fixture done"),ModelEvent("done"))})
        graph = self.build({"first":a,"second":b,"quiet":quiet})
        other = Workflow(self.ledger,graph.root,graph.profiles)
        key = graph.create((
            Node("a","Fixture A",profile="first",scopes=("files:write",),output="result.txt"),
            Node("b","Fixture B",profile="second",scopes=("files:write",),output="result.txt"),
            Node("c","Another independent node",profile="quiet",scopes=()),
            Node("d","Depends on the first two",profile="quiet",depends_on=("a","b"),scopes=()),
        ),parallel=2)
        foreign = graph.create((Node("unselected","Other graph",profile="quiet",scopes=()),))
        original = ScriptedProvider.generate

        async def observe_overlap():
            entered, ready, release = set(), asyncio.Event(), asyncio.Event()
            async def wait_for_sibling(provider,messages,tools,settings):
                if provider is a or provider is b:
                    entered.add("a" if provider is a else "b")
                    if entered=={"a","b"}:
                        ready.set()
                    await release.wait()
                async for item in original(provider,messages,tools,settings):
                    yield item

            with patch.object(ScriptedProvider,"generate",new=wait_for_sibling):
                operation = asyncio.create_task(graph.run_batch(key,limit=4))
                try:
                    await asyncio.wait_for(ready.wait(),timeout=8)
                    self.assertEqual({row["label"]:row["status"] for row in graph.inspect(key)["nodes"]},
                                     {"a":"RUNNING","b":"RUNNING","c":"PENDING","d":"PENDING"})
                    self.assertEqual(await other.run_batch(key,limit=4),[])
                    self.assertIsNone(other.claim(key))
                    self.assertEqual(graph.inspect(foreign)["nodes"][0]["status"],"PENDING")
                    self.assertFalse((graph.root/key/"a"/"result.txt").exists())
                    self.assertFalse((graph.root/key/"b"/"result.txt").exists())
                finally:
                    release.set()
                    result = await asyncio.wait_for(operation,timeout=8)
            return result

        self.assertEqual(asyncio.run(observe_overlap()),
                         [{"label":"a","status":"WAITING"},{"label":"b","status":"WAITING"}])
        before = {row["label"]:row for row in graph.inspect(key)["nodes"]}
        for label in ("a","b"):
            task_id = before[label]["task_id"]
            pending = next(e["payload"] for e in self.ledger.events(task_id) if e["kind"]=="tool_pending")
            self.assertEqual(self.ledger.get(task_id)["state"],"WAITING_APPROVAL")
            self.assertFalse((graph.root/key/label/"result.txt").exists())
            self.ledger.approve(task_id,pending["operation"],"allow","operator")
            graph.resume(key,label)
        self.assertEqual(asyncio.run(other.run_batch(key,limit=2)),
                         [{"label":"a","status":"COMPLETE"},{"label":"b","status":"COMPLETE"}])
        self.assertEqual((graph.root/key/"a"/"result.txt").read_text(),"only a")
        self.assertEqual((graph.root/key/"b"/"result.txt").read_text(),"only b")
        self.assertEqual({row["label"]:row["status"] for row in graph.inspect(key)["nodes"]},
                         {"a":"COMPLETE","b":"COMPLETE","c":"PENDING","d":"PENDING"})
        self.assertEqual(list((graph.root/key/"d"/"inputs").iterdir()),[])
        self.assertEqual(graph.inspect(foreign)["nodes"][0]["status"],"PENDING")
        store = "PostgreSQL" if self.progress_dsn else "SQLite"
        print(f"{store} workflow batch proved simultaneous nodes, capacity, explicit approvals, and isolated outputs")

    def test_operator_batch_refuses_nonfixture_and_does_not_reclaim_expired_lease(self):
        class NonFixture(ScriptedProvider):
            pass
        script = {0:(ModelEvent("text","Fixture run"),ModelEvent("done"))}
        fixture, refused = ScriptedProvider(script), NonFixture(script)
        now = [time.time()]
        graph = self.build({"fixture":fixture,"alternate":refused},clock=lambda:now[0])
        rejected = graph.create((Node("a","first"),Node("b","second",profile="alternate")))
        snapshot = graph.inspect(rejected)
        with self.assertRaisesRegex(ValueError,"fixture profiles"):
            asyncio.run(graph.run_batch(rejected,limit=2))
        self.assertEqual(graph.inspect(rejected),snapshot)
        self.assertEqual(fixture.observations,[])
        self.assertEqual(refused.observations,[])
        for limit in (-1,0,5,True):
            with self.assertRaises(ValueError):
                asyncio.run(graph.run_batch(rejected,limit=limit))

        key = graph.create((Node("a","existing lease"),Node("b","independent fixture")),parallel=2)
        lease = graph.claim(key)
        self.assertEqual(lease["label"],"a")
        now[0] += 121
        self.assertEqual(asyncio.run(graph.run_batch(key,limit=4)),[{"label":"b","status":"COMPLETE"}])
        remaining = graph.inspect(key)["nodes"][0]
        self.assertEqual((remaining["status"],remaining["attempts"]),("RUNNING",1))
        self.assertEqual(graph.claim(key)["label"],"a")
        delayed = graph.create((Node("later","not yet"),),due=now[0]+600)
        self.assertEqual(asyncio.run(graph.run_batch(delayed,limit=2)),[])
        graph.cancel(delayed)
        self.assertEqual(asyncio.run(graph.run_batch(delayed,limit=2)),[])

    def test_operator_batch_keeps_sibling_result_when_one_dispatch_is_interrupted(self):
        quiet = ScriptedProvider({0:(ModelEvent("text","Independent result"),ModelEvent("done"))})
        graph = self.build({"fixture":quiet})
        key = graph.create((Node("a","Interrupted fixture"),Node("b","Independent fixture")),parallel=2)
        run = graph._run_claim
        async def fail_one(claim):
            if claim["label"]=="a":
                raise OSError("private fixture diagnostic")
            return await run(claim)
        with patch.object(graph,"_run_claim",side_effect=fail_one):
            self.assertEqual(asyncio.run(graph.run_batch(key,limit=2)),
                             [{"label":"a","status":"INTERRUPTED"},{"label":"b","status":"COMPLETE"}])
        nodes = graph.inspect(key)["nodes"]
        self.assertEqual([(row["label"],row["status"]) for row in nodes],
                         [("a","RUNNING"),("b","COMPLETE")])
        self.assertEqual(self.ledger.get(nodes[0]["task_id"])["state"],"NEW")
        self.assertEqual(asyncio.run(graph.run_batch(key,limit=4)),[])

    def test_operator_batch_preserves_failure_blocking_for_only_its_graph(self):
        silent = ScriptedProvider({})
        quiet = ScriptedProvider({0:(ModelEvent("text","Useful fixture answer"),ModelEvent("done"))})
        graph = self.build({"silent":silent,"quiet":quiet})
        key = graph.create((Node("a","empty result",profile="silent"),
                            Node("b","independent",profile="quiet"),
                            Node("c","blocked",depends_on=("a",),profile="quiet")),parallel=2)
        self.assertEqual(asyncio.run(graph.run_batch(key,limit=3)),
                         [{"label":"a","status":"FAILED"},{"label":"b","status":"COMPLETE"}])
        self.assertEqual([(row["label"],row["status"]) for row in graph.inspect(key)["nodes"]],
                         [("a","FAILED"),("b","COMPLETE"),("c","BLOCKED")])
        self.assertEqual(asyncio.run(graph.run_batch(key,limit=4)),[])

    def test_progress_cli_observes_real_branching_paused_completed_and_failed_workflow(self):
        graph = self.build(script() | {
            "clean": ScriptedProvider({0: (ModelEvent("text", "PRIVATE_ANSWER"), ModelEvent("done"))}),
            "fail": ScriptedProvider({}),
        })
        write = ("files:read", "files:write")
        key = graph.create((
            Node("a", "PRIVATE_SEED", profile="clean"),
            Node("b", "PRIVATE_EDIT", depends_on=("a",), scopes=write, output="result.txt"),
            Node("c", "PRIVATE_FAILURE", depends_on=("a",), profile="fail"),
            Node("d", "PRIVATE_MERGE", depends_on=("b", "c")),
        ))
        before, nodes = self.observation(graph, key)
        self.assertEqual(nodes["a"]["reason"], "eligible_on_next_valid_tick")
        self.assertEqual(nodes["d"]["prerequisites"], [
            {"label": "b", "status": "PENDING"}, {"label": "c", "status": "PENDING"},
        ])
        self.assertEqual(nodes["d"]["reason"], "waiting_for_prerequisite")
        self.assertEqual(asyncio.run(graph.run_once(key)), {"label": "a", "status": "COMPLETE"})
        self.assertEqual(asyncio.run(graph.run_once(key)), {"label": "b", "status": "WAITING"})
        self.assertEqual(asyncio.run(graph.run_once(key)), {"label": "c", "status": "FAILED"})
        selected = graph.inspect(key)
        ids = [node["task_id"] for node in selected["nodes"]]
        events = [self.ledger.events(task) for task in ids]
        settled, nodes = self.observation(graph, key)
        self.assertGreaterEqual(settled["observed_at"], before["observed_at"])
        self.assertEqual({label: node["reason"] for label, node in nodes.items()}, {
            "a": "recorded_complete", "b": "waiting_approval_state",
            "c": "recorded_failed", "d": "recorded_blocked",
        })
        self.assertEqual(nodes["d"]["prerequisites"], [
            {"label": "b", "status": "WAITING"}, {"label": "c", "status": "FAILED"},
        ])
        self.assertEqual(graph.inspect(key), selected)
        self.assertEqual([self.ledger.events(task) for task in ids], events)
        self.assertFalse((graph.root / key / "b" / "result.txt").exists())
        paused_id = ids[1]
        pending = next(event["payload"] for event in events[1] if event["kind"] == "tool_pending")
        self.ledger.approve(paused_id, pending["operation"], "allow", "operator")
        graph.resume(key, "b")
        self.assertEqual(asyncio.run(graph.run_once(key)), {"label": "b", "status": "COMPLETE"})
        self.assertEqual(self.observation(graph, key)[1]["b"]["reason"], "recorded_complete")

    def test_progress_cli_distinguishes_delay_capacity_reclaim_and_binding(self):
        now = [time.time()]
        graph = self.build(clock=lambda: now[0])
        nodes = (Node("one", "PRIVATE_1"), Node("two", "PRIVATE_2"))
        delayed = graph.create(nodes, parallel=1, due=now[0] + 600)
        state, entries = self.observation(graph, delayed)
        self.assertEqual(state["due"], now[0] + 600)
        self.assertEqual(state["max_parallel"], 1)
        self.assertEqual(entries["two"]["reason"], "not_due")
        key = graph.create(nodes, parallel=1, due=0)
        for _ in range(3):
            claim = graph.claim(key)
            self.assertEqual(claim["label"], "one")
            with self.ledger.transaction() as db:
                db.execute("UPDATE workflow_node SET lease_until=? WHERE workflow_id=? AND label=?",
                           (now[0] + 600, key, "one"))
            state, entries = self.observation(graph, key)
            self.assertEqual(state["active_nodes"], 1)
            self.assertEqual(entries["one"]["reason"], "active")
            self.assertEqual(entries["two"]["reason"], "at_capacity")
            with self.ledger.transaction() as db:
                db.execute("UPDATE workflow_node SET lease_until=0 WHERE workflow_id=? AND label=?",
                           (key, "one"))
            state, entries = self.observation(graph, key)
            self.assertEqual(state["active_nodes"], 0)
            self.assertEqual(entries["one"]["reason"], "expired_attempts_exhausted"
                             if claim["attempts"] == 3 else "eligible_on_next_valid_tick")
            self.assertEqual(entries["one"]["status"], "RUNNING")
        graph.cancel(key)
        self.assertTrue(self.observation(graph, key)[0]["cancelled"])
        elsewhere = graph.root.parent / "other"
        (elsewhere / key).mkdir(parents=True)
        for selector, root in ((key, elsewhere), ("1"*32, graph.root), ("PRIVATE_BAD_ID", graph.root)):
            denied = self.progress_cli(graph, selector, root=root)
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertEqual(denied.stdout, "")
            self.assertNotIn("PRIVATE", denied.stderr)
            self.assertNotIn(str(root), denied.stderr)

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
    progress_dsn = None

    def test_progress_cli_only_reads_existing_store_and_does_not_guess_approval(self):
        graph = self.build()
        key = graph.create((Node("one", "PRIVATE_STATE"),))
        claim = graph.claim(key)
        graph.finish(claim, "WAITING", failure="PRIVATE_FAILURE")
        self.assertEqual(self.ledger.get(claim["task_id"])["state"], "NEW")
        guard = """
import sqlite3, sys
from xenteck import ledger, profiles
real = sqlite3.connect
def read_only(filename, *args, **kwargs):
    assert filename.endswith("?mode=ro") and kwargs.get("uri") is True
    db = real(filename, *args, **kwargs)
    allowed = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}
    def check(action, table, column, database, origin):
        if action == sqlite3.SQLITE_PRAGMA and (table, column) in {
            ("trusted_schema", "OFF"), ("query_only", "ON")
        }:
            return sqlite3.SQLITE_OK
        if action in allowed and table not in {"event", "approval", "memory", "workflow_extension"}:
            assert column not in {"prompt", "lease", "failure", "artifact", "artifact_digest", "output"}
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY
    db.set_authorizer(check)
    return db
sqlite3.connect = read_only
def forbidden(*args, **kwargs):
    raise AssertionError("progress must not initialize a ledger or provider")
ledger.Ledger.__init__ = profiles.ScriptedProvider = profiles.OllamaProvider = forbidden
def observe(event, args):
    if event.startswith("socket.") or event == "subprocess.Popen":
        raise AssertionError("progress attempted runtime activity")
sys.addaudithook(observe)
from xenteck.cli import main
raise SystemExit(main())
"""
        before = graph.inspect(key)
        actual, nodes = self.observation(graph, key, prefix=[sys.executable, "-c", guard])
        self.assertEqual(nodes["one"]["reason"], "waiting_for_operator_resume")
        self.assertEqual(actual["active_nodes"], 0)
        self.assertEqual(graph.inspect(key), before)
        missing = graph.root.parent / "PRIVATE_MISSING"
        alias = graph.root.parent / "PRIVATE_SYMLINK"
        alias.symlink_to(self.ledger.path)
        shared = graph.root.parent / "PRIVATE_HARDLINK"
        os.link(self.ledger.path, shared)
        try:
            for db in (missing, alias, shared):
                denied = self.progress_cli(graph, key, db=db)
                self.assertEqual(denied.returncode, 2, denied.stderr)
                self.assertEqual(denied.stdout, "")
                self.assertNotIn("PRIVATE", denied.stderr)
        finally:
            shared.unlink()
        self.assertFalse(missing.exists())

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
        cls.progress_dsn = server.get_uri(database="postgres")
        cls.ledger=PostgresLedger(cls.progress_dsn,migrate=True)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_bound_workflow_progress_api_reads_native_postgres_without_mutation(self):
        try:
            from fastapi.testclient import TestClient
            from xenteck.api import create_app
        except ImportError:
            self.skipTest("requires API test dependencies")
        graph = self.build()
        root = Path(self.temp.name)
        work = root/"standalone"
        work.mkdir()
        token = "synthetic-postgres-progress-api-token"
        client = TestClient(create_app(root/"must-not-create.sqlite",work,token,
                                       allowed_hosts=("testserver",),postgres_dsn=self.progress_dsn,
                                       workflow_root=graph.root,workflow_profiles=graph.profiles))
        key = graph.create((
            Node("first","PRIVATE_POSTGRES_EDIT",scopes=("files:write",), output="result.txt"),
            Node("later","PRIVATE_POSTGRES_DEPENDENT",depends_on=("first",)),
        ))
        self.assertEqual(asyncio.run(graph.run_once(key)),{"label":"first","status":"WAITING"})
        before = graph.inspect(key)
        tasks = [node["task_id"] for node in before["nodes"]]
        events = [self.ledger.events(task) for task in tasks]
        route = f"/workflows/{key}/progress"
        headers = {"Authorization":"Bearer "+token}
        reply = client.get(route,headers=headers)
        self.assertEqual(reply.status_code,200,reply.text)
        self.assertEqual({row["label"]:row["reason"] for row in reply.json()["nodes"]},
                         {"first":"waiting_approval_state","later":"waiting_for_prerequisite"})
        self.assertNotIn("PRIVATE_POSTGRES",reply.text)
        self.assertEqual(graph.inspect(key),before)
        self.assertEqual([self.ledger.events(task) for task in tasks],events)
        self.assertFalse((root/"must-not-create.sqlite").exists())
        foreign = root/"foreign"
        foreign.mkdir()
        (foreign/key).mkdir()
        other = TestClient(create_app(root/"never.sqlite",work,token,allowed_hosts=("testserver",),
                                      postgres_dsn=self.progress_dsn,workflow_root=foreign,
                                      workflow_profiles=graph.profiles))
        self.assertEqual(other.get(route,headers=headers).status_code,404)
        print("Native PostgreSQL workflow progress API preserved task history and refused a foreign graph root")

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
    def test_foreground_batch_cli_is_explicit_and_selects_only_ready_nodes(self):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root/"files"
            work.mkdir()
            db = root/"state.sqlite"
            base=[sys.executable,"-m","xenteck.workflow_cli","--db",str(db),
                  "--workspaces",str(work),"--profiles",str(source/"examples/workflow-profiles.json")]
            def invoke(*args):
                return subprocess.run([*base,*args],capture_output=True,text=True,timeout=10)
            wrong = invoke("--allow-local-model","run-batch","a"*32,"--limit","2")
            self.assertEqual(wrong.returncode,2)
            self.assertFalse(db.exists())
            created = invoke("create",str(source/"examples/workflow-plan.json"))
            self.assertEqual(created.returncode,0,created.stderr)
            key = json.loads(created.stdout)["id"]
            self.assertEqual(invoke("run-batch",key).returncode,2)
            self.assertEqual(invoke("run-batch",key,"--limit","5").returncode,2)
            batch = invoke("run-batch",key,"--limit","4")
            self.assertEqual(batch.returncode,0,batch.stderr)
            self.assertEqual(json.loads(batch.stdout)["executed"],[
                {"label":"part-a","status":"WAITING"},{"label":"part-b","status":"WAITING"}])
            rerun = invoke("run-batch",key,"--limit","2")
            self.assertEqual(rerun.returncode,0,rerun.stderr)
            self.assertEqual(json.loads(rerun.stdout),{"executed":[]})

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
