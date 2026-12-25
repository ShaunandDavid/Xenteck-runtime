"""Time and token counts of a task's model calls (run plan v7 item 13, B3).

Every model call the engine makes for a task records one KIND event in the same ledger change
as what the call produced: a turn's answer, a summary of older turns, or the failure of either.
The event holds the call's wall time measured on the bench, from the request to the end of the
reply, and the token counts the model server reported for it. A count the server did not report
is None (null), never estimated and never zero. A call interrupted by a hold, a cancel or the
task's own time limit records nothing: its effects are the hold's business, not this record's.

The counts are the operator's record. The model view (context_window) ignores these events, so
the model never sees them, and nothing in the runtime decides anything from them.
"""
import json
import math

KIND = "model_usage"
PICTURE_KIND = "picture_cost"  # what one made picture cost (picture_maker.py): money, no tokens
PURPOSES = ("turn", "summary")
OUTCOMES = ("answered", "failed")


def record(purpose, turn, seconds, usage, outcome):
    """One (KIND, payload) ledger record for a call that reached the model server."""
    if purpose not in PURPOSES or outcome not in OUTCOMES or type(turn) is not int or turn < 1:
        raise ValueError("invalid model usage record")
    return (KIND, {"purpose": purpose, "turn": turn, "seconds": round(max(0.0, seconds), 3),
                   "prompt_tokens": usage.prompt_tokens if usage is not None else None,
                   "output_tokens": usage.output_tokens if usage is not None else None,
                   "outcome": outcome}
            | ({"cost": usage.cost} if usage is not None and usage.cost is not None else {}))


def _seconds(value):
    return value if type(value) in {int, float} and math.isfinite(value) and value >= 0 else 0


def _count(value):
    return value if type(value) is int and value >= 0 else None


def totals(events):
    """Per-task totals of the recorded calls, or None when the task made no model call.

    A token total is the sum of the counts that were reported, or None when no call reported
    one; `tokens_complete` is true only when every call reported both counts, so a total over
    some calls is never mistaken for a total over all of them."""
    calls = [event["payload"] for event in events if event["kind"] == KIND and type(event["payload"]) is dict]
    if not calls:
        return None

    def total(field):
        known = [_count(call.get(field)) for call in calls if _count(call.get(field)) is not None]
        return sum(known) if known else None

    costs = [call["cost"] for call in calls if type(call.get("cost")) in {int, float}]
    costs += [event["payload"]["cost"] for event in events if event["kind"] == PICTURE_KIND]
    return {"model_calls": len(calls),
            "seconds": round(sum(_seconds(call.get("seconds")) for call in calls), 3),
            "prompt_tokens": total("prompt_tokens"), "output_tokens": total("output_tokens"),
            "tokens_complete": all(_count(call.get("prompt_tokens")) is not None
                                   and _count(call.get("output_tokens")) is not None for call in calls)} | (
               {"cost": round(sum(costs), 6)} if costs else {})


def totals_by_task(db, task_ids):
    """Totals for several tasks with one read of their KIND events (task history pages)."""
    found = {task_id: [] for task_id in task_ids}
    if not found:
        return {}
    marks = ",".join("?" * len(found))
    for row in db.execute(f"SELECT task_id, kind, payload FROM event WHERE kind IN (?,?) AND task_id IN ({marks}) ORDER BY seq",
                          (KIND, PICTURE_KIND, *found)):
        found[row["task_id"]].append({"kind": row["kind"], "payload": json.loads(row["payload"])})
    return {task_id: totals(events) for task_id, events in found.items()}
