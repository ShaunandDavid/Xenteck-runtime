import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import tempfile
import time
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace


class WorkerScenarios:
    async def test_due_job_waits_for_exact_human_decision_across_restart(self):
        now = [100.0]
        state = State(self.ledger, clock=lambda: now[0])
        path = self.work.root / "updated"
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "updated", "text": "first"})),
                ModelEvent("done")),
            1: (ModelEvent("tool", call=ToolCall("file.write", {"path": "updated", "text": "second"})),
                ModelEvent("done")),
            2: (ModelEvent("text", "finished"), ModelEvent("done")),
        })
        providers = ProviderRegistry({"fixture": provider})
        identity = self.work.identity()
        engine = Engine(self.ledger, providers, Broker(self.work.specs()), workspace=identity)
        task = self.ledger.create("write after approval", scopes=("files:write",), workspace=identity)
        key = state.schedule(task, 102.0)
        with self.assertRaises(Conflict):
            state.schedule(task, 100)
        self.assertEqual(await once(state, engine), {"job": None})
        now[0] = 102.0
        self.assertEqual((await once(state, engine))["outcome"], "WAITING_OPERATOR")
        self.assertFalse(path.exists())
        reopened = self.reopen()
        state = State(reopened, clock=lambda: now[0])
        engine = Engine(reopened, providers, Broker(self.work.specs()), workspace=identity)
        self.assertEqual(await once(state, engine), {"job": None})
        first = next(e["payload"]["operation"] for e in reopened.events(task) if e["kind"] == "tool_pending")
        reopened.approve(task, first, "allow", "human-one")
        self.assertEqual((await once(state, engine))["outcome"], "WAITING_OPERATOR")
        self.assertEqual(path.read_text(), "first")
        self.assertEqual(await once(state, engine), {"job": None})
        second = next(e["payload"]["operation"] for e in reversed(reopened.events(task)) if e["kind"] == "tool_pending")
        self.assertNotEqual(first, second)
        reopened.approve(task, second, "deny", "human-two")
        self.assertEqual(await once(state, engine), {"job": key, "outcome": "DONE"})
        self.assertEqual(path.read_text(), "first")
        self.assertEqual(sum(e["kind"] == "tool_started" for e in reopened.events(task)), 1)
        self.assertNotIn("lease", state.jobs(identity)[0])

    async def test_concurrent_workers_do_not_duplicate_and_crash_does_not_replay(self):
        now = [100.0]
        identity = self.work.identity()
        state = State(self.ledger, clock=lambda: now[0])
        call = ToolCall("file.write", {"path": "untouched", "text": "never"})
        provider = ScriptedProvider({0: (ModelEvent("tool", call=call), ModelEvent("done"))})
        providers = ProviderRegistry({"fixture": provider})
        task = self.ledger.create("must never repeat", scopes=("files:write",), workspace=identity)
        key = state.schedule(task, now[0])
        engine = Engine(self.ledger, providers, Broker(self.work.specs()), workspace=identity)
        self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
        op = next(e["payload"]["operation"] for e in self.ledger.events(task) if e["kind"] == "tool_pending")
        self.ledger.approve(task, op, "allow", "human")
        self.ledger.change(self.ledger.get(task), target="RUNNING", consume=op,
                           records=[("tool_started", {"operation": op})])
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(lambda _: State(self.reopen(), clock=lambda: now[0])
                                   .claim(2, workspace=identity), range(4)))
        self.assertEqual([item["id"] for item in claims if item], [key])
        self.assertEqual(await once(state, engine), {"job": None})
        now[0] += 2
        self.assertEqual(await once(State(self.reopen(), clock=lambda: now[0]), engine),
                         {"job": key, "outcome": "FAILED"})
        self.assertFalse((self.work.root / "untouched").exists())
        self.assertEqual(sum(e["kind"] == "tool_started" for e in self.ledger.events(task)), 1)
        self.assertTrue(any("manual reconciliation" in e["payload"].get("code", "")
                            for e in self.ledger.events(task) if e["kind"] == "failure"))

    async def test_expired_approval_resumes_as_denied_without_writing(self):
        identity = self.work.identity()
        state = State(self.ledger)
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "expired", "text": "no"})),
                ModelEvent("done")),
            1: (ModelEvent("text", "Action expired"), ModelEvent("done")),
        })
        engine = Engine(self.ledger, ProviderRegistry({"fixture": provider}), Broker(self.work.specs()),
                        workspace=identity)
        task = self.ledger.create("do not write after expiry", scopes=("files:write",), workspace=identity)
        state.schedule(task, 0)
        self.assertEqual((await once(state, engine))["outcome"], "WAITING_OPERATOR")
        with self.ledger.transaction() as db:
            db.execute("UPDATE approval SET expires=? WHERE task_id=?", (time.time() - 1, task))
        self.assertEqual((await once(state, engine))["outcome"], "DONE")
        self.assertFalse((self.work.root / "expired").exists())
        self.assertTrue(any(e["kind"] == "tool_denied" for e in self.ledger.events(task)))

    async def test_limits_claims_to_matching_workspace_profile_and_tool_catalog(self):
        state = State(self.ledger, clock=lambda: 100)
        identity = self.work.identity()
        other = self.ledger.create("other", workspace=identity + ":other")
        profile = self.ledger.create("local", profile="unloaded-profile", workspace=identity)
        missing_tool = self.ledger.create("git", scopes=("git:read",), workspace=identity)
        for key in (other, profile, missing_tool):
            state.schedule(key, 100)
        provider = ScriptedProvider({0: (ModelEvent("text", "would not run"), ModelEvent("done"))})
        engine = Engine(self.ledger, ProviderRegistry({"fixture": provider}), Broker(self.work.specs()),
                        workspace=identity)
        self.assertEqual(await once(state, engine), {"job": None})
        self.assertEqual({row["task_id"] for row in state.jobs(identity)}, {profile, missing_tool})
        self.assertEqual(provider.observations, [])


class SQLiteWorker(WorkerScenarios, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        directory = self.root / "work"
        directory.mkdir()
        self.work = Workspace(directory)
        self.ledger = Ledger(self.root / "state.sqlite")

    def reopen(self):
        return Ledger(self.ledger.path)


class WorkerCLI(unittest.TestCase):
    def test_worker_process_restarts_parks_resumes_without_manual_restart_and_stops(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "work"
            directory.mkdir()
            (directory / "input.txt").write_text("fixture")
            base = [sys.executable, "-m", "xenteck.cli", "--db", str(root / "worker.sqlite"),
                    "--workspace", str(directory)]

            def call(*args):
                return json.loads(subprocess.check_output(base + list(args), timeout=8))

            def start():
                proc = subprocess.Popen(base + ["worker-run", "--poll-seconds", "0.2"],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
                self.addCleanup(kill, proc)
                self.assertEqual(line(proc)["worker"], "ready")
                return proc

            def kill(proc):
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
                proc.stdout.close()

            def line(proc):
                with selectors.DefaultSelector() as selector:
                    selector.register(proc.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=8), "worker did not report a state")
                    return json.loads(proc.stdout.readline())

            def stop(proc):
                proc.terminate()
                self.assertEqual(line(proc)["worker"], "stopped")
                self.assertEqual(proc.wait(timeout=8), 0)

            task = call("start", "--queue-only", "--allow-file-write", "queued fixture")["id"]
            job = call("schedule", task, "0")["job"]
            worker = start()
            self.assertEqual(line(worker), {"job": job, "outcome": "WAITING_OPERATOR"})
            self.assertFalse((directory / "result.txt").exists())
            stop(worker)

            worker = start()
            status = call("status", task)
            self.assertEqual(status["state"], "WAITING_APPROVAL")
            self.assertFalse((directory / "result.txt").exists())
            call("approve", task, status["approval"]["operation"], "allow")
            self.assertEqual(line(worker), {"job": job, "outcome": "DONE"})
            self.assertEqual((directory / "result.txt").read_text(), "fixture complete\n")
            self.assertEqual(call("jobs")[0]["state"], "DONE")
            stop(worker)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires live PostgreSQL fixture")
class PostgresWorker(WorkerScenarios, unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        server = pgserver.get_server(Path(temp.name) / "db", cleanup_mode="stop")
        cls.addClassCleanup(server.cleanup)
        cls.dsn = server.get_uri(database="postgres")

    def setUp(self):
        from xenteck.postgres import PostgresLedger
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Workspace(temp.name)
        self.ledger = PostgresLedger(self.dsn, migrate=True)

    def reopen(self):
        from xenteck.postgres import PostgresLedger
        return PostgresLedger(self.dsn)
