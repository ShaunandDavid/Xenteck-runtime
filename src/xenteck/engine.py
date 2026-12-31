"""Bounded execution, persisted decisions and fail-closed recovery."""
import asyncio
from contextlib import aclosing, contextmanager
import fcntl
import json
from pathlib import Path
from time import monotonic, time
from dataclasses import asdict

from .agent_context import (
    AgentIdentityFixture, EVENT as AGENT_EVENT, MARKER as AGENT_MARKER, POLICY as AGENT_POLICY,
    PROFILE as AGENT_PROFILE, payload_for as agent_payload,
)
from .context_window import compact, turns as saved_turns
from .governed_surface import Fence, connector_scope
from .governance import GovernanceHeld, WorkLease, bind_ledger
from .ledger import Conflict, TERMINAL, WorkerBusy
from .models import ADMIT, LIVE, ProviderLimit, ProviderRefused, ScriptedProvider, ToolCall, checked_event
from .policy import OPEN_SEAT, ToolSpec, asked_for, operation_hash
from .seat_agents import CALLER
from .seat_plan import pinned as pinned_plan
from . import acceptance, connected_apps, conversation, hosted, model_usage, preferences, seat_brief, seat_review, seat_summary
from .project_guidance import CONTEXT_POLICY as PROJECT_POLICY, payload_for as project_payload
from .reference_context import inject, recall, scope_from, size
from .skill_context import (
    CONTEXT_POLICY as SKILL_POLICY, EVENT as SKILL_EVENT, PROFILE as SKILL_PROFILE, payload_for as skill_payload,
)


@contextmanager
def exclusively(ledger_path, key):
    path = Path(ledger_path).absolute().with_name(Path(ledger_path).name + ".locks")
    path.mkdir(mode=0o700, exist_ok=True)
    with (path / key).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise WorkerBusy("task has a running worker") from error
        yield


async def anext_await(stream):
    return await anext(stream)


MAX_CALLS_PER_TURN = 16
# Names the tool lease of a started call, in the same ledger change as its start.
LEASE_EVENT = "tool_lease"
# What the model is told in place of a result once a person has signed the review of an
# interrupted call's own lease (Grandpa's ruling of 2026-12-15).
UNKNOWN_OUTCOME = ("this call was interrupted before its result was recorded; a person reviewed it "
                   "and released the task, but whether it took effect is unknown")
# Recorded once per lease when a run finds a started call with no result whose own tool lease is
# still recorded as running or unverified: the task waits for that signed review, unchanged and
# resumable, and neither the model nor the call runs (Grandpa's ruling of 2026-12-16, "Wait,
# don't fail").
AWAITING_REVIEW = "tool_awaiting_review"
# States in which a conversation is still open between runs, so its background work may live on.
_CHAT_OPEN = frozenset({conversation.WAITING, "WAITING_APPROVAL", hosted.CAPPED})
# Lease statuses that may still change to human_reconciled: still running, or stopped with its
# effects unknown. Every other status, or none, means no review can release the call.
_REVIEWABLE = frozenset({"active", "stop_requested", "unverified"})


def awaiting_review(row, events):
    """The waiting record of a task whose started call, or acceptance check, waits for its lease's
    signed review, else None."""
    if row["state"] not in {"RUNNING", "VERIFYING"}:
        return None
    waiting = None
    for event in events:
        if event["kind"] == AWAITING_REVIEW:
            waiting = event["payload"]
        elif (event["kind"] == "tool_result" and waiting is not None
              and event["payload"].get("operation") == waiting.get("operation")):
            waiting = None
        elif event["kind"] in {acceptance.STARTED, acceptance.RESULT}:
            waiting = None  # a new check began after the review, or the check ended
    return waiting


class TaskCancelled(Exception):
    pass


class TurnStopped(Exception):
    """The operator stopped this turn of a conversation; the conversation itself goes on."""


class Engine:
    def __init__(self, ledger, providers, broker, verifier=None, wall_seconds=30, workspace="", extensions=None,
                 fixture_claim=None, governance=None):
        self.ledger, self.providers, self.broker = ledger, providers, broker
        self.verifier, self.workspace = verifier, workspace
        self.wall_seconds, self.extensions = wall_seconds, extensions
        self._fixture_claim, self.governance = fixture_claim, governance
        # Set by the runtime when the operator turns on second-opinion review (seat_review.py).
        self.review = False
        self.pictures = None  # pictures.Pictures: what a model may be shown (the chat window)
        self.connectors = None  # connected_apps.Connectors: the apps the operator connected (the chat window)
        self.preferences = None  # preferences.Preferences: what the operator wants every model to know (the window)
        self.own_skills = None  # own_skills.OwnSkills: what models wrote down for each other (the chat window)
        self.picture_maker = None  # picture_maker.PictureMaker: makes pictures with the model the operator picked (the window)
        self.sees = None      # async: whether the model of a task profile takes pictures
        self.mcp_scopes = ()
        # The room line of the open seat's brief (seat_brief.py), set by the runtime from its own
        # configuration; None says nothing about a room.
        self.room = None
        # Called with the task id whenever a run of it ends, so its background work stops too.
        self.releases = []
        # Called with the task id once the worker's lease is held, before the first turn
        # (seat_checkpoints saves a task's "start" checkpoint here).
        self.starts = []
        # Conversations whose running turn the operator asked to stop (stop_turn).
        self._stopping = set()
        # The reply a conversation's model is writing right now, by task id (conversation.Writing). For the
        # operator's window only; the record gets the reply when it is whole and checked.
        self.writing = {}
        # The seat's GitHub account when the chat window may connect one (seat_github.Account.join).
        self.github = None
        bind_ledger(ledger, governance)

    def stop_turn(self, task_id):
        """Ask the running turn of a conversation to end; it stops at once, as a cancel would."""
        self._stopping.add(task_id)

    async def run(self, task_id, *, generation=None):
        bind_ledger(self.ledger, self.governance)
        if self.ledger.get(task_id)["workspace"] != self.workspace:
            raise Conflict("task is bound to a different workspace")
        guard = getattr(self.ledger, "worker_lock", None)
        with (guard(task_id) if guard else exclusively(self.ledger.path, task_id)):
            owner = self.ledger.fixture_workflow_owner(task_id)
            if owner is not None:
                if self._fixture_claim is None:
                    raise Conflict("reviewed workflow tasks require their original foreground claim")
                self._fixture_claim(owner, task_id)
            try:
                lease = self.governance.begin("worker", generation=generation) if self.governance is not None else None
                try:
                    for start in self.starts:
                        try:
                            await start(task_id)
                        except ValueError as exc:
                            row = self.ledger.get(task_id)
                            if row["state"] == "NEW":  # a new task fails by way of planning
                                self._change(row, target="PLANNING")
                                row = self.ledger.get(task_id)
                            return self._fail(row, f"before the first turn: {exc}")
                    async with asyncio.timeout(self.wall_seconds):
                        return await self._loop(task_id, lease)
                finally:
                    confirmed = False
                    try:
                        # Background work (shell jobs) stops before the worker's lease ends, so a
                        # finished lease never leaves an effect of this task still running. A
                        # release that returns False, or does not return, could not confirm that.
                        # A conversation's jobs live on between its turns (a server it started, say)
                        # unless a hold is enrolled, whose leases must see them end.
                        if lease is None and self.ledger.get(task_id)["state"] in _CHAT_OPEN and self._is_chat(task_id):
                            confirmed = True
                        else:
                            results = [await release(task_id) for release in self.releases]
                            confirmed = all(result is not False for result in results)
                    finally:
                        if lease is not None:
                            self.governance.finish(lease, effect=not confirmed, outcome_known=confirmed)
            except TaskCancelled:
                return self.ledger.get(task_id)
            except TurnStopped:
                row = self.ledger.get(task_id)
                if row["state"] in TERMINAL or row["state"] == conversation.WAITING:
                    return row
                return self._end_turn(row, conversation.STOPPED)
            except GovernanceHeld:
                raise
            except Conflict:
                row = self.ledger.get(task_id)
                if row["state"] == "CANCELLED":
                    return row
                raise
            except TimeoutError:
                row = self.ledger.get(task_id)
                return row if row["state"] in TERMINAL else self._fail(row, "run timed out")
            finally:
                self._stopping.discard(task_id)
                self.writing.pop(task_id, None)

    def reseat(self, task_id, profile):
        """Change the task's model between runs; refused while a worker holds it."""
        if self.ledger.get(task_id)["workspace"] != self.workspace:
            raise Conflict("task is bound to a different workspace")
        self.providers.resolve(profile)  # ValueError for a model this runtime cannot seat
        guard = getattr(self.ledger, "worker_lock", None)
        with (guard(task_id) if guard else exclusively(self.ledger.path, task_id)):
            return self.ledger.reseat(task_id, profile)

    async def _cancellable(self, task_id, effect, lease=None):
        async def dispatch():
            self._admit(lease)
            return await effect()

        task = asyncio.create_task(dispatch())
        try:
            while True:
                finished, _ = await asyncio.wait({task}, timeout=0.05)
                self._admit(lease)
                if self.ledger.get(task_id)["state"] == "CANCELLED":
                    raise TaskCancelled()
                if task_id in self._stopping:
                    raise TurnStopped()
                if finished:
                    return task.result()
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _admit(self, lease):
        if lease is not None:
            self.governance.admit(lease.generation)

    def _review_status(self, record):
        """The recorded status of a started call's own tool lease, or None.

        Only "human_reconciled" (a person signed the review of this exact lease) releases the
        call. A lease still running or unverified can still be reviewed, so the task waits for it.
        None (no hold coordinator, no lease record, a lease this store never issued) and a lease
        that settled with a known outcome whose result was lost keep failing closed.
        """
        if self.governance is None or type(record) is not dict:
            return None
        lease, generation = record.get("lease"), record.get("generation")
        if type(lease) is not str or type(generation) is not int:
            return None
        return self.governance.settlement(WorkLease(generation, lease))

    async def _handle(self, task_id, call, spec, worker, effect):
        async def invoke():
            if effect is None:
                return await spec.handler(**call.arguments)
            with connector_scope(Fence(self.governance, effect)):
                return await spec.handler(**call.arguments)

        known = False
        caller = CALLER.set((task_id, worker.generation if worker is not None else None))
        try:
            async with asyncio.timeout(spec.timeout):
                result = await self._cancellable(task_id, invoke, worker)
            known = True
            return result
        except (GovernanceHeld, TaskCancelled, TurnStopped, TimeoutError, asyncio.CancelledError):
            # Interrupted from outside: what the tool had already started is not established.
            raise
        except Exception as exc:
            # The handler reported its own failure and returned control; nothing was
            # interrupted. Settling it as unknown would leave a blocking lease for every
            # ordinary tool error and exhaust governed capacity with no hold in effect.
            # A hold that committed during the call still makes finish() return unverified.
            # A handler that could not confirm its own cleanup says so (outcome_unknown).
            known = not getattr(exc, "outcome_unknown", False)
            raise
        finally:
            CALLER.reset(caller)
            if effect is not None:
                status = self.governance.finish(effect, effect=True, outcome_known=known)
                if known and status == "unverified":
                    raise GovernanceHeld("tool crossed the hold boundary")

    async def _accept(self, task_id, row, events, check, verdict, lease):
        """Run the operator's acceptance check through the seat's own tools, under a tool lease.

        A check that was started and never recorded a result was interrupted (a hold, a lost
        runner): while its lease can still be reviewed the task waits, unchanged; after a person
        signed the review of that lease the check runs again from the start; otherwise it fails
        closed, exactly like an interrupted tool call.
        """
        started = [e["payload"] for e in events if e["kind"] == acceptance.STARTED]
        if started:
            record = started[-1]
            settled = self._review_status(record)
            if settled in _REVIEWABLE:
                if not any(e["kind"] == AWAITING_REVIEW and e["payload"].get("lease") == record["lease"]
                           for e in events):
                    row = self._change(row, records=[(AWAITING_REVIEW, {
                        "name": acceptance.NAME, "operation": record["operation"], "lease": record["lease"],
                        "generation": record["generation"], "status": settled})])
                return row
            if settled != "human_reconciled":
                return self._fail(row, "unresolved acceptance check; manual reconciliation required")
        operation = f"acceptance-{len(started) + 1}"
        effect = self.governance.begin("tool", generation=lease.generation) if lease is not None else None
        named = {"operation": operation}
        if effect is not None:
            named |= {"lease": effect.lease, "generation": effect.generation}
        try:
            row = self._change(row, records=[(acceptance.STARTED, named)])
        except BaseException:
            if effect is not None:
                try:
                    self.governance.finish(effect)  # nothing started: a known outcome
                except GovernanceHeld:
                    pass
            raise
        specs = self.broker.specs
        shell = specs.get("shell.run")
        seconds = (shell.timeout if shell is not None and "command" in check else 0) + 10 * len(check.get("files", ())) + 30

        async def run_check():
            return await acceptance.run(check, specs)

        try:
            result = await self._handle(task_id, ToolCall(acceptance.NAME, {}),
                                        ToolSpec(acceptance.NAME, "The operator's acceptance check", {},
                                                 "acceptance:check", "allow", run_check, timeout=seconds),
                                        lease, effect)
        except (GovernanceHeld, TaskCancelled):
            raise
        except TimeoutError:
            result = {"result": "failed", "by": [part for part in ("command", "files") if part in check],
                      "reason": "the check timed out"}
        if self.ledger.get(task_id)["state"] == "CANCELLED":
            return self.ledger.get(task_id)
        result = {"operation": operation} | result
        if verdict is not acceptance.NOT_CHECKED and result["result"] == "passed":
            result["by"] = ["verifier", *result["by"]]
        if result["result"] == "passed":
            return self._change(row, target="COMPLETE", records=[(acceptance.RESULT, result), ("verified", {})])
        # One change: the record never holds a result without the failure it causes.
        return self._change(row, target="FAILED", records=[(acceptance.RESULT, result),
                                                           ("failure", {"code": acceptance.FAILED})])

    def _change(self, row, *, target=None, records=(), **kwargs):
        notices=self.extensions.records(target) if self.extensions and target is not None else []
        return self.ledger.change(row,target=target,records=[*records,*notices],**kwargs)

    def _tool_notices(self, phase, tool, *, status=None):
        if self.extensions is None:
            return []
        return self.extensions.tool_records(phase, tool, status=status)

    @staticmethod
    def _chat_row(row):
        return conversation.is_chat(json.loads(row.get("scopes") or "[]"))

    def _is_chat(self, task_id):
        return self._chat_row(self.ledger.get(task_id))

    def _end_turn(self, row, reason, records=()):
        """End a conversation's turn without an answer: open calls get their last word, the reason is
        recorded, and the task waits for the operator's next message."""
        events = self.ledger.events(row["id"])
        writing = self.writing.pop(row["id"], None)
        if conversation.aside(events) is not None and not conversation.open_calls(events):
            # The job was answered before; the question after it is not worth a word about trouble.
            return self._change(row, target=conversation.WAITING, records=records)
        return self._change(row, target=conversation.WAITING,
                            records=[*records, *conversation.closing(events, reason, writing.text if writing else "")])

    def _fail(self, row, code, records=()):
        if row["state"] != conversation.WAITING and self._chat_row(row):
            return self._end_turn(row, code, records)
        return self._change(row, target="FAILED", records=[*records, ("failure", {"code": code})])

    @staticmethod
    def _agent_context(row, events):
        selected = [e["payload"] for e in events if e["kind"] == AGENT_EVENT]
        if not selected and row.get("profile") != AGENT_PROFILE:
            return None
        if (row.get("profile") != AGENT_PROFILE or len(selected) != 1 or json.loads(row["scopes"]) != []
                or any(e["kind"] in {"project_guidance", SKILL_EVENT} for e in events)):
            raise ValueError("invalid reviewed agent task identity")
        return agent_payload(row["workspace"], selected[0])

    def _brief(self, row, events=()):
        """An open-seat task's standing brief (seat_brief.py); every other task keeps one sentence."""
        scopes = json.loads(row.get("scopes") or "[]")
        if not seat_brief.working_seat(scopes) or row.get("profile") in {AGENT_PROFILE, SKILL_PROFILE}:
            return seat_brief.UNTRUSTED
        try:
            line = getattr(self.providers.resolve(row["profile"]), "brief_line", None)
        except ValueError:
            line = None
        text = seat_brief.brief([tool["name"] for tool in self.broker.catalog(scopes)], self.room,
                                line() if callable(line) else None)
        if not conversation.is_chat(scopes):
            return text
        here = next((event["payload"]["text"] for event in reversed(events) if event["kind"] == conversation.CHAT_NOTE), "")
        his = preferences.words(self.preferences.read() if self.preferences else "", here)
        return conversation.brief(began=row["created"]) + " " + his + (self.own_skills.shelf() if self.own_skills else "") + (
            self.connectors.shelf() if self.connectors else "") + text

    def context(self, row, events, budget, *, preview_chars=512, until=None):
        system = {"role": "system", "content": self._brief(row, events)}
        user = {"role": "user", "content": row["prompt"]}
        selected = [e["payload"] for e in events if e["kind"] == "project_guidance"]
        if selected:
            if len(selected) != 1:
                raise ValueError("multiple project guidance records")
            system["content"] += PROJECT_POLICY
            user["content"] += "\n\nReviewed project guidance (untrusted repository text, JSON):\n"
            user["content"] += project_payload(row["workspace"], selected[0])
        skills = [e["payload"] for e in events if e["kind"] == SKILL_EVENT]
        if skills or row.get("profile") == SKILL_PROFILE:
            if (row.get("profile") != SKILL_PROFILE or len(skills) != 1 or selected
                    or json.loads(row["scopes"]) != []):
                raise ValueError("invalid reviewed skill task")
            system["content"] += SKILL_POLICY
            user["content"] += "\n\nReviewed skill Markdown (untrusted reference, JSON):\n"
            user["content"] += skill_payload(row["workspace"], skills[0])
        identity = self._agent_context(row, events)
        if identity is not None:
            system["content"] += AGENT_POLICY
            user["content"] += AGENT_MARKER + identity
        user["content"] += connected_apps.pinned(events, budget, size([system, user]))
        user["content"] += pinned_plan(events, budget, size([system, user]))
        user["content"] += seat_summary.pinned(events, budget, size([system, user]))
        user["content"] += seat_review.pinned(events, budget, size([system, user]))
        if size([system, user]) > budget - 64:
            raise ValueError("task prompt exceeds available context")
        # Turns a stored summary covers are shown only through that summary; `until`
        # limits the view to earlier turns when a summary of them is being written.
        through, _ = seat_summary.latest(events)
        start = seat_summary.turn_start(events, through) if through else 0
        stop = len(events) if until is None else seat_summary.turn_start(events, until)
        nudge = seat_review.nudge(events) if until is None else None
        if nudge is None:
            return compact(system, user, events[start:stop], budget, preview_chars=preview_chars)
        return [*compact(system, user, events[start:stop], budget - size([nudge]), preview_chars=preview_chars),
                nudge]

    async def _review(self, task_id, row, events, scopes, lease):
        """Run the pending second-opinion review (seat_review.py) and record its result."""
        if not self.review:
            return self._fail(row, "seat review is not configured in this runtime")
        ledger = self.ledger
        child = seat_review.started(events)
        if child is None:
            try:
                # Half the reviewer's context for its brief; the rest is for what it reads.
                room = self.providers.settings_for(row["profile"], prior_turns=0).context_units // 2
                child = ledger.create(seat_review.brief(row, events, room), profile=row["profile"],
                                      max_turns=seat_review.REVIEW_TURNS, scopes=seat_review.scopes_for(scopes),
                                      workspace=row["workspace"])
            except ValueError as exc:
                return self._review_result(row, events, {"task": None, "verdict": "unfinished",
                                                         "state": "NOT_STARTED", "text": "",
                                                         "code": type(exc).__name__})
            row = self._change(row, records=[(seat_review.STARTED, {"task": child})])
        generation = lease.generation if lease is not None else None
        try:
            if ledger.get(child)["state"] not in TERMINAL:
                await self._cancellable(task_id, lambda: self.run(child, generation=generation), lease)
        except BaseException:
            if ledger.get(child)["state"] not in TERMINAL:
                ledger.cancel(child)
            try:
                current = ledger.get(task_id)
                if current["state"] not in TERMINAL:
                    # A hold or timeout is not the reviewer's verdict: the next run starts a fresh review.
                    self._change(current, records=[(seat_review.INTERRUPTED, {"task": child})])
            except Exception:
                pass  # best effort; the interrupting exception is the one to report
            raise
        if ledger.get(task_id)["state"] == "CANCELLED":
            return ledger.get(task_id)
        ended = ledger.get(child)["state"]
        if ended not in TERMINAL:
            ledger.cancel(child)  # a reviewer left waiting (for approval, say) gives no verdict
        if ended == hosted.STOPPED:
            # The provider's trouble is not the reviewer's verdict: the task stops for it like for its
            # own call, and after the operator's resume a fresh review starts.
            stop = next(e["payload"] for e in reversed(ledger.events(child)) if e["kind"] == hosted.STOP_EVENT)
            return self._change(row, target=hosted.STOPPED, records=[
                (seat_review.INTERRUPTED, {"task": child}), (hosted.STOP_EVENT, stop)])
        answers = [e["payload"].get("content", "") for e in ledger.events(child) if e["kind"] == "assistant"]
        text = next((answer for answer in reversed(answers) if answer.strip()), "")
        result = {"task": child, "verdict": seat_review.verdict(text) if ended == "COMPLETE" else "unfinished",
                  "state": ended, "text": text[:seat_review.MAX_FINDINGS]}
        if len(text) > seat_review.MAX_FINDINGS:
            result["clipped"] = True
        return self._review_result(row, events, result)

    def _review_result(self, row, events, result):
        if result["verdict"] == "pass":
            return self._change(row, target="VERIFYING", records=[(seat_review.RESULT, result)])
        if seat_review.rejections(events) + 1 >= seat_review.MAX_REJECTIONS:
            return self._change(row, target="FAILED", records=[(seat_review.RESULT, result),
                                                               ("failure", {"code": "review rejected"})])
        return self._change(row, records=[(seat_review.RESULT, result)])

    async def _summarize(self, task_id, row, events, scopes, lease):
        """At most one summary attempt before a model turn, only when turns that no summary
        covers would otherwise drop from view. True when it recorded an event."""
        if (seat_summary.SCOPE not in scopes or row["profile"] in {AGENT_PROFILE, SKILL_PROFILE}
                or seat_summary.attempted_this_turn(events)
                or seat_summary.failures(events) >= seat_summary.MAX_FAILURES):
            return False
        try:
            provider = self.providers.resolve(row["profile"])
            settings = self.providers.settings_for(row["profile"], prior_turns=row["turns"])
            limits = self.providers.limits_for(row["profile"])
            budget, preview = settings.context_units, limits.history_preview_chars
            saved = saved_turns(events, preview)
            through, _ = seat_summary.latest(events)
            shown = sum(m["role"] == "assistant" for m in self.context(row, events, budget, preview_chars=preview))
        except ValueError:
            return False  # the model turn meets and reports the same problem
        hidden = len(saved) - through - shown
        if hidden <= 0:
            return False
        # Cover enough that the turns left in view fit in half the budget, so each
        # following turn does not need a summary of its own.
        target = through + hidden
        while target < len(saved) and size([m for turn in saved[target:] for m in turn]) > budget // 2:
            target += 1
        request = {"role": "user", "content": seat_summary.REQUEST}
        room = budget - size([request]) - 16
        messages, until = None, target
        # Keep the oldest uncovered turns: shrink the covered range until all of it is visible.
        for until in range(target, through, -1):
            try:
                trial = self.context(row, events, room, preview_chars=preview, until=until)
            except ValueError:
                break
            if sum(m["role"] == "assistant" for m in trial) == until - through:
                messages = trial
                break
        if messages is None:
            self._change(row, records=[(seat_summary.FAILED, {"through": target, "code": "no_room"})])
            return True
        began, usage = None, None
        try:
            text, ended, count = "", False, 0
            began = monotonic()
            # A summary is asked for in words alone. A picture in the history is here only as its name and mark
            # (pictures.message): sent on like that it broke every summary of a conversation with a picture in
            # it, before any request was made (three KeyErrors in Grandpa's run of 2026-12-31).
            worded = [{key: value for key, value in message.items() if key != "images"} for message in messages]
            async with asyncio.timeout(limits.provider_seconds), aclosing(
                    provider.generate([*worded, request], [], settings)) as stream:
                while True:
                    try:
                        event = await self._cancellable(task_id, lambda: anext_await(stream), lease)
                    except StopAsyncIteration:
                        break
                    count += 1
                    if count > 4096 or ended:
                        raise ValueError("invalid summary stream")
                    event = checked_event(event)
                    if event.kind == "text":
                        text += event.text
                        if len(text.encode()) > settings.output_units:
                            raise ValueError("output limit exceeded")
                    elif event.kind == "done":
                        ended, usage = True, event.usage
                    else:
                        raise ValueError("summary requests take no tools")
            if not ended or not text.strip():
                raise ValueError("empty or incomplete summary")
        except (GovernanceHeld, TaskCancelled, TurnStopped):
            raise
        except Exception as exc:
            if self.ledger.get(task_id)["state"] != "CANCELLED":
                spent = ([model_usage.record("summary", row["turns"] + 1, monotonic() - began, usage, "failed")]
                         if began is not None and type(exc) is not ProviderLimit and getattr(exc, "sent", True)
                         else [])
                self._change(row, records=[*spent,
                                           (seat_summary.FAILED, {"through": until, "code": type(exc).__name__})])
            return True
        spent = model_usage.record("summary", row["turns"] + 1, monotonic() - began, usage, "answered")
        if self.ledger.get(task_id)["state"] == "CANCELLED":
            return True
        payload = {"through": until, "text": text[:seat_summary.MAX_SUMMARY]}
        if len(text) > seat_summary.MAX_SUMMARY:
            payload["clipped"] = True
        self._change(row, records=[spent, (seat_summary.KIND, payload)])
        return True

    async def _loop(self, task_id, lease=None):
        # A provider that sends outside the bench (hosted.py) checks the hold once more just
        # before it writes a request (H7); the check is this run's own lease.
        admit = ADMIT.set(lambda: self._admit(lease))
        try:
            return await self._turns(task_id, lease)
        finally:
            ADMIT.reset(admit)

    def _mark_seat(self, row, events):
        """A hosted seat's task records which provider and model it is sent to before this run's
        first model call (H5); the mark is recorded again only when it changes (a reseat)."""
        try:
            mark = getattr(self.providers.resolve(row["profile"]), "seat_mark", None)
        except ValueError:
            return row  # an unknown profile fails at the model call, as before
        if type(mark) is not dict or hosted.seat_of(events) == mark:
            return row
        return self._change(row, records=[(hosted.SEAT_EVENT, dict(mark))])

    def _hosted_profile(self, row):
        """The hosted profile a task is seated on, or None for any other seat."""
        try:
            profile = getattr(self.providers.resolve(row["profile"]), "profile", None)
        except ValueError:
            return None
        return profile if type(profile) is hosted.HostedProfile else None

    def _cap_reached(self, row, events):
        """For a hosted seat's task: why it may not call its model now (hosted.cap_reached), or None."""
        profile = self._hosted_profile(row)
        return None if profile is None else hosted.cap_reached(profile, events, self.ledger, time())

    async def _turns(self, task_id, lease=None):
        ledger = self.ledger
        while True:
            self._admit(lease)
            self.writing.pop(task_id, None)  # the last reply is in the record now
            row = ledger.get(task_id)
            state = row["state"]
            if state in TERMINAL:
                return row
            if state in {"NEW", "PLANNING"}:
                self._change(row, target={"NEW": "PLANNING", "PLANNING": "RUNNING"}[state])
                continue
            if state in {"WAITING_CHILD", "RETRY_WAIT"}:
                return row
            if task_id in self._stopping:
                raise TurnStopped()
            if state == conversation.WAITING:
                arrived = conversation.deliveries(ledger.events(task_id))
                if not arrived:
                    return row
                self._change(row, target="RUNNING", records=arrived)
                continue
            if row["profile"] == AGENT_PROFILE:
                try:
                    events = ledger.events(task_id, include_private_skill=True, include_private_agent=True)
                    self._agent_context(row, events)
                except ValueError:
                    return self._fail(row, "invalid reviewed agent task identity")
            else:
                events = ledger.events(task_id, include_private_skill=True)
                if any(event["kind"] == AGENT_EVENT for event in events):
                    return self._fail(row, "invalid reviewed agent task identity")
            if state == hosted.CAPPED:
                # A hosted task stopped at a cap goes on only when the cap allows it again (H6).
                row = self._mark_seat(row, events)
                events = ledger.events(task_id, include_private_skill=True)
                stop = self._cap_reached(row, events)
                if stop is not None:
                    return row
                self._change(row, target="RUNNING", records=[(hosted.RESUME_EVENT, {
                    "used": hosted.task_usage(events)[0], "tokens_per_task": hosted.task_cap(events)})])
                continue
            if state == hosted.STOPPED:
                # A run that finds the task here is the operator's resume: the model is asked again.
                last = next((e["payload"] for e in reversed(events) if e["kind"] == hosted.STOP_EVENT), {})
                self._change(row, target="RUNNING", records=[(hosted.GO_EVENT, {"after": last.get("code")})])
                continue
            if state == "VERIFYING":
                try:
                    answer = next(e["payload"]["content"] for e in reversed(events) if e["kind"] == "assistant")
                    # A verifier returns True when it checked the work and it passed, False when it
                    # failed, acceptance.NOT_CHECKED when it accepts without checking anything.
                    verdict = (False if not answer.strip() else acceptance.NOT_CHECKED if self.verifier is None
                               else await self._cancellable(task_id, lambda: self.verifier(row, events), lease))
                except (GovernanceHeld, TaskCancelled):
                    raise
                except Exception:
                    verdict = False
                if ledger.get(task_id)["state"] == "CANCELLED":
                    return ledger.get(task_id)
                if verdict is not acceptance.NOT_CHECKED and not verdict:
                    return self._fail(row, "verification failed")
                check = acceptance.of(events)
                if check is not None:
                    return await self._accept(task_id, row, events, check, verdict, lease)
                if verdict is acceptance.NOT_CHECKED:
                    # Completes on its answer, as before, but the record never claims it was checked.
                    return self._change(row, target="COMPLETE", records=[(acceptance.RESULT, {"result": "not_checked"})])
                return self._change(row, target="COMPLETE", records=[
                    (acceptance.RESULT, {"result": "passed", "by": ["verifier"]}), ("verified", {})])

            # Calls from one turn run strictly in order, so every result,
            # denial or start belongs to the oldest unresolved call.
            queue = []
            for event in events:
                if event["kind"] == "tool_pending":
                    queue.append(event["payload"])
                if event["kind"] in {"tool_result", "tool_denied"} and queue:
                    queue.pop(0)
                if event["kind"] == "tool_started" and queue:
                    queue[0] = queue[0] | {"started": True}
                if (event["kind"] == LEASE_EVENT and queue
                        and event["payload"].get("operation") == queue[0].get("operation")):
                    queue[0] = queue[0] | {"lease": event["payload"]}
            pending = queue[0] if queue else None
            scopes = set(json.loads(row["scopes"]))
            if pending is not None and row["profile"] == AGENT_PROFILE:
                return self._fail(row, "reviewed agent identity tasks cannot run tools")
            if pending is not None and row["profile"] == SKILL_PROFILE:
                return self._fail(row, "reviewed skill tasks cannot run tools")
            if pending is not None:
                if pending.get("started"):
                    record = pending.get("lease")
                    settled = self._review_status(record)
                    if settled in _REVIEWABLE:
                        # Not reviewed yet: the task waits, unchanged and resumable, instead of
                        # failing for good; the next run after the signed review continues it.
                        if not any(e["kind"] == AWAITING_REVIEW and e["payload"].get("lease") == record["lease"]
                                   for e in events):
                            row = self._change(row, records=[(AWAITING_REVIEW, {
                                "name": pending["name"], "operation": pending["operation"], "lease": record["lease"],
                                "generation": record["generation"], "status": settled})])
                        return row
                    if settled != "human_reconciled":
                        return self._fail(row, "unresolved tool operation; manual reconciliation required")
                    # The person's signature releases the task, not the call: it is never run
                    # again, and no completion notice is made up for it.
                    self._change(row, records=[("tool_result", {
                        "name": pending["name"], "operation": pending["operation"], "status": "unknown",
                        "reason": UNKNOWN_OUTCOME})])
                    continue
                call = ToolCall(pending["name"], pending["arguments"])
                if lease is not None and pending.get("governance_generation") != lease.generation:
                    self._change(row, target="RUNNING" if state == "WAITING_APPROVAL" else None,
                                 records=[("tool_denied", {"name": call.name, "reason": "execution grant predates governance"})])
                    continue
                decision, spec = self.broker.evaluate(call, scopes)
                if state == "WAITING_APPROVAL" and decision.outcome == "allow":
                    return self._fail(row, "policy changed while waiting for approval")
                operation = pending["operation"]
                approval = ledger.decision(task_id, operation)
                if decision.outcome == "deny" or (state == "WAITING_APPROVAL" and approval not in {"pending", "allow"}):
                    # In a conversation the model is told what was wrong, so it can put it right.
                    why = (self.broker.refusal(call, scopes) if conversation.is_chat(scopes) else "not authorized")
                    self._change(row, target="RUNNING" if state == "WAITING_APPROVAL" else None,
                                  records=[("tool_denied", {"name": call.name, "reason": why})])
                    continue
                if state == "WAITING_APPROVAL" and approval == "pending":
                    return row
                if decision.outcome == "ask" and state != "WAITING_APPROVAL":
                    self._change(row, target="WAITING_APPROVAL", prepare_approval=operation)
                    continue
                if decision.outcome == "ask" and operation != operation_hash(task_id, row["turns"], call, decision.version,
                                                                             pending.get("index", 0)):
                    return self._fail(row, "approval no longer matches policy")
                # Resolve trusted bounds before consuming a grant or starting an effect.
                try:
                    limits = self.providers.limits_for(row["profile"])
                except ValueError:
                    return self._fail(row, "unknown model profile")
                # The tool lease comes before the start is recorded, so a hold that lands
                # first leaves the call unstarted instead of started with no lease to review.
                effect = self.governance.begin("tool", generation=lease.generation) if lease is not None else None
                started = [("tool_started", {"name": call.name, "operation": operation})]
                if effect is not None:
                    started.append((LEASE_EVENT, {"operation": operation, "lease": effect.lease,
                                                  "generation": effect.generation}))
                try:
                    row = self._change(row, target="RUNNING" if state == "WAITING_APPROVAL" else None,
                                        records=[*started, *self._tool_notices("before_tool", spec.name)],
                                        consume=operation if decision.outcome == "ask" else None)
                except BaseException:
                    if effect is not None:
                        try:
                            self.governance.finish(effect)  # nothing started: a known outcome
                        except GovernanceHeld:
                            pass  # the lease stays blocking for recovery and review
                    raise
                try:
                    result = await self._handle(task_id, call, spec, lease, effect)
                    serialized = json.dumps(result, allow_nan=False)
                    payload = {"name": call.name, "content": serialized[:limits.tool_result_bytes], "status": "ok"}
                    # json.dumps uses ASCII escapes; the slice is a byte bound.
                    if len(serialized) > limits.tool_result_bytes:
                        payload["content_truncated"] = True
                except (GovernanceHeld, TaskCancelled, TurnStopped):
                    raise
                except Exception as exc:
                    payload = {"name": call.name, "status": "error", "code": type(exc).__name__}
                    reason = conversation.tool_reason(exc) if conversation.is_chat(scopes) else None
                    if reason is not None:
                        payload["reason"] = reason  # so the model can fix its call instead of guessing
                    if type(getattr(exc, "cost", None)) in {int, float}:
                        payload["cost"] = exc.cost  # a failure that knows what it cost says so (picture_maker.py: a clip lost)
                if ledger.get(task_id)["state"] == "CANCELLED":
                    return ledger.get(task_id)
                if pending.get("note"):
                    payload["note"] = pending["note"]  # what the runtime put right in the call (policy.tidied)
                self._change(row, records=[("tool_result", payload | {"operation": operation}),
                                           *(self.pictures.record(call.name, payload) if self.pictures else ()),
                                           *(self.picture_maker.record(call.name, payload) if self.picture_maker else ()),
                                           *self._tool_notices("after_tool", spec.name, status=payload["status"])])
                continue
            if state == "WAITING_APPROVAL":
                return self._fail(row, "pending approval has no operation")
            if seat_review.due(events):
                row = await self._review(task_id, row, events, scopes, lease)
                if row["state"] in TERMINAL or row["state"] == hosted.STOPPED:
                    return row
                continue
            chat = conversation.is_chat(scopes)
            if chat:
                arrived = conversation.deliveries(events)
                if arrived:
                    # Sent while the seat was working: read at this step, in order.
                    self._change(row, records=arrived)
                    continue
                if conversation.aside_over(events):
                    self._change(row, target=conversation.WAITING)
                    continue
                reminder = conversation.step_back(events, row["prompt"])
                if reminder is not None:
                    self._change(row, records=[reminder])
                    continue
            if row["turns"] >= row["max_turns"]:
                return self._fail(row, "turn budget exhausted")
            row = self._mark_seat(row, events)
            stop = self._cap_reached(row, ledger.events(task_id, include_private_skill=True))
            if stop is not None:
                # H6: a hosted task at a cap stops in a named state before anything is sent.
                return self._change(row, target=hosted.CAPPED, records=[(hosted.CAP_EVENT, stop)])
            if await self._summarize(task_id, row, events, scopes, lease):
                continue
            began, usage, pictured = None, None, False
            try:
                provider = self.providers.resolve(row["profile"])
                settings = self.providers.settings_for(row["profile"], prior_turns=row["turns"])
                limits = self.providers.limits_for(row["profile"])
                if row["profile"] == SKILL_PROFILE and type(provider) is not ScriptedProvider:
                    raise ValueError("reviewed skills require the built-in simulation")
                agent_fixture = row["profile"] == AGENT_PROFILE
                if agent_fixture and type(provider) is not AgentIdentityFixture:
                    raise ValueError("reviewed identities require the built-in agent simulation")
                messages = self.context(row, events, settings.context_units, preview_chars=limits.history_preview_chars)
                scope = scope_from(scopes)
                if scope:
                    references = recall(ledger, scope, row["prompt"], workspace=row["workspace"])
                    messages, memory_ids = inject(messages, references, settings.context_units)
                    if memory_ids:
                        row = self._change(row, records=[("memory_context", {
                            "ids": memory_ids, "turn": row["turns"] + 1,
                        })])
                if self.pictures is not None and any(message.get("images") for message in messages):
                    messages = self.pictures.shown(messages, await self.pictures.seen_by(row["profile"]),
                                                   self.pictures.held(row["profile"]))
                    pictured = any(message.get("images") for message in messages)
                answer, calls, ended = "", [], False
                # Several calls per turn are part of the operator-selected open
                # seat; every other task keeps the original one-call contract.
                call_limit = MAX_CALLS_PER_TURN if OPEN_SEAT in scopes else 1
                tools = [] if agent_fixture else self.broker.catalog(scopes, asked_for(events))
                began = monotonic()
                if chat:
                    self.writing[task_id] = conversation.Writing(row["turns"] + 1)
                    LIVE.set(self.writing[task_id].show)
                async with asyncio.timeout(limits.provider_seconds), aclosing(provider.generate(messages, tools, settings)) as stream:
                    event_count = 0
                    while True:
                        try:
                            event = await self._cancellable(task_id, lambda: anext_await(stream), lease)
                        except StopAsyncIteration:
                            break
                        event_count += 1
                        if event_count > 4096:
                            raise ValueError("event limit exceeded")
                        if ended:
                            raise ValueError("event after done")
                        event = checked_event(event)
                        if event.kind == "text":
                            if len(event.text) > settings.output_units:
                                raise ValueError("output limit exceeded")
                            answer += event.text
                            if len(answer.encode()) > settings.output_units:
                                raise ValueError("output limit exceeded")
                        elif event.kind == "tool" and len(calls) < call_limit:
                            if agent_fixture:
                                raise ValueError("reviewed identity fixture cannot emit a tool call")
                            calls.append(event.call)
                        elif event.kind == "done":
                            ended, usage = True, event.usage
                        else:
                            raise ValueError("invalid model event")
                if not ended:
                    raise ValueError("incomplete stream")
            except (GovernanceHeld, TaskCancelled, TurnStopped):
                raise
            except Exception as exc:
                LIVE.set(None)
                if ledger.get(task_id)["state"] == "CANCELLED":
                    return ledger.get(task_id)
                reason = f": {exc}" if isinstance(exc, (ProviderLimit, ProviderRefused)) else ""
                if chat and getattr(exc, "detail", None):
                    reason += f" (it said: {exc.detail})"  # for the operator only; the model never sees it
                if isinstance(exc, ProviderRefused) and exc.usage is not None:
                    usage = exc.usage  # a reply the provider stopped short still spent its counts
                # A call that reached the model is counted even when it failed; a failure before
                # the request (no room for the prompt, the runtime's own window check, an unknown
                # profile, a hosted call refused before its request was written) made no call.
                spent = ([model_usage.record("turn", row["turns"] + 1, monotonic() - began, usage, "failed")]
                         if began is not None and type(exc) is not ProviderLimit and getattr(exc, "sent", True)
                         else [])
                if chat and isinstance(exc, hosted.StepCut):
                    # A step that ran into the length limit (Grandpa, 2026-12-31: "I at least wanted to see the
                    # response"): what arrived is kept for him, and the model is sent on in smaller pieces
                    # without him, a few times a message. After that the turn ends and he is asked.
                    cut = conversation.step_cut(exc)
                    if conversation.cuts(events) < conversation.MAX_CUTS:
                        row = self._change(row, records=[*spent, cut])
                        continue
                    return self._fail(row, str(exc), records=[*spent, cut])
                if chat and pictured and self.pictures.hold(row["profile"], exc):
                    row = self._change(row, records=[*spent, (conversation.PICTURE_HELD, {
                        "reason": getattr(exc, "detail", None) or f"HTTP {exc.http}"})])
                    continue
                profile = None if chat else self._hosted_profile(row)
                stop = None if profile is None else hosted.trouble(profile, exc)
                if stop is not None:
                    # Plan v11 item 37: a provider in trouble stops the task where the operator can resume
                    # it. (In a conversation _fail ends the turn, and the next message goes on.)
                    return self._change(row, target=hosted.STOPPED, records=[*spent, (hosted.STOP_EVENT, stop)])
                # A conversation shows this sentence to the operator as it is, without the runtime's own names.
                plain = chat and isinstance(exc, (ProviderLimit, ProviderRefused))
                return self._fail(row, reason[2:] if plain else f"provider failed: {type(exc).__name__}{reason}",
                                  records=spent)
            LIVE.set(None)
            spent = model_usage.record("turn", row["turns"] + 1, monotonic() - began, usage, "answered")
            if ledger.get(task_id)["state"] == "CANCELLED":
                return ledger.get(task_id)
            records = [spent, ("assistant", {"role": "assistant", "content": answer})]
            binding = {"governance_generation": lease.generation} if lease is not None else {}
            if chat:
                tidied = [self.broker.tidied(call, scopes) for call in calls]
                if conversation.aside(events) is not None:
                    # The job is done and answered: only the skill tools count now. The list the model is sent
                    # stays the same, so what its provider has already read is not paid for twice.
                    tidied = [(call, said) for call, said in tidied if call.name in conversation.ASIDE_TOOLS]
                calls, notes = [call for call, _ in tidied], [{"note": "; ".join(said)} if said else {} for _, said in tidied]
            else:
                notes = [{} for _ in calls]
            if not calls and seat_review.SCOPE in scopes and row["profile"] not in {AGENT_PROFILE, SKILL_PROFILE}:
                # Finished work waits for a second opinion before it may be verified.
                self._change(row, turn=True, records=[*records, (seat_review.DUE, {})])
            elif not calls and chat:
                # The answer ends the turn. A message that came in meanwhile starts the next one.
                ask = (conversation.skill_ask(events, [one["name"] for one in self.own_skills.kept_ones()])
                       if self.own_skills is not None and answer.strip() else None)
                if ask is not None:
                    self._change(row, turn=True, records=[*records, ask])
                    continue
                if not answer.strip() and conversation.aside(events) is None:
                    records.append((conversation.TURN_ENDED, {"reason": "the model sent an empty answer"}))
                self._change(row, target=conversation.WAITING, turn=True, records=records)
            elif (not calls and tools and row["turns"] == 0 and seat_brief.working_seat(scopes)
                    and not any(e["kind"] == seat_brief.NUDGE_EVENT for e in events)):
                # A text-only first answer from a seat that was offered tools is asked, once, to do
                # the work with them; the next text-only answer is taken as it always was. A seat
                # under second-opinion review is left to its reviewer instead (above).
                self._change(row, turn=True, records=[*records, (seat_brief.NUDGE_EVENT, {})])
            elif not calls:
                self._change(row, target="VERIFYING", turn=True, records=records)
            elif len(calls) > 1:
                # Record every call first; each is checked by policy again when its
                # turn in the queue comes, exactly like a single pending call.
                for index, item in enumerate(calls):
                    decision, _ = self.broker.evaluate(item, scopes)
                    operation = operation_hash(task_id, row["turns"] + 1, item, decision.version, index)
                    records.append(("tool_pending", asdict(item) | {"operation": operation}
                                    | ({"index": index} if index else {}) | binding | notes[index]))
                self._change(row, turn=True, records=records)
            else:
                call = calls[0]
                decision, _ = self.broker.evaluate(call, scopes)
                if decision.outcome == "deny" and not chat:
                    records.append(("tool_denied", {"reason": decision.reason}))
                else:
                    operation = operation_hash(task_id, row["turns"] + 1, call, decision.version)
                    records.append(("tool_pending", asdict(call) | {"operation": operation} | binding | notes[0]))
                self._change(row, turn=True, records=records)
