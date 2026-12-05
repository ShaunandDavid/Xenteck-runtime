"""Private historical evidence of the fixed two-turn Bash PTY fixture."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .execution_receipt import _private_dir, _read
from .private_artifact import publish

_OBSERVATIONS = ("created", "running", "exited", "not_listed")
_TERMINAL = {"outcome": "state_preserved", "input_records": 2, "container_removed": True}
_EVENTS = ("begun", *_OBSERVATIONS, "verified")
_SCHEMA = "xenteck.pty-lifecycle.v1"


def _filename(index):
    return f"{index:02d}-{_EVENTS[index]}.json"


def _bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _hash(value):
    return sha256(_bytes(value)).hexdigest()


def _event(index, run, previous):
    result = {"schema": _SCHEMA, "run": run, "phase": _EVENTS[index], "previous": previous}
    if index == len(_EVENTS) - 1:
        result["result"] = _TERMINAL.copy()
    return result


class LifecycleEvidence:
    """Write only the next fixed entry, from the owner of the synthetic run."""

    def __init__(self, directory):
        self.directory = Path(directory).absolute()
        _private_dir(self.directory.parent)
        self.directory.mkdir(mode=0o700)
        self.run = uuid4().hex
        self.index = 0
        self.previous = None
        self._record("begun")

    def _record(self, expected):
        if self.index >= len(_EVENTS) or _EVENTS[self.index] != expected:
            raise ValueError("fixture evidence transition is out of sequence")
        _private_dir(self.directory)
        event = _event(self.index, self.run, self.previous)
        publish(self.directory / _filename(self.index), _bytes(event))
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        self.previous = _hash(event)
        self.index += 1

    def observed(self, state):
        if state not in _OBSERVATIONS:
            raise ValueError("unrecognized fixture observation")
        self._record(state)

    def finish(self, summary):
        if (_bytes(summary) != _bytes(_TERMINAL | {"separate_client_states": list(_OBSERVATIONS)})):
            raise ValueError("fixture evidence cannot record an unverified owner outcome")
        self._record("verified")


def read_evidence(directory):
    """Return a redacted historical prefix, not current daemon state or authority."""
    directory = Path(directory).absolute()
    _private_dir(directory)
    try:
        # Newest first: a writer appending concurrently can leave a shorter
        # valid prefix but cannot create a false gap in this read.
        records = [None] * len(_EVENTS)
        for index in reversed(range(len(_EVENTS))):
            try:
                records[index] = _read(directory, _filename(index))
            except FileNotFoundError:
                continue
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid private PTY lifecycle evidence") from exc
    if records[0] is None:
        raise ValueError("PTY lifecycle evidence has no start entry")
    run = records[0].get("run")
    if not isinstance(run, str) or not re.fullmatch(r"[0-9a-f]{32}", run):
        raise ValueError("invalid PTY lifecycle evidence identity")
    previous = None
    prefix = []
    gap = False
    for index, record in enumerate(records):
        if record is None:
            gap = True
            continue
        if gap or _bytes(record) != _bytes(_event(index, run, previous)):
            raise ValueError("PTY lifecycle evidence is inconsistent or crossed")
        previous = _hash(record)
        prefix.append(_EVENTS[index])
    complete = prefix[-1] == "verified"
    return {"state": "verified" if complete else "incomplete",
            "observations": [phase for phase in prefix if phase in _OBSERVATIONS],
            "outcome": _TERMINAL["outcome"] if complete else None,
            "historical_only": True}
