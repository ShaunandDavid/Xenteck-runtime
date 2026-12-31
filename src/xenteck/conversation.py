"""A conversation: one task the operator keeps talking to (run plan v11 item 38).

Grandpa's word of 2026-12-24 (decision runtime_plan_v11_yes_20261224): "everything you said and 100% on
the chat window". A conversation is an ordinary open-seat task that also carries SCOPE. What changes:

- An answer with no tool call ends the TURN, not the task: the task waits in the named state WAITING
  for the operator's next message, with its history, files and notes.
- The operator's messages arrive through the task's inbox (`say`), at any time, also while the seat
  works. The engine delivers them between complete tool exchanges, at the seat's next step, as MESSAGE
  events, so the order in the record is the order the model saw.
- A reply shows in the window as it is written (Writing), and is recorded once it is whole and checked. When a
  turn ends in the middle of one, what the operator had seen is kept beside the reason.
- The operator can stop a turn (Engine.stop_turn). What was waiting is refused, what had started is
  recorded as unknown, and the conversation goes on with the next message.
- Anything that would fail an ordinary task (a provider error, the run's time limit) ends the turn with
  a TURN_ENDED event that says why, and the conversation goes on. Only the operator ends it (cancel).
- Every EVERY_STEPS answers in one turn the runtime adds a STEP_BACK reminder of what was asked, marked as
  the runtime's own, so a model lost in one part comes back to the job.
- After a job that taught something, the runtime asks the model once whether to write it down as a skill
  (SKILL_ASK). The answer is with the operator by then; what is said in this aside is not shown as one.
- Nothing is verified or marked complete: a conversation is never recorded as checked work.

Every other rule is the engine's own and holds per call: scopes, approvals, caps, the hold, the record.
"""
from datetime import date, datetime, timezone
import json
import re

SCOPE = "seat:chat"
WAITING = "WAITING_USER"
INBOX = "chat_inbox"        # a message the operator sent; delivered later, in order
MESSAGE = "user_message"    # the same message as the model saw it, after a complete exchange
TURN_ENDED = "turn_ended"   # a turn that ended without an answer, and why
PICTURE = "picture"         # a picture the model is shown (pictures.py), after a complete exchange
STEP_BACK = "step_back"     # the runtime's reminder in a long turn: what was asked, and to move on
PICTURE_HELD = "picture_held"  # the provider would not take a picture, so the turn goes on without it
STEP_CUT = "step_cut"       # a step that ran into the length limit: what arrived is kept, the model is told to go on smaller
MAX_CUTS = 2                # so many times on one message the model is sent on by itself; after that the operator is asked
MAX_ARRIVED = 60_000        # characters of a cut-off step kept for the operator to read
EVERY_STEPS = 15
SKILL_ASK = "skill_ask"     # after a job that taught something: would a later model want it as a skill?
SKILL_DECIDED = "skill_decided"  # the operator's word on a skill the model wrote (own_skills.py)
LONG_JOB = 8                # calls that make a job worth asking about; three, when something went wrong first
ASIDE_STEPS = 3             # model answers the question may take
ASIDE_TOOLS = frozenset({"skill.save", "skill.load", "skill.list"})
TITLE = "chat_title"
CHAT_NOTE = "chat_note"       # what the operator wants known in this conversation only (preferences.py)
APP_NOTES = "app_notes"       # the index of a connected app that remembers, read as the conversation began (connected_apps.py)
MAX_MESSAGE = 32_768
MAX_TITLE = 80
MAX_JOB = 1200
STOPPED = "stopped by you"
UNKNOWN = "the turn ended before this finished; whether it took effect is unknown"
NOT_STARTED = "the turn ended before this started"
MAX_REASON = 400
MAX_PARTIAL = 32_768

BRIEF = (
    "You are in a conversation with the operator, in a chat window on their own machine. They pick the model "
    "and may switch it between turns. Do the work yourself with the tools offered, in the workspace bound to "
    "you: write programs, run them, look things up, fix what fails. Do not ask permission for ordinary work; "
    "the runtime itself stops and asks the operator for the few things that need them. When a question is "
    "just a question, answer it without tools. Look before you change anything and check the result. "
    "Do not get stuck on one part: after about five tries that get nowhere, take the best answer you have, say "
    "plainly what you could not find, and finish the rest of the job. "
    "State as fact only what you saw in a result, and say where; call a guess a guess, in your answer and in "
    "what you make. A time given without its time zone has none you know. "
    "Say in a few plain words what you did and what is left. Markdown is shown formatted. Your answer ends your "
    "turn and the operator can reply. "
    "One step of yours has a length limit, for most models about 16,000 tokens: write a long file or a long "
    "report in several parts, one part a step. In a long job your oldest steps leave your view and a short "
    "summary takes their place: put the facts you will need later in your plan as you go. "
    "A web page you build is opened in the operator's own browser with no reach to any other address: put every "
    "library, font and picture it needs in the workspace beside it.")


def brief(today=None, began=None):
    """BRIEF with the day on this machine's calendar, and the clock time the conversation began: a model knows
    neither otherwise. On 2026-12-25 one took the 25th for the whole answer and set a UTC time down as MST; it
    was 11 PM on the 24th there. The time is the beginning's, not the present one, so the instructions stay
    the same from step to step and a provider can reuse what it read."""
    text = f"{BRIEF} Today is {(today or date.today()).strftime('%A, %B %-d, %Y')}."
    if began is None:
        return text
    there, world = datetime.fromtimestamp(began).astimezone(), datetime.fromtimestamp(began, timezone.utc)
    return (f"{text} This conversation began {there:%Y-%m-%d} at {there:%H:%M} on the operator's clock "
            f"({there.tzname()}, UTC{there:%z}), which was {world:%Y-%m-%d %H:%M} UTC. Your terminal's clock is in UTC; "
            "run date there for the time now.")


def is_chat(scopes):
    return SCOPE in scopes


def checked(text):
    if type(text) is not str or not text.strip() or len(text) > MAX_MESSAGE or "\0" in text:
        raise ValueError(f"a message is 1 to {MAX_MESSAGE} characters")
    return text


def undelivered(events):
    """The operator's messages the model has not been given yet, oldest first: (seq, text)."""
    delivered = {event["payload"].get("inbox") for event in events if event["kind"] == MESSAGE}
    return [(event["seq"], event["payload"]["text"]) for event in events
            if event["kind"] == INBOX and event["seq"] not in delivered]


def deliveries(events):
    return [(MESSAGE, {"text": text, "inbox": seq}) for seq, text in undelivered(events)]


def step_back(events, prompt):
    """The reminder due now, as a record, or None: one for every EVERY_STEPS answers since the operator's
    last message. A small model loses the job in a long turn (Grandpa's Santa page, 2026-12-25: three runs,
    each lost on one hidden address, the page never begun). It refuses nothing and stops nothing."""
    steps, told, job = 0, 0, prompt
    for event in events:
        if event["kind"] == MESSAGE:
            steps, told, job = 0, 0, event["payload"]["text"]
        elif event["kind"] == TURN_ENDED:
            steps, told = 0, 0
        elif event["kind"] == "assistant":
            steps += 1
        elif event["kind"] == STEP_BACK:
            told = steps
    if steps - told < EVERY_STEPS or aside(events) is not None:
        return None
    asked = job if len(job) <= MAX_JOB else job[:MAX_JOB] + " [...]"
    return (STEP_BACK, {"steps": steps, "text": (
        f"[Runtime reminder, not the operator: {steps} steps so far on this request: \"{asked}\" Take stock now. "
        "Which parts of the request are not started yet? If one part will not give way, stop working on it, use the "
        "best answer you have, say plainly what you could not find, and do the parts that are not started. " + (
            "You were reminded before. If a part is still not started, your very next step must start it, for example "
            "by writing its file; do not search or look any further first.]" if told else
            "If the work is moving, carry on.]"))})


def readable(arrived):
    """What a cut-off call's input held, as text a person can read: the longest piece of text in it when the
    broken end can be closed, else as it came."""
    def strings(value):
        if type(value) is str:
            yield value
        elif type(value) is dict:
            for item in value.values():
                yield from strings(item)
        elif type(value) is list:
            for item in value:
                yield from strings(item)

    if type(arrived) is not str:
        return ""
    for trim in range(7):  # the end may be half an escape, such as a lone backslash or a cut \u00e
        for tail in ('"}', '"]}', '"}}', "}", ""):
            try:
                found = list(strings(json.loads(arrived[:len(arrived) - trim] + tail)))
            except (ValueError, RecursionError):
                continue
            if found:
                return max(found, key=len)
    return arrived


def cuts(events):
    """How many steps of this message's turn ran into the length limit."""
    return sum(event["kind"] == STEP_CUT for event in _this_turn(events))


def step_cut(cut):
    """The record of a step cut at the length limit (hosted.StepCut): what arrived, for the operator, and the
    runtime's words to the model. The cut-off call was not run and is no part of the model's history."""
    limit = f" (about {cut.limit:,} tokens)" if type(cut.limit) is int else ""
    where = f" in the middle of a call to {cut.tool}, so that call was not run and nothing from it was saved" if cut.tool else (
        ", so nothing from it was used")
    text = readable(cut.arrived) if cut.tool else cut.text
    return (STEP_CUT, {"tool": cut.tool, "arrived": text[:MAX_ARRIVED], "chars": len(text), "text": (
        f"[Runtime, not the operator: your last step was cut off at the length limit for one step{limit}{where}. "
        "Do it again in smaller pieces: a long file or a long report in several parts, one part a step.]")}
        | ({"said": cut.text[:MAX_PARTIAL]} if cut.tool and cut.text.strip() else {}))


def _this_turn(events):
    """The events since the operator's last message."""
    start = max((index for index, event in enumerate(events) if event["kind"] == MESSAGE), default=-1)
    return events[start + 1:]


def _went_wrong(event):
    if event["kind"] == "tool_denied":
        return True
    if event["kind"] != "tool_result":
        return False
    payload = event["payload"]
    if payload.get("status") != "ok":
        return True
    try:
        return json.loads(payload.get("content") or "null").get("exit_code", 0) != 0
    except (ValueError, AttributeError):
        return False


def skill_ask(events, kept=()):
    """The question due now that a job is answered, as a record, or None. A template: it is asked once per
    message, after LONG_JOB calls, or after three when something failed and then something worked."""
    turn = _this_turn(events)
    if any(event["kind"] == SKILL_ASK or event["kind"] == "tool_result" and event["payload"].get("name") == "skill.save"
           and event["payload"].get("status") == "ok" for event in turn):
        return None
    calls = sum(event["kind"] == "tool_pending" for event in turn)
    wrong = next((index for index, event in enumerate(turn) if _went_wrong(event)), None)
    learned = wrong is not None and any(event["kind"] == "tool_result" and not _went_wrong(event) for event in turn[wrong:])
    if calls < (3 if learned else LONG_JOB):
        return None
    known = f" Already kept: {', '.join(kept)}; use the same name to improve one." if kept else ""
    return (SKILL_ASK, {"calls": calls, "text": (
        "[Runtime, not the operator: your answer is with the operator and this job is done. One last thing, for the "
        "models that come after you. Did you learn something here that would save one of them time on a job like it: "
        "what worked after something else did not, or steps worth repeating? If so, call skill_save once: a short name, "
        "one line on when to use it, and the steps in a few plain lines, with what did not work. Write it for any job of "
        "the kind, not this one, and only what you saw work." + known + " If there is nothing worth keeping, which is "
        "often so, answer with the one word: nothing.]")})


def aside(events):
    """How many answers the model has given since it was asked for a skill; None when it was not asked, or a
    new message came since. What it says in the aside is not part of its answer to the operator."""
    turn = _this_turn(events)
    asked = next((index for index, event in enumerate(turn) if event["kind"] == SKILL_ASK), None)
    if asked is None:
        return None
    return sum(event["kind"] == "assistant" for event in turn[asked:])


def aside_over(events):
    turn = _this_turn(events)
    return aside(events) is not None and (aside(events) >= ASIDE_STEPS or any(
        event["kind"] == "tool_result" and event["payload"].get("name") == "skill.save"
        and event["payload"].get("status") == "ok" for event in turn))


def open_calls(events):
    """The calls of the newest turn that have no result yet, oldest first; each says if it started."""
    queue = []
    for event in events:
        kind = event["kind"]
        if kind == "tool_pending":
            queue.append(dict(event["payload"]))
        elif kind in {"tool_result", "tool_denied"} and queue:
            queue.pop(0)
        elif kind == "tool_started" and queue:
            queue[0]["started"] = True
    return queue


class Writing:
    """The reply being written in one model call: the text so far, for the operator's window. The provider's
    thread writes it and the page's look reads it; one that is no longer the engine's changes nothing."""

    def __init__(self, turn):
        self.turn, self.text = turn, ""

    def show(self, text):
        self.text = text


def closing(events, reason, partial=""):
    """The records that end a turn early: every open call gets its last word, then why it ended, with what
    the operator had already seen of an unfinished reply. The model is not shown that part again."""
    records = []
    for call in open_calls(events):
        if call.get("started"):
            records.append(("tool_result", {"name": call["name"], "operation": call["operation"],
                                            "status": "unknown", "reason": UNKNOWN}))
        else:
            records.append(("tool_denied", {"name": call["name"], "reason": NOT_STARTED}))
    return [*records, (TURN_ENDED, {"reason": str(reason)[:MAX_REASON]}
                       | ({"partial": partial[:MAX_PARTIAL]} if partial.strip() else {}))]


def title_of(prompt):
    """A short name for the list: the first line of the first message."""
    line = " ".join(next((part for part in prompt.splitlines() if part.strip()), "").split())
    return line if len(line) <= MAX_TITLE else line[:MAX_TITLE - 1].rsplit(" ", 1)[0] + "…"


_SECRET_PATH = re.compile(r"(?:/[^\s'\":,;()]+){2,}")


def tool_reason(exc):
    """What the model is told about a tool that refused or failed: the runtime's own sentence for a
    ValueError or RuntimeError, with this machine's paths taken out; nothing for any other error."""
    if not isinstance(exc, (ValueError, RuntimeError)) or isinstance(exc, UnicodeError):
        return None
    text = " ".join(str(exc).split())
    if not text:
        return None
    return _SECRET_PATH.sub("[path]", text)[:MAX_REASON]
