"""Trusted catalog, validation and policy. The model cannot register handlers."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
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

    def schema(self):
        return {"name": self.name, "description": self.description, "parameters": {
            "type": "object", "properties": {key: {"type": "string"} for key in self.fields},
            "required": sorted(self.fields), "additionalProperties": False}}


# Operator-selected open seat. It turns "ask" into "allow" only for scopes whose
# every effect stays inside the task's bound workspace. Nothing that leaves the
# workspace is listed here, and "deny" rules and input validation are untouched.
OPEN_SEAT = "seat:open"
# shell:run qualifies only because shell_tool.py runs every command with --network=none
# and mounts nothing but the workspace; a networked shell must use a different scope.
WORKSPACE_INTERNAL = frozenset({"files:read", "files:write", "shell:run"})
OPEN_SEAT_VERSION = "1+open-seat"


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    version: str = "1"


class Broker:
    def __init__(self, specs):
        self.specs = {spec.name: spec for spec in specs}

    def catalog(self, scopes):
        return [spec.schema() for spec in self.specs.values()
                if spec.scope in scopes and spec.risk in {"allow", "ask"}]

    def evaluate(self, call, scopes):
        spec = self.specs.get(call.name)
        if spec is None or spec.scope not in scopes or spec.risk not in {"allow", "ask"}:
            return Decision("deny", "not granted by policy"), None
        args = call.arguments
        if not isinstance(args, dict) or args.keys() != spec.fields.keys() or any(
            not isinstance(args[key], str) or len(args[key]) > spec.fields[key] for key in spec.fields
        ):
            return Decision("deny", "invalid input"), None
        if spec.risk == "ask" and OPEN_SEAT in scopes and spec.scope in WORKSPACE_INTERNAL:
            return Decision("allow", "open seat: effect stays inside the bound workspace", OPEN_SEAT_VERSION), spec
        return Decision(spec.risk, "trusted catalog rule"), spec


def operation_hash(task_id, turn, call, version, index=0):
    # The index separates identical calls in one turn; index 0 keeps the
    # original single-call hash, so earlier approvals still match.
    fields = [task_id, turn, call.name, call.arguments, version] + ([index] if index else [])
    payload = json.dumps(fields,
                         sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode()).hexdigest()
