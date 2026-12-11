"""Subagents for an open seat: the occupant starts a child task and gets its answer back.

A child runs in the same workspace, on the same model profile, with the parent's scopes
minus this one, seat:review, seat:checkpoints and every mcp: and web: scope (so a child
cannot start children of its own, only the parent's finished work is reviewed, a child
cannot rewind the parent's workspace, and a child never waits on an MCP or web approval
nobody is there to give). It runs to the end inside
the parent's tool call, one child at a time. The parent receives the child's task id,
final state and final text; the child's full history stays in the ledger under its own id.
A child that stops for approval (an effect outside the workspace) is returned as
WAITING_APPROVAL for the operator; a parent cancelled mid-child cancels the child.
"""
import asyncio
from contextvars import ContextVar
import json

from .governance import GovernanceHeld
from .ledger import TERMINAL
from .policy import ToolSpec

NAME = "agent.run"
SCOPE = "seat:agents"
MAX_PROMPT = 16_384
DEFAULT_TURNS = 100
MAX_TURNS = 1_000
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


class SeatAgents:
    def __init__(self, engine):
        self.engine = engine

    def spec(self):
        return ToolSpec(NAME, "Hand a self-contained piece of work to a subagent: a fresh copy of you in the same "
                              "workspace with the same tools, which starts with only the prompt you write and "
                              "returns its final answer. Use it for research or a separable change while you keep "
                              f"your own context small. turns is optional (default {DEFAULT_TURNS}). Subagents "
                              "cannot start subagents.",
                        {"prompt": MAX_PROMPT, "turns": MAX_TURNS}, SCOPE, "allow", self.run,
                        timeout=self.engine.wall_seconds + 30, types={"turns": "integer"},
                        optional=frozenset({"turns"}))

    async def run(self, prompt, turns=DEFAULT_TURNS):
        caller = CALLER.get()
        if caller is None:
            raise ValueError("subagents can only be started from a running task")
        parent_id, generation = caller
        if type(turns) is not int or not 1 <= turns <= MAX_TURNS or not prompt.strip():
            raise ValueError("give a prompt and 1 to 1000 turns")
        ledger = self.engine.ledger
        parent = ledger.get(parent_id)
        # A child starts no children of its own and is not reviewed on its own (the parent is).
        scopes = [scope for scope in json.loads(parent["scopes"])
                  if scope not in {SCOPE, "seat:review", "seat:checkpoints"}
                  and not scope.startswith(("mcp:", "web:"))]
        child = ledger.create(prompt, profile=parent["profile"], max_turns=turns, scopes=scopes,
                              workspace=parent["workspace"])
        try:
            row = await self.engine.run(child, generation=generation)
        except (asyncio.CancelledError, GovernanceHeld):
            if ledger.get(child)["state"] not in TERMINAL:
                ledger.cancel(child)
            raise
        answers = [event["payload"].get("content", "") for event in ledger.events(child)
                   if event["kind"] == "assistant"]
        return {"task": child, "state": row["state"], "turns": row["turns"],
                "output": next((text for text in reversed(answers) if text.strip()), "")}
