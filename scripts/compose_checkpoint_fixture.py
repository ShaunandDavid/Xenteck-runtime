"""Binary checkpoint pipe for the trusted, generated Compose smoke fixture only."""
from contextlib import closing
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

from xenteck.sqlite_checkpoint import inspect

_ROOT = Path("/var/lib/xenteck")
_MAX_BYTES = 2 * 1024 * 1024
_HASH = re.compile(r"[a-f0-9]{64}", re.ASCII)


class RehearsalRefused(ValueError):
    pass


def _ledger(root):
    return root / "state" / "ledger.sqlite"


def backup(root):
    """Capture the active fixture through SQLite's online backup API, read-only source."""
    with TemporaryDirectory(prefix="xenteck-compose-snapshot-") as working:
        target = Path(working) / "fixture.sqlite"
        with closing(sqlite3.connect(_ledger(root).as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(target)) as destination:
                source.backup(destination)
                if destination.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",):
                    raise RehearsalRefused("fixture backup failed SQLite integrity")
        with target.open("rb") as file:
            data = file.read(_MAX_BYTES + 1)
        if not data or len(data) > _MAX_BYTES:
            raise RehearsalRefused("fixture backup exceeded the allowed size")
        return data


def restore(root, stream, pin):
    """Restore exact trusted fixture bytes into an empty, separate state volume."""
    if not _HASH.fullmatch(pin):
        raise RehearsalRefused("an exact checkpoint SHA-256 is required")
    target = _ledger(root)
    if any(target.parent.iterdir()):
        raise RehearsalRefused("candidate state volume is not empty")
    data = stream.read(_MAX_BYTES + 1)
    if not data or len(data) > _MAX_BYTES or not hmac.compare_digest(sha256(data).hexdigest(), pin):
        raise RehearsalRefused("fixture checkpoint fingerprint mismatch")
    with TemporaryDirectory(prefix="xenteck-compose-restore-") as working:
        source = Path(working) / "fixture.sqlite"
        with os.fdopen(os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(data)
        inspect(source, root / "workspace", expect=pin, destination=target)
    with target.open("rb") as file:
        exact = file.read(_MAX_BYTES + 1)
    if exact != data:
        raise RehearsalRefused("published checkpoint bytes are not exact")


def main(args):
    try:
        if args == ["backup"]:
            sys.stdout.buffer.write(backup(_ROOT))
        elif len(args) == 2 and args[0] == "restore":
            restore(_ROOT, sys.stdin.buffer, args[1])
        else:
            raise RehearsalRefused("invalid Compose fixture checkpoint command")
    except RehearsalRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print("Compose fixture checkpoint could not be verified", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
