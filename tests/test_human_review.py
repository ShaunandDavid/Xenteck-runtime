from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import time
import unittest
from unittest.mock import patch

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from xenteck.human_review import Enrollment, HumanReview, ReviewDenied, VerifiedActor
    from xenteck.review_notice import (DurableFixtureReviewNotices, FixtureReviewInbox,
                                       FixtureReviewNotices, NoticeUnavailable)
except ImportError:
    Ed25519PrivateKey = None

from xenteck.engine import Engine
from xenteck.ledger import LIVE_REVIEW_SCOPE, Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace


class FixtureReviewAdapter:
    """Fixture boundary, not a Telegram API or an MCP production identity verifier."""
    def __init__(self, channel, subject, keys):
        self.channel, self.subject, self.keys = channel, subject, keys

    @property
    def principal(self):
        return VerifiedActor(self.channel, self.subject, interactive_human=True)

    def sign(self, challenge, decision):
        return self.keys.sign(challenge.signable(decision))

    def enrollment(self, workspace):
        return Enrollment(self.channel, self.subject, workspace, self.keys.public_key().public_bytes_raw())


class ReviewScenarios:
    async def pending(self, *, protected=False):
        self.telegram = FixtureReviewAdapter("telegram", "fixture-local-user", Ed25519PrivateKey.generate())
        self.brain = FixtureReviewAdapter("mcp-brain", "fixture-local-user", Ed25519PrivateKey.generate())
        self.identity = self.workspace.identity()
        self.provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "change.txt", "text": "reviewed"})),
                ModelEvent("done")),
            1: (ModelEvent("text", "Finished"), ModelEvent("done")),
        })
        self.providers = ProviderRegistry({"fixture": self.provider})
        scopes = ("files:write", LIVE_REVIEW_SCOPE) if protected else ("files:write",)
        self.task = self.ledger.create("Apply the approved fixture", scopes=scopes, workspace=self.identity)
        self.queue = State(self.ledger)
        self.queue.schedule(self.task, 0)
        self.engine = Engine(self.ledger, self.providers, Broker(self.workspace.specs()), workspace=self.identity)
        self.assertEqual((await once(self.queue, self.engine))["outcome"], "WAITING_OPERATOR")
        self.operation = next(e["payload"]["operation"] for e in self.ledger.events(self.task)
                              if e["kind"] == "tool_pending")
        self.enrollment = [self.telegram.enrollment(self.identity), self.brain.enrollment(self.identity)]
        self.review = HumanReview(self.ledger, self.enrollment)

    async def test_notice_is_redacted_and_an_independent_signed_decision_is_required(self):
        await self.pending(protected=True)
        inbox = FixtureReviewInbox("telegram")
        notices = FixtureReviewNotices(self.review, inbox, workspace=self.identity)
        task_before, events_before = self.ledger.get(self.task), self.ledger.events(self.task)
        prepared = notices.prepare(self.task, self.operation)
        self.assertEqual(inbox.messages(), ())
        self.assertEqual(notices.deliver(prepared), {"status": "delivered_to_fixture", "authorizes": False})
        message, = inbox.messages()
        self.assertEqual(asdict(message), {
            "kind": "review_pending",
            "text": "A XenTeck operation is waiting for review. Open your trusted XenTeck review surface separately.",
            "authorizes": False,
        })
        for private in (self.task, self.operation, self.identity, "fixture-local-user", "Apply the approved fixture",
                        "change.txt", "file.write", "https:", "nonce"):
            self.assertNotIn(private, repr(message))
        self.assertEqual(self.ledger.get(self.task), task_before)
        self.assertEqual(self.ledger.events(self.task), events_before)
        self.assertEqual(self.review._pending, {})
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        self.assertEqual(await once(self.queue, self.engine), {"job": None})
        with self.assertRaisesRegex(Conflict, "fresh signed human"):
            self.ledger.approve(self.task, self.operation, "allow", "telegram:fixture-local-user")
        challenge, _ = self.review.issue(self.brain.principal, self.task, self.operation)
        signed = self.brain.sign(challenge, "allow")
        self.review.submit(self.brain.principal, challenge.nonce, "allow", signed)
        with self.assertRaises(ReviewDenied):
            notices.deliver(prepared)
        self.assertEqual((await once(self.queue, self.engine))["outcome"], "DONE")
        self.assertEqual((self.workspace.root / "change.txt").read_text(), "reviewed")

    async def test_notice_rejects_crossed_workspace_surface_and_unrecognized_operation(self):
        await self.pending(protected=True)
        one, two = FixtureReviewInbox("telegram"), FixtureReviewInbox("mcp-brain")
        left = FixtureReviewNotices(self.review, one, workspace=self.identity)
        right = FixtureReviewNotices(self.review, two, workspace=self.identity)
        with self.assertRaises(ReviewDenied):
            FixtureReviewNotices(self.review, one, workspace=self.identity + ":other")
        only_telegram = HumanReview(self.ledger, [self.telegram.enrollment(self.identity)])
        with self.assertRaises(ReviewDenied):
            FixtureReviewNotices(only_telegram, two, workspace=self.identity)
        with self.assertRaises(ReviewDenied):
            left.prepare(self.task, "f" * 64)
        with self.assertRaises(ReviewDenied):
            left.prepare(self.task, "--not-a-task-operation")
        another = self.ledger.create("fixture-private unrelated workspace", workspace=self.identity + ":other")
        with self.assertRaises(ReviewDenied):
            left.prepare(another, self.operation)
        prepared = left.prepare(self.task, self.operation)
        with self.assertRaises(ReviewDenied):
            right.deliver(prepared)
        with self.assertRaises(ReviewDenied):
            left.deliver({"task": self.task, "operation": self.operation})
        self.assertEqual(one.messages(), ())
        self.assertEqual(two.messages(), ())
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")

    async def test_notice_rechecks_expiry_revision_and_current_decision(self):
        await self.pending(protected=True)
        now = [time.time()]
        review = HumanReview(self.ledger, self.enrollment, clock=lambda: now[0])
        inbox = FixtureReviewInbox("telegram")
        notices = FixtureReviewNotices(review, inbox, workspace=self.identity)
        first = notices.prepare(self.task, self.operation)
        self.ledger.change(self.ledger.get(self.task))
        with self.assertRaisesRegex(ReviewDenied, "stale"):
            notices.deliver(first)
        second = notices.prepare(self.task, self.operation)
        now[0] += 901
        with self.assertRaises(ReviewDenied):
            notices.deliver(second)
        now[0] -= 901
        last = notices.prepare(self.task, self.operation)
        self.ledger.approve(self.task, self.operation, "deny", "synthetic-local-operator")
        with self.assertRaises(ReviewDenied):
            notices.deliver(last)
        self.assertEqual(inbox.messages(), ())
        self.assertFalse((self.workspace.root / "change.txt").exists())

    async def test_notice_unavailable_is_retryable_and_concurrent_duplicate_is_local_only(self):
        await self.pending(protected=True)
        inbox = FixtureReviewInbox("mcp-brain", available=False)
        first = FixtureReviewNotices(self.review, inbox, workspace=self.identity)
        later = FixtureReviewNotices(self.review, inbox, workspace=self.identity)
        a, b = (channel.prepare(self.task, self.operation) for channel in (first, later))
        with self.assertRaises(NoticeUnavailable):
            first.deliver(a)
        self.assertEqual(inbox.messages(), ())
        inbox.set_available(True)
        barrier = Barrier(2)
        def send(pair):
            port, ticket = pair
            barrier.wait(timeout=5)
            return port.deliver(ticket)["status"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(send, [(first, a), (later, b)]))
        self.assertCountEqual(statuses, ["delivered_to_fixture", "already_delivered_in_fixture"])
        self.assertEqual(len(inbox.messages()), 1)
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        self.assertEqual(self.review._pending, {})

    async def test_exact_live_authorization_releases_queue_and_second_channel_cannot_replay(self):
        await self.pending(protected=True)
        with self.assertRaisesRegex(Conflict, "fresh signed human"):
            self.ledger.approve(self.task, self.operation, "allow", "telegram:fixture-local-user")
        a, proposed = self.review.issue(self.telegram.principal, self.task, self.operation)
        b, _ = self.review.issue(self.brain.principal, self.task, self.operation)
        self.assertEqual(proposed, {"name": "file.write", "arguments": {"path": "change.txt", "text": "reviewed"}})
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        self.assertEqual(await once(self.queue, self.engine), {"job": None})
        proof = self.telegram.sign(a, "allow")
        result = self.review.submit(self.telegram.principal, a.nonce, "allow", proof)
        self.assertEqual(result["operation"], self.operation)
        for adapter, challenge, signed in [(self.telegram, a, proof), (self.brain, b, self.brain.sign(b, "deny"))]:
            with self.assertRaises(ReviewDenied):
                self.review.submit(adapter.principal, challenge.nonce, "allow", signed)

        reopened = self.reopen()
        worker = Engine(reopened, self.providers, Broker(self.workspace.specs()), workspace=self.identity)
        self.assertEqual((await once(State(reopened), worker))["outcome"], "DONE")
        self.assertEqual((self.workspace.root / "change.txt").read_text(), "reviewed")
        audit = [e["payload"] for e in reopened.events(self.task) if e["kind"] == "approval"]
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0]["actor"], "telegram:fixture-local-user")
        self.assertNotIn(a.nonce, repr(audit))
        self.assertNotIn(proof.hex(), repr(audit))

    async def test_rejects_bot_unknown_cross_workspace_forged_or_changed_choice(self):
        await self.pending()
        for actor in (VerifiedActor("telegram", "fixture-local-user", False),
                      VerifiedActor("mcp-brain", "stranger", True),
                      {"channel": "telegram", "subject": "fixture-local-user", "interactive_human": True}):
            with self.assertRaises(ReviewDenied):
                self.review.issue(actor, self.task, self.operation)
        wrong = HumanReview(self.ledger, [self.telegram.enrollment(self.identity + ":other")])
        with self.assertRaises(ReviewDenied):
            wrong.issue(self.telegram.principal, self.task, self.operation)
        with self.assertRaises(ReviewDenied):
            self.review.issue(self.telegram.principal, self.task, "0" * 64)
        challenge, _ = self.review.issue(self.telegram.principal, self.task, self.operation)
        valid = self.telegram.sign(challenge, "deny")
        attacks = [
            (self.telegram.principal, "allow", valid),
            (self.brain.principal, "deny", valid),
            (self.telegram.principal, "allow", self.brain.sign(challenge, "allow")),
            (self.telegram.principal, "approve please", valid),
        ]
        for actor, decision, sig in attacks:
            with self.assertRaises(ReviewDenied):
                self.review.submit(actor, challenge.nonce, decision, sig)
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        self.assertFalse((self.workspace.root / "change.txt").exists())

    async def test_expiry_restart_and_grant_deadline_are_fail_closed(self):
        await self.pending()
        now = [time.time()]
        first = HumanReview(self.ledger, self.enrollment, clock=lambda: now[0], ttl=10)
        challenge, _ = first.issue(self.brain.principal, self.task, self.operation)
        sig = self.brain.sign(challenge, "allow")
        restarted = HumanReview(self.reopen(), self.enrollment)
        with self.assertRaises(ReviewDenied):
            restarted.submit(self.brain.principal, challenge.nonce, "allow", sig)
        now[0] += 11
        with self.assertRaises(ReviewDenied):
            first.submit(self.brain.principal, challenge.nonce, "allow", sig)
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        live, _ = restarted.issue(self.brain.principal, self.task, self.operation)
        restarted.submit(self.brain.principal, live.nonce, "allow", self.brain.sign(live, "allow"))
        with closing(self.ledger.connect()) as db:
            deadline = db.execute("SELECT expires FROM approval WHERE task_id=? AND operation=?",
                                 (self.task, self.operation)).fetchone()["expires"]
        self.assertEqual(deadline, live.expires_at)
        with self.ledger.transaction() as db:
            db.execute("UPDATE approval SET expires=? WHERE task_id=?", (time.time() - 1, self.task))
        self.assertEqual((await once(self.queue, self.engine))["outcome"], "DONE")
        self.assertFalse((self.workspace.root / "change.txt").exists())

    async def test_protected_task_still_accepts_a_local_denial(self):
        await self.pending(protected=True)
        self.ledger.approve(self.task, self.operation, "deny", "fixture-local-operator")
        self.assertEqual((await once(self.queue, self.engine))["outcome"], "DONE")
        self.assertFalse((self.workspace.root / "change.txt").exists())

    async def test_two_independent_ingress_instances_share_single_durable_decision(self):
        await self.pending()
        other = HumanReview(self.reopen(), self.enrollment)
        barrier = Barrier(2)
        def submit(pair):
            bridge, who, choice = pair
            challenge, _ = bridge.issue(who.principal, self.task, self.operation)
            barrier.wait(timeout=5)
            try:
                bridge.submit(who.principal, challenge.nonce, choice, who.sign(challenge, choice))
                return True
            except ReviewDenied:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, [(self.review, self.telegram, "allow"), (other, self.brain, "deny")]))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(sum(e["kind"] == "approval" for e in self.ledger.events(self.task)), 1)


class DurableNoticeScenarios:
    def durable(self, *, channel="telegram", workspace=None, review=None):
        return DurableFixtureReviewNotices(
            review or self.review, channel=channel, workspace=workspace or self.identity
        )

    async def test_durable_notice_survives_process_exit_and_deduplicates_concurrent_delivery(self):
        await self.pending(protected=True)
        pending_before = self.ledger.get(self.task), self.ledger.events(self.task)
        dsn_or_path = self.ledger.path if self.notice_backend == "sqlite" else self.dsn
        request = json.dumps([self.notice_backend, dsn_or_path, self.identity, self.task, self.operation,
                              self.enrollment[0].verification_key.hex()])
        child = """
import json, sys
from dataclasses import asdict
from xenteck.human_review import Enrollment, HumanReview
from xenteck.ledger import Ledger
from xenteck.review_notice import DurableFixtureReviewNotices
backend, path, workspace, task, operation, public_key = json.loads(sys.stdin.readline())
if backend == "postgres":
    from xenteck.postgres import PostgresLedger
    ledger = PostgresLedger(path)
else:
    ledger = Ledger(path)
review = HumanReview(ledger, [
    Enrollment("telegram", "fixture-local-user", workspace, bytes.fromhex(public_key))
])
port = DurableFixtureReviewNotices(review, workspace=workspace, channel="telegram")
cmd = sys.stdin.readline().strip()
result = {
    "enqueue": lambda: port.enqueue(task, operation),
    "deliver": lambda: port.deliver(task, operation),
    "messages": lambda: [asdict(message) for message in port.messages()]
}[cmd]()
print(json.dumps(result))
"""

        def invoke(cmd):
            process = subprocess.run(
                [sys.executable, "-c", child], input=request + "\n" + cmd + "\n",
                capture_output=True, text=True, timeout=20
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            return json.loads(process.stdout)

        self.assertEqual(invoke("enqueue"), {"status": "queued_in_fixture", "authorizes": False})
        self.assertEqual(invoke("enqueue"), {"status": "already_queued_in_fixture", "authorizes": False})
        self.assertEqual(invoke("messages"), [])

        # Start two independent interpreters and release their delivery calls
        # together. The ledger lock, not a shared Python lock, arbitrates.
        def send(command):
            barrier.wait(timeout=5)
            return invoke(command)

        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            sent = list(pool.map(send, ("deliver", "deliver")))
        self.assertCountEqual(sent, [
            {"status": "delivered_to_fixture", "authorizes": False},
            {"status": "already_delivered_in_fixture", "authorizes": False}
        ])
        message, = invoke("messages")
        self.assertEqual(message, {
            "kind": "review_pending", "authorizes": False,
            "text": "A XenTeck operation is waiting for review. Open your trusted XenTeck review surface separately."
        })
        for private in (self.task, self.operation, self.identity, "fixture-local-user",
                        "change.txt", "file.write", "nonce", "https:"):
            self.assertNotIn(private, json.dumps(message))
        self.assertEqual(self.durable(channel="mcp-brain").messages(), ())
        self.assertEqual((self.ledger.get(self.task), self.ledger.events(self.task)), pending_before)
        self.assertEqual(self.review._pending, {})
        self.assertEqual(await once(self.queue, self.engine), {"job": None})
        with self.assertRaisesRegex(Conflict, "fresh signed human"):
            self.ledger.approve(self.task, self.operation, "allow", "telegram:fixture-local-user")
        challenge, _ = self.review.issue(self.brain.principal, self.task, self.operation)
        self.review.submit(self.brain.principal, challenge.nonce, "allow", self.brain.sign(challenge, "allow"))
        self.assertEqual((await once(self.queue, self.engine))["outcome"], "DONE")
        self.assertEqual((self.workspace.root / "change.txt").read_text(), "reviewed")
        if self.notice_backend == "sqlite":
            print("Independent SQLite fixture processes recovered one redacted notice and still required signed review")
        else:
            print("Independent PostgreSQL fixture processes recovered one redacted notice and still required signed review")

    async def test_durable_notice_refuses_unqueued_crossed_ambiguous_and_decided(self):
        await self.pending(protected=True)
        port, other = self.durable(), self.durable(channel="mcp-brain")
        with self.assertRaises(ReviewDenied):
            port.deliver(self.task, self.operation)
        with self.assertRaises(ReviewDenied):
            self.durable(workspace=self.identity + ":foreign")
        with self.assertRaises(ReviewDenied):
            port.enqueue(self.task, "invalid")
        with self.assertRaises(ReviewDenied):
            port.enqueue(self.task, "f" * 64)
        port.enqueue(self.task, self.operation)
        with self.assertRaises(ReviewDenied):
            other.deliver(self.task, self.operation)
        with self.ledger.transaction() as db:
            db.execute("INSERT INTO approval(task_id,operation,expires) VALUES(?,?,?)",
                       (self.task, "f" * 64, time.time() + 100))
        with self.assertRaisesRegex(ReviewDenied, "unambiguous"):
            self.durable().deliver(self.task, self.operation)
        self.ledger.approve(self.task, self.operation, "deny", "synthetic-local-operator")
        with self.assertRaises(ReviewDenied):
            self.durable().deliver(self.task, self.operation)
        self.assertEqual(port.messages(), ())
        self.assertEqual(other.messages(), ())

    async def test_durable_notice_rejects_stale_revision_and_expiry_after_reopen(self):
        await self.pending(protected=True)
        self.durable().enqueue(self.task, self.operation)
        self.ledger.change(self.ledger.get(self.task))
        reopened = HumanReview(self.reopen(), self.enrollment)
        with self.assertRaisesRegex(ReviewDenied, "stale"):
            self.durable(review=reopened).deliver(self.task, self.operation)
        with self.assertRaisesRegex(ReviewDenied, "stale"):
            self.durable(review=reopened).enqueue(self.task, self.operation)
        self.durable(channel="mcp-brain").enqueue(self.task, self.operation)
        expired = HumanReview(self.reopen(), self.enrollment, clock=lambda: time.time() + 901)
        with self.assertRaises(ReviewDenied):
            self.durable(channel="mcp-brain", review=expired).deliver(self.task, self.operation)
        self.assertEqual(self.durable().messages(), ())
        self.assertEqual(self.durable(channel="mcp-brain").messages(), ())
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")

@unittest.skipIf(Ed25519PrivateKey is None, "requires approval extra")
class SQLiteReview(ReviewScenarios, DurableNoticeScenarios, unittest.IsolatedAsyncioTestCase):
    notice_backend = "sqlite"
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.ledger = Ledger(root / "status.sqlite")
        (root / "work").mkdir()
        self.workspace = Workspace(root / "work")

    def reopen(self):
        return Ledger(self.ledger.path)

    async def test_durable_notice_retry_keeps_a_committed_intent_and_capacity(self):
        await self.pending(protected=True)
        port = self.durable()
        port.enqueue(self.task, self.operation)
        # Fail exactly at the synthetic sink. Transaction rollback must retain
        # the queued pin, not publish the message or mutate any approval.
        with self.ledger.transaction() as db:
            db.execute("""CREATE TRIGGER test_sink_failure BEFORE UPDATE ON fixture_review_notice
                          BEGIN SELECT RAISE(ABORT,'fixture sink closed'); END""")
        from sqlite3 import IntegrityError
        with self.assertRaises(IntegrityError):
            port.deliver(self.task, self.operation)
        self.assertEqual(port.messages(), ())
        self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
        with self.ledger.transaction() as db:
            db.execute("DROP TRIGGER test_sink_failure")
        first_task, first_operation = self.task, self.operation
        await self.pending(protected=True)
        with patch("xenteck.review_notice._CAPACITY", 1):
            with self.assertRaises(NoticeUnavailable):
                self.durable().enqueue(self.task, self.operation)
            self.assertEqual(self.durable().deliver(first_task, first_operation)["status"], "delivered_to_fixture")
            self.assertEqual(len(self.durable().messages()), 1)
            self.assertEqual(self.durable(channel="mcp-brain").enqueue(self.task, self.operation)["status"],
                             "queued_in_fixture")


@unittest.skipUnless(Ed25519PrivateKey and os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1",
                     "requires live PostgreSQL fixture and approval extra")
class PostgresReview(ReviewScenarios, DurableNoticeScenarios, unittest.IsolatedAsyncioTestCase):
    notice_backend = "postgres"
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
        self.workspace = Workspace(temp.name)
        self.ledger = PostgresLedger(self.dsn, migrate=True)

    def reopen(self):
        from xenteck.postgres import PostgresLedger
        return PostgresLedger(self.dsn)

    async def test_failed_native_receipt_write_rolls_back_and_same_pin_can_retry(self):
        from psycopg.errors import CheckViolation

        await self.pending(protected=True)
        port = self.durable()
        port.enqueue(self.task, self.operation)
        # Apply a test-only constraint that rejects the future receipt. It
        # doesn't revalidate earlier delivery rows in this synthetic database.
        with self.ledger.transaction() as db:
            db.execute("ALTER TABLE fixture_review_notice ADD CONSTRAINT fixture_force_retry "
                       "CHECK (delivered=0) NOT VALID")
        try:
            with self.assertRaises(CheckViolation):
                port.deliver(self.task, self.operation)
            self.assertEqual(port.messages(), ())
            self.assertEqual(self.ledger.decision(self.task, self.operation), "pending")
            self.assertEqual(port.enqueue(self.task, self.operation)["status"], "already_queued_in_fixture")
        finally:
            with self.ledger.transaction() as db:
                db.execute("ALTER TABLE fixture_review_notice DROP CONSTRAINT fixture_force_retry")
        self.assertEqual(port.deliver(self.task, self.operation)["status"], "delivered_to_fixture")
        self.assertEqual(len(port.messages()), 1)

    async def test_real_v7_upgrade_preserves_existing_waiting_task_and_decisions(self):
        import pgserver
        import psycopg
        from xenteck.postgres import MIGRATIONS, PostgresLedger
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="xt-remind-v7-")))
        server = pgserver.get_server(root / "db", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        key, operation = "a" * 32, "b" * 64
        workspace = self.workspace.identity()
        with psycopg.connect(dsn) as db:
            db.execute("CREATE SCHEMA xenteck_runtime")
            db.execute("SET search_path TO xenteck_runtime,pg_catalog")
            db.execute("CREATE TABLE schema_version(singleton INTEGER PRIMARY KEY,version INTEGER NOT NULL)")
            db.execute("INSERT INTO schema_version VALUES(1,7)")
            for migration in range(1, 8):
                db.execute(MIGRATIONS[migration])
            db.execute("""INSERT INTO task(id,state,profile,max_turns,revision,prompt,workspace,scopes,created)
                          VALUES(%s,'WAITING_APPROVAL','fixture',8,3,'private prior prompt',%s,'[]',0)""",
                       (key, workspace))
            db.execute("INSERT INTO event(task_id,seq,kind,payload,created) VALUES(%s,1,'state','{}',0)", (key,))
            db.execute("INSERT INTO approval(task_id,operation,expires) VALUES(%s,%s,%s)",
                       (key, operation, time.time() + 900))
            self.assertIsNone(db.execute("SELECT to_regclass('xenteck_runtime.fixture_review_notice')").fetchone()[0])
        with self.assertRaisesRegex(ValueError, "migration"):
            PostgresLedger(dsn)
        PostgresLedger(dsn, migrate=True)
        PostgresLedger(dsn, migrate=True)
        current = PostgresLedger(dsn)
        member = FixtureReviewAdapter("telegram", "fixture-local-user", Ed25519PrivateKey.generate())
        review = HumanReview(current, [member.enrollment(workspace)])
        port = DurableFixtureReviewNotices(review, channel="telegram", workspace=workspace)
        original = current.get(key), current.events(key)
        self.assertEqual(original[0]["revision"], 3)
        self.assertEqual(port.enqueue(key, operation)["status"], "queued_in_fixture")
        self.assertEqual(port.deliver(key, operation)["status"], "delivered_to_fixture")
        self.assertEqual(current.decision(key, operation), "pending")
        self.assertEqual((current.get(key), current.events(key)), original)
        print("Native PostgreSQL v7 upgraded without changing the exact pending task or granting approval")
