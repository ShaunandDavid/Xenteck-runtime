"""One bounded local queue consumer; never changes task authority."""
import asyncio
import math
import signal
from contextlib import nullcontext

from .engine import awaiting_review
from .governance import GovernanceHeld, bind_ledger

from .ledger import WorkerBusy

_OUTCOME = {"COMPLETE": "DONE", "CANCELLED": "DONE", "FAILED": "FAILED",
            "WAITING_APPROVAL": "WAITING_OPERATOR", "WAITING_CHILD": "WAITING_OPERATOR",
            "RETRY_WAIT": "WAITING_OPERATOR", "CAP_REACHED": "WAITING_OPERATOR",
            "PROVIDER_STOPPED": "WAITING_OPERATOR", "WAITING_USER": "WAITING_OPERATOR"}


async def once(state, engine):
    gate = getattr(engine, "governance", None)
    try:
        if gate is not None or getattr(engine, "ledger", None) is not None:
            bind_ledger(state.ledger, gate)
        with (gate.admission() if gate is not None else nullcontext()) as generation:
            job = state.claim(math.ceil(engine.wall_seconds) + 30, workspace=engine.workspace,
                              profiles=engine.providers.profiles, git_enabled="git.inspect" in engine.broker.specs)
    except GovernanceHeld:
        return {"job": None, "outcome": "GOVERNANCE_HELD"}
    if not job:
        return {"job": None}
    if generation is not None:
        job = job | {"governance_generation": generation}
    return await run_claimed(state, engine, job)


async def run_claimed(state, engine, job):
    """Settle a job already claimed by a narrowly scoped caller."""
    try:
        if "governance_generation" in job:
            task = await engine.run(job["task_id"], generation=job["governance_generation"])
        else:
            task = await engine.run(job["task_id"])
    except GovernanceHeld:
        state.defer_busy(job["id"], job["lease"])
        return {"job": job["id"], "outcome": "GOVERNANCE_HELD"}
    except WorkerBusy:
        state.defer_busy(job["id"], job["lease"])
        return {"job": job["id"], "outcome": "DEFERRED_BUSY"}
    outcome = _OUTCOME.get(task["state"])
    if not outcome and awaiting_review(task, state.ledger.events(task["id"])) is not None:
        # A started call waits for its lease's signed review (ruling of 2026-12-16): the task is
        # unchanged and resumable; the claim leaves it alone until something else changes it.
        outcome = "WAITING_OPERATOR"
    if not outcome:
        # Leave the lease intact for investigation/recovery, not an unsafe reread loop.
        raise ValueError("unexpected task state after queue execution")
    state.finish(job["id"], job["lease"], outcome)
    return {"job": job["id"], "outcome": outcome}


async def serve(state, engine, *, interval, emit):
    if not 0.2 <= interval <= 60:
        raise ValueError("worker poll interval must be between 0.2 and 60 seconds")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        emit({"worker": "ready", "poll_seconds": interval})
        while not stop.is_set():
            event = await once(state, engine)
            if event["job"] is not None:
                emit(event)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                pass
        emit({"worker": "stopped"})
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(sig)
