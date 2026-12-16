"""Private local operator channel for signed hold control and notification reads."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from .governance import ControlCommand, GovernanceHeld, load_governance

# A signed command that meets a busy store is refused before anything is written, so the same
# signed bytes are tried again for this long. Its one-use id and 120 s expiry still apply.
SUBMIT_RETRY_SECONDS = 5.0
# Room for one signed review naming REVIEW_LIMIT leases (about 6.6 KB), with margin.
ENVELOPE_LIMIT = 8192


def _busy(exc):
    cause = exc.__cause__
    return isinstance(cause, sqlite3.OperationalError) and any(
        word in str(cause).lower() for word in ("locked", "busy"))


def _patiently(step, *, seconds=SUBMIT_RETRY_SECONDS, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + seconds
    while True:
        try:
            return step()
        except GovernanceHeld as exc:
            if not _busy(exc) or clock() >= deadline:
                raise
            sleep(0.1)


def submit(gate, command, signature, **options):
    """Submit one signed command, retrying only while the store is busy. Any other refusal
    (bad signature, stale generation, replay, expiry, no matching lease) is final at once."""
    return _patiently(lambda: gate.submit(command, signature), **options)


def recover_at_start(gate, **options):
    """Auto-recover once at governed startup (Grandpa's ruling of 2026-12-16).

    Exactly recover(): only leases whose recorded owner is provably absent become
    unverified; nothing is released or cleared and the generation does not change. A
    store that predates owner identity is reported, not fatal. A busy store is waited
    out like a signed submit; any other failure stays fatal, as the work would be fenced.
    """
    if not gate.owner_identity:
        return {"recovery": "unavailable", "reason": "this enrolled store predates owner identity"}
    return _patiently(gate.recover, **options)


def _read_envelope(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError("select an absolute private signed envelope")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or stat.S_IMODE(meta.st_mode) != 0o600 or meta.st_nlink != 1
                or path.parent.stat().st_mode & 0o077):
            raise ValueError("signed envelope must be a private standalone file")
        raw = stream.read(ENVELOPE_LIMIT + 1)
    if len(raw) > ENVELOPE_LIMIT:
        raise ValueError("signed envelope exceeds limit")

    def reject_duplicates(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate keys in signed envelope")
        return obj

    value = json.loads(raw, object_pairs_hook=reject_duplicates)
    if (type(value) is not dict or set(value) != {"command", "signature"}
            or type(value["command"]) is not dict
            or set(value["command"]) != {"system", "generation", "action", "detail", "command", "expires"}
            or type(value["signature"]) is not str or not re.fullmatch(r"[a-f0-9]{128}", value["signature"])):
        raise ValueError("invalid signed envelope")
    return ControlCommand(**value["command"]), bytes.fromhex(value["signature"])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck governance-control", description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status")
    queue = sub.add_parser("notifications")
    queue.add_argument("--after-generation", type=int, default=0)
    sub.add_parser("submit", help="Submit one signed command; a reconcile may name up to 64 "
                                  "lease_id:evidence_sha256 entries, separated by commas, all or nothing"
                   ).add_argument("envelope")
    sub.add_parser("recover", help="Mark leases whose owner process is provably absent as unverified; "
                                   "works with or without a hold and never touches a live owner")
    sub.add_parser("recoveries", help="Read recorded owner-absence observations")
    args = parser.parse_args(argv)
    try:
        # Opening reads the store too, so a signer meeting a busy store waits there as well.
        gate = (_patiently(lambda: load_governance(args.config)) if args.action == "submit"
                else load_governance(args.config))
        if args.action == "status":
            result = gate.open_generation()
        elif args.action == "recover":
            result = gate.recover()
        elif args.action == "recoveries":
            result = {"recoveries": gate.recoveries()}
        elif args.action == "notifications":
            result = {"notifications": gate.notifications(after_generation=args.after_generation)}
        else:
            command, signature = _read_envelope(args.envelope)
            result = {"accepted": True, "generation": submit(gate, command, signature)}
    except (GovernanceHeld, OSError, ValueError, ImportError, RecursionError) as exc:
        parser.exit(2, f"Governance control refused: {exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
