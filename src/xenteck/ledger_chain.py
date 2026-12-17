"""The tamper-evident record: every ledger event carries a link to the one before (plan v7 B5).

A link is the SHA-256 of one event's task, sequence number, kind, stored payload text and time,
and the link of the event before it in the same task. The first event of a task links to
GENESIS. A task that already had events when its store was upgraded starts its chain from a seal
over those older events, so an old event changed after that seal breaks the first link; what
happened to them before the upgrade cannot be known and is reported as "unchained from before the
change".

What a chain shows: an edit, deletion, insertion or reordering that did not also rebuild every
later link. What it cannot show: whoever can write the store can recompute every link, and a
deleted tail or a deleted task leaves no gap. A signed export (evidence.py) pins what one task's
record was at export time, and checking a store against it catches those as well.
"""
from hashlib import sha256
import json

GENESIS = "0" * 64
LINK_TAG = "xenteck-ledger-event-v1"
SEAL_TAG = "xenteck-ledger-before-chain-v1"
BEFORE_NOTE = "events unchained from before the change cannot be checked; later edits to them break the first link"


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()


def link(task_id, seq, kind, payload, created, prev):
    """The link of one event: its own stored fields and the link before it."""
    if (type(task_id) is not str or type(seq) is not int or type(kind) is not str or type(payload) is not str
            or type(created) not in (int, float) or type(prev) is not str):
        raise ValueError("a ledger link needs the stored event fields")
    return sha256(_canonical([LINK_TAG, task_id, seq, kind, payload, float(created), prev])).hexdigest()


class Seal:
    """A digest of a task's events from before the chain began, in sequence order."""

    def __init__(self, task_id):
        self._hash = sha256(_canonical([SEAL_TAG, task_id]))

    def add(self, seq, kind, payload, created):
        self._hash.update(b"\n" + _canonical([seq, kind, payload, float(created)]))

    def digest(self):
        return self._hash.copy().hexdigest()


def previous(db, task_id):
    """(next seq, the link it must chain to), read inside the appending transaction."""
    last = db.execute("SELECT seq, chain FROM event WHERE task_id=? ORDER BY seq DESC LIMIT 1",
                      (task_id,)).fetchone()
    if last is None:
        return 1, GENESIS
    if last["chain"] is not None:
        return last["seq"] + 1, last["chain"]
    # The task's events so far were written before the chain began: seal them.
    seal = Seal(task_id)
    for row in db.execute("SELECT seq, kind, payload, created FROM event WHERE task_id=? ORDER BY seq",
                          (task_id,)):
        seal.add(row["seq"], row["kind"], row["payload"], row["created"])
    return last["seq"] + 1, seal.digest()


class Walk:
    """Check one task's events in sequence order and keep the first broken link."""

    def __init__(self, task_id):
        self.task = task_id
        self.events = self.linked = self.before = 0
        self.head = None
        self.broken = None
        self._expected = 1
        self._seal = Seal(task_id)
        self._prev = None

    def _break(self, seq, reason):
        self.broken = {"task": self.task, "seq": seq, "reason": reason}

    def add(self, seq, kind, payload, created, chain):
        self.events += 1
        if self.broken is not None:
            return
        if seq != self._expected:
            self._break(self._expected, f"event {self._expected} is missing: the record goes on at {seq}")
            return
        self._expected += 1
        if chain is None:
            if self._prev is None:
                self.before += 1
                self._seal.add(seq, kind, payload, created)
            else:
                self._break(seq, "it has no link, after the chain began")
            return
        prev = self._prev
        if prev is None:
            prev = GENESIS if seq == 1 else self._seal.digest()
        try:
            expected = link(self.task, seq, kind, payload, created, prev)
        except ValueError:
            expected = None
        if chain != expected:
            reason = ("its link does not match its own contents and the record before it"
                      if self._prev is not None or seq == 1 else
                      "its link does not match its own contents and the events from before the change")
            self._break(seq, reason)
            return
        self.linked += 1
        self._prev = chain
        self.head = {"seq": seq, "chain": chain}

    def missing(self):
        """A task with no events at all."""
        if self.events == 0 and self.broken is None:
            self._break(1, "event 1 is missing: the task has no record")

    def report(self):
        result = {"task": self.task, "verified": self.broken is None, "events": self.events,
                  "linked": self.linked, "before_chain": self.before, "head": self.head,
                  "first_broken": self.broken}
        if self.before:
            result["note"] = f"{self.before} {BEFORE_NOTE}"
        return result


def walk(task_id, rows):
    """Report on one task's rows (seq, kind, payload, created, chain), in sequence order."""
    check = Walk(task_id)
    for row in rows:
        check.add(row["seq"], row["kind"], row["payload"], row["created"], row["chain"])
    check.missing()
    return check.report()
