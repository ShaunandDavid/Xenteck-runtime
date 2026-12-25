"""Trusted catalog, validation and policy. The model cannot register handlers."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from hashlib import sha256
import json


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    fields: dict
    scope: str
    risk: str
    handler: Callable[..., Awaitable[object]]
    timeout: float = 3.0
    # fields maps each argument to its bound: the maximum length of a string, or the
    # maximum value (minimum 0) of an "integer". types marks the non-string fields as
    # "integer" or "boolean"; optional fields may be left out and take the handler's default.
    types: dict = field(default_factory=dict)
    optional: frozenset = frozenset()

    def __post_init__(self):
        if not set(self.types) <= set(self.fields) or not set(self.types.values()) <= {"integer", "boolean"}:
            raise ValueError("tool field types must name declared integer or boolean fields")
        if not set(self.optional) <= set(self.fields):
            raise ValueError("optional tool fields must be declared fields")

    def schema(self):
        properties = {}
        for key, bound in self.fields.items():
            kind = self.types.get(key, "string")
            properties[key] = ({"type": "string"} if kind == "string" else
                               {"type": "integer", "minimum": 0, "maximum": bound} if kind == "integer" else
                               {"type": "boolean"})
        return {"name": self.name, "description": self.description, "parameters": {
            "type": "object", "properties": properties,
            "required": sorted(set(self.fields) - set(self.optional)), "additionalProperties": False}}

    def accepts(self, args):
        if not isinstance(args, dict) or not set(args) <= set(self.fields):
            return False
        if not set(self.fields) - set(self.optional) <= set(args):
            return False
        for key, value in args.items():
            kind, bound = self.types.get(key, "string"), self.fields[key]
            if kind == "string" and not (isinstance(value, str) and len(value) <= bound):
                return False
            if kind == "integer" and not (type(value) is int and 0 <= value <= bound):
                return False
            if kind == "boolean" and type(value) is not bool:
                return False
        return True


# Operator-selected open seat. It turns "ask" into "allow" only for scopes whose
# every effect stays inside the task's bound workspace. Nothing that leaves the
# workspace is listed here, and "deny" rules and input validation are untouched.
OPEN_SEAT = "seat:open"
# shell:run qualifies only because shell_tool.py runs every command with --network=none
# and mounts nothing but the workspace; a networked shell must use a different scope (the light
# room's gateway option, light_gateway.py, uses shell:gateway, which is not listed here).
# shell:room-closed is the solid room's shell (solid_shell.py) on a room whose settings say its
# network is closed and whose probe from the room confirmed it before use (room_channel.check):
# its effects stay on that separate, disposable machine. A room making no such claim uses
# shell:room, which is not listed here, so every call there asks.
WORKSPACE_INTERNAL = frozenset({"files:read", "files:write", "shell:run", "shell:room-closed"})
OPEN_SEAT_VERSION = "1+open-seat"
TRYOUT_VERSION = "1+tryout"


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    version: str = "1"


class Broker:
    def __init__(self, specs, free=()):
        self.specs = {spec.name: spec for spec in specs}
        # Scopes the operator's tryout switch lets an open seat use without asking (tryout.FREE).
        self.free = frozenset(free)

    def catalog(self, scopes):
        return [spec.schema() for spec in self.specs.values()
                if spec.scope in scopes and spec.risk in {"allow", "ask"}]

    def evaluate(self, call, scopes):
        spec = self.specs.get(call.name)
        if spec is None or spec.scope not in scopes or spec.risk not in {"allow", "ask"}:
            return Decision("deny", "not granted by policy"), None
        if not spec.accepts(call.arguments):
            return Decision("deny", "invalid input"), None
        if spec.risk == "ask" and OPEN_SEAT in scopes and spec.scope in WORKSPACE_INTERNAL:
            return Decision("allow", "open seat: effect stays inside the bound workspace", OPEN_SEAT_VERSION), spec
        if spec.risk == "ask" and OPEN_SEAT in scopes and spec.scope in self.free:
            return Decision("allow", "tryout mode: the operator lets the seat do this without asking",
                            TRYOUT_VERSION), spec
        return Decision(spec.risk, "trusted catalog rule"), spec


def operation_hash(task_id, turn, call, version, index=0):
    # The index separates identical calls in one turn; index 0 keeps the
    # original single-call hash, so earlier approvals still match.
    fields = [task_id, turn, call.name, call.arguments, version] + ([index] if index else [])
    payload = json.dumps(fields,
                         sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode()).hexdigest()
