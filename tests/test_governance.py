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

from xenteck.cli import status
from xenteck.context_window import turns as saved_turns
from xenteck.engine import AWAITING_REVIEW, LEASE_EVENT, UNKNOWN_OUTCOME, Engine, awaiting_review
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator, WorkLease, load_governance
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
        # The signed review releases the task, not the call (ruling of 2026-12-15).
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        self.assertEqual(len(calls), 1)
        self.assertEqual([e["payload"]["status"] for e in self.ledger.events(task) if e["kind"] == "tool_result"],
                         ["unknown"])
        print("Native child was reaped after governance hold; unverified effect stayed blocked until signed review")

    async def _lost_mid_call(self, calls, *, hold=False):
        """Start one long call, then stop it mid-call by a hold or by losing the worker."""
        entered = asyncio.Event()

        async def handler():
            calls.append("ran")
            entered.set()
            await asyncio.sleep(60)

        task = self.ledger.create("Run one long call", scopes=("fixture:work",))
        running = asyncio.create_task(self.engine(handler).run(task))
        await asyncio.wait_for(entered.wait(), 3)
        if hold:
            self.hold()
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(running, 4)
        else:
            running.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await running
        [named] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == LEASE_EVENT]
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "unverified")
        return task, named, handler

    async def test_signed_review_of_the_calls_own_lease_resumes_the_task_with_an_unknown_outcome(self):
        calls = []
        task, named, handler = await self._lost_mid_call(calls, hold=True)
        [blocking] = self.gate.open_generation()["blocking"]
        self.assertEqual((blocking["id"], blocking["lane"]), (named["lease"], "tool"))
        # Held and unreviewed: resuming is refused, without failing the task or running the call again.
        with self.assertRaises(GovernanceHeld):
            await self.engine(handler).run(task)
        self.assertEqual(self.ledger.get(task)["state"], "RUNNING")
        self.submit("reconcile", named["lease"] + ":" + "d" * 64, 1)
        self.clear()
        row = await self.engine(handler).run(task)
        self.assertEqual((row["state"], calls), ("COMPLETE", ["ran"]))
        events = self.ledger.events(task)
        [result] = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual(result, {"name": "fixture.work", "operation": named["operation"], "status": "unknown",
                                  "reason": UNKNOWN_OUTCOME})
        self.assertFalse(any(e["kind"] == "failure" for e in events))
        told = [message["content"] for turn in saved_turns(events) for message in turn if message["role"] == "tool"]
        self.assertEqual([json.loads(content) for content in told],
                         [{"name": "fixture.work", "status": "unknown", "reason": UNKNOWN_OUTCOME}])
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "human_reconciled")
        print("A hold mid-call stopped the task; after signed review of that call's own lease it resumed, "
              "the model was told the outcome is unknown, and the call never ran again")

    async def test_without_a_signed_review_of_its_own_lease_a_started_call_waits_unchanged(self):
        # Grandpa's ruling of 2026-12-16 ("Wait, don't fail"): the task waits for the review.
        calls = []
        first, mine, handler = await self._lost_mid_call(calls)
        second, other, _ = await self._lost_mid_call(calls)
        # A review of another call's lease releases that call only.
        self.submit("reconcile", other["lease"] + ":" + "e" * 64, 1)
        before = self.ledger.get(first)
        for _ in range(2):
            engine = self.engine(handler)
            row = await engine.run(first)
            self.assertEqual((row["state"], row["turns"]), (before["state"], before["turns"]))
            self.assertEqual(engine.providers.resolve("fixture").observations, [])  # the model was not asked
        events = self.ledger.events(first)
        waiting = {"name": "fixture.work", "operation": mine["operation"], "lease": mine["lease"],
                   "generation": mine["generation"], "status": "unverified"}
        self.assertEqual([e["payload"] for e in events if e["kind"] == AWAITING_REVIEW], [waiting])
        self.assertFalse(any(e["kind"] in {"failure", "tool_result"} for e in events))
        self.assertEqual(awaiting_review(self.ledger.get(first), events), waiting)
        self.assertEqual(status(self.ledger, first)["awaiting_review"], waiting)
        self.assertEqual(self.gate.settlement(WorkLease(mine["generation"], mine["lease"])), "unverified")
        self.assertEqual((await self.engine(handler).run(second))["state"], "COMPLETE")
        self.assertIsNone(awaiting_review(self.ledger.get(second), self.ledger.events(second)))
        # After its own signed review, the next resume continues with an unknown outcome.
        self.submit("reconcile", mine["lease"] + ":" + "d" * 64, 1)
        row = await self.engine(handler).run(first)
        self.assertEqual(row["state"], "COMPLETE")
        events = self.ledger.events(first)
        [result] = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual((result["status"], result["reason"]), ("unknown", UNKNOWN_OUTCOME))
        self.assertFalse(any(e["kind"] == "failure" for e in events))
        self.assertIsNone(awaiting_review(row, events))
        self.assertNotIn("awaiting_review", status(self.ledger, first))
        self.assertEqual(calls, ["ran", "ran"])
        print("Without a signed review of its own lease a started call left its task waiting, unchanged and "
              "resumable: neither the model nor the call ran, the wait was recorded once, and a review of another "
              "call released only that call; after its own signed review the task completed with an unknown outcome")

    async def test_a_call_whose_owner_may_still_be_alive_waits_for_review(self):
        class Lost(BaseException):
            pass

        class Dying(Engine):
            async def _handle(self, *args):
                raise Lost()  # the tool lease is never settled, as if its runner died mid-call

        calls = []

        async def handler():
            calls.append("ran")
            return "done"

        task = self.ledger.create("Lose the runner mid-call", scopes=("fixture:work",))
        engine = self.engine(handler)
        with self.assertRaises(Lost):
            await Dying(engine.ledger, engine.providers, engine.broker, governance=self.gate).run(task)
        [named] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == LEASE_EVENT]
        lease = WorkLease(named["generation"], named["lease"])
        self.assertEqual(self.gate.settlement(lease), "active")
        # Its recorded owner is this live process: recovery leaves it running and a review is refused.
        [outcome] = self.gate.recover()["leases"]
        self.assertEqual((outcome["lease"], outcome["status"], "refused" in outcome), (named["lease"], "active", True))
        self.assertEqual(self.gate.settlement(lease), "active")
        with self.assertRaises(GovernanceHeld):
            self.submit("reconcile", named["lease"] + ":" + "c" * 64, 1)
        for _ in range(2):
            engine = self.engine(handler)
            self.assertEqual((await engine.run(task))["state"], "RUNNING")
            self.assertEqual(engine.providers.resolve("fixture").observations, [])
        events = self.ledger.events(task)
        self.assertEqual([(e["payload"]["lease"], e["payload"]["status"]) for e in events
                          if e["kind"] == AWAITING_REVIEW], [(named["lease"], "active")])
        self.assertFalse(any(e["kind"] in {"failure", "tool_result"} for e in events))
        self.assertEqual((calls, self.gate.settlement(lease)), ([], "active"))
        print("A started call whose lease was still recorded as running, with an owner that may be alive, "
              "left its task waiting for review instead of failing, and nothing ran")

    async def test_a_started_call_with_no_lease_record_still_fails_closed(self):
        calls = []

        async def handler():
            calls.append("ran")
            return "done"

        task = self.ledger.create("Start a call with no lease record", scopes=("fixture:work",))
        self.assertEqual((await self.engine(handler, risk="ask").run(task))["state"], "WAITING_APPROVAL")
        [pending] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_pending"]
        self.ledger.approve(task, pending["operation"], "allow", "human")
        # A start recorded with no lease, as a store from before leases were named would hold.
        self.ledger.change(self.ledger.get(task), target="RUNNING", consume=pending["operation"],
                           records=[("tool_started", {"name": "fixture.work", "operation": pending["operation"]})])
        self.assertEqual((await self.engine(handler, risk="ask").run(task))["state"], "FAILED")
        events = self.ledger.events(task)
        self.assertIn({"code": "unresolved tool operation; manual reconciliation required"},
                      [e["payload"] for e in events if e["kind"] == "failure"])
        self.assertFalse(any(e["kind"] == AWAITING_REVIEW for e in events))
        self.assertEqual(calls, [])
        print("A started call with no lease record still failed closed and nothing ran")

    async def test_a_queued_task_waiting_for_review_is_neither_failed_nor_claimed_again(self):
        calls = []
        task, named, handler = await self._lost_mid_call(calls)
        state = State(self.ledger)
        engine = self.engine(handler)
        key = state.schedule(task, time(), workspace=engine.workspace)
        self.assertEqual(await once(state, engine), {"job": key, "outcome": "WAITING_OPERATOR"})
        self.assertEqual(state.jobs(engine.workspace)[0]["state"], "WAITING_OPERATOR")
        self.assertEqual(await once(state, engine), {"job": None})
        self.submit("reconcile", named["lease"] + ":" + "b" * 64, 1)
        # The queue cannot see the review; the operator's resume continues the task.
        self.assertEqual(await once(state, engine), {"job": None})
        self.assertEqual((await self.engine(handler).run(task))["state"], "COMPLETE")
        self.assertEqual(await once(state, engine), {"job": key, "outcome": "DONE"})
        self.assertEqual(calls, ["ran"])
        self.assertEqual(sum(e["kind"] == AWAITING_REVIEW for e in self.ledger.events(task)), 1)
        print("A queued task whose started call waited for review left its job waiting for the operator and was "
              "not claimed again; after the signed review the operator's resume completed it and the queue "
              "settled the job")

    async def test_a_call_that_settled_but_lost_its_result_is_not_released(self):
        class Lost(BaseException):
            pass

        class Losing(Engine):
            def _change(self, row, **kwargs):
                if any(kind == "tool_result" for kind, _ in kwargs.get("records", ())):
                    raise Lost()
                return super()._change(row, **kwargs)

        async def handler():
            return "done"

        task = self.ledger.create("Finish a call, then lose its result", scopes=("fixture:work",))
        engine = self.engine(handler)
        losing = Losing(engine.ledger, engine.providers, engine.broker, governance=self.gate)
        with self.assertRaises(Lost):
            await losing.run(task)
        [named] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == LEASE_EVENT]
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "finished")
        with self.assertRaises(GovernanceHeld):
            self.submit("reconcile", named["lease"] + ":" + "f" * 64, 1)
        self.assertEqual((await self.engine(handler).run(task))["state"], "FAILED")
        self.assertFalse(any(e["kind"] == AWAITING_REVIEW for e in self.ledger.events(task)))
        print("A call whose lease settled with a known outcome but lost its result was not released")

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
            # Released by the signed review, with an unknown outcome; the peer is not called again.
            self.assertEqual((await self.engine(handler).run(task))["state"], "COMPLETE")
            self.assertEqual([e["payload"]["status"] for e in self.ledger.events(task) if e["kind"] == "tool_result"],
                             ["unknown"])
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
