"""Deterministic model view of durable history; never a source of authority."""
import json

from .conversation import MESSAGE, PICTURE, SKILL_ASK, STEP_BACK, STEP_CUT
from .reference_context import size
from .seat_brief import NUDGE, NUDGE_EVENT

_TEXT_LIMIT = 512
_DENIED = "[Runtime observation: a tool request was refused without execution.]"


def _preview(text, limit):
    if not isinstance(text, str):
        raise ValueError("invalid saved conversation text")
    return text[:limit], len(text) > limit


def _history(events, preview_chars):
    from .pictures import message as picture
    turns = []
    queue, held = [], []
    for event in events:
        kind, payload = event["kind"], event["payload"]
        if kind == "assistant":
            if queue:
                raise ValueError("saved tool exchange is incomplete")
            content, clipped = _preview(payload["content"], preview_chars)
            turns.append([{"role": "assistant", "content": content + ("\n[Text clipped]" if clipped else "")}])
        elif kind == NUDGE_EVENT:
            # The runtime's one request to use the tools, kept after the answer it followed.
            if queue or not turns:
                raise ValueError("saved runtime nudge has no matching answer")
            turns[-1].append({"role": "user", "content": NUDGE})
        elif kind == MESSAGE:
            # The operator's next message in a conversation, delivered after a complete exchange. One
            # that came before any answer is shown by compact() right after the first message.
            if queue:
                raise ValueError("saved message arrived inside a tool exchange")
            if turns:
                turns[-1].append({"role": "user", "content": payload["text"]})
        elif kind == PICTURE:
            # One that comes while calls are still open waits for the exchange to be complete.
            if queue:
                held.append(picture(payload))
            elif turns:
                turns[-1].append(picture(payload))
        elif kind in {STEP_BACK, SKILL_ASK}:
            if queue or not turns:
                raise ValueError("saved runtime reminder has no complete exchange before it")
            turns[-1].append({"role": "user", "content": payload["text"]})
        elif kind == STEP_CUT:
            # The cut-off step itself is no part of the history; the runtime's words about it are. One that
            # came before any answer is shown by compact() with the first message.
            if queue:
                raise ValueError("saved cut-off step arrived inside a tool exchange")
            if turns:
                turns[-1].append({"role": "user", "content": payload["text"]})
        elif kind == "tool_pending":
            if not turns or len(turns[-1]) != 1:
                raise ValueError("saved tool call has no matching assistant turn")
            queue.append(payload)
            message, call = turns[-1][0], {key: payload[key] for key in ("name", "arguments")}
            # A single call keeps its original shape; several become one list.
            if "tool_calls" in message:
                message["tool_calls"].append(call)
            elif "tool_call" in message:
                message["tool_calls"] = [message.pop("tool_call"), call]
            else:
                message["tool_call"] = call
        elif kind in {"tool_result", "tool_denied"}:
            pending = queue[0] if queue else None
            if pending is None:
                if kind != "tool_denied" or not turns or len(turns[-1]) != 1:
                    raise ValueError("saved tool result has no matching call")
                # A conversation's older record may hold such a denial. Shown as the model's own words it is
                # copied and believed (Grandpa's first real job, 2026-12-24), so there it is left out.
                if not any(e["kind"] == MESSAGE for e in events):
                    turns[-1][0]["content"] += "\n" + _DENIED
                continue
            # Results carry an exact operation anchor in the durable log;
            # historical denials only carry the pending tool's name.
            if payload.get("name") != pending["name"] or (
                kind == "tool_result" and payload.get("operation") != pending.get("operation")
            ):
                raise ValueError("saved tool result does not match the pending exchange")
            record = {key: payload[key] for key in ("name", "status", "code", "reason", "note") if key in payload}
            if "content" in payload:
                content, clipped = _preview(payload["content"], preview_chars)
                record["content"] = content
                if clipped or payload.get("content_truncated") is True:
                    record["content_truncated"] = True
            turns[-1].append({"role": "tool", "name": pending["name"],
                              "content": json.dumps(record, ensure_ascii=False)})
            queue.pop(0)
            if not queue:
                turns[-1].extend(held)
                held = []
    if queue:
        raise ValueError("saved tool exchange is incomplete")
    return turns


def turns(events, preview_chars=_TEXT_LIMIT):
    """The saved conversation as complete turns, exactly as compact() renders them."""
    return _history(events, preview_chars)


def compact(system, user, events, budget, *, preview_chars=_TEXT_LIMIT):
    """Fit a contiguous suffix of complete turns with an explicit loss marker.

    The event log remains the sole record. Counts are generated by trusted
    code; dropped text, approval decisions and tool operation IDs never enter
    the marker. Each invocation rebuilds from the same persisted inputs.
    """
    turns = _history(events, preview_chars)
    lead = []
    for event in events:
        if event["kind"] == "assistant":
            break
        if event["kind"] in {MESSAGE, STEP_CUT}:
            lead.append({"role": "user", "content": event["payload"]["text"]})
        elif event["kind"] == PICTURE:
            from .pictures import message as picture
            lead.append(picture(event["payload"]))
    newest = next((e["payload"]["text"] for e in reversed(events) if e["kind"] == MESSAGE), None)
    for omitted in range(len(turns) + 1):
        instructions = system
        if omitted:
            marker = f" Older saved turns omitted: {omitted}."
            instructions = system | {"content": system["content"] + marker}
        shown = [item for turn in turns[omitted:] for item in turn]
        head = lead if not omitted else []
        if newest is not None and not any(m["role"] == "user" and m["content"] == newest for m in head + shown):
            # The operator's newest message never drops out of view, however long the turn runs.
            head = [{"role": "user", "content": newest}]
        visible = [instructions, user, *head, *shown]
        if size(visible) <= budget:
            return visible
    raise ValueError("task prompt exceeds available context")
