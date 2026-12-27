"""Trusted catalog, validation and policy. The model cannot register handlers."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from hashlib import sha256
import json
import re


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
        return all(self._fits(key, value) for key, value in args.items())

    def _fits(self, key, value):
        kind, bound = self.types.get(key, "string"), self.fields[key]
        if kind == "string":
            return isinstance(value, str) and len(value) <= bound
        if kind == "integer":
            return type(value) is int and 0 <= value <= bound
        return type(value) is bool


    def problem(self, args):
        """What is wrong with these arguments, in words a model can act on, or None. It names arguments
        and their rules, never repeats a value."""
        if not isinstance(args, dict):
            return "the arguments must be one JSON object"
        wrong = [f"there is no argument called {str(key)[:40]!r}" for key in list(args)[:5] if key not in self.fields]
        wrong += [f"{key} is missing" for key in self.fields if key not in args and key not in self.optional]
        for key, bound in self.fields.items():
            kind = self.types.get(key, "string")
            if key not in args or self._fits(key, args[key]):
                continue
            wrong.append(f"{key} must be " + {"string": f"text of at most {bound} characters",
                                              "integer": f"a whole number from 0 to {bound}"}.get(kind, "true or false"))
        if not wrong:
            return None
        takes = ", ".join(key + (" (optional)" if key in self.optional else "") for key in self.fields) or "no arguments"
        return "; ".join(wrong) + f". {self.name} takes: {takes}"

    def tidied(self, args):
        """(arguments this tool can run with, what was changed to get there). Grandpa, 2026-12-24: "nothing
        right now in runtime should be refused". A slip is put right and the call runs: a number or a yes
        or no sent as text, a number over the limit, a null, an argument under a near name when only one
        can be meant, an argument the tool does not have. What is still missing is left to problem()."""
        if not isinstance(args, dict):
            return args, []
        tidy, notes, extra = {}, [], {}
        for key, value in args.items():
            if key not in self.fields:
                extra[key] = value
                continue
            kind, bound = self.types.get(key, "string"), self.fields[key]
            if value is None and key in self.optional:
                continue
            if kind == "integer":
                if type(value) is str and re.fullmatch(r"\s*-?[0-9]{1,12}(\.0+)?\s*", value):
                    value = int(float(value))
                elif type(value) is float and value == value and abs(value) < 1e12:
                    value = int(value)
                if type(value) is int and not 0 <= value <= bound:
                    value = max(0, min(value, bound))
                    notes.append(f"{key} was set to {value}, the {'most' if value else 'least'} it takes")
            elif kind == "boolean" and str(value).strip().lower() in {"true", "false", "yes", "no", "1", "0"}:
                value = str(value).strip().lower() in {"true", "yes", "1"}
            elif kind == "string" and type(value) in {int, float}:
                value = str(value)
            if kind != "string" and key in self.optional and not self._fits(key, value):
                notes.append(f"{key} was left out: it must be " + ("a whole number" if kind == "integer" else "true or false"))
                continue
            tidy[key] = value
        missing = [key for key in self.fields if key not in tidy and key not in self.optional]
        if len(missing) == 1 and len(extra) == 1:
            (name, value), = extra.items()
            if self._fits(missing[0], value):
                tidy[missing[0]] = value
                notes.append(f"{str(name)[:40]} was taken as {missing[0]}")
                extra = {}
        if extra and not [key for key in missing if key not in tidy]:
            notes.append("ignored, since this tool does not have them: " + ", ".join(str(key)[:40] for key in list(extra)[:5]))
            extra = {}
        return tidy | extra, notes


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
RUN = "shell.run"  # the tool that runs one terminal command
# Tryout mode's short shelf. With 35 tools a small free model took the wrong one in 5 of its first 10 calls and
# reached for the terminal when it had said it would use the browser (Grandpa's Santa run, 2026-12-25).
FIRST = ("shell.run", "file.write", "file.read", "file.patch", "file.list", "web.search", "web.fetch", "browser.open",
         "picture.look", "picture.make", "video.make",
         "plan.update", "memory.save", "memory.search", "agent.run", "agent.start", "agent.wait", "skill.list", "skill.load", "skill.save",
         "shell.start", "shell.output", "shell.stop", "tools.more")
# Kept off the shelf, in plain words. A model asks for one with MORE (Grandpa, 2026-12-25: "hey, we've got more
# tools ... if you need something, just ask") and has it from its next step on.
SPARE = {
    "file.find": "find files by a name pattern", "file.grep": "search for text inside many files",
    "file.search": "search for text in one file", "file.move": "move or rename a file", "file.delete": "delete a file",
    "file.diff": "preview and compare a change before writing it", "file.page": "read a long file page by page",
    "file.line": "read one exact line of a file", "file.rank": "find the places in source code that fit some words best",
    "file.rank_language": "find the places in source code of one programming language",
    "python.symbols": "find python functions and classes", "python.imports": "list the imports of a python file",
    "shell.input": "type into a running background program and answer its questions",
    "memory.forget": "delete or forget a saved note", "agent.message": "send a message to a helper that is still working",
    "agent.inbox": "read the messages helpers sent you"}
MORE = "tools.more"
APP = "app."          # a connected app's tool (connected_apps.py)
_ADD_AT_ONCE = 4
_APP_AT_ONCE = 12     # an app asked for by its name brings its tools together
_APPS_SHOWN = 8       # this many connected tools or fewer are simply on the list


class Offered(list):
    """The tool schemas shown to a model, and the names it may call though they are not shown."""
    def __init__(self, items, also=()):
        super().__init__(items)
        self.also = tuple(also)


def more_spec(broker):
    """The tool that hands out the tools kept off the short shelf. It grants nothing: each is the seat's already."""
    def words(text):
        return {word[:5] for word in re.findall(r"[a-z]{3,}", text.lower())} - {"the", "and", "file", "files", "tool", "tools",
                                                                               "need", "want", "with", "for", "some", "one"}

    async def more(need=None):
        spare = {name: about for name, about in (SPARE | broker.connected()).items() if name in broker.specs}
        asked = (need or "").lower().replace("_", ".")
        fits, most = [name for name in spare if name.replace("_", ".") in asked.split()], _ADD_AT_ONCE
        for app in {name.split(".")[1] for name in spare if name.startswith(APP)} if not fits else ():
            if set(app.split("_")) <= set(re.findall(r"[a-z0-9]+", asked)):
                spare = {name: about for name, about in spare.items() if name.startswith(f"{APP}{app}.")}
                fits, most = list(spare), _APP_AT_ONCE
                asked = " ".join(set(re.findall(r"[a-z0-9]+", asked)) - set(app.split("_")))
                break
        if not fits or len(fits) > most:
            score = {name: len(words(asked) & words(name + " " + about)) for name, about in spare.items()}
            best = max(score.values(), default=0)
            fits = [name for name in spare if best and score[name] == best]
        if not fits or len(fits) > most:
            return {"added": [], "there are": {name: about[:120] for name, about in spare.items()},
                    "note": "ask again with one of these names to have it on your list"}
        return {"added": [{"name": name, "does": broker.specs[name].description,
                           "takes": broker.specs[name].schema()["parameters"]["properties"]} for name in fits],
                "note": "on your list from your next step on"}
    return ToolSpec(MORE, "Your list of tools is kept short; there are more. Ask here when none on the list fits: say what "
                          "you need in a few words, such as 'rename a file' or 'type into a running program', and the tools "
                          "that fit are on your list from your next step on. Leave need out to see all their names.",
                    {"need": 200}, "files:read", "allow", more, optional=frozenset({"need"}))


def asked_for(events):
    """The SPARE tools a task's record shows it asked for."""
    names = set()
    for event in events:
        payload = event["payload"]
        if event["kind"] == "tool_result" and payload.get("name") == MORE and payload.get("status") == "ok":
            try:
                names |= {item["name"] for item in json.loads(payload["content"])["added"]}
            except (KeyError, TypeError, ValueError):
                continue  # an odd or shortened record adds nothing
    return {name for name in names if name in SPARE or str(name).startswith(APP)}


_PLACES = frozenset({"path", "directory", "source", "destination"})


def _inside(value):
    """A path as the terminal shows it, as the file tools take it; anything else is left alone, so what
    leads out of the workspace is still judged, and refused, by the workspace itself."""
    if type(value) is not str:
        return value
    place = value
    if place == "/workspace" or place.startswith("/workspace/"):
        place = place[len("/workspace"):].lstrip("/")
    while place.startswith("./"):
        place = place[2:].lstrip("/")
    return value if value and not value.strip("/") else place.rstrip("/") or "."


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
        self.connected = dict  # {tool: about} of the connected apps' tools, when there are any (connected_apps.py)
        self.near = frozenset()  # the few of them that stay on the list however many there are

    def catalog(self, scopes, asked=()):
        """The tools a model is offered. In tryout mode with a terminal, a short shelf (FIRST, then the rest):
        SPARE tools are shown once the model asked for them (asked_for), and a call to one runs either way."""
        granted = [spec for spec in self.specs.values() if spec.scope in scopes and spec.risk in {"allow", "ask"}]
        run = self.specs.get(RUN)
        if not self.free or OPEN_SEAT not in scopes or run not in granted:
            return [spec.schema() for spec in granted]
        place = {name: index for index, name in enumerate(FIRST)}
        apps = [spec.name for spec in granted if spec.name.startswith(APP)]
        spare = set(SPARE) | (set(apps) - self.near if len(apps) > _APPS_SHOWN else set())
        away = {spec.name for spec in granted if spec.name in spare and spec.name not in asked}
        shelf = sorted((spec for spec in granted if spec.name not in away), key=lambda spec: place.get(spec.name, len(place)))
        return Offered((spec.schema() for spec in shelf), also=sorted(away))

    def tidied(self, call, scopes):
        """(the call as its tool can take it, what was changed). A terminal command handed to another shell
        tool, or to a tool that does not exist, is run as the command it plainly is; nothing else changes
        tools, and policy judges the call that will run. An unknown tool's other calls are left as they came."""
        spec, run = self.specs.get(call.name), self.specs.get(RUN)
        if (run is not None and run.scope in scopes and isinstance(call.arguments, dict)
                and type(call.arguments.get("command")) is str
                and (spec is None or call.name.startswith("shell.") and "command" not in spec.fields)):
            arguments, notes = run.tidied(call.arguments)
            return replace(call, name=RUN, arguments=arguments), [
                f"{call.name} does not take a command, so it was run with {RUN}", *notes]
        if spec is None:
            return call, []
        arguments, notes = spec.tidied(call.arguments)
        if spec.scope.startswith("files:") and isinstance(arguments, dict):
            # The terminal calls this folder /workspace; the file tools count from inside it.
            inside = {key: _inside(value) if key in _PLACES else value for key, value in arguments.items()}
            if inside != arguments:
                arguments, notes = inside, [*notes, "file tools count from inside /workspace, so the path was read that way"]
        return replace(call, arguments=arguments), notes

    def refusal(self, call, scopes):
        """Why evaluate() denies this call, in words for the model that made it."""
        spec = self.specs.get(call.name)
        if spec is None or spec.scope not in scopes or spec.risk not in {"allow", "ask"}:
            return "there is no tool by that name; the tools are " + ", ".join(
                sorted(name for name, one in self.specs.items() if one.scope in scopes))
        return spec.problem(call.arguments) or "the operator did not allow it"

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
