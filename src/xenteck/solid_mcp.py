"""The seat's MCP peers in the solid room: each peer runs on the room machine, never on the bench.

Every tool "mcp.<peer>.<tool>" keeps the light room's name, description, fields, scope
("mcp:<peer>"), risk (the operator approves each call unless the file marks the tool "allow"),
input-schema pin and result (P9 in docs/SOLID_ROOM.md). What changes is where the peer runs. In
the solid room the operator's --seat-mcp file names each peer's command, arguments and working
folder ON THE ROOM; for each call the bench starts the peer there through
room_channel.RoomChannel.peer (key-pinned SSH), as the room's ordinary account, in a session of
its own, and speaks MCP with it over that SSH connection (P3, P4). No peer process runs under the
bench's account. Subagents and the reviewer never get MCP scopes, as in the light room.

The contract checks are the light room's own code (mcp_local.approved_call): the arguments are
checked, the peer's listing is read and bounded, the advertised input schema must match the pin
the operator reviewed, and the hold is checked again just before the call is sent. What the peer
returns is data, bounded as in the light room, and only the operator's description reaches the
model. A light-room peer runs with the operator's trust on the bench, so its files must sit
outside the workspace the seat can write; a room peer runs as the room's account, the same
account as the seat's shell, so the room refuses to start one whose command, working folder or
argument paths that account could change (the helper's op_peer): the seat cannot rewrite the
program the operator reviewed.

The peer is a job on the room. When the call ends (answered, refused, failed, timed out,
cancelled or held), the bench closes its side, the room kills the peer and every process it
started, and the bench then has the room confirm that no process of the job is left
(RoomChannel.stop_confirmed). When the room does not confirm that, the call raises
RoomUnconfirmed (outcome_unknown), so the engine leaves the lease unverified for signed review, as
it does for the solid shell and browser. The room ends the peer by itself after the peer's time
limit plus ROOM_SECONDS, so a bench that goes away leaves nothing running there.

The time limit of each tool is the light one plus ROOM_SECONDS for the SSH round trips. The peer
gets no network from the bench: the room's own network rules apply to it (P7); the task's
allow-list gateway is for the seat's shell.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
import math

from .governed_surface import check_connector, peer_enrollment_field, peer_operation
from .room_channel import RoomChannel, RoomError, RoomRefused, new_job_id
from .seat_mcp import SeatMcp

ROOM_SECONDS = 30


def lifetime(timeout):
    """How long the room lets a peer live for one call: its own time limit plus the round trips."""
    return int(math.ceil(timeout)) + ROOM_SECONDS


@asynccontextmanager
async def room_stdio(stream):
    """The MCP SDK's stdio transport over a PeerStream: newline-delimited JSON-RPC both ways, as the
    SDK's own stdio_client reads and writes a local process. Yields (read_stream, write_stream) for
    ClientSession. Every line the peer writes is parsed as data; a line that is not a JSON-RPC
    message reaches the session as an exception, as in the SDK."""
    import anyio
    from mcp import types
    from mcp.shared.message import SessionMessage

    incoming_writer, incoming = anyio.create_memory_object_stream(0)
    outgoing, outgoing_reader = anyio.create_memory_object_stream(0)

    async def from_peer():
        try:
            async with incoming_writer:
                while True:
                    line = await stream.reader.readline()
                    if not line.endswith(b"\n"):
                        return  # the peer's output ended (a last unfinished line is not a message)
                    try:
                        message = types.JSONRPCMessage.model_validate_json(line)
                    except Exception as exc:
                        await incoming_writer.send(exc)
                        continue
                    await incoming_writer.send(SessionMessage(message))
        except (anyio.ClosedResourceError, anyio.BrokenResourceError, ValueError):
            await anyio.lowlevel.checkpoint()

    async def to_peer():
        try:
            async with outgoing_reader:
                async for session_message in outgoing_reader:
                    text = session_message.message.model_dump_json(by_alias=True, exclude_none=True)
                    stream.writer.write((text + "\n").encode("utf-8"))
                    await stream.writer.drain()
        except (anyio.ClosedResourceError, anyio.BrokenResourceError, BrokenPipeError, ConnectionResetError):
            await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as group:
        group.start_soon(from_peer)
        group.start_soon(to_peer)
        try:
            yield incoming, outgoing
        finally:
            group.cancel_scope.cancel()
            for end in (incoming, outgoing, incoming_writer, outgoing_reader):
                await end.aclose()


@asynccontextmanager
async def room_session(channel, command, args, cwd, seconds, started=None):
    """An MCP ClientSession with a peer started on the room for this one use. On leaving, whatever
    happened, the room stops the peer and every process it started and confirms that none is left
    (RoomUnconfirmed otherwise); a room that refused the bench ran nothing and needs no stop.
    started, when given, gets {"job", "uid", "pid"} as the room reported the start."""
    from mcp import ClientSession

    job, stream = new_job_id(), None
    try:
        stream = await channel.peer(job, command, list(args), cwd, seconds)
        facts = await stream.ready()
        if "error" in facts:
            raise RoomError(facts["error"])  # the room's own sentence: it did not start the peer
        if started is not None:
            started.append({"job": job, "uid": facts["uid"], "pid": facts["pid"]})
        async with room_stdio(stream) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                yield session
    except RoomRefused:
        if stream is not None:  # the room refused the bench's connection: nothing ran there
            stream.kill()
            stream = None
        raise
    finally:
        if stream is not None:
            await _to_the_end(_confirm(channel, stream, job))


async def _confirm(channel, stream, job):
    """Close the bench's side, wait for the room's last word, then have the room stop the job and
    remove its folder. Raises RoomUnconfirmed when the room does not confirm no process is left."""
    await stream.finish()
    await channel.stop_confirmed(job)


async def _to_the_end(coroutine):
    """Run coroutine to its end even if the caller is cancelled meanwhile; then re-raise the cancel."""
    task = asyncio.ensure_future(coroutine)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


@dataclass(frozen=True)
class RoomPeer:
    """One operator-approved peer on the room, for one call; LocalPeer's contract, on the room.
    Construction is operator-only. Never use a command from model or tool content."""
    channel: RoomChannel
    command: str
    args: tuple[str, ...]
    allowed_tools: frozenset[str]
    timeout: float = 8.0
    cwd: str = "/"
    started: list | None = field(default=None, compare=False, repr=False)
    _enrollment: tuple | None = peer_enrollment_field()

    def __post_init__(self):
        if not isinstance(self.channel, RoomChannel) or not 0 < self.timeout <= 30:
            raise ValueError("configure a room channel and a bounded timeout")

    @peer_operation
    async def call(self, name, arguments, *, expected_input_schema_sha256=None, before_call=None):
        from .mcp_local import approved_call, checked_call_input
        if name not in self.allowed_tools:
            raise PermissionError("MCP tool not approved by operator")
        arguments = checked_call_input(name, arguments, expected_input_schema_sha256)
        await self.channel.check()
        failure, result = None, None
        async with asyncio.timeout(self.timeout):
            check_connector()
            async with room_session(self.channel, self.command, self.args, self.cwd, lifetime(self.timeout),
                                    self.started) as session:
                failure, result = await approved_call(session, name, arguments,
                                                      expected_input_schema_sha256=expected_input_schema_sha256,
                                                      before_call=before_call)
        if failure:
            raise ValueError(failure)
        return result


class SolidMcp(SeatMcp):
    """SeatMcp with every peer on the room: same tools, a RoomPeer per call."""

    def __init__(self, channel, peers, engine=None):
        if not isinstance(channel, RoomChannel):
            raise ValueError("the solid room's MCP peers need a room channel")
        super().__init__(peers, engine)
        self.channel = channel
        self.started = []  # each peer start, as the room reported it (evidence for tests)

    def specs(self):
        return [replace(spec, timeout=spec.timeout + ROOM_SECONDS) for spec in super().specs()]

    def client(self, config, tool):
        return RoomPeer(self.channel, config["command"], tuple(config["args"]), frozenset({tool}),
                        config["timeout"], config["cwd"], self.started)

    def kept(self, exc):
        """The room's own failures leave as they are: RoomUnconfirmed carries outcome_unknown for the
        engine, and a refusal or an unreachable room is the room's word, not the peer's."""
        return exc if isinstance(exc, RoomError) else None
