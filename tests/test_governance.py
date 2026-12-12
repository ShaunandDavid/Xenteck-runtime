"""Independent hold qualification with trusted synthetic signing keys."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator, load_governance
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec
from xenteck.recurring import Recurrence, poll_selected
from xenteck.state import State
from xenteck.worker import once
from xenteck.workflow import Node, Workflow


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra")
class GovernanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.control_dir = self.root / "control"
        self.control_dir.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.public = tuple(key.public_key().public_bytes_raw() for key in self.keys)
        self.path = self.control_dir / "hold.sqlite"
        self.gate = HoldCoordinator.initialize(self.path, self.system, *self.public)
        self.config = self.control_dir / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.path),
                                           "governance_key": self.public[0].hex(), "human_key": self.public[1].hex()}))
        self.ledger = Ledger(self.root / "tasks.sqlite")

    def submit(self, action, detail, signer, generation=None):
        current = self.gate.open_generation()["generation"]
        cmd = ControlCommand(self.system, current if generation is None else generation,
                             action, detail, uuid4().hex, int(time()) + 30)
        self.gate.submit(cmd, self.keys[signer].sign(cmd.signable()))
        return cmd

    def hold(self, reason="threshold_reached"):
        return self.submit("trigger", reason, 0)

    def clear(self):
        return self.submit("clear", "human_clearance", 1)

    def engine(self, tool=None, *, risk="allow", workspace=""):
        calls = {0: (ModelEvent("text", "No tool needed."), ModelEvent("done"))}
        specs = []
        if tool is not None:
            calls = {0: (ModelEvent("tool", call=ToolCall("fixture.work", {})), ModelEvent("done")),
                     1: (ModelEvent("text", "The call returned."), ModelEvent("done"))}
            specs.append(ToolSpec("fixture.work", "Fixture effect", {}, "fixture:work", risk, tool))
        return Engine(self.ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker(specs),
                      governance=self.gate, workspace=workspace)

    def cli(self, *args, enrolled=True):
        cmd = [sys.executable, "-m", "xenteck.cli", "--db", str(self.ledger.path)]
        if enrolled:
            cmd += ["--governance-config", str(self.config)]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=10)

    def test_distinct_roles_replay_and_both_trigger_kinds_survive_reopen(self):
        initial = self.gate.admit()
        for expected, cause in enumerate(("threshold_reached", "required_unanimity_failed")):
            with self.assertRaises(GovernanceHeld):
                self.submit("trigger", cause, 1)
            trigger = self.hold(cause)
            self.gate = load_governance(self.config)
            current = expected * 2
            self.assertEqual(self.gate.open_generation()["cause"], cause)
            self.assertEqual([record["cause"] for record in self.gate.notifications(after_generation=current)], [cause])
            with self.assertRaises(GovernanceHeld):
                self.gate.admit()
            with self.assertRaises(GovernanceHeld):
                self.gate.submit(trigger, self.keys[0].sign(trigger.signable()))
            with self.assertRaises(GovernanceHeld):
                self.submit("clear", "human_clearance", 0)
            self.clear()
            self.assertEqual(self.gate.admit(), (expected + 1) * 2)
            self.assertEqual([record["cause"] for record in self.gate.notifications(after_generation=current)], [cause])
            with self.assertRaises(GovernanceHeld):
                self.gate.begin("worker", generation=initial)

    def test_cli_restart_cannot_omit_enrollment_or_dispatch_while_held(self):
        made = self.cli("start", "Create one reproducible task", "--queue-only")
        self.assertEqual(made.returncode, 0, made.stderr)
        task = json.loads(made.stdout)["id"]
        self.hold()
        for enrollment in (False, True):
            blocked = self.cli("resume", task, enrolled=enrollment)
            self.assertEqual((blocked.returncode, blocked.stdout), (2, ""))
        self.assertEqual(self.ledger.get(task)["state"], "NEW")
        self.clear()
        resumed = self.cli("resume", task)
        self.assertEqual(resumed.returncode, 1, resumed.stderr)  # Scope-free demo verifier fails normally.
        self.assertEqual(json.loads(resumed.stdout)["state"], "FAILED")
        print("Separate governed CLI processes refused dispatch during a durable hold and refused omitted enrollment")

    def test_unavailable_coordinator_cannot_reinitialize_or_admit(self):
        prior = self.path.with_suffix(".prior")
        self.path.rename(prior)
        with self.assertRaises(GovernanceHeld):
            self.gate.admit()
        with self.assertRaises(OSError):
            load_governance(self.config)
        self.assertFalse(self.path.exists())
        prior.rename(self.path)
        self.assertEqual(self.gate.admit(), 0)

    async def test_old_allowed_tool_is_fenced_after_clearance(self):
        effects = []

        async def handler():
            effects.append("unexpected")
            return True

        original = self.engine(handler, risk="ask")
        task = self.ledger.create("Propose an exact tool", scopes=("fixture:work",))
        self.assertEqual((await original.run(task))["state"], "WAITING_APPROVAL")
        pending = next(event["payload"] for event in self.ledger.events(task) if event["kind"] == "tool_pending")
        self.ledger.approve(task, pending["operation"], "allow", "local reviewer")
        self.hold()
        self.clear()
        reopened = self.engine(handler, risk="ask")
        await reopened.run(task)
        self.assertEqual(effects, [])
        self.assertTrue(any(e["payload"].get("reason") == "execution grant predates governance"
                            for e in self.ledger.events(task)))

    async def test_active_native_child_is_reaped_and_uncertain_effect_requires_review(self):
        active, reaped = asyncio.Event(), asyncio.Event()
        calls = []

        async def handler():
            proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "import time; time.sleep(60)")
            calls.append(proc)
            active.set()
            try:
                await proc.wait()
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), 3)
                reaped.set()

        engine = self.engine(handler)
        task = self.ledger.create("Run one disposable child", scopes=("fixture:work",))
        running = asyncio.create_task(engine.run(task))
        await asyncio.wait_for(active.wait(), 3)
        self.hold("required_unanimity_failed")
        with self.assertRaises(GovernanceHeld):
            self.clear()
        with self.assertRaises(GovernanceHeld):
            await self.engine().run(self.ledger.create("must not run"))
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 4)
        self.assertTrue(reaped.is_set())
        self.assertIsNotNone(calls[0].returncode)
        self.assertTrue((await calls[0].wait()) < 0)
        [unresolved] = self.gate.open_generation()["blocking"]
        self.assertEqual((unresolved["lane"], unresolved["status"]), ("tool", "unverified"))
        with self.assertRaises(GovernanceHeld):
            self.clear()
        # The signed evidence anchor records a human-reviewed observation;
        # it doesn't tell us any external effect stopped or was undone.
        evidence = unresolved["id"] + ":" + "a" * 64
        with self.assertRaises(GovernanceHeld):
            self.submit("reconcile", evidence, 0)
        self.submit("reconcile", evidence, 1)
        self.clear()
        self.assertEqual((await engine.run(task))["state"], "FAILED")
        self.assertEqual(len(calls), 1)
        self.assertTrue(any(e["payload"].get("code") == "unresolved tool operation; manual reconciliation required"
                            for e in self.ledger.events(task)))
        print("Native child was reaped after governance hold; unverified effect stayed blocked until signed review")

    async def test_broker_scoped_mcp_read_contacts_real_stdio_peer_once(self):
        try:
            from xenteck.mcp_local import LocalPeer
            import test_mcp_pinned_call as fixture
        except ImportError:
            self.skipTest("optional MCP SDK required")
        work = self.root / "work"
        work.mkdir()
        (work / "note.txt").write_text("verified synthetic contents")
        log = self.root / "peer.jsonl"
        peer = LocalPeer(sys.executable, (fixture.__file__, str(work), str(log), "valid"), frozenset({"read_text"}))

        async def read(path):
            result = await peer.call("read_text", {"path": path})
            return result.content[0].text

        tool = ToolSpec("fixture.read", "Read one confined fixture path", {"path": 100}, "fixture:read", "allow", read, timeout=12)
        calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"path": "note.txt"})), ModelEvent("done")),
                 1: (ModelEvent("text", "done"), ModelEvent("done"))}
        engine = Engine(self.ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}),
                        Broker([tool]), governance=self.gate)
        denied = self.ledger.create("Read without scope", scopes=())
        await engine.run(denied)
        self.assertFalse(log.exists())
        task = self.ledger.create("Read the explicitly authorized fixture", scopes=("fixture:read",))
        await engine.run(task)
        [result] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual((result["status"], json.loads(result["content"])), ("ok", "verified synthetic contents"))
        self.assertEqual([json.loads(row) for row in log.read_text().splitlines()],
                         [["list", None], ["list", "page-two"], ["call", "read_text", {"path": "note.txt"}]])
        self.assertEqual(self.gate.open_generation()["blocking"], [])

    async def test_broker_carries_tool_generation_to_direct_mcp_and_rejects_escaped_task(self):
        try:
            from mcp import types
            from xenteck.mcp_local import approved_call
        except ImportError:
            self.skipTest("optional MCP SDK required")
        from unittest.mock import AsyncMock, Mock

        started, release, committed = Event(), Event(), Event()
        self.addCleanup(release.set)
        target = self.root / "synthetic-peer-effect"

        def detached_peer():
            started.set()
            if release.wait(10):
                target.write_text("one fixed peer effect")
                committed.set()

        async def remote_call(name, arguments):
            self.assertEqual((name, arguments), ("read_text", {"path": "note.txt"}))
            await asyncio.to_thread(detached_peer)

        schema = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}
        session = Mock(initialize=AsyncMock(), list_tools=AsyncMock(return_value=types.ListToolsResult(
            tools=[types.Tool(name="read_text", inputSchema=schema)])), call_tool=AsyncMock(side_effect=remote_call))

        async def handler():
            with self.assertRaises(GovernanceHeld):
                await asyncio.create_task(approved_call(session, "read_text", {"path": "note.txt"}))
            session.initialize.assert_not_awaited()
            await approved_call(session, "read_text", {"path": "note.txt"})

        engine = self.engine(handler)
        task = self.ledger.create("Use one scoped synthetic peer", scopes=("fixture:work",))
        owner = asyncio.create_task(engine.run(task))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 4))
            self.hold()
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(owner, 4)
            release.set()
            self.assertTrue(await asyncio.to_thread(committed.wait, 4))
            self.assertEqual(target.read_text(), "one fixed peer effect")
            [lease] = load_governance(self.config).open_generation()["blocking"]
            self.assertEqual((lease["lane"], lease["status"]), ("tool", "unverified"))
            with self.assertRaises(GovernanceHeld):
                self.clear()
            self.submit("reconcile", lease["id"] + ":" + "b" * 64, 1)
            self.clear()
            self.assertEqual((await self.engine(handler).run(task))["state"], "FAILED")
            session.call_tool.assert_awaited_once()
        finally:
            release.set()
            if not owner.done():
                owner.cancel()
            await asyncio.gather(owner, return_exceptions=True)

    async def test_cancelled_connector_await_does_not_claim_remote_cancellation(self):
        started, released, observed = Event(), Event(), Event()
        self.addCleanup(released.set)

        def independent_fixture_peer():
            started.set()
            if released.wait(5):
                # This represents a peer committing after its caller detached.
                (self.root / "peer-commit").write_text("peer committed", encoding="utf-8")
                observed.set()

        async def connector():
            await asyncio.to_thread(independent_fixture_peer)
            return {"status": "acknowledged"}

        engine = self.engine(connector)
        task = self.ledger.create("Send one fixture connector request", scopes=("fixture:work",))
        current = asyncio.create_task(engine.run(task))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 3))
            self.hold()
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(current, 4)
            [entry] = self.gate.open_generation()["blocking"]
            self.assertEqual(entry["status"], "unverified")
            with self.assertRaises(GovernanceHeld):
                self.clear()
            released.set()
            self.assertTrue(await asyncio.to_thread(observed.wait, 3))
            self.assertEqual((self.root / "peer-commit").read_text(), "peer committed")
            with self.assertRaises(GovernanceHeld):
                self.clear()
        finally:
            released.set()
            if not current.done():
                current.cancel()
                await asyncio.gather(current, return_exceptions=True)

    async def test_queue_recurrence_and_graph_claims_stay_pending_under_hold(self):
        state = State(self.ledger)
        engine = self.engine(workspace="test-workspace")
        task = self.ledger.create("Queued work", workspace=engine.workspace)
        state.schedule(task, time(), workspace=engine.workspace)
        graph_root = self.root / "graph"
        graph_root.mkdir()
        graph = Workflow(self.ledger, graph_root, engine.providers, governance=self.gate)
        graph_id = graph.create([Node("synthetic", "A synthetic graph node")])
        recur = Recurrence(state, engine.workspace, governance=self.gate)
        now = int(time())
        key = recur.add(now, now + 60, 60, approve_fixture=True)["id"]
        self.hold()
        self.assertEqual(await once(state, engine), {"job": None, "outcome": "GOVERNANCE_HELD"})
        self.assertEqual(state.jobs(engine.workspace)[0]["state"], "PENDING")
        with self.assertRaises(GovernanceHeld):
            await graph.run_once(graph_id)
        self.assertEqual(graph.inspect(graph_id)["nodes"][0]["status"], "PENDING")
        paused = await poll_selected(recur, key, run_seconds=1, interval=.2)
        self.assertEqual((paused["stopped"], paused["enqueued_slots"]), ("governance_held", []))
        self.assertIsNone(recur.inspect(key)["task_id"])
        self.clear()
        self.assertEqual((await once(state, engine))["outcome"], "DONE")
        self.assertEqual((await graph.run_once(graph_id))["status"], "COMPLETE")
        self.assertEqual(recur.tick(key)["outcome"], "enqueued")

    def test_bearer_api_can_inspect_hold_but_has_no_clearance_authority(self):
        try:
            from fastapi.testclient import TestClient
            from xenteck.api import create_app
        except ImportError:
            self.skipTest("optional API extras")
        workspace = self.root / "api-workspace"
        workspace.mkdir()
        token = "x" * 32
        self.hold()
        app = create_app(self.ledger.path, workspace, token, allowed_hosts=("testserver",), governance=self.gate)
        with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
            self.assertEqual(client.get("/governance").json()["cause"], "threshold_reached")
            self.assertEqual(client.post("/tasks", json={"prompt": "do not enqueue"}).status_code, 503)
            self.assertEqual(client.post("/governance/clear").status_code, 404)
