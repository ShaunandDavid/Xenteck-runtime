"""A one-shot local continuation for the fixed two-turn PTY fixture."""
import asyncio
from contextlib import contextmanager, suppress
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
from time import time_ns
from uuid import uuid4

from .execution_receipt import _read
from .local_paths import _path, _root, _stamp
from .move_transition import _rename_no_replace
from .sandbox import SandboxUnavailable

WINDOW = 26
_TICKET = "waiting.json"
_REPLY = "continue.json"
_HEX = re.compile(r"[a-f0-9]{64}")


@contextmanager
def _private(path):
    with _root(path) as fd:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("select a real private operator-owned handoff directory")
        yield fd, _stamp(info)


def _publish(fd, name, entry):
    temp = "." + uuid4().hex
    data = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_EXCL | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=fd), "wb") as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            _rename_no_replace(fd, temp, fd, name)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(temp, dir_fd=fd)
    os.fsync(fd)


def _pin(path, identity, ticket):
    return sha256(json.dumps(["fixture-pty-handoff/v1", str(path), identity, ticket],
                             sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _ticket(fd):
    value = _read(None, _TICKET, dir_fd=fd)
    if (set(value) != {"nonce", "until"} or not isinstance(value["nonce"], str)
            or not _HEX.fullmatch(value["nonce"]) or type(value["until"]) is not int):
        raise ValueError("invalid fixture continuation")
    return value


def submit(directory, expected, *, clock=time_ns):
    if not isinstance(expected, str) or not _HEX.fullmatch(expected):
        raise ValueError("select the exact fixture continuation pin")
    root = _path(directory)
    with _private(root) as (fd, identity):
        ticket = _ticket(fd)
        now = clock()
        if (not 0 < ticket["until"] - now <= WINDOW * 10**9
                or not compare_digest(_pin(root, identity, ticket), expected)):
            raise ValueError("fixture continuation window or pin does not match")
        with _private(root) as (_, current):
            if identity != current or _ticket(fd) != ticket:
                raise ValueError("fixture handoff changed")
        _publish(fd, _REPLY, {"continue": expected})
    return {"submitted": True, "outcome_confirmed": False, "operator_shell_enabled": False}


class Continuation:
    """The original owner keeps the PTY open; the other client gets no handle."""

    def __init__(self, directory):
        self.path = _path(directory)
        with _private(self.path.parent) as (parent, _):
            os.mkdir(self.path.name, 0o700, dir_fd=parent)
            with _private(self.path) as (_, self.identity):
                pass
        self.used = False

    async def wait(self, announce, *, clock=time_ns):
        if self.used:
            raise ValueError("fixture continuation can be published only once")
        self.used = True
        deadline = asyncio.get_running_loop().time() + WINDOW
        with _private(self.path) as (fd, identity):
            if identity != self.identity:
                raise ValueError("fixture handoff directory changed")
            ticket = {"nonce": uuid4().hex + uuid4().hex, "until": clock() + WINDOW * 10**9}
            pin = _pin(self.path, identity, ticket)
            _publish(fd, _TICKET, ticket)
            announce({"phase": "waiting_for_fixture_continuation", "continuation_sha256": pin,
                      "window_seconds": WINDOW})
            while asyncio.get_running_loop().time() < deadline and clock() < ticket["until"]:
                with _private(self.path) as (_, current):
                    if current != identity or _ticket(fd) != ticket:
                        raise ValueError("fixture handoff changed")
                with suppress(FileNotFoundError):
                    reply = _read(None, _REPLY, dir_fd=fd)
                    if reply != {"continue": pin}:
                        raise ValueError("invalid fixture continuation")
                    if clock() >= ticket["until"] or asyncio.get_running_loop().time() >= deadline:
                        break
                    return
                await asyncio.sleep(.10)
        raise SandboxUnavailable("fixed PTY continuation reached its deadline")
