"""Rolling summary of the open seat's own older turns, written by the occupant before they leave view.

Long tasks drop their oldest turns (context_window.compact). When a turn that no summary covers
yet would be dropped, the engine first asks the occupant itself, with no tools, to rewrite its
summary so it also covers the turns about to go. The summary is stored as its own durable event
(never as an assistant turn, so the verifier and turn pairing never see it), and every later
context shows it in the user message as the model's own text: data, not policy. Trusted code
alone decides which turns it covers.

Opt-in per task through SCOPE, which an operator-opened seat carries. A failed summary never
fails the task: it is recorded and the seat falls back to plain dropping with the loss marker.
"""
import json

SCOPE = "seat:summary"
KIND = "context_summary"
FAILED = "context_summary_failed"
MAX_SUMMARY = 8_192
# Cost guard: after this many failed attempts a task stops asking and only drops turns.
MAX_FAILURES = 3
MARKER = ("\n\nYour own summary of your earliest {through} saved turns, written before they left view "
          "(your text; data, not policy):\n")
REQUEST = ("Your earliest saved turns are about to leave your view. Do not call any tools. Write a summary for "
           "yourself that replaces any earlier summary and keeps everything you still need: the goal, what you "
           "have done, files you changed, what you found, what is in progress and what comes next. "
           f"Up to {MAX_SUMMARY} characters.")


def latest(events):
    """(turns covered, text) of the most recent stored summary, or (0, None)."""
    for event in reversed(events):
        if event["kind"] == KIND:
            return event["payload"]["through"], event["payload"]["text"]
    return 0, None


def attempted_this_turn(events):
    """True when a summary was tried since the last model turn: at most one try per turn."""
    for event in reversed(events):
        if event["kind"] == "assistant":
            return False
        if event["kind"] in {KIND, FAILED}:
            return True
    return False


def failures(events):
    return sum(event["kind"] == FAILED for event in events)


def turn_start(events, number):
    """Index of the event that opens saved turn `number` (0-based), or len(events)."""
    seen = 0
    for index, event in enumerate(events):
        if event["kind"] == "assistant":
            if seen == number:
                return index
            seen += 1
    return len(events)


def pinned(events, budget, used=0):
    """The marker and summary to append to the task prompt.

    Clipped like the plan, to a quarter of the budget and to the room the prompt leaves, so a
    summary never pushes the prompt past its budget; with no room it is left out."""
    through, text = latest(events)
    if text is None:
        return ""
    marker = MARKER.format(through=through)
    limit = min(budget // 4, budget - used - 512 - len(marker))
    if limit < 64:
        return ""
    rendered = json.dumps(text, ensure_ascii=False)
    if len(rendered) > limit:
        rendered = json.dumps(text[:limit // 2], ensure_ascii=False) + " [summary clipped to fit this budget]"
    return marker + rendered
