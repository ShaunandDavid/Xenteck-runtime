"""Private review reminders for synthetic enrolled surfaces only."""

from contextlib import closing
from dataclasses import dataclass
import math
import re
from threading import Lock

from .human_review import HumanReview, ReviewDenied
from .ledger import Ledger

_TASK = re.compile(r"[0-9a-f]{32}", re.ASCII)
_OPERATION = re.compile(r"[0-9a-f]{64}", re.ASCII)
_CHANNELS = frozenset({"telegram", "mcp-brain"})
_SUBJECT = "fixture-local-user"
_TEXT = "A XenTeck operation is waiting for review. Open your trusted XenTeck review surface separately."
_CAPACITY = 32


class NoticeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class DeliveredNotice:
    kind: str = "review_pending"
    text: str = _TEXT
    authorizes: bool = False


@dataclass(frozen=True, repr=False)
class _Prepared:
    owner: object
    task: str
    operation: str
    revision: int
    deadline: float


class FixtureReviewInbox:
    """A closed memory-only recipient, not a Telegram API or MCP tool."""

    def __init__(self, channel, *, available=True):
        if channel not in _CHANNELS or type(available) is not bool:
            raise ValueError("select a fixed synthetic review recipient")
        self._channel = channel
        self._available = available
        self._lock = Lock()
        self._delivered = {}

    def set_available(self, available):
        if type(available) is not bool:
            raise ValueError("availability must be a boolean")
        with self._lock:
            self._available = available

    def messages(self):
        with self._lock:
            return tuple(self._delivered.values())


class FixtureReviewNotices:
    """Exact pending snapshots and delivery; never creates a challenge or approves."""

    def __init__(self, review, inbox, *, workspace):
        if type(review) is not HumanReview or type(inbox) is not FixtureReviewInbox:
            raise ValueError("review reminders require the closed in-process fixture")
        self._review, self._inbox = review, inbox
        self._workspace = workspace
        self._target = (inbox._channel, _SUBJECT)
        self._owner = object()
        self._check_binding()

    def _check_binding(self):
        # A notification target is not a VerifiedActor. Looking up enrollment never
        # authenticates the recipient or elevates its authority.
        enrolled = self._review._members.get(self._target)
        if (self._inbox._channel != self._target[0] or not isinstance(self._workspace, str)
                or not self._workspace or not enrolled or enrolled[0] != self._workspace):
            raise ReviewDenied("review reminder is not enrolled for this workspace")

    def _observe(self, task, operation):
        self._check_binding()
        # One statement sees task and exact approval together. Project no prompts,
        # operation arguments, actor names, challenge nonces, or event payloads.
        with closing(self._review._ledger.connect()) as db:
            row = db.execute("""
                SELECT t.revision, a.expires
                FROM task t JOIN approval a ON a.task_id=t.id
                WHERE t.id=? AND t.workspace=? AND t.state='WAITING_APPROVAL'
                      AND a.operation=? AND a.decision IS NULL AND a.consumed=0
                """, (task, self._workspace, operation)).fetchone()
        if row is not None:
            rev, deadline = row["revision"], row["expires"]
            now = self._review._clock()
            if (type(rev) is int and rev >= 0 and type(deadline) in (float, int) and math.isfinite(deadline)
                    and math.isfinite(now) and deadline > now):
                return rev, deadline
        raise ReviewDenied("review reminder has no current pending operation")

    def prepare(self, task, operation):
        if (not isinstance(task, str) or not _TASK.fullmatch(task)
                or not isinstance(operation, str) or not _OPERATION.fullmatch(operation)):
            raise ReviewDenied("select an exact task and operation")
        rev, deadline = self._observe(task, operation)
        return _Prepared(self._owner, task, operation, rev, deadline)

    def deliver(self, prepared):
        if type(prepared) is not _Prepared or prepared.owner is not self._owner:
            raise ReviewDenied("review reminder belongs to another fixture")
        inbox = self._inbox
        with inbox._lock:
            if self._observe(prepared.task, prepared.operation) != (prepared.revision, prepared.deadline):
                raise ReviewDenied("review reminder is stale")
            key = (self._workspace, prepared.task, prepared.operation)
            if key in inbox._delivered:
                return {"status": "already_delivered_in_fixture", "authorizes": False}
            if not inbox._available or len(inbox._delivered) >= _CAPACITY:
                raise NoticeUnavailable("synthetic review inbox is unavailable")
            inbox._delivered[key] = DeliveredNotice()
        return {"status": "delivered_to_fixture", "authorizes": False}


def _fixture_ledger(ledger):
    if type(ledger) is Ledger:
        return True
    try:
        from .postgres import PostgresLedger
    except ImportError:
        return False
    return type(ledger) is PostgresLedger


class DurableFixtureReviewNotices:
    """One closed database outbox and sink; never used by runtime dispatch."""

    def __init__(self, review, *, channel, workspace):
        if (type(review) is not HumanReview or not _fixture_ledger(review._ledger)
                or type(channel) is not str or channel not in _CHANNELS):
            raise ValueError("durable review reminders require a closed SQLite or PostgreSQL fixture")
        self._review, self._ledger = review, review._ledger
        self._channel, self._workspace = channel, workspace
        self._check_binding()

    def _check_binding(self):
        member = self._review._members.get((self._channel, _SUBJECT))
        if type(self._workspace) is not str or not self._workspace or not member or member[0] != self._workspace:
            raise ReviewDenied("review reminder is not enrolled for this workspace")

    def _snapshot(self, db, task, operation):
        self._check_binding()
        if (type(task) is not str or not _TASK.fullmatch(task)
                or type(operation) is not str or not _OPERATION.fullmatch(operation)):
            raise ReviewDenied("select an exact task and operation")
        now = self._review._clock()
        if type(now) not in (float, int) or not math.isfinite(now):
            raise ReviewDenied("review reminder clock is unavailable")
        rows = db.execute("""
            SELECT t.revision, a.expires, a.operation
            FROM task t JOIN approval a ON a.task_id=t.id
            WHERE t.id=? AND t.workspace=? AND t.state='WAITING_APPROVAL'
                AND a.decision IS NULL AND a.consumed=0 AND a.expires>?
            LIMIT 2
        """, (task, self._workspace, now)).fetchall()
        if len(rows) == 1:
            row = rows[0]
            rev, deadline = row["revision"], row["expires"]
            if (row["operation"] == operation and type(rev) is int and rev >= 0
                    and type(deadline) in (int, float) and math.isfinite(deadline)):
                return rev, deadline
        raise ReviewDenied("review reminder has no current unambiguous pending operation")

    def _key(self, task, operation):
        return self._workspace, self._channel, task, operation

    @staticmethod
    def _stored(db, key):
        return db.execute("""
            SELECT revision, deadline, delivered FROM fixture_review_notice
            WHERE workspace=? AND channel=? AND task_id=? AND operation=?
        """, key).fetchone()

    @staticmethod
    def _check_snapshot(stored, snapshot):
        if (stored["revision"], stored["deadline"]) != snapshot:
            raise ReviewDenied("queued review reminder is stale")

    def enqueue(self, task, operation):
        """Pin exactly one live operation. Re-enqueue cannot replace a stale pin."""
        with self._ledger.transaction() as db:
            snapshot = self._snapshot(db, task, operation)
            key = self._key(task, operation)
            stored = self._stored(db, key)
            if stored is not None:
                self._check_snapshot(stored, snapshot)
                status = "already_delivered_in_fixture" if stored["delivered"] else "already_queued_in_fixture"
            else:
                count = db.execute("""
                    SELECT count(*) AS total FROM fixture_review_notice WHERE workspace=? AND channel=?
                """, key[:2]).fetchone()["total"]
                if count >= _CAPACITY:
                    raise NoticeUnavailable("synthetic review outbox is full")
                db.execute("""
                    INSERT INTO fixture_review_notice(workspace,channel,task_id,operation,revision,deadline)
                    VALUES(?,?,?,?,?,?)
                """, (*key, *snapshot))
                status = "queued_in_fixture"
        return {"status": status, "authorizes": False}

    def deliver(self, task, operation):
        """Commit to the synthetic sink under the approval ledger's write lock."""
        with self._ledger.transaction() as db:
            snapshot = self._snapshot(db, task, operation)
            key = self._key(task, operation)
            stored = self._stored(db, key)
            if stored is None:
                raise ReviewDenied("review reminder was not queued for this recipient")
            self._check_snapshot(stored, snapshot)
            if stored["delivered"]:
                status = "already_delivered_in_fixture"
            else:
                db.execute("""
                    UPDATE fixture_review_notice SET delivered=1
                    WHERE workspace=? AND channel=? AND task_id=? AND operation=?
                """, key)
                status = "delivered_to_fixture"
        return {"status": status, "authorizes": False}

    def messages(self):
        """Fixed-text receipt history, not a view of current pending work."""
        self._check_binding()
        with closing(self._ledger.connect()) as db:
            rows = db.execute("""
                SELECT 1 FROM fixture_review_notice WHERE workspace=? AND channel=? AND delivered=1 LIMIT ?
            """, (self._workspace, self._channel, _CAPACITY)).fetchall()
        return tuple(DeliveredNotice() for _ in rows)
