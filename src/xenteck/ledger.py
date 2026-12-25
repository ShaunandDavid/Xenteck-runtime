"""Single-host reference ledger. PostgreSQL is a separate release gate."""
from contextlib import closing, contextmanager
import json
import sqlite3
from time import time
from uuid import uuid4

from .agent_context import EVENT as AGENT_EVENT, PROFILE as AGENT_PROFILE, payload_for as agent_payload
from .ledger_chain import link, previous
from .review_notice_schema import FIXTURE_REVIEW_NOTICE_SCHEMA
from .skill_context import EVENT as SKILL_EVENT, PROFILE as SKILL_PROFILE, payload_for as skill_payload
from .workflow_schema import IDENTITY_INTAKE_PIN

# Turns are model round trips. Standard tasks default to 8; an open seat defaults to
# OPEN_SEAT_TURNS so the occupant is limited by wall time and budget, not a small count.
DEFAULT_TURNS = 8
OPEN_SEAT_TURNS = 1_000
MAX_TURNS = 10_000

TERMINAL = {"COMPLETE", "FAILED", "CANCELLED"}
# Records another seat may add to a working task (seat_agents.py): who started it, the
# messages sent to it and how far it has read them. Never a tool, state or approval record.
NOTES = frozenset({"agent_parent", "agent_message", "agent_inbox_read"})
# A conversation's records from its operator (conversation.py): a message sent, a name for the list.
CHAT_NOTES = frozenset({"chat_inbox", "chat_title", "chat_note", "picture", "skill_decided"})
LIVE_REVIEW_SCOPE = "review:live"
AUDIT_PAGE_SIZE = 64
TERMINAL_AUDIT_ROWS = 40
AUDIT_MAX_CURSOR = 99_999_999_999
HISTORY_INDEX = """CREATE INDEX IF NOT EXISTS task_workspace_history
                   ON task(workspace, created DESC, id DESC)"""
TRANSITIONS = {
    "NEW": {"PLANNING", "CANCELLED"},
    "PLANNING": {"RUNNING", "WAITING_USER", "FAILED", "CANCELLED"},
    "RUNNING": {"WAITING_APPROVAL", "WAITING_CHILD", "RETRY_WAIT", "CAP_REACHED", "PROVIDER_STOPPED",
                "WAITING_USER", "VERIFYING", "FAILED", "CANCELLED"},
    "WAITING_APPROVAL": {"RUNNING", "WAITING_USER", "FAILED", "CANCELLED"},
    "WAITING_CHILD": {"RUNNING", "FAILED", "CANCELLED"},
    "RETRY_WAIT": {"RUNNING", "FAILED", "CANCELLED"},
    # A hosted task stopped at a token cap (hosted.py, H6); it goes on only when the cap allows.
    "CAP_REACHED": {"RUNNING", "WAITING_USER", "FAILED", "CANCELLED"},
    # A hosted task whose provider stayed busy, broke off or refused (hosted.trouble); resume goes on.
    "PROVIDER_STOPPED": {"RUNNING", "FAILED", "CANCELLED"},
    # A conversation whose turn ended (conversation.py): it goes on with the operator's next message.
    "WAITING_USER": {"RUNNING", "FAILED", "CANCELLED"},
    "VERIFYING": {"COMPLETE", "FAILED", "CANCELLED"},
}


class Conflict(RuntimeError):
    pass


class WorkerBusy(Conflict):
    """An independent engine invocation still holds this task."""


class Ledger:
    def __init__(self, path):
        self.path = str(path)
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS task(
              id TEXT PRIMARY KEY, state TEXT NOT NULL, profile TEXT NOT NULL,
              max_turns INT NOT NULL, turns INT NOT NULL DEFAULT 0, revision INT NOT NULL DEFAULT 0,
              prompt TEXT NOT NULL, workspace TEXT NOT NULL, scopes TEXT NOT NULL, created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS event(
              id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id),
              seq INT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL,
              chain TEXT, UNIQUE(task_id, seq));
            CREATE TABLE IF NOT EXISTS hold_binding(
              singleton INTEGER PRIMARY KEY CHECK(singleton=1), enrollment TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS approval(
              task_id TEXT NOT NULL REFERENCES task(id), operation TEXT NOT NULL, expires REAL NOT NULL,
              actor TEXT, decision TEXT, consumed INT NOT NULL DEFAULT 0, PRIMARY KEY(task_id, operation));
            """)
            db.executescript(FIXTURE_REVIEW_NOTICE_SCHEMA)
            db.execute(HISTORY_INDEX)
            # The tamper-evident record (ledger_chain.py): a store from before it gains the link
            # column; its existing events stay unlinked and are reported as from before the change.
            db.execute("BEGIN IMMEDIATE")
            try:
                if "chain" not in {row["name"] for row in db.execute("PRAGMA table_info(event)")}:
                    db.execute("ALTER TABLE event ADD COLUMN chain TEXT")
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def _append(self, db, task_id, kind, payload):
        # Every caller holds the store's write transaction, so the last event read here is still
        # the last one when this one is inserted. Each event links to the one before it.
        text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        created = time()
        seq, prev = previous(db, task_id)
        db.execute("""INSERT INTO event(task_id, seq, kind, payload, created, chain)
        VALUES(?, ?, ?, ?, ?, ?)""", (task_id, seq, kind, text, created, link(task_id, seq, kind, text, created, prev)))

    def create(self, prompt, *, profile="fixture", max_turns=8, scopes=(), workspace="", guidance=None, skill_reference=None, agent_identity=None, check=None):
        with self.transaction() as db:
            return self.create_in(db, prompt, profile=profile, max_turns=max_turns, scopes=scopes,
                                  workspace=workspace, guidance=guidance, skill_reference=skill_reference,
                                  agent_identity=agent_identity, check=check)

    def create_in(self, db, prompt, *, profile="fixture", max_turns=8, scopes=(), workspace="", guidance=None, skill_reference=None, agent_identity=None, check=None):
        if type(max_turns) is not int or not 1 <= max_turns <= MAX_TURNS or not isinstance(prompt, str) or not 0 < len(prompt) <= 32768:
            raise ValueError("invalid task limits or prompt")
        if check is not None:
            # The operator's acceptance check, fixed at creation (acceptance.py).
            from .acceptance import checked
            check = checked(check)
        if guidance is not None:
            if not workspace:
                raise ValueError("project guidance requires a bound workspace")
            from .project_guidance import payload_for
            payload_for(workspace, guidance)
        scopes = set(scopes)
        if skill_reference is not None or profile == SKILL_PROFILE:
            if profile != SKILL_PROFILE or scopes or guidance is not None:
                raise ValueError("reviewed skills require a scope-free simulated task")
            skill_payload(workspace, skill_reference)
        if agent_identity is not None or profile == AGENT_PROFILE:
            if profile != AGENT_PROFILE or scopes or guidance is not None or skill_reference is not None:
                raise ValueError("agent identities require a scope-free fixture task")
            agent_payload(workspace, agent_identity)
        key = uuid4().hex
        db.execute("INSERT INTO task(id,state,profile,max_turns,prompt,workspace,scopes,created) VALUES(?,?,?,?,?,?,?,?)",
                   (key, "NEW", profile, max_turns, prompt, workspace, json.dumps(sorted(set(scopes))), time()))
        self._append(db, key, "state", {"from": None, "to": "NEW"})
        if guidance is not None:
            self._append(db, key, "project_guidance", guidance)
        if skill_reference is not None:
            self._append(db, key, SKILL_EVENT, skill_reference)
        if agent_identity is not None:
            self._append(db, key, AGENT_EVENT, agent_identity)
        if check is not None:
            from .acceptance import CHECK
            self._append(db, key, CHECK, check)
        return key

    def fixture_workflow_owner(self, task_id):
        """Find a candidate-v2 task owner without initializing workflow tables."""
        with closing(self.connect()) as db:
            if getattr(self, "dialect", "") != "postgres":
                tables = db.execute("""SELECT COUNT(*) AS count FROM sqlite_master WHERE type='table'
                    AND name IN ('workflow_node', 'workflow_extension')""").fetchone()["count"]
                if tables != 2:
                    return None
            row = db.execute("""SELECT n.workflow_id FROM workflow_node n
                JOIN workflow_extension e ON e.workflow_id=n.workflow_id
                WHERE n.task_id=? AND e.profile=?""", (task_id, IDENTITY_INTAKE_PIN)).fetchone()
            return row["workflow_id"] if row else None

    def get(self, task_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError(task_id)
        return dict(row)

    def list(self, workspace=None):
        with closing(self.connect()) as db:
            if workspace is None:
                rows = db.execute("SELECT id,state,turns,created FROM task ORDER BY created DESC LIMIT 200")
            else:
                rows = db.execute("""SELECT id,state,turns,created FROM task WHERE workspace=?
                                  ORDER BY created DESC LIMIT 200""",(workspace,))
            return [dict(row) for row in rows]

    @staticmethod
    def _visible_event(row, *, include_private_skill=False, include_private_agent=False):
        hidden = ((row["kind"] == SKILL_EVENT and not include_private_skill)
                  or (row["kind"] == AGENT_EVENT and not include_private_agent))
        return {"seq": row["seq"], "kind": row["kind"], "created": row["created"],
                "payload": {"private": True} if hidden else json.loads(row["payload"])}

    def events(self, task_id, after=0, *, include_private_skill=False, include_private_agent=False):
        self.get(task_id)
        with closing(self.connect()) as db:
            return [self._visible_event(row, include_private_skill=include_private_skill,
                                        include_private_agent=include_private_agent) for row in db.execute(
                "SELECT seq,kind,payload,created FROM event WHERE task_id=? AND seq>? ORDER BY seq", (task_id, after)
            )]

    @contextmanager
    def _operator_snapshot_connection(self):
        # Deferred and read-only: do not acquire the engine's writer lock.
        with closing(self.connect()) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db

    @staticmethod
    def _latest_operator_event(db, task_id, kind):
        row = db.execute("""SELECT payload FROM event WHERE task_id=? AND kind=?
                            ORDER BY seq DESC LIMIT 1""", (task_id, kind)).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def terminal_snapshot(self, task_id, workspace):
        """Read one already-selected task's summary and bounded audit tail."""
        if not workspace:
            raise ValueError("terminal audit requires a bound workspace")
        with self._operator_snapshot_connection() as db:
            row = db.execute("""SELECT id,state,turns,profile,prompt FROM task
                                WHERE id=? AND workspace=?""", (task_id, workspace)).fetchone()
            if row is None:
                raise KeyError(task_id)
            summary = dict(row)
            state = summary["state"]
            if state == "WAITING_APPROVAL":
                pending = self._latest_operator_event(db, task_id, "tool_pending")
                if (type(pending) is not dict or not isinstance(pending.get("operation"), str)
                        or not isinstance(pending.get("name"), str)):
                    raise ValueError("selected task has no valid pending review")
                decision = db.execute("""SELECT decision,expires,consumed FROM approval
                                         WHERE task_id=? AND operation=?""",
                                      (task_id, pending["operation"])).fetchone()
                approval_state = self._approval_state(decision)
                if approval_state == "pending":
                    summary["approval"] = {"name": pending["name"], "operation": pending["operation"]}
                else:
                    summary["approval_state"] = approval_state
            elif state == "FAILED":
                failure = self._latest_operator_event(db, task_id, "failure")
                summary["failure"] = failure["code"] if failure is not None else ""
            elif state == "COMPLETE":
                answer = self._latest_operator_event(db, task_id, "assistant")
                if type(answer) is not dict or not isinstance(answer.get("content"), str):
                    raise ValueError("selected task has no valid terminal answer")
                summary["answer"] = answer["content"]
            tail = db.execute("""SELECT seq,kind,created,
                                CASE WHEN kind IN (?,?) THEN NULL ELSE payload END AS payload
                                FROM event WHERE task_id=? ORDER BY seq DESC LIMIT ?""",
                              (SKILL_EVENT, AGENT_EVENT, task_id, TERMINAL_AUDIT_ROWS)).fetchall()
            return summary, [self._visible_event(event) for event in reversed(tail)]

    def audit_page(self, task_id, workspace, after):
        """Read task state and a bounded, redacted suffix in one SQL snapshot."""
        with closing(self.connect()) as db:
            return self.read_audit_page(db, task_id, workspace, after)

    @classmethod
    def read_audit_page(cls, db, task_id, workspace, after):
        if type(after) is not int or not 0 <= after <= AUDIT_MAX_CURSOR or not workspace:
            raise ValueError("invalid audit page")
        # A left join preserves the scoped task and its state at EOF. The
        # terminal state and its transition are committed together by change().
        rows = db.execute("""SELECT t.state, e.seq, e.kind, e.payload, e.created
            FROM task AS t LEFT JOIN event AS e ON e.task_id=t.id AND e.seq>?
            WHERE t.id=? AND t.workspace=? ORDER BY e.seq LIMIT ?""",
            (after, task_id, workspace, AUDIT_PAGE_SIZE + 1)).fetchall()
        if not rows:
            raise KeyError(task_id)
        return rows[0]["state"], [
            cls._visible_event(row) for row in rows[:AUDIT_PAGE_SIZE] if row["seq"] is not None
        ], len(rows) > AUDIT_PAGE_SIZE

    def change(self, row, *, target=None, records=(), turn=False, prepare_approval=None, consume=None):
        old = row["state"]
        if old in TERMINAL or (target is not None and target not in TRANSITIONS.get(old, set())):
            raise Conflict(f"invalid transition {old} -> {target}")
        if turn and row["turns"] >= row["max_turns"]:
            raise Conflict("turn budget exhausted")
        with self.transaction() as db:
            updated = db.execute("""UPDATE task SET state=?, revision=revision+1, turns=turns+?
               WHERE id=? AND revision=?""", (target or old, int(turn), row["id"], row["revision"]))
            if updated.rowcount != 1:
                raise Conflict("task changed concurrently")
            if prepare_approval is not None:
                db.execute("INSERT INTO approval(task_id,operation,expires) VALUES(?,?,?)",
                           (row["id"], prepare_approval, time() + 900))
            if consume is not None:
                used = db.execute("""UPDATE approval SET consumed=1 WHERE task_id=? AND operation=?
                     AND expires>? AND consumed=0 AND decision='allow'""", (row["id"], consume, time()))
                if used.rowcount != 1:
                    raise Conflict("approval not valid")
            for kind, payload in records:
                self._append(db, row["id"], kind, payload)
            if target:
                self._append(db, row["id"], "state", {"from": old, "to": target})
        return self.get(row["id"])

    def note(self, task_id, kind, payload):
        """Append a seat-to-seat record to a task that is still working, without touching its
        state or revision, so the task's own worker is never disturbed by it. Only the kinds in
        NOTES are accepted; the model view (context_window) ignores them. Returns the seq."""
        if kind not in NOTES | CHAT_NOTES:
            raise ValueError("not a note kind")
        with self.transaction() as db:
            row = db.execute("SELECT state FROM task WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(task_id)
            if row["state"] in TERMINAL:
                raise Conflict("task has finished")
            self._append(db, task_id, kind, payload)
            return db.execute("SELECT MAX(seq) AS seq FROM event WHERE task_id=?", (task_id,)).fetchone()["seq"]

    def network(self, task_id, payload):
        """Append one "network" event of the solid room's allow-list gateway (gateway.py) to a task
        that has not finished, without touching its state or revision, so the task's own worker is
        never disturbed by it. The model view (context_window) ignores these events."""
        if not isinstance(payload, dict):
            raise ValueError("a network event is a mapping")
        with self.transaction() as db:
            row = db.execute("SELECT state FROM task WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(task_id)
            if row["state"] in TERMINAL:
                raise Conflict("task has finished")
            self._append(db, task_id, "network", payload)

    def decision(self, task_id, operation):
        with closing(self.connect()) as db:
            row = db.execute("SELECT decision,expires,consumed FROM approval WHERE task_id=? AND operation=?",
                             (task_id, operation)).fetchone()
        return self._approval_state(row)

    @staticmethod
    def _approval_state(row):
        if row is None:
            return "missing"
        if row["expires"] <= time() or row["consumed"]:
            return "expired"
        return row["decision"] or "pending"

    def approve(self, task_id, operation, decision, actor):
        return self._decide_approval(task_id, operation, decision, actor)

    def _approve_live(self, task_id, operation, decision, actor, *, use_until):
        # Trusted caller: HumanReview, after authenticating and verifying the complete proof.
        if not 0 < use_until - time() <= 120:
            raise Conflict("approval proof is no longer live")
        return self._decide_approval(task_id, operation, decision, actor, live_deadline=use_until)

    def _decide_approval(self, task_id, operation, decision, actor, *, live_deadline=None):
        if decision not in {"allow", "deny"} or not actor:
            raise ValueError("invalid approval")
        deadline = 253402300799 if live_deadline is None else live_deadline
        with self.transaction() as db:
            now = time()
            task = db.execute("SELECT scopes FROM task WHERE id=?", (task_id,)).fetchone()
            if (task and decision == "allow" and live_deadline is None
                    and LIVE_REVIEW_SCOPE in json.loads(task["scopes"])):
                raise Conflict("this task requires fresh signed human review")
            if not now < deadline <= 253402300799:
                raise Conflict("approval proof is no longer live")
            changed = db.execute("""UPDATE approval SET decision=?, actor=?,
                 expires=CASE WHEN ? < expires THEN ? ELSE expires END
                 WHERE task_id=? AND operation=?
                 AND expires>? AND decision IS NULL AND consumed=0
                 AND EXISTS(SELECT 1 FROM task WHERE id=? AND state='WAITING_APPROVAL')""",
                                 (decision, actor, deadline, deadline, task_id, operation, now, task_id))
            if changed.rowcount != 1:
                raise Conflict("no matching pending approval")
            self._append(db, task_id, "approval", {"operation": operation, "decision": decision, "actor": actor})

    def reseat(self, task_id, profile):
        """Hand an unfinished task to another registered model between runs.

        The durable event log is the whole conversation, so the next occupant
        continues from it. Reviewed fixture profiles keep their own checks and
        never change seat. Callers hold the task's worker lock.
        """
        row = self.get(task_id)
        if type(profile) is not str or not 0 < len(profile) <= 160:
            raise ValueError("invalid model profile")
        if row["state"] in TERMINAL:
            raise Conflict("finished tasks cannot change seat")
        if {row["profile"], profile} & {SKILL_PROFILE, AGENT_PROFILE}:
            raise Conflict("reviewed fixture tasks cannot change seat")
        if profile == row["profile"]:
            return row
        with self.transaction() as db:
            updated = db.execute("UPDATE task SET profile=?, revision=revision+1 WHERE id=? AND revision=?",
                                 (profile, row["id"], row["revision"]))
            if updated.rowcount != 1:
                raise Conflict("task changed concurrently")
            self._append(db, row["id"], "seat_changed",
                         {"from": row["profile"], "to": profile, "after_turn": row["turns"]})
        return self.get(task_id)

    def forget(self, task_ids):
        """Take finished tasks out of the store for good: their rows, events and approvals, overwritten on disk.

        Only the tryout window asks for this, for a conversation its operator deletes (chat_api.py). A task that
        has not ended, or that other work refers to, stays and nothing is removed."""
        marks, keys = ",".join("?" * len(task_ids)), list(task_ids)
        with closing(self.connect()) as db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            try:
                if any(row["state"] not in TERMINAL for row in db.execute(f"SELECT state FROM task WHERE id IN ({marks})", keys)):
                    raise Conflict("a task that has not ended is not removed")
                for table, column in (("approval", "task_id"), ("event", "task_id"), ("task", "id")):
                    db.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", keys)
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                raise Conflict("other work refers to that task") from None
            except BaseException:
                db.rollback()
                raise
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def cancel(self, task_id):
        row = self.get(task_id)
        if row["state"] not in TERMINAL:
            return self.change(row, target="CANCELLED")
        return row
