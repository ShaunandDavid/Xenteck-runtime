"""Private in-process review reminders for synthetic enrolled surfaces only."""

from contextlib import closing
from dataclasses import dataclass
import math
import re
from threading import Lock

from .human_review import HumanReview, ReviewDenied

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
