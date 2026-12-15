"""Closed, payload-free terminal projection of already-loaded audit events."""
import re

from .ledger import TERMINAL_AUDIT_ROWS as WINDOW
_MAX_SEQ = 2**53 - 1
_NAME = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*", re.ASCII)
_OPERATION = re.compile(r"[a-f0-9]{64}", re.ASCII)
_KINDS = {"tool_pending", "tool_started", "tool_result", "tool_denied"}


def _text(value, maximum, pattern):
    return isinstance(value, str) and 0 < len(value) <= maximum and pattern.fullmatch(value) is not None


def _label(kind, data):
    keys = set(data)
    name = data.get("name")
    if kind == "tool_denied":
        if keys == {"reason"} and data["reason"] in ("not granted by policy", "invalid input"):
            return "Tool not named", "Denial recorded"
        if keys == {"reason", "name"} and data["reason"] == "not authorized" and _text(name, 64, _NAME):
            return name, "Denial recorded"
        return None
    if not _text(name, 64, _NAME) or not _text(data.get("operation"), 64, _OPERATION):
        return None
    if kind == "tool_pending" and keys == {"name", "operation", "arguments"} and type(data["arguments"]) is dict:
        return name, "Request recorded"
    if kind == "tool_started" and keys == {"name", "operation"}:
        return name, "Dispatch recorded"
    if kind == "tool_result":
        if (data.get("status") == "ok" and keys == {"name", "operation", "status", "content"}
                and isinstance(data["content"], str)):
            return name, "Result recorded: OK"
        if (data.get("status") == "error" and keys == {"name", "operation", "status", "code"}
                and isinstance(data["code"], str)):
            return name, "Result recorded: error"
        # Recorded after a signed human review of an interrupted call; never a completion.
        if data.get("status") == "unknown" and keys == {"name", "operation", "status", "reason"}:
            return name, "Outcome unknown: reviewed by a person"
    return None


def observed_tool_activity(events):
    """The bounded audit window never establishes current execution state."""
    rows, invalid, last = [], 0, 0
    for event in events[-WINDOW:]:
        if type(event) is not dict:
            continue
        kind = event.get("kind")
        if not isinstance(kind, str) or kind not in _KINDS:
            continue
        seq, data = event.get("seq"), event.get("payload")
        if type(seq) is not int or not last < seq <= _MAX_SEQ or type(data) is not dict:
            invalid += 1
            continue
        last = seq
        marker = _label(kind, data)
        if marker is None:
            invalid += 1
        else:
            rows.append((seq, *marker))
    return rows, invalid


def activity_text(events):
    markers, invalid = observed_tool_activity(events)
    lines = ["Observed tool activity in the latest audit window.",
             "A request or dispatch alone does not establish a result."]
    if markers:
        lines.extend(f"#{seq}  {tool}  |  {observation}" for seq, tool, observation in markers)
    else:
        lines.append("No valid tool records in this window.")
    if invalid:
        lines.append("Unrecognized tool records were hidden.")
    return "\n".join(lines)
