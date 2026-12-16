"""Private single-host hold coordinator. No policy scoring or model authority."""
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic, sleep, time
from uuid import uuid4

from .ledger import Conflict


_CONTROL = re.compile(r"[a-f0-9]{32}", re.ASCII)
_RECOVERY_EVIDENCE = re.compile(r"[a-f0-9]{32}:[a-f0-9]{64}", re.ASCII)
_TRIGGERS = frozenset({"threshold_reached", "required_unanimity_failed"})
_LANES = frozenset({"worker", "tool", "queue", "workflow", "schedule", "terminal", "connector"})
_BLOCKING = ("active", "stop_requested", "unverified")
_BOOT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.ASCII)
_NAMESPACE = re.compile(r"pid:\[[0-9]{1,20}\]", re.ASCII)
_ABSENCE = ("rebooted", "absent", "starttime_changed")


class GovernanceHeld(Conflict):
    """No work may proceed without a reachable coordinator and matching generation."""


class ProcessIdentity:
    """Linux /proc observation of a lease owner. Any doubt is a refusal, never absence.

    Absence of the owner process says nothing about its children, containers or
    remote peers; recovery therefore only ever produces an unverified lease.
    """

    def __init__(self, root="/proc"):
        self.root = Path(root)

    def _read(self, relative):
        with open(self.root / relative, "rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            raise ValueError("process record exceeds limit")
        return raw

    def boot(self):
        value = self._read("sys/kernel/random/boot_id").decode("ascii").strip()
        if not _BOOT.fullmatch(value):
            raise ValueError("unrecognized boot identity")
        return value

    def namespace(self):
        # A procfs mounted from another PID namespace indexes different PIDs; refuse it.
        if os.readlink(self.root / "self") != str(os.getpid()):
            raise ValueError("process filesystem does not belong to this PID namespace")
        value = os.readlink(self.root / "self" / "ns" / "pid")
        if not _NAMESPACE.fullmatch(value):
            raise ValueError("unrecognized PID namespace")
        return value

    def start(self, pid):
        if type(pid) is not int or not 0 < pid < 2**31:
            raise ValueError("invalid process ID")
        raw = self._read(f"{pid}/stat")
        # comm (field 2) may contain spaces and parentheses; fields resume after the last ")".
        fields = raw[raw.rindex(b")") + 2:].split()
        value = int(fields[19])  # fields[0] is field 3 (state); starttime is field 22.
        if not 0 <= value < 2**63:
            raise ValueError("invalid process start time")
        return value

    def current(self):
        """Owner identity for a new lease; None when the host cannot provide one."""
        try:
            pid = os.getpid()
            return self.boot(), self.namespace(), pid, self.start(pid)
        except (OSError, ValueError, IndexError, UnicodeError):
            return None

    def absence(self, boot, namespace, pid, start):
        """Return (reason, None) only for a provably absent owner, else (None, refusal)."""
        if (type(boot) is not str or type(namespace) is not str or type(pid) is not int
                or type(start) is not int):
            return None, "owner identity was not recorded"
        try:
            if self.boot() != boot:
                return "rebooted", None
            if self.namespace() != namespace:
                return None, "owner ran in a different PID namespace"
        except (OSError, ValueError, UnicodeError):
            return None, "host process identity is unavailable"
        try:
            observed = self.start(pid)
        except FileNotFoundError:
            return "absent", None
        except (OSError, ValueError, IndexError, UnicodeError):
            return None, "owner process state is unavailable"
        if observed != start:
            return "starttime_changed", None
        return None, "owner process is still running"


@dataclass(frozen=True)
class ControlCommand:
    system: str
    generation: int
    action: str
    detail: str
    command: str
    expires: int

    def signable(self):
        return json.dumps({"protocol": "xenteck-hold-v1", **asdict(self)},
                          sort_keys=True, separators=(",", ":")).encode("ascii")


@dataclass(frozen=True)
class WorkLease:
    generation: int
    lease: str


class HoldCoordinator:
    """Trusted services share one enrolled SQLite file outside agent workspaces.

    Opening never initializes a missing coordinator. Private file permissions
    are not an integrity guarantee against another process with this OS identity.
    """

    def __init__(self, path, system, governance_key, human_key, *, clock=time, host=None):
        self.path = Path(path).absolute()
        self.system = system
        self._clock = clock
        self._host = ProcessIdentity() if host is None else host
        if (type(system) is not str or not _CONTROL.fullmatch(system)
                or type(governance_key) is not bytes or len(governance_key) != 32
                or type(human_key) is not bytes or len(human_key) != 32 or governance_key == human_key):
            raise ValueError("independent control identities are required")
        self._keys = (governance_key, human_key)
        self._private()
        self._identity = self._file()
        with self._transaction() as db:
            self._state(db)
            # Opening never migrates; stores enrolled before owner identity stay unrecoverable.
            self._owners = db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' "
                                      "AND name IN ('lease_owner','recovery')").fetchone()[0] == 2

    def enrollment(self):
        serialized = json.dumps([self.system, str(self.path), *(key.hex() for key in self._keys)],
                                separators=(",", ":")).encode("ascii")
        return sha256(serialized).hexdigest()

    def _private(self):
        if self.path.resolve() != self.path:
            raise GovernanceHeld("governance must use a canonical private path")
        meta = self.path.parent.stat()
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
            raise GovernanceHeld("governance parent must be private and service-owned")

    def _file(self):
        shape = self.path.lstat()
        if (not stat.S_ISREG(shape.st_mode) or shape.st_nlink != 1 or shape.st_uid != os.geteuid()
                or stat.S_IMODE(shape.st_mode) != 0o600):
            raise GovernanceHeld("governance requires a private standalone database")
        return shape.st_dev, shape.st_ino

    @classmethod
    def initialize(cls, path, system, governance_key, human_key):
        """Trusted enrollment only; never invoked by worker startup or recovery."""
        path = Path(path).absolute()
        if (path.resolve() != path or type(system) is not str or not _CONTROL.fullmatch(system)
                or any(type(key) is not bytes or len(key) != 32 for key in (governance_key, human_key))
                or governance_key == human_key):
            raise ValueError("invalid control enrollment")
        parent = path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
            raise GovernanceHeld("governance parent must be private and service-owned")
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        # Never attempt automatic recreation or reopening of a partially enrolled store.
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
            CREATE TABLE state(singleton INTEGER PRIMARY KEY CHECK(singleton=1), system TEXT NOT NULL,
                               generation INTEGER NOT NULL, cause TEXT, governance BLOB, human BLOB);
            CREATE TABLE command(id TEXT PRIMARY KEY, generation INTEGER NOT NULL,
                                 action TEXT NOT NULL, detail TEXT NOT NULL, expiry INTEGER NOT NULL,
                                 signature BLOB NOT NULL);
            CREATE TABLE lease(id TEXT PRIMARY KEY, generation INTEGER NOT NULL, lane TEXT NOT NULL,
                               status TEXT NOT NULL);
            CREATE INDEX lease_status ON lease(status);
            CREATE TABLE notification(id TEXT PRIMARY KEY REFERENCES command(id), generation INTEGER NOT NULL,
                                      cause TEXT NOT NULL);
            CREATE TABLE lease_owner(lease TEXT PRIMARY KEY REFERENCES lease(id), boot TEXT, namespace TEXT,
                                     pid INTEGER, start INTEGER);
            CREATE TABLE recovery(lease TEXT PRIMARY KEY REFERENCES lease(id), generation INTEGER NOT NULL,
                                  reason TEXT NOT NULL, observed INTEGER NOT NULL, boot TEXT NOT NULL,
                                  namespace TEXT NOT NULL, pid INTEGER NOT NULL, start INTEGER NOT NULL);
            """)
            db.execute("INSERT INTO state VALUES (1, ?, 0, NULL, ?, ?)", (system, governance_key, human_key))
        return cls(path, system, governance_key, human_key)

    @contextmanager
    def _transaction(self, *, write=False):
        try:
            self._private()
            if self._file() != self._identity:
                raise GovernanceHeld("governance store identity changed")
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None,
                                         timeout=0.25)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                try:
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except (OSError, sqlite3.Error) as exc:
            raise GovernanceHeld("governance store is unavailable; execution fenced") from exc

    def _state(self, db):
        row = db.execute("SELECT system,generation,cause,governance,human FROM state WHERE singleton=1").fetchone()
        if (row is None or row["system"] != self.system or (row["governance"], row["human"]) != self._keys
                or type(row["generation"]) is not int or not 0 <= row["generation"] < 2**62
                or (row["cause"] is not None and row["cause"] not in _TRIGGERS)):
            raise GovernanceHeld("governance state does not match enrollment")
        return row

    @staticmethod
    def _open(row, generation=None):
        if row["cause"] is not None or (generation is not None and row["generation"] != generation):
            raise GovernanceHeld("execution is held or its grant predates a governance decision")

    def admit(self, generation=None):
        with self._transaction() as db:
            row = self._state(db)
            self._open(row, generation)
            return row["generation"]

    @contextmanager
    def admission(self, generation=None):
        """Serialize one short local state change against the hold commit.

        Never keep this guard across inference, process startup, or network I/O.
        Long work registers a tracked lease and checks its fence instead.
        """
        with self._transaction(write=True) as db:
            row = self._state(db)
            self._open(row, generation)
            yield row["generation"]

    def begin(self, lane, *, generation=None):
        if lane not in _LANES:
            raise ValueError("unknown execution lane")
        owner = self._host.current() if self._owners else None
        with self._transaction(write=True) as db:
            row = self._state(db)
            self._open(row, generation)
            if db.execute("SELECT count(*) FROM lease WHERE status IN (?,?,?)", _BLOCKING).fetchone()[0] >= 64:
                raise GovernanceHeld("governed work capacity exhausted")
            lease = WorkLease(row["generation"], uuid4().hex)
            db.execute("INSERT INTO lease VALUES (?, ?, ?, 'active')", (lease.lease, lease.generation, lane))
            if self._owners:
                # Same transaction: a lease is never durable without its owner record.
                db.execute("INSERT INTO lease_owner VALUES (?, ?, ?, ?, ?)", (lease.lease, *(owner or (None,) * 4)))
            return lease

    def finish(self, lease, *, effect=False, outcome_known=True):
        """Called only by the owning trusted runner after it has stopped locally."""
        with self._transaction(write=True) as db:
            state = self._state(db)
            row = db.execute("SELECT generation,status FROM lease WHERE id=?", (lease.lease,)).fetchone()
            if row is None or row["generation"] != lease.generation or row["status"] not in {
                "active", "stop_requested"
            }:
                raise GovernanceHeld("cannot settle a foreign or previously settled execution lease")
            known = outcome_known and (not effect or state["generation"] == lease.generation)
            status = ("finished" if row["status"] == "active" else "local_worker_stopped") if known else "unverified"
            db.execute("UPDATE lease SET status=? WHERE id=?", (status, lease.lease))
            return status

    def settlement(self, lease):
        """Read one lease's recorded status, or None if this store never issued it.

        An observation of the record only: never evidence of what the lease's work did.
        """
        if type(lease) is not WorkLease or type(lease.lease) is not str or type(lease.generation) is not int:
            raise ValueError("invalid execution lease")
        with self._transaction() as db:
            self._state(db)
            row = db.execute("SELECT generation,status FROM lease WHERE id=?", (lease.lease,)).fetchone()
            return None if row is None or row["generation"] != lease.generation else row["status"]

    def open_generation(self):
        with self._transaction() as db:
            row = self._state(db)
            blocking = [dict(item) for item in db.execute(
                "SELECT id,lane,status FROM lease WHERE status IN (?,?,?) ORDER BY id LIMIT 64", _BLOCKING)]
            return {"system": self.system, "generation": row["generation"], "cause": row["cause"],
                    "blocking": blocking}

    def recover(self):
        """Reconciliation-channel step for runners that died before settling.

        Only for leases still recorded as running (stop-requested during a hold, active
        with no hold) whose recorded owner process is provably absent from this host
        and namespace. The lease becomes unverified: its effects, children and peers
        remain unknown, so signed human reconciliation is still required, and clearance
        too during a hold. Nothing is terminated here. A live owner is never touched.

        With no hold in effect this keeps a killed runner from holding governed
        capacity until the next hold (2026-12-12).
        """
        if not self._owners:
            raise GovernanceHeld("this enrolled store predates owner identity; recovery is unavailable")
        with self._transaction(write=True) as db:
            row = self._state(db)
            outcomes = []
            for lease in db.execute(
                    "SELECT l.id,l.lane,l.status,o.boot,o.namespace,o.pid,o.start FROM lease l "
                    "LEFT JOIN lease_owner o ON o.lease=l.id WHERE l.status IN ('active','stop_requested') "
                    "ORDER BY l.id LIMIT 64").fetchall():
                identity = (lease["boot"], lease["namespace"], lease["pid"], lease["start"])
                if any(value is None for value in identity):
                    # Decided here, independent of the observer: no identity, no absence claim.
                    reason, refusal = None, "owner identity was not recorded"
                else:
                    reason, refusal = self._host.absence(*identity)
                if reason not in _ABSENCE:
                    outcomes.append({"lease": lease["id"], "lane": lease["lane"], "status": lease["status"],
                                     "refused": refusal or "owner absence not established"})
                    continue
                db.execute("UPDATE lease SET status='unverified' WHERE id=? AND status IN ('active','stop_requested')",
                           (lease["id"],))
                db.execute("INSERT INTO recovery VALUES (?,?,?,?,?,?,?,?)",
                           (lease["id"], row["generation"], reason, int(self._clock()), *identity))
                outcomes.append({"lease": lease["id"], "lane": lease["lane"], "status": "unverified",
                                 "owner": reason, "effects_confirmed": False})
            return {"generation": row["generation"], "leases": outcomes}

    @property
    def owner_identity(self):
        """True when this store records lease owners, so recover() can run."""
        return self._owners

    def recoveries(self):
        """Durable record of owner-absence observations; never evidence that work stopped."""
        if not self._owners:
            return []
        with self._transaction() as db:
            self._state(db)
            return [dict(row) for row in db.execute(
                "SELECT lease,generation,reason,observed,pid FROM recovery ORDER BY observed,lease LIMIT 64")]

    def notifications(self, *, after_generation=0):
        """Read durable delivery work across clearance; never claim it was sent."""
        if type(after_generation) is not int or not 0 <= after_generation < 2**62:
            raise ValueError("invalid notification cursor")
        with self._transaction() as db:
            self._state(db)
            return [dict(row) for row in db.execute(
                "SELECT id,generation,cause FROM notification WHERE generation>? ORDER BY generation LIMIT 32",
                (after_generation,))]

    def submit(self, cmd, signature):
        """Accept externally classified, key-verified decisions from trusted ingress only."""
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if (type(cmd) is not ControlCommand or type(signature) is not bytes or len(signature) != 64
                or cmd.system != self.system or type(cmd.generation) is not int
                or not 0 <= cmd.generation < 2**62 or type(cmd.command) is not str
                or not _CONTROL.fullmatch(cmd.command) or type(cmd.detail) is not str
                or type(cmd.expires) is not int or type(cmd.action) is not str
                or not ((cmd.action == "trigger" and cmd.detail in _TRIGGERS)
                        or (cmd.action == "clear" and cmd.detail == "human_clearance")
                        or (cmd.action == "reconcile" and _RECOVERY_EVIDENCE.fullmatch(cmd.detail)))):
            raise GovernanceHeld("invalid control command")
        key = self._keys[0 if cmd.action == "trigger" else 1]
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(signature, cmd.signable())
        except InvalidSignature:
            raise GovernanceHeld("control signature rejected") from None
        with self._transaction(write=True) as db:
            row = self._state(db)
            if (not 0 < cmd.expires - self._clock() <= 120 or cmd.generation != row["generation"]
                    or db.execute("SELECT 1 FROM command WHERE id=?", (cmd.command,)).fetchone()):
                raise GovernanceHeld("stale, replayed, or expired control command")
            if cmd.action == "trigger":
                self._open(row)
                db.execute("UPDATE state SET cause=?,generation=generation+1 WHERE singleton=1", (cmd.detail,))
                db.execute("UPDATE lease SET status='stop_requested' WHERE status='active'")
                db.execute("INSERT INTO notification VALUES (?,?,?)", (cmd.command, cmd.generation + 1, cmd.detail))
            else:
                if cmd.action == "reconcile":
                    # Accepted with or without a hold (2026-12-12): the same human key reviews
                    # one unverified lease. It starts nothing, clears nothing and never applies
                    # to a lease that is still recorded as running.
                    changed = db.execute("UPDATE lease SET status='human_reconciled' WHERE id=? "
                                         "AND status='unverified'", (cmd.detail.split(":", 1)[0],))
                    if changed.rowcount != 1:
                        raise GovernanceHeld("no matching unresolved lease")
                else:
                    if row["cause"] is None:
                        raise GovernanceHeld("no hold to clear")
                    if db.execute("SELECT 1 FROM lease WHERE status IN (?,?,?)", _BLOCKING).fetchone():
                        raise GovernanceHeld("work has not quiesced or remains unverified")
                    db.execute("UPDATE state SET cause=NULL,generation=generation+1 WHERE singleton=1")
            db.execute("INSERT INTO command VALUES(?,?,?,?,?,?)", (cmd.command, cmd.generation, cmd.action,
                                                                   cmd.detail, cmd.expires, signature))
            return cmd.generation + int(cmd.action != "reconcile")


def recover_at_start(gate, *, wait=5.0):
    """Auto-recover once at governed startup (Grandpa's ruling of 2026-12-16).

    Exactly recover(): only leases whose recorded owner is provably absent become
    unverified; nothing is released or cleared and the generation does not change. A
    store that predates owner identity is reported, not fatal. A busy store is retried
    for up to `wait` seconds; any other failure stays fatal, as the work would be fenced.
    """
    if not gate.owner_identity:
        return {"recovery": "unavailable", "reason": "this enrolled store predates owner identity"}
    deadline = monotonic() + wait
    while True:
        try:
            return gate.recover()
        except GovernanceHeld as exc:
            cause = exc.__cause__
            busy = isinstance(cause, sqlite3.OperationalError) and any(
                word in str(cause) for word in ("locked", "busy"))
            if not busy or monotonic() >= deadline:
                raise
            sleep(0.1)


def load_governance(path):
    """Read trusted launch settings; never source this document from an agent."""
    chosen = Path(path)
    if not chosen.is_absolute() or chosen.resolve() != chosen:
        raise ValueError("governance configuration must be absolute and canonical")
    fd = os.open(chosen, os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_nlink != 1
                or stat.S_IMODE(meta.st_mode) != 0o600):
            raise ValueError("governance configuration must be private and service-owned")
        parent = chosen.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o077:
            raise ValueError("governance configuration directory must be private")
        raw = stream.read(2049)
    if len(raw) > 2048:
        raise ValueError("governance configuration is too large")
    def distinct(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("duplicate governance configuration key")
        return result

    config = json.loads(raw, object_pairs_hook=distinct)
    if (type(config) is not dict or set(config) != {"system", "store", "governance_key", "human_key"}
            or any(type(value) is not str for value in config.values())
            or not Path(config["store"]).is_absolute()
            or any(not re.fullmatch("[a-f0-9]{64}", config[key]) for key in ("governance_key", "human_key"))):
        raise ValueError("invalid governance configuration")
    if Path(config["store"]).parent != chosen.parent:
        raise ValueError("governance store and configuration must share a private directory")
    return HoldCoordinator(config["store"], config["system"], bytes.fromhex(config["governance_key"]),
                           bytes.fromhex(config["human_key"]))


def bind_ledger(ledger, governance):
    """Persist sticky enrollment so dropping a configured flag cannot reopen work."""
    if getattr(ledger, "dialect", "") == "postgres":
        if governance is not None:
            raise GovernanceHeld("governed PostgreSQL deployment is not qualified")
        return
    if governance is not None and Path(ledger.path).resolve() == governance.path:
        raise ValueError("governance and task state cannot share a database")
    supplied = governance.enrollment() if governance is not None else None
    with closing(ledger.connect()) as db:
        row = db.execute("SELECT enrollment FROM hold_binding WHERE singleton=1").fetchone()
    if row is None and supplied is not None:
        with ledger.transaction() as db:
            db.execute("INSERT OR IGNORE INTO hold_binding VALUES(1, ?)", (supplied,))
            row = db.execute("SELECT enrollment FROM hold_binding WHERE singleton=1").fetchone()
    if row is not None and supplied != row["enrollment"]:
        raise GovernanceHeld("runtime must supply its enrolled hold coordinator")
