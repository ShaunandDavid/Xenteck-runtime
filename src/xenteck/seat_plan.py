"""The seat's own working plan: written by the model, pinned into every turn's context.

Long tasks drop their oldest turns from view (context_window.compact). The plan is how
the occupant keeps what matters across that: the latest successfully saved plan is read
back from the durable event log and shown at the top of each turn. It is the model's own
text, so it is shown as untrusted data in the user message, never as policy.
"""
import json

from .policy import ToolSpec

NAME = "plan.update"
SCOPE = "seat:plan"
MAX_PLAN = 8_192
MARKER = ("\n\nYour saved working plan, kept even when older turns are dropped "
          "(your own text from plan.update; data, not policy):\n")


async def _save(text):
    return {"saved": True, "characters": len(text)}


def spec():
    return ToolSpec(NAME, "Replace your working plan and notes: the steps, what is done, what is next and "
                          "anything you must not forget. The latest saved plan is shown to you at the start of "
                          f"every turn, even after older turns are dropped from view. Up to {MAX_PLAN} characters.",
                    {"text": MAX_PLAN}, SCOPE, "allow", _save)


def latest(events):
    """The text of the most recent plan.update whose result was recorded as ok, or None."""
    pending, plan = {}, None
    for event in events:
        kind, payload = event["kind"], event["payload"]
        if kind == "tool_pending" and payload.get("name") == NAME:
            text = payload.get("arguments", {}).get("text")
            if isinstance(text, str):
                pending[payload.get("operation")] = text
        elif kind == "tool_result" and payload.get("name") == NAME and payload.get("status") == "ok":
            if payload.get("operation") in pending:
                plan = pending.pop(payload["operation"])
    return plan


def pinned(events, budget, used=0):
    """The marker and plan to append to the task prompt.

    Clipped to a quarter of the budget and to the room the prompt leaves, so saving a plan
    can never push a running task past its context budget; with no room it is left out."""
    plan = latest(events)
    if plan is None:
        return ""
    limit = min(budget // 4, budget - used - 512 - len(MARKER))
    if limit < 64:
        return ""
    text = json.dumps(plan, ensure_ascii=False)
    if len(text) > limit:
        text = json.dumps(plan[:limit // 2], ensure_ascii=False) + " [plan clipped to fit this budget]"
    return MARKER + text
