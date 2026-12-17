"""The seat's file tools in the solid room: the light room's own file code, run on the room machine.

file.read, file.search, file.diff, file.patch, file.write, file.move, file.delete, file.list,
file.grep, file.rank, file.rank_language, file.line, file.page, python.symbols, python.imports and
file.find keep the light room's names, fields, scopes and risks (P9 in docs/SOLID_ROOM.md). What changes is
where they act: the room's workspace folder, as the room's ordinary account, through
room_channel.RoomChannel (key-pinned SSH), never the operator's machine (P3, P4).

The path rules are the light room's by construction, not by imitation: every call sends the
light room's own file modules (workspace.py and the standard-library-only modules it uses, plus
seat_find.py) to the room helper, which loads them from memory under the room's
`/usr/bin/python3 -I -S`, builds the light room's Workspace on the room's workspace folder and runs
the tool's own handler there. So the same names are refused (parent and absolute paths, NUL,
links followed nowhere, hard-linked files, .env, .git, .ssh, .aws, .codex), with the same limits
and the same results. Those modules need Python 3.11 or newer on the room (tomllib); an older
room says so and runs nothing.

What the room answers is the room's word (SOLID_ROOM.md, "Not promised"): the bench parses it as
data and runs nothing it sends. A tool's own refusal comes back as the light room's exception
class (ValueError, FileNotFoundError and the other built-in ones in RAISED); any other class
name becomes RoomError, so a room can never raise the engine's own GovernanceHeld or
TaskCancelled on the bench. There is no fallback: when the room is not configured, not
reachable or refused, the tool fails and nothing is read or written anywhere.

The hold is checked just before each call is sent (governed_surface.check_connector). A write
(file.write, file.patch, file.move, file.delete) whose call was sent but whose answer never came
may have landed: it raises RoomUnconfirmed (outcome_unknown), so the engine keeps its lease for signed review.

Each tool's time limit is the light one plus ROOM_SECONDS for the SSH round trip to another
machine; the room's answer is bounded by room_channel.FILES_REPLY_BYTES.
"""
from dataclasses import replace
from importlib.resources import files as package_files

from .governed_surface import check_connector
from .room_channel import RoomChannel, RoomError, RoomRefused, RoomUnavailable, RoomUnconfirmed

TOOLS = frozenset({"file.read", "file.search", "file.diff", "file.patch", "file.write", "file.move", "file.delete",
                   "file.list", "file.grep", "file.rank", "file.rank_language", "file.line", "file.page",
                   "python.symbols", "python.imports", "file.find"})
WRITES = frozenset({"file.patch", "file.write", "file.move", "file.delete"})
# The light room's file tools, standard library only: sent to the room with every call.
MODULES = ("policy", "edit_check", "source_discovery", "source_line", "source_page", "source_rank",
           "python_navigation", "workspace", "seat_find")
ROOM_SECONDS = 30
RAISED = {kind.__name__: kind for kind in (
    ValueError, TypeError, KeyError, LookupError, OSError, FileNotFoundError, FileExistsError, IsADirectoryError,
    NotADirectoryError, PermissionError, BlockingIOError, InterruptedError, RecursionError, UnicodeError)}


def bundle(names=MODULES):
    """The light room's file modules (or the named ones), as the bench has them, by module name."""
    root = package_files("xenteck")
    return {name: root.joinpath(name + ".py").read_text(encoding="utf-8") for name in names}


def raised(name, message):
    """The exception a room's refusal stands for: the light room's built-in class, or RoomError."""
    message = str(message)[:500]
    if name == "UnicodeDecodeError":
        return UnicodeDecodeError("utf-8", b"", 0, 1, message)
    kind = RAISED.get(name)
    return kind(message) if kind is not None else RoomError(f"{str(name)[:80]}: {message}")


class SolidFiles:
    def __init__(self, channel, readonly=()):
        if not isinstance(channel, RoomChannel):
            raise ValueError("the solid room's file tools need a room channel")
        self.channel, self.readonly = channel, tuple(sorted(readonly))
        self.modules = bundle()

    def serve(self, specs):
        """The same list with every light file tool served by the room: same name, description,
        fields, types, scope and risk; a handler that acts only on the room."""
        return [replace(spec, handler=self.handler(spec.name, spec.timeout + ROOM_SECONDS),
                        timeout=spec.timeout + ROOM_SECONDS) if spec.name in TOOLS else spec for spec in specs]

    def handler(self, name, seconds):
        async def call(**args):
            await self.channel.check()
            check_connector()
            try:
                reply = await self.channel.files(name, args, self.modules, self.readonly, seconds=seconds)
            except RoomRefused:
                raise
            except RoomUnavailable:
                if name in WRITES:
                    raise RoomUnconfirmed("could not confirm whether the write reached the room") from None
                raise
            if "result" in reply:
                return reply["result"]
            raise raised(reply["raised"], reply["message"])
        return call
