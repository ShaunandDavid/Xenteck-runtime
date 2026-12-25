"""Subagents for an open seat: the occupant starts child tasks and gets their answers back.

A child runs in the same workspace, on the same model profile, with the parent's scopes
minus this one, seat:review, seat:checkpoints and every mcp: and web: scope (so a child
cannot start children of its own, only the parent's finished work is reviewed, a child
cannot rewind the parent's workspace, and a child never waits on an MCP or web approval
nobody is there to give). The parent receives the child's task id, final state and final
text; the child's full history stays in the ledger under its own id. A child that stops
for approval (an effect outside the workspace) is returned as WAITING_APPROVAL for the
operator; a parent cancelled mid-child cancels the child.

Two ways to run a child:

* agent.run runs it to the end inside the parent's tool call, one child at a time.
* agent.start runs it in the background and returns at once, so several children work at
  the same time while the parent keeps working; agent.wait reads one back. Background
  children belong to the task that started them, run under its governance generation
  (each holds its own worker lease, so a hold stops them like any run) and are stopped
  when that task's run ends, as background shell jobs are.

Seats that work together can talk: agent.message leaves text for the parent, a child or a
sibling while that seat is still working, and agent.inbox reads what was left for the
caller, each message once. Messages are ledger records on the recipient (Ledger.note): they
never change its state, and they reach the model only when it reads its inbox, as
untrusted data like every tool result.
"""
import asyncio
from contextvars import Context, ContextVar
import json
import re
import time

from .governance import GovernanceHeld
from .hosted import STOPPED as PROVIDER_STOPPED
from .ledger import TERMINAL, Conflict
from .policy import ToolSpec

NAME = "agent.run"
START = "agent.start"
WAIT = "agent.wait"
MESSAGE = "agent.message"
INBOX = "agent.inbox"
SCOPE = "seat:agents"
# Kept by children (unlike SCOPE), so a child can talk to its parent and siblings.
MESSAGE_SCOPE = "seat:messages"
MAX_PROMPT = 16_384
DEFAULT_TURNS = 100
MAX_TURNS = 1_000
MAX_CHILDREN = 4  # background children of one task running at once
MAX_WAIT = 600
MAX_MESSAGE = 4_096  # bytes of text in one message
MAX_UNREAD = 64  # messages waiting for one seat before more are refused
MAX_READ = 16  # messages returned by one inbox read
PARENT_EVENT, MESSAGE_EVENT, READ_EVENT = "agent_parent", "agent_message", "agent_inbox_read"
TASK_ID = re.compile(r"[0-9a-f]{32}")
# Set by the engine around each tool call: (calling task id, its governance generation or None).
# The child runs under the parent's generation, so a hold decided since the parent started stops it.
CALLER = ContextVar("xenteck_tool_caller", default=None)


def admit_caller(governance):
    """Refuse at the last moment before an outside effect once a hold has committed.

    Tools whose effect leaves the workspace (MCP peers, web fetch) call this just before
    sending, between the engine's own hold checks."""
    caller = CALLER.get()
    if governance is not None and caller is not None and caller[1] is not None:
        governance.admit(caller[1])


class Child:
    def __init__(self, owner, runner):
        self.owner, self.runner = owner, runner


class SeatAgents:
    def __init__(self, engine):
        self.engine = engine
        self.children = {}  # background child task id -> Child, while its parent's run lasts
        self._stopped = {}  # child whose provider was in trouble -> its parent, while the parent's run lasts
        self._mail = {}  # task id -> events of its inbox reads waiting here, set when a message is left

    def spec(self):
        return ToolSpec(NAME, "Hand a self-contained piece of work to a subagent: a fresh copy of you in the same "
                              "workspace with the same tools, which starts with only the prompt you write and "
                              "returns its final answer. Use it for research or a separable change while you keep "
                              f"your own context small. turns is optional (default {DEFAULT_TURNS}). Subagents "
                              f"cannot start subagents. To run several at the same time, use {START}.",
                        {"prompt": MAX_PROMPT, "turns": MAX_TURNS}, SCOPE, "allow", self.run,
                        timeout=self.engine.wall_seconds + 30, types={"turns": "integer"},
                        optional=frozenset({"turns"}))

    def specs(self):
        return [
            self.spec(),
            ToolSpec(START, "Start a subagent in the background and return its task id at once, so several "
                            "subagents work at the same time while you keep working. It is a fresh copy of you in "
                            "the same workspace that starts with only the prompt you write. Read its answer with "
                            f"{WAIT}. At most {MAX_CHILDREN} run at a time; any still running when your task's "
                            f"run ends are stopped. turns is optional (default {DEFAULT_TURNS}).",
                     {"prompt": MAX_PROMPT, "turns": MAX_TURNS}, SCOPE, "allow", self.start,
                     timeout=60, types={"turns": "integer"}, optional=frozenset({"turns"})),
            ToolSpec(WAIT, "Read a subagent you started: whether it is still running and, once finished, its "
                           f"final state and answer. wait is optional: up to {MAX_WAIT} seconds to wait for it "
                           "to finish first.",
                     {"task": 32, "wait": MAX_WAIT}, SCOPE, "allow", self.wait,
                     timeout=MAX_WAIT + 30, types={"wait": "integer"}, optional=frozenset({"wait"})),
            ToolSpec(MESSAGE, "Leave a message for another seat that is still working: your parent, a subagent "
                              "you started or a sibling subagent, named by its task id. It reads it with "
                              f"{INBOX}. Up to {MAX_MESSAGE} bytes of text.",
                     {"to": 32, "text": MAX_MESSAGE}, MESSAGE_SCOPE, "allow", self.message, timeout=30),
            ToolSpec(INBOX, "Read the messages other seats left for you since your last read, oldest first, each "
                            f"once (up to {MAX_READ} per read). wait is optional: up to {MAX_WAIT} seconds to wait "
                            "for the first one.",
                     {"wait": MAX_WAIT}, MESSAGE_SCOPE, "allow", self.inbox,
                     timeout=MAX_WAIT + 30, types={"wait": "integer"}, optional=frozenset({"wait"})),
        ]

    # Children

    def _caller(self):
        caller = CALLER.get()
        if caller is None:
            raise ValueError("subagents can only be started from a running task")
        return caller

    def _create(self, parent_id, prompt, turns):
        if type(turns) is not int or not 1 <= turns <= MAX_TURNS or not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("give a prompt and 1 to 1000 turns")
        ledger = self.engine.ledger
        parent = ledger.get(parent_id)
        # A child starts no children of its own and is not reviewed on its own (the parent is).
        scopes = [scope for scope in json.loads(parent["scopes"])
                  if scope not in {SCOPE, "seat:review", "seat:checkpoints", "seat:chat"}
                  and not scope.startswith(("mcp:", "web:", "github:", "app:", "picture:"))]
        child = ledger.create(prompt, profile=parent["profile"], max_turns=turns, scopes=scopes,
                              workspace=parent["workspace"])
        ledger.note(child, PARENT_EVENT, {"task": parent_id})
        return child

    async def run(self, prompt, turns=DEFAULT_TURNS):
        parent_id, generation = self._caller()
        child = self._create(parent_id, prompt, turns)
        ledger = self.engine.ledger
        try:
            row = await self.engine.run(child, generation=generation)
        except (asyncio.CancelledError, GovernanceHeld):
            if ledger.get(child)["state"] not in TERMINAL:
                ledger.cancel(child)
            raise
        if row["state"] == PROVIDER_STOPPED:
            self._stopped[child] = parent_id  # its broken call is not sent again in this run (wait)
        return {"task": child, "state": row["state"], "turns": row["turns"], "output": self._answer(child)}

    async def start(self, prompt, turns=DEFAULT_TURNS):
        parent_id, generation = self._caller()
        if sum(c.owner == parent_id and not c.runner.done() for c in self.children.values()) >= MAX_CHILDREN:
            raise ValueError(f"at most {MAX_CHILDREN} subagents run at a time; wait for one to finish first")
        child = self._create(parent_id, prompt, turns)
        self._launch(parent_id, child, generation)
        await asyncio.sleep(0)  # let it begin before the parent's next step
        return {"task": child, "running": not self.children[child].runner.done()}

    def _launch(self, parent_id, child, generation):
        # A fresh context: the child carries neither the parent's caller identity nor the
        # fence of the parent's tool lease; its own run takes its own worker lease.
        runner = asyncio.create_task(self._background(child, generation), context=Context())
        self.children[child] = Child(parent_id, runner)
        return self.children[child]

    async def _background(self, child, generation):
        ledger = self.engine.ledger
        try:
            return await self.engine.run(child, generation=generation)
        except (asyncio.CancelledError, GovernanceHeld):
            if ledger.get(child)["state"] not in TERMINAL:
                ledger.cancel(child)
            raise

    def _answer(self, child):
        answers = [event["payload"].get("content", "") for event in self.engine.ledger.events(child)
                   if event["kind"] == "assistant"]
        return next((text for text in reversed(answers) if text.strip()), "")

    def parent_of(self, task_id):
        for event in self.engine.ledger.events(task_id):
            if event["kind"] == PARENT_EVENT:
                return event["payload"].get("task")
        return None

    def _known(self, task_id):
        if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
            raise ValueError("name a seat by its 32-character task id")
        try:
            return self.engine.ledger.get(task_id)
        except KeyError:
            raise ValueError("no such seat") from None

    async def wait(self, task, wait=None):
        parent_id, generation = self._caller()
        row = self._known(task)
        if self.parent_of(task) != parent_id:
            raise ValueError("that is not a subagent of this task")
        if wait is not None and (type(wait) is not int or not 1 <= wait <= MAX_WAIT):
            raise ValueError(f"wait must be 1 to {MAX_WAIT} seconds")
        found = self.children.get(task)
        if found is None and row["state"] not in TERMINAL and task not in self._stopped:
            # Started by an earlier run of this task (its runner ended): carry it on here.
            found = self._launch(parent_id, task, generation)
        if found is not None and wait is not None:
            await asyncio.wait({found.runner}, timeout=wait)
        running = found is not None and not found.runner.done()
        row = self.engine.ledger.get(task)
        result = {"task": task, "running": running, "state": row["state"], "turns": row["turns"]}
        if not running:
            result["output"] = self._answer(task)
            if found is not None and not found.runner.cancelled() and found.runner.exception() is not None:
                result["error"] = type(found.runner.exception()).__name__
        return result

    async def release(self, task_id):
        """Stop every background child a task started; the engine calls this when the task's
        run ends. A stopped child is cancelled in the ledger."""
        owned = {key: child for key, child in self.children.items() if child.owner == task_id}
        live = [child.runner for child in owned.values() if not child.runner.done()]
        for runner in live:
            runner.cancel()
        await asyncio.gather(*live, return_exceptions=True)
        for key, child in owned.items():
            if not child.runner.cancelled():
                child.runner.exception()  # retrieved, so an ended child is never reported unread
            del self.children[key]
        self._stopped = {child: parent for child, parent in self._stopped.items() if parent != task_id}
        return all(child.runner.done() for child in owned.values())

    # Messages

    def _related(self, sender, recipient):
        mine, theirs = self.parent_of(sender), self.parent_of(recipient)
        return theirs == sender or mine == recipient or (mine is not None and mine == theirs)

    def _unread(self, task_id):
        events = self.engine.ledger.events(task_id)
        through = max((e["payload"].get("through", 0) for e in events if e["kind"] == READ_EVENT), default=0)
        return [e for e in events if e["kind"] == MESSAGE_EVENT and e["seq"] > through]

    async def message(self, to, text):
        sender, _ = self._caller()
        if not isinstance(text, str) or not text.strip() or "\0" in text or len(text.encode("utf-8")) > MAX_MESSAGE:
            raise ValueError(f"give 1 to {MAX_MESSAGE} bytes of text without NUL characters")
        self._known(to)
        if to == sender:
            raise ValueError("a seat cannot message itself")
        if not self._related(sender, to):
            raise ValueError("message only your parent, your subagents or their siblings")
        if len(self._unread(to)) >= MAX_UNREAD:
            raise ValueError(f"that seat already has {MAX_UNREAD} unread messages")
        try:
            self.engine.ledger.note(to, MESSAGE_EVENT, {"from": sender, "text": text})
        except Conflict:
            raise ValueError("that seat has finished; it can no longer read messages") from None
        for waiting in self._mail.get(to, ()):
            waiting.set()
        return {"to": to, "sent": True, "running": self.engine.ledger.get(to)["state"] not in TERMINAL}

    async def inbox(self, wait=None):
        reader, _ = self._caller()
        if wait is not None and (type(wait) is not int or not 1 <= wait <= MAX_WAIT):
            raise ValueError(f"wait must be 1 to {MAX_WAIT} seconds")
        deadline = time.monotonic() + (wait or 0)
        mail = asyncio.Event()
        self._mail.setdefault(reader, set()).add(mail)
        try:
            while True:
                mail.clear()
                unread = self._unread(reader)
                left = deadline - time.monotonic()
                if unread or left <= 0:
                    break
                # Woken at once by a message left in this process; polled for any other writer.
                try:
                    await asyncio.wait_for(mail.wait(), min(left, 0.25))
                except TimeoutError:
                    pass
        finally:
            self._mail[reader].discard(mail)
            if not self._mail[reader]:
                del self._mail[reader]
        shown = unread[:MAX_READ]
        if shown:
            self.engine.ledger.note(reader, READ_EVENT, {"through": shown[-1]["seq"]})
        return {"messages": [{"from": e["payload"]["from"], "text": e["payload"]["text"]} for e in shown],
                "more": len(unread) - len(shown)}
