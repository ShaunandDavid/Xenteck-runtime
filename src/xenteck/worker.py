"""One bounded local queue consumer; never changes task authority."""
import asyncio
import math
import signal

from .ledger import WorkerBusy

_OUTCOME = {"COMPLETE": "DONE", "CANCELLED": "DONE", "FAILED": "FAILED",
            "WAITING_APPROVAL": "WAITING_OPERATOR", "WAITING_CHILD": "WAITING_OPERATOR",
            "RETRY_WAIT": "WAITING_OPERATOR"}


async def once(state, engine):
    job = state.claim(math.ceil(engine.wall_seconds) + 30, workspace=engine.workspace,
                      profiles=engine.providers.profiles, git_enabled="git.inspect" in engine.broker.specs)
    if not job:
        return {"job": None}
    return await run_claimed(state, engine, job)


async def run_claimed(state, engine, job):
    """Settle a job already claimed by a narrowly scoped caller."""
    try:
        task = await engine.run(job["task_id"])
    except WorkerBusy:
        state.defer_busy(job["id"], job["lease"])
        return {"job": job["id"], "outcome": "DEFERRED_BUSY"}
    outcome = _OUTCOME.get(task["state"])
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
