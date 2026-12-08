"""Private cooperative cancellation mailbox for the disposable test rehearsal.

No Docker credentials, PID signalling, command routing, or operator CLI mutation.
Only the owner awaiting its own active test task applies a cancellation request.
"""
import asyncio
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path

from xenteck.execution_receipt import _read, _write, read_receipt

_NAME = "fixture-cancel.json"


def _verify(directory, run_id, snapshot):
    receipt = read_receipt(directory)
    if receipt["run_id"] != run_id or receipt["snapshot"] != snapshot:
        raise ValueError("cancellation identity does not match the exact test session")
    return receipt


def _request(run_id, snapshot):
    return {"version": 1, "purpose": "cancel_generated_test_session", "run_id": run_id, "snapshot": snapshot}


@contextmanager
def _directory_lock(directory, flags):
    # Serialize publication and observation: private_artifact briefly uses a
    # second hardlink, which must not look like a tampered record to the reader.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, flags)
        yield fd
    finally:
        os.close(fd)


def _read_request(directory, run_id, snapshot):
    try:
        value = _read(directory, _NAME)
    except FileNotFoundError:
        return False
    if value != _request(run_id, snapshot):
        raise ValueError("invalid fixture cancellation request")
    return True


def request(directory, run_id, snapshot):
    """Request, but do not execute, a stop against the exact active fixture."""
    directory = Path(directory).absolute()
    with _directory_lock(directory, fcntl.LOCK_EX) as fd:
        if _verify(directory, run_id, snapshot)["state"] != "incomplete":
            return "finished"
        try:
            _write(directory, _NAME, _request(run_id, snapshot))
        except FileExistsError:
            if _read_request(directory, run_id, snapshot):
                return "already_requested"
            raise ValueError("cancellation request could not be observed") from None
        os.fsync(fd)
        return "requested"


async def supervise(task, directory, snapshot, *, poll_interval=0.05):
    """Apply at most one matching stop to this exact owned asyncio task."""
    directory = Path(directory).absolute()
    run_id = None
    while not task.done():
        try:
            current = read_receipt(directory)
        except FileNotFoundError:
            await asyncio.sleep(poll_interval)
            continue
        if run_id is None:
            run_id = current["run_id"]
        if current["run_id"] != run_id or current["snapshot"] != snapshot:
            raise ValueError("active cancellation mailbox session identity changed")
        try:
            with _directory_lock(directory, fcntl.LOCK_SH | fcntl.LOCK_NB):
                pending = current["state"] == "incomplete" and _read_request(directory, run_id, snapshot)
        except BlockingIOError:
            pending = False
        if pending:
            # Removing or resetting the request would permit replay. Keep the
            # marker, stop polling, and let only the owning task clean up.
            if not task.done() and not task.cancelling():
                task.cancel()
                return True
            return False
        await asyncio.sleep(poll_interval)
    return False
