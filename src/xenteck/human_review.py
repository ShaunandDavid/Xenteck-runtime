"""Local approval protocol. No chat credentials, networking, or private signer keys."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re
from secrets import token_hex
from threading import RLock
from time import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .ledger import Conflict

_ID = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_NONCE = re.compile(r"[0-9a-f]{64}")
_CHANNELS = frozenset({"telegram", "mcp-brain"})


class ReviewDenied(RuntimeError):
    pass


@dataclass(frozen=True)
class VerifiedActor:
    """Constructed by trusted ingress after transport authentication, never deserialized from user text."""
    channel: str
    subject: str
    interactive_human: bool


@dataclass(frozen=True)
class Enrollment:
    channel: str
    subject: str
    workspace: str
    verification_key: bytes


@dataclass(frozen=True)
class Challenge:
    channel: str
    subject: str
    task: str
    operation: str
    proposal_sha256: str
    nonce: str
    expires_at: int

    def signable(self, decision):
        if decision not in {"allow", "deny"}:
            raise ReviewDenied("explicit allow or deny required")
        return _canonical({"protocol": "xenteck-human-review-v1", **asdict(self), "decision": decision})


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


class HumanReview:
    def __init__(self, ledger, enrollments=(), *, ttl=90, clock=time):
        if type(ttl) is not int or not 10 <= ttl <= 120:
            raise ValueError("invalid review lifetime")
        self._ledger, self._clock, self._ttl = ledger, clock, ttl
        self._members = {}
        for entry in enrollments:
            identity = (entry.channel, entry.subject)
            if (entry.channel not in _CHANNELS or not _ID.fullmatch(entry.subject)
                    or not entry.workspace or identity in self._members or len(self._members) >= 32):
                raise ValueError("invalid or duplicate review enrollment")
            key = Ed25519PublicKey.from_public_bytes(entry.verification_key)
            self._members[identity] = (entry.workspace, key)
        self._pending = {}
        self._lock = RLock()

    def _member(self, actor):
        if not isinstance(actor, VerifiedActor) or actor.interactive_human is not True:
            raise ReviewDenied("an authenticated human is required")
        member = self._members.get((actor.channel, actor.subject))
        if not member:
            raise ReviewDenied("review actor is not enrolled")
        return member

    def _operation(self, task, workspace):
        try:
            row = self._ledger.get(task)
            if row["workspace"] == workspace and row["state"] == "WAITING_APPROVAL":
                pending = next((e["payload"] for e in reversed(self._ledger.events(task))
                                if e["kind"] == "tool_pending"), None)
                if pending and self._ledger.decision(task, pending["operation"]) == "pending":
                    proposal = {"name": pending["name"], "arguments": pending["arguments"]}
                    return pending["operation"], proposal
        except KeyError:
            pass
        raise ReviewDenied("no reviewable operation for this actor")

    def _prune(self, now):
        for nonce in [key for key, value in self._pending.items() if value.expires_at <= now]:
            self._pending.pop(nonce)

    def issue(self, actor, task, operation):
        """Called from a trusted review surface. Proposal detail is not a chat notification."""
        workspace, _ = self._member(actor)
        with self._lock:
            current, proposal = self._operation(task, workspace)
            if current != operation:
                raise ReviewDenied("operation changed; review it again")
            now = self._clock()
            self._prune(now)
            if len(self._pending) >= 128:
                raise ReviewDenied("too many active review challenges")
            proof = Challenge(actor.channel, actor.subject, task, current, sha256(_canonical(proposal)).hexdigest(),
                              token_hex(32), int(now) + self._ttl)
            self._pending[proof.nonce] = proof
            return proof, proposal

    def submit(self, actor, nonce, decision, signature):
        workspace, key = self._member(actor)
        if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
            raise ReviewDenied("invalid review challenge")
        if type(signature) is not bytes or len(signature) != 64:
            raise ReviewDenied("invalid human signature")
        with self._lock:
            self._prune(self._clock())
            proof = self._pending.get(nonce)
            if not proof or (proof.channel, proof.subject) != (actor.channel, actor.subject):
                raise ReviewDenied("review challenge is expired, consumed or belongs to another actor")
            try:
                key.verify(signature, proof.signable(decision))
            except InvalidSignature:
                raise ReviewDenied("invalid human signature") from None

            operation, proposal = self._operation(proof.task, workspace)
            if (operation != proof.operation
                    or sha256(_canonical(proposal)).hexdigest() != proof.proposal_sha256):
                raise ReviewDenied("operation changed; review it again")
            # The same ledger performs the atomic, exact pending check used by the local console.
            # The accepted grant itself cannot outlive the live proof.
            try:
                self._ledger._approve_live(proof.task, proof.operation, decision,
                                     f"{actor.channel}:{actor.subject}", use_until=proof.expires_at)
            except Conflict:
                raise ReviewDenied("operation is no longer open for review") from None
            for key in [k for k, value in self._pending.items()
                        if (value.task, value.operation) == (proof.task, proof.operation)]:
                self._pending.pop(key)
            return {"task": proof.task, "operation": proof.operation, "decision": decision}
