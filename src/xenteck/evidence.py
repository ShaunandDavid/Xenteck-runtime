"""Check and export the ledger's tamper-evident record (run plan v7 B5; docs/DECISIONS.md).

    xenteck evidence verify (--db FILE | --postgres) [--task ID]
    xenteck evidence export (--db FILE | --postgres) --task ID --key KEY.pem --out NEW.json
    xenteck evidence check EXPORT.json --public-key HEX [--db FILE | --postgres]

verify walks every task's chain of links (ledger_chain.py) and names the first broken link of each
task; it exits 0 when nothing is broken and 1 otherwise. export writes one task's whole record into
a new private file, signed with the operator's Ed25519 evidence key (an unencrypted PKCS#8 PEM
file, 0600, in a private folder, outside every workspace the store records). check verifies an
export's signature with the public key the operator names, re-walks its chain and, with a store,
reports whether the store still holds exactly what was exported.

Operator-only. The store is opened read-only and nothing in it changes. An export holds every
stored payload of the task, private ones included: keep it private and never publish it. A
signature here says what the store held when it was exported; it approves nothing.
"""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import time

from .audit_cli import directory_stamp, file_stamp
from .ledger_chain import BEFORE_NOTE, Walk, walk
from .local_paths import _path

FORMAT = "xenteck-evidence-v1"
DOMAIN = b"xenteck-evidence-v1\n"
EXPORT_LIMIT = 64 * 1024 * 1024
KEY_LIMIT = 4096
BROKEN_LISTED = 20
_TASK = re.compile(r"[a-f0-9]{32}", re.ASCII)
_HEX_KEY = re.compile(r"[a-f0-9]{64}", re.ASCII)
_HEX_SIGNATURE = re.compile(r"[a-f0-9]{128}", re.ASCII)
_WORKSPACE = re.compile(r"(/.*):[0-9]+:[0-9]+(?::readonly=.*)?", re.DOTALL)
_DOCUMENT = {"format", "exported", "store", "task", "events", "report", "public_key"}
_EVENT = {"seq", "kind", "payload", "created", "chain"}
_TASK_FIELDS = "id,state,profile,max_turns,turns,revision,prompt,workspace,scopes,created"


def canonical(document):
    return json.dumps(document, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()


@contextmanager
def sqlite_store(path):
    """One read-only snapshot of a private SQLite ledger; yields (connection, has the link column)."""
    path = _path(path)
    parent = directory_stamp(path.parent, private=True)
    marker = file_stamp(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(event)")}
        if not columns:
            raise ValueError("the selected file is not a ledger")
        yield db, "chain" in columns
    if directory_stamp(path.parent, private=True) != parent or file_stamp(path) != marker:
        raise ValueError("the selected store changed during the check")


@contextmanager
def postgres_store():
    """One read-only, repeatable-read snapshot of the operator's local PostgreSQL ledger."""
    try:
        import psycopg
        from psycopg.rows import dict_row
        from .postgres import PostgresConnection, SCHEMA_VERSION, validated_conninfo
    except ImportError:
        raise ValueError("install the optional PostgreSQL support for this store") from None
    try:
        config = validated_conninfo(os.environ.get("XENTECK_POSTGRES_DSN", ""))
    except (ValueError, psycopg.Error):
        raise ValueError("configure an existing local PostgreSQL Unix-socket store") from None
    if (not config.get("host", "").startswith("/") or "hostaddr" in config
            or os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE")):
        raise ValueError("configure an existing local PostgreSQL Unix-socket store")
    try:
        with closing(PostgresConnection(psycopg.connect(
                **config, row_factory=dict_row, autocommit=True, connect_timeout=3, sslmode="disable",
                options="-csearch_path=xenteck_runtime,pg_catalog -cstatement_timeout=60000 "
                        "-cdefault_transaction_read_only=on"))) as db:
            version = db.execute("SELECT version FROM schema_version WHERE singleton=1").fetchone()
            if version is None or version["version"] != SCHEMA_VERSION:
                raise ValueError("run the required PostgreSQL schema migration first")
            with db.connection.transaction():
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                if db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] != "on":
                    raise ValueError("PostgreSQL did not honor a read-only check")
                yield db, True
    except psycopg.Error:
        raise ValueError("cannot read the existing local PostgreSQL store") from None


def _events(db, linked, task_id):
    chain = "chain" if linked else "NULL AS chain"
    return db.execute(f"SELECT seq, kind, payload, created, {chain} FROM event WHERE task_id=? ORDER BY seq",
                      (task_id,))


def verify(db, linked, task_id=None):
    """The chain report of one task, or of every task in the store."""
    if task_id is not None:
        if db.execute("SELECT 1 AS present FROM task WHERE id=?", (task_id,)).fetchone() is None:
            raise KeyError(task_id)
        return walk(task_id, _events(db, linked, task_id))
    order = [row["id"] for row in db.execute("SELECT id FROM task ORDER BY created, id")]
    walks = {}
    current = None
    chain = "chain" if linked else "NULL AS chain"
    for row in db.execute(f"SELECT task_id, seq, kind, payload, created, {chain} FROM event ORDER BY task_id, seq"):
        if current is None or current.task != row["task_id"]:
            current = walks.setdefault(row["task_id"], Walk(row["task_id"]))
        current.add(row["seq"], row["kind"], row["payload"], row["created"], row["chain"])
    reports = []
    for task in order:
        check = walks.get(task) or Walk(task)
        check.missing()
        reports.append(check.report())
    broken = [report["first_broken"] for report in reports if report["first_broken"] is not None]
    before = sum(report["before_chain"] for report in reports)
    result = {"verified": not broken, "tasks": len(reports), "events": sum(r["events"] for r in reports),
              "linked": sum(r["linked"] for r in reports), "before_chain": before,
              "tasks_with_events_before_chain": sum(1 for r in reports if r["before_chain"]),
              "first_broken": broken[0] if broken else None, "broken_tasks": len(broken),
              "broken": broken[:BROKEN_LISTED]}
    if before:
        result["note"] = f"{before} {BEFORE_NOTE}"
    return result


def _workspace_roots(db):
    roots = set()
    for row in db.execute("SELECT DISTINCT workspace FROM task"):
        found = _WORKSPACE.fullmatch(row["workspace"] or "")
        if found:
            roots.add(Path(found.group(1)))
    return roots


def _outside(path, roots, what):
    for root in roots:
        for candidate in {root, root.resolve()}:
            if path == candidate or path.is_relative_to(candidate):
                raise ValueError(f"the {what} must sit outside every workspace the store records")


def _private_folder(folder, what):
    meta = os.lstat(folder)
    if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077
            or folder.resolve() != folder):
        raise ValueError(f"the {what} must sit in a private folder of yours (0700, no links)")


def read_key(path):
    """The operator's Ed25519 evidence key: a private file in a private folder, never followed."""
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        raise ValueError("install the optional approval support (cryptography) to sign evidence") from None
    path = _path(path)
    _private_folder(path.parent, "evidence key")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_nlink != 1
                or stat.S_IMODE(meta.st_mode) != 0o600):
            raise ValueError("the evidence key must be a private file of yours (0600, one link)")
        data = stream.read(KEY_LIMIT + 1)
    if len(data) > KEY_LIMIT:
        raise ValueError("the evidence key file is too large")
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except (TypeError, ValueError):
        raise ValueError("the evidence key must be an unencrypted PKCS#8 PEM Ed25519 private key") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the evidence key must be an Ed25519 private key")
    return path, key


def public_hex(key):
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def export(db, linked, task_id, key, key_path, out, store):
    roots = _workspace_roots(db)
    _outside(key_path, roots, "evidence key")
    _outside(out, roots, "export")
    row = db.execute(f"SELECT {_TASK_FIELDS} FROM task WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(task_id)
    events = [{"seq": e["seq"], "kind": e["kind"], "payload": e["payload"], "created": float(e["created"]),
               "chain": e["chain"]} for e in _events(db, linked, task_id)]
    task = dict(row)
    task["created"] = float(task["created"])
    document = {"format": FORMAT, "exported": time(), "store": store, "task": task, "events": events,
                "report": walk(task_id, events), "public_key": public_hex(key)}
    signature = key.sign(DOMAIN + canonical(document)).hex()
    data = json.dumps({**document, "signature": signature}, sort_keys=True, ensure_ascii=True,
                      allow_nan=False).encode() + b"\n"
    if len(data) > EXPORT_LIMIT:
        raise ValueError("this task's record is larger than an export holds")
    return document, data


def write_new(out, data):
    """Create the export: a new file, 0600, never through a link, never over an existing file."""
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        out.unlink(missing_ok=True)
        raise


def _no_duplicates(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate keys in the export")
    return value


def read_export(path):
    path = _path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("select an export file")
        raw = stream.read(EXPORT_LIMIT + 1)
    if len(raw) > EXPORT_LIMIT:
        raise ValueError("the export is larger than an export holds")
    try:
        value = json.loads(raw, object_pairs_hook=_no_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("the export is not valid JSON") from None
    if (type(value) is not dict or set(value) != _DOCUMENT | {"signature"} or value["format"] != FORMAT
            or type(value["task"]) is not dict or type(value["task"].get("id")) is not str
            or not _TASK.fullmatch(value["task"]["id"]) or type(value["events"]) is not list
            or type(value["public_key"]) is not str or not _HEX_KEY.fullmatch(value["public_key"])
            or type(value["signature"]) is not str or not _HEX_SIGNATURE.fullmatch(value["signature"])):
        raise ValueError("the file is not a XenTeck evidence export")
    for event in value["events"]:
        if (type(event) is not dict or set(event) != _EVENT or type(event["seq"]) is not int
                or type(event["kind"]) is not str or type(event["payload"]) is not str
                or type(event["created"]) is not float
                or not (event["chain"] is None or (type(event["chain"]) is str and _HEX_KEY.fullmatch(event["chain"])))):
            raise ValueError("the export holds an event of the wrong shape")
    signature = bytes.fromhex(value.pop("signature"))
    return value, signature


def signature_valid(document, signature, public):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if public != document["public_key"]:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(signature, DOMAIN + canonical(document))
    except InvalidSignature:
        return False
    return True


def compare(db, linked, document):
    """Does the store still hold exactly the exported events of this task?"""
    task_id = document["task"]["id"]
    if db.execute("SELECT 1 AS present FROM task WHERE id=?", (task_id,)).fetchone() is None:
        return {"outcome": "task missing", "first_difference": {"seq": None, "reason": "the task is not in the store"}}
    stored = {row["seq"]: row for row in _events(db, linked, task_id)}
    for event in document["events"]:
        row = stored.get(event["seq"])
        if row is None:
            return {"outcome": "differs", "first_difference": {"seq": event["seq"], "reason": "missing from the store"}}
        if (row["kind"], row["payload"], float(row["created"]), row["chain"]) != (
                event["kind"], event["payload"], event["created"], event["chain"]):
            return {"outcome": "differs", "first_difference": {"seq": event["seq"], "reason": "differs from the export"}}
    last = max((event["seq"] for event in document["events"]), default=0)
    return {"outcome": "matches", "first_difference": None, "events_after_export": sum(1 for seq in stored if seq > last)}


def _store(args):
    if args.postgres:
        return postgres_store(), "postgres"
    return sqlite_store(args.db), "sqlite"


def _task(value):
    if not _TASK.fullmatch(value):
        raise argparse.ArgumentTypeError("select an exact task ID")
    return value


def _public(value):
    if not _HEX_KEY.fullmatch(value):
        raise argparse.ArgumentTypeError("give the evidence key's public key as 64 lowercase hex digits")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck evidence", description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="action", required=True)

    def backend(command, required=True):
        group = command.add_mutually_exclusive_group(required=required)
        group.add_argument("--db", type=Path, help="Existing private SQLite ledger")
        group.add_argument("--postgres", action="store_true",
                           help="Existing local Unix-socket PostgreSQL ledger (XENTECK_POSTGRES_DSN)")

    check_store = sub.add_parser("verify", help="Walk every task's chain and name the first broken link")
    backend(check_store)
    check_store.add_argument("--task", type=_task)
    out = sub.add_parser("export", help="Write one task's record, signed, into a new private file")
    backend(out)
    out.add_argument("--task", type=_task, required=True)
    out.add_argument("--key", type=Path, required=True, help="The operator's Ed25519 evidence key (PKCS#8 PEM, 0600)")
    out.add_argument("--out", type=Path, required=True, help="A new file in a private folder outside every workspace")
    check = sub.add_parser("check", help="Check an export's signature and chain, and the store against it")
    check.add_argument("export", type=Path)
    check.add_argument("--public-key", type=_public, required=True)
    backend(check, required=False)
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            context, _ = _store(args)
            with context as (db, linked):
                result = verify(db, linked, args.task)
            code = 0 if result["verified"] else 1
        elif args.action == "export":
            key_path, key = read_key(args.key)
            target = _path(args.out)
            _private_folder(target.parent, "export")
            context, kind = _store(args)
            with context as (db, linked):
                document, data = export(db, linked, args.task, key, key_path, target, kind)
            write_new(target, data)
            result = {"exported": str(target), "task": args.task, "events": len(document["events"]),
                      "verified": document["report"]["verified"], "head": document["report"]["head"],
                      "public_key": document["public_key"], "sha256": sha256(data).hexdigest()}
            code = 0 if result["verified"] else 1
        else:
            document, signature = read_export(args.export)
            valid = signature_valid(document, signature, args.public_key)
            chain = walk(document["task"]["id"], document["events"])
            result = {"task": document["task"]["id"], "signature_valid": valid, "verified": chain["verified"],
                      "exported": document["exported"], "chain": chain}
            code = 0 if valid and chain["verified"] else 1
            if args.db is not None or args.postgres:
                context, _ = _store(args)
                with context as (db, linked):
                    result["store"] = compare(db, linked, document)
                if result["store"]["outcome"] != "matches":
                    code = 1
    except KeyError:
        parser.exit(2, "Evidence refused: no such task in the selected store\n")
    except (OSError, sqlite3.Error):
        parser.exit(2, "Evidence refused: the selected file, folder or store is unavailable\n")
    except (ValueError, ImportError, RecursionError) as exc:
        parser.exit(2, f"Evidence refused: {exc}\n")
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
