"""The seat's MCP peers in the solid room (run plan v7 A9; docs/SOLID_ROOM.md).

Pass line (RealSolidMcp, opt-in, against a test room):
"MCP peers, solid room: the seat's operator-approved peer tool ran on a peer started on the room as
the room's account, never under the bench's, after the operator's approval and with the pinned
schema checked; a changed schema and a peer the room's account could change were refused before
any call; a hold during a call stopped the peer and every process it started, and nothing of it
was left on the room."

Pass line (RealSolidSkills, opt-in, against a test room):
"Skills, solid room: the project's skills were listed and read in the room's workspace by the
light room's own skill code, as the room's account; the operator's skills were read on the bench;
a skill only in the bench's checkout was not seen; a name in both places was named a collision as
in the light room."

SolidMcpWiring runs everywhere and needs no room: with --seat-room, the --seat-mcp file names
each peer's paths on the room, and every mcp.<peer>.<tool> keeps the light tool's name, fields,
scope, risk and description (P9), with the light time limit plus the room's round trips; the
room's own failures leave the call as they are (RoomUnconfirmed keeps outcome_unknown).

RoomHelperPeer runs the room helper's peer operation on this machine as this account, with
/bin/sh standing in for the SSH client (Fixture-tested: no second account, no sshd): the peer's
input and output relayed, every process it started stopped when the bench closes its side or its
time runs out, and the refusals of a peer this account could change or that is not there.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock
from uuid import uuid4

try:
    import mcp  # noqa: F401
    from xenteck.mcp_tool_review import input_contract
except ImportError:
    mcp = None

from test_solid_browser import StandIn, alive, operator_files
from test_solid_shell import _room_processes
from xenteck import room_channel as room
from xenteck.cli import build_runtime
from xenteck.engine import Engine
from xenteck.governance import GovernanceHeld
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import Broker
from xenteck.seat_mcp import SeatMcp, SeatMcpError, load
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

if mcp is not None:
    from xenteck.solid_mcp import ROOM_SECONDS, RoomPeer, SolidMcp, lifetime
from xenteck.seat_skills import LIST, LOAD, SeatSkills
from xenteck.solid_skills import SolidSkills

PASS = ("MCP peers, solid room: the seat's operator-approved peer tool ran on a peer started on the room as the "
        "room's account, never under the bench's, after the operator's approval and with the pinned schema "
        "checked; a changed schema and a peer the room's account could change were refused before any call; a "
        "hold during a call stopped the peer and every process it started, and nothing of it was left on the room.")
NON_ROOT = hasattr(os, "geteuid") and os.geteuid() != 0
SKILLS_PASS = ("Skills, solid room: the project's skills were listed and read in the room's workspace by the light "
               "room's own skill code, as the room's account; the operator's skills were read on the bench; a skill "
               "only in the bench's checkout was not seen; a name in both places was named a collision as in the "
               "light room.")
PEER = Path(__file__).with_name("room_mcp_peer.py")
SCHEMA = {"type": "object", "properties": {"term": {"type": "string", "maxLength": 64}},
          "required": ["term"], "additionalProperties": False}
# A peer that needs no file: it starts a child that leaves its session, then echoes its input.
ECHO = ("import subprocess, sys\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)', sys.argv[1] + '-child'],"
        " start_new_session=True)\n"
        "for line in sys.stdin:\n"
        "    sys.stdout.write(line)\n"
        "    sys.stdout.flush()\n")


def call(name, **arguments):
    return (ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done"))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class Seat:
    def __init__(self, script):
        self.script = script

    async def generate(self, messages, tools, settings):
        for event in self.script.get(settings.prior_turns, say("done")):
            yield event


def operator_file(folder, command, args, cwd="/", risk="ask", timeout=8):
    """The operator's private --seat-mcp file, naming one peer by its paths on the room."""
    body = {"version": 1, "peers": {"notes": {"command": command, "args": args, "cwd": cwd, "timeout": timeout,
                                              "tools": {"lookup": {"description": "Look up a term in the team notes",
                                                                   "arguments": {"term": 64},
                                                                   "pin": input_contract("lookup", SCHEMA)[1],
                                                                   "risk": risk}}}}}
    path = folder / f"seat-mcp-{uuid4().hex[:8]}.json"
    path.write_text(json.dumps(body))
    path.chmod(0o600)
    return path


@unittest.skipIf(mcp is None, "requires the optional MCP SDK")
class SolidMcpWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-mcp-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.keys, known, identity = operator_files(self.root)
        self.work = self.root / "work"
        self.work.mkdir()
        self.settings = self.keys / "room.json"
        self.settings.write_text(json.dumps({"host": "127.0.0.1", "port": 2222, "user": "room",
                                             "known_hosts": str(known), "identity": str(identity),
                                             "test_room": True, "network": "closed"}))
        self.settings.chmod(0o600)
        # Paths on the room: the bench has no such files.
        self.file = operator_file(self.keys, "/opt/room-only/python3", ["-I", "/opt/room-only/peer.py", "valid", "m"],
                                  cwd="/opt/room-only")

    def runtime(self, name, **options):
        return build_runtime(self.root / f"{name}.sqlite", Workspace(self.work), seat_budget="open", **options)

    def test_with_the_room_each_peer_is_the_rooms_and_keeps_the_light_tool(self):
        _, engine = self.runtime("solid", seat_room=str(self.settings), seat_mcp=str(self.file))
        spec = engine.broker.specs["mcp.notes.lookup"]
        self.assertFalse(spec.description.startswith("Not available in the solid room"))
        light = SeatMcp(load(self.file, self.work, room=True)).specs()[0]
        self.assertEqual((spec.name, spec.fields, spec.types, spec.optional, spec.scope, spec.risk, spec.description),
                         (light.name, light.fields, light.types, light.optional, "mcp:notes", "ask", light.description))
        self.assertEqual(spec.timeout, light.timeout + ROOM_SECONDS)
        self.assertEqual(lifetime(8.0), 8 + ROOM_SECONDS)
        self.assertEqual(engine.mcp_scopes, ("mcp:notes",))
        with self.assertRaises(ValueError):  # the light room still needs the peer on this machine
            self.runtime("light", seat_mcp=str(self.file))
        _, plain = self.runtime("plain", seat_room=str(self.settings))
        self.assertNotIn("mcp.notes.lookup", plain.broker.specs)

    def test_room_paths_are_checked_for_shape_and_the_file_stays_private_and_outside(self):
        peers = load(self.file, self.work, room=True)
        self.assertEqual(peers["notes"]["command"], "/opt/room-only/python3")
        self.assertEqual(peers["notes"]["args"], ("-I", "/opt/room-only/peer.py", "valid", "m"))
        self.assertEqual(peers["notes"]["cwd"], "/opt/room-only")
        default = operator_file(self.keys, "/usr/bin/python3", [])
        body = json.loads(default.read_text())
        del body["peers"]["notes"]["cwd"]
        default.write_text(json.dumps(body))
        self.assertEqual(load(default, self.work, room=True)["notes"]["cwd"], "/")
        for command, args, cwd in (("python3", [], "/"), ("/opt/../bin/python3", [], "/"), ("/opt/py 3", [], "/"),
                                   ("/usr/bin/python3", [], "relative"), ("/usr/bin/python3", [], "/a/../b"),
                                   ("/usr/bin/python3", ["x\0y"], "/"), ("/usr/bin/python3", ["a"] * 33, "/")):
            with self.subTest(command=command, cwd=cwd), self.assertRaises(ValueError):
                load(operator_file(self.keys, command, args, cwd), self.work, room=True)
        inside = self.work / "seat-mcp.json"
        shutil.copy(self.file, inside)
        inside.chmod(0o600)
        with self.assertRaises(ValueError):  # the seat can write the workspace
            load(inside, self.work, room=True)
        self.file.chmod(0o666)
        with self.assertRaises(ValueError):
            load(self.file, self.work, room=True)

    def test_the_rooms_own_failures_leave_the_call_as_they_are(self):
        channel = room.RoomChannel(room.RoomSettings.load(self.settings))
        tools = SolidMcp(channel, load(self.file, self.work, room=True))
        self.assertIsInstance(tools.client(tools.peers["notes"], "lookup"), RoomPeer)

        class Failing:
            def __init__(self, exc):
                self.exc = exc

            async def call(self, *args, **kwargs):
                raise self.exc

        for raised, expected in ((room.RoomUnconfirmed("could not confirm"), room.RoomUnconfirmed),
                                 (room.RoomRefused("refused"), room.RoomRefused),
                                 (room.RoomError("the room's account could change it"), room.RoomError),
                                 (ValueError("peer text"), SeatMcpError), (TimeoutError(), SeatMcpError)):
            with self.subTest(raised=type(raised).__name__), \
                    mock.patch.object(SolidMcp, "client", lambda self, config, tool: Failing(raised)), \
                    self.assertRaises(expected) as caught:
                asyncio.run(tools.call("notes", "lookup", {"term": "x"}))
            self.assertIs(type(caught.exception), expected)
        with mock.patch.object(SolidMcp, "client", lambda self, config, tool: Failing(room.RoomUnconfirmed("x"))), \
                self.assertRaises(room.RoomUnconfirmed) as caught:
            asyncio.run(tools.call("notes", "lookup", {"term": "x"}))
        self.assertTrue(caught.exception.outcome_unknown)

    def test_every_session_has_the_room_confirm_its_stop_even_when_cancelled(self):
        from xenteck.solid_mcp import room_session

        class Stream:
            def __init__(self, ready):
                self.reader = asyncio.StreamReader()  # the peer never answers
                self.sent, self.calls, self._ready = bytearray(), [], ready
                self.writer = self

            def write(self, data):
                self.sent += data

            async def drain(self):
                pass

            async def ready(self):
                if isinstance(self._ready, BaseException):
                    raise self._ready
                return self._ready

            async def finish(self):
                self.calls.append("finish")

            def kill(self):
                self.calls.append("kill")

        class Channel:
            def __init__(self, ready, stop=None):
                self.ready, self.stop, self.stopped, self.stream = ready, stop, [], None

            async def peer(self, job, command, args, cwd, seconds):
                self.job, self.stream = job, Stream(self.ready)  # made in the running loop
                return self.stream

            async def stop_confirmed(self, job):
                self.stopped.append(job)
                if self.stop is not None:
                    raise self.stop

        async def cancelled(channel):
            async def use():
                async with room_session(channel, "/usr/bin/python3", (), "/", 10) as session:
                    await session.initialize()
            task = asyncio.ensure_future(use())
            while not (channel.stream and b"initialize" in channel.stream.sent) and not task.done():
                await asyncio.sleep(0.01)
            task.cancel()
            await task

        channel = Channel({"uid": 1, "pid": 2})
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(cancelled(channel))
        self.assertEqual((channel.stream.calls, channel.stopped), (["finish"], [channel.job]))
        channel = Channel({"uid": 1, "pid": 2}, stop=room.RoomUnconfirmed("not confirmed"))
        with self.assertRaises(room.RoomUnconfirmed):  # outcome unknown wins over the cancel
            asyncio.run(cancelled(channel))
        self.assertEqual(channel.stopped, [channel.job])
        channel = Channel({"error": "the room has no executable peer command at that path"})
        with self.assertRaises(room.RoomError):
            asyncio.run(cancelled(channel))
        self.assertEqual((channel.stream.calls, channel.stopped), (["finish"], [channel.job]))
        channel = Channel(room.RoomRefused("the room refused the bench's key"))  # nothing ran on the room
        with self.assertRaises(room.RoomRefused):
            asyncio.run(cancelled(channel))
        self.assertEqual((channel.stream.calls, channel.stopped), (["kill"], []))


def skill_text(name, description, body):
    return f"---\nname: {name}\ndescription: {description}\n---\n{body}\n"


@unittest.skipUnless(hasattr(os, "geteuid"), "needs POSIX")
class SolidSkillsWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-skills-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.keys, known, identity = operator_files(self.root)
        self.work = self.root / "work"
        self.work.mkdir()
        self.installed = self.root / "installed"
        self.installed.mkdir(mode=0o700)
        self.settings = self.keys / "room.json"
        self.settings.write_text(json.dumps({"host": "127.0.0.1", "port": 2222, "user": "room",
                                             "known_hosts": str(known), "identity": str(identity),
                                             "test_room": True, "network": "closed"}))
        self.settings.chmod(0o600)

    def test_with_the_room_the_skill_tools_are_kept_with_the_light_contract(self):
        _, engine = build_runtime(self.root / "solid.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings), seat_skills=str(self.installed))
        light = {spec.name: spec for spec in SeatSkills(Workspace(self.work), str(self.installed)).specs()}
        for name in (LIST, LOAD):
            with self.subTest(name):
                spec = engine.broker.specs[name]
                self.assertFalse(spec.description.startswith("Not available in the solid room"))
                self.assertIsInstance(spec.handler.__self__, SolidSkills)
                self.assertEqual((spec.name, spec.fields, spec.scope, spec.risk, spec.description),
                                 (light[name].name, light[name].fields, light[name].scope, light[name].risk,
                                  light[name].description))
                self.assertEqual(spec.timeout, light[name].timeout + ROOM_SECONDS)


@unittest.skipUnless(NON_ROOT and Path("/usr/bin/python3").exists(), "needs /usr/bin/python3 and a non-root account")
class RoomHelperPeer(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-room-peer-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.stand_in = StandIn(self.root)
        self.marker = "xt-room-peer-" + uuid4().hex[:8]

    def tearDown(self):
        for pid in alive(self.marker):
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass

    async def start(self, channel, seconds, args=None):
        job = room.new_job_id()
        stream = await channel.peer(job, "/usr/bin/python3", args or ["-I", "-S", "-c", ECHO, self.marker], "/",
                                    seconds)
        return job, stream, await asyncio.wait_for(stream.ready(), 20)

    def test_the_peers_input_and_output_are_relayed_and_every_process_it_started_ends_with_it(self):
        async def scenario(channel, seconds, close):
            job, stream, facts = await self.start(channel, seconds)
            stream.writer.write(b'{"jsonrpc": "2.0", "method": "ping", "id": 1}\n')
            await stream.writer.drain()
            echoed = await asyncio.wait_for(stream.reader.readline(), 10)
            await self.until(lambda: len(alive(self.marker)) == 2, "the peer and its child")
            if close:
                stream.close()
            else:  # the bench keeps its side open: the room's own time limit ends the peer
                await asyncio.wait_for(asyncio.shield(stream.demux), seconds + 10)
            end = await stream.finish(seconds + 10)
            await channel.stop_confirmed(job)
            return facts, echoed, end

        with self.stand_in as channel:
            facts, echoed, end = asyncio.run(scenario(channel, 60, close=True))
            self.assertEqual(facts["uid"], os.getuid())
            self.assertEqual(echoed, b'{"jsonrpc": "2.0", "method": "ping", "id": 1}\n')
            self.assertEqual((end["remaining"], end["timed_out"]), (0, False))
            self.assertEqual(alive(self.marker), [], "a process the peer started is still alive")
            self.assertEqual(self.stand_in.jobs(), [])
            _, _, end = asyncio.run(scenario(channel, 2, close=False))
            self.assertEqual((end["remaining"], end["timed_out"]), (0, True))
            self.assertEqual(alive(self.marker), [])
            self.assertEqual(self.stand_in.jobs(), [])

    def test_a_peer_this_account_could_change_or_that_is_not_there_never_starts(self):
        # The stand-in's "room account" is this account, which owns this test's folders.
        script = self.root / "peer.py"
        ran = self.root / "RAN"
        script.write_text(f"open({str(ran)!r}, 'w').write('ran')\n")
        script.chmod(0o755)
        mine = self.root / "mine"
        mine.mkdir()
        shown = self.root / "python3"
        shown.symlink_to("/usr/bin/python3")
        cases = [
            (str(script), [], "/", "the room's account could change the peer's command, working folder or argument "
                                   "paths"),
            ("/usr/bin/python3", ["-I", str(script)], "/", "the room's account could change the peer's command, "
                                                           "working folder or argument paths"),
            ("/usr/bin/python3", ["-I", "--config=" + str(script)], "/", "the room's account could change the "
                                                                         "peer's command, working folder or "
                                                                         "argument paths"),
            ("/usr/bin/python3", ["-I", "-c", "pass"], str(mine), "the room's account could change the peer's "
                                                                  "command, working folder or argument paths"),
            (str(shown), ["-I", "-c", "pass"], "/", "the room's account could change the peer's command, working "
                                                    "folder or argument paths"),
            (str(self.root / "absent"), [], "/", "the room has no executable peer command at that path"),
            ("/usr/bin/python3", [], str(self.root / "absent"), "the peer's working folder is not a folder on the room"),
        ]

        async def refused(channel, command, args, cwd):
            job = room.new_job_id()
            stream = await channel.peer(job, command, args, cwd, 20)
            facts = await asyncio.wait_for(stream.ready(), 20)
            await stream.finish()
            await channel.stop_confirmed(job)
            return facts

        with self.stand_in as channel:
            for command, args, cwd, sentence in cases:
                with self.subTest(command=command, args=args, cwd=cwd):
                    self.assertEqual(asyncio.run(refused(channel, command, args, cwd)), {"error": sentence})
                    self.assertFalse(ran.exists())
                    self.assertEqual(self.stand_in.jobs(), [])

    def test_the_bench_refuses_paths_that_are_not_plain(self):
        async def scenario(channel):
            for command, args, cwd in (("python3", [], "/"), ("/usr/bin/python3", [], "/a/../b"),
                                       ("/usr/bin/python3", ["a"] * 33, "/"), ("/usr/bin/py thon", [], "/"),
                                       ("/usr/bin/python3", ["x" * 1025], "/")):
                with self.subTest(command=command, cwd=cwd), self.assertRaises(ValueError):
                    await channel.peer(room.new_job_id(), command, args, cwd, 20)
            with self.assertRaises(ValueError):
                await channel.peer(room.new_job_id(), "/usr/bin/python3", [], "/", room.PEER_SECONDS + 1)

        with self.stand_in as channel:
            asyncio.run(scenario(channel))
        self.assertEqual(self.stand_in.jobs(), [])

    @staticmethod
    async def until(predicate, what, seconds=20):
        end = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > end:
                raise AssertionError(f"timed out waiting for {what}")
            await asyncio.sleep(0.05)


class Watch:
    """Every account that ran a process whose command line carries marker, while the watch was on.

    The watch reads /proc again and again, so on a busy machine a peer that answers at once can come
    and go between two readings. It therefore makes the file seen after the first whole reading that
    found such a process, whatever its account, and the peer waits for that file (room_mcp_peer.py)."""

    def __init__(self, marker, seen, pause=0.02):
        self.marker, self.uids, self.stop = marker.encode(), set(), threading.Event()
        self.seen, self.pause = seen, pause
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop.is_set():
            for name in os.listdir("/proc"):
                if not name.isdigit():
                    continue
                try:
                    if self.marker in Path(f"/proc/{name}/cmdline").read_bytes():
                        self.uids.add(os.stat(f"/proc/{name}").st_uid)
                except OSError:
                    continue
            if self.uids:
                self.seen.touch()
            self.stop.wait(self.pause)

    def __enter__(self):
        self.seen.unlink(missing_ok=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(5)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
@unittest.skipUnless(NON_ROOT and mcp is not None and Ed25519PrivateKey is not None,
                     "needs the MCP SDK, the approval extra and a non-root account")
class RealSolidMcp(unittest.TestCase):
    def setUp(self):
        env = os.environ
        self.uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.root = Path(tempfile.mkdtemp(prefix="xt-real-room-mcp-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.work = self.root / "work"
        self.work.mkdir()
        self.operator = self.root / "operator"
        self.operator.mkdir(mode=0o700)
        self.settings_file = self.operator / "room.json"
        self.settings_file.write_text(json.dumps({
            "host": env["XENTECK_TEST_ROOM_HOST"], "port": int(env["XENTECK_TEST_ROOM_PORT"]),
            "user": env["XENTECK_TEST_ROOM_USER"], "known_hosts": env["XENTECK_TEST_ROOM_KNOWN_HOSTS"],
            "identity": env["XENTECK_TEST_ROOM_IDENTITY"], "test_room": True,
            "network": env.get("XENTECK_TEST_ROOM_NETWORK", "open"), "workspace": "mcp-" + os.urandom(4).hex()}))
        self.settings_file.chmod(0o600)
        self.settings = room.RoomSettings.load(self.settings_file)
        # The operator's peer, where the room's account can read it and change nothing: a folder of the
        # bench's account in /tmp (sticky), readable by everyone.
        self.peers = Path(tempfile.mkdtemp(prefix="xt-room-mcp-peer-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.peers)
        self.peers.chmod(0o755)
        shutil.copy(PEER, self.peers / "peer.py")
        (self.peers / "peer.py").chmod(0o644)
        self.marker = "xt-room-mcp-" + uuid4().hex[:8]
        self.seen = self.peers / "seen"  # the watch makes it; the room's account can only look for it
        self.gate, self.system, self.keys = self.enroll()

    def enroll(self):
        from xenteck.governance import HoldCoordinator
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        return gate, system, keys

    def trip(self):
        from xenteck.governance import ControlCommand
        command = ControlCommand(self.system, self.gate.open_generation()["generation"], "trigger",
                                 "threshold_reached", uuid4().hex, int(time.time()) + 45)
        self.gate.submit(command, self.keys[0].sign(command.signable()))

    def tools(self, variant, script=None, risk="ask", watched=False):
        """watched: the peer stays up until a Watch has seen it, within a time limit that leaves room for that."""
        path = operator_file(self.operator, "/usr/bin/python3",
                             ["-I", str(script or self.peers / "peer.py"), variant, self.marker,
                              *([str(self.seen)] if watched else [])], risk=risk, timeout=30 if watched else 8)
        return path, SolidMcp(room.RoomChannel(self.settings), load(path, self.work, room=True))

    def engine(self, tools, script, name):
        ws = Workspace(self.work)
        engine = Engine(Ledger(self.root / f"{name}.sqlite"), ProviderRegistry({"fixture": Seat(script)}),
                        Broker([*ws.specs(), *tools.specs()]), workspace=ws.identity(), governance=self.gate)
        tools.engine = engine
        task = engine.ledger.create("look it up", scopes=("mcp:notes",), workspace=ws.identity(), profile="fixture",
                                    max_turns=10)
        return engine, task

    def results(self, engine, task):
        return [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]

    def run_task(self, engine, task):
        return asyncio.run(engine.run(task, generation=self.gate.open_generation()["generation"]))

    def test_solid_mcp_pass_line(self):
        self.assertEqual(self.settings.network, "closed", "the test room's network must be closed")
        self.assertNotEqual(self.uid, os.getuid())
        self.assertEqual(_room_processes(self.uid), [])

        # 1. The seat asks, the operator approves, the peer answers from the room as the room's account.
        path, tools = self.tools("valid", watched=True)
        engine, task = self.engine(tools, {0: call("mcp.notes.lookup", term="probe"), 1: say("found it")}, "valid")
        with Watch(self.marker, self.seen) as watch:
            row = self.run_task(engine, task)
            self.assertEqual(row["state"], "WAITING_APPROVAL")
            self.assertEqual(tools.started, [], "the peer started before the operator approved the call")
            pending = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_pending"][-1]
            engine.ledger.approve(task, pending["operation"], "allow", "operator")
            row = self.run_task(engine, task)
        self.assertEqual(row["state"], "COMPLETE")
        [result] = self.results(engine, task)
        self.assertEqual(result["status"], "ok", result)
        content = json.loads(result["content"])
        self.assertEqual((content["peer"], content["tool"], content["untrusted"]), ("notes", "lookup", True))
        self.assertEqual(content["content"], f"fixture answer (uid {self.uid})")
        self.assertEqual([start["uid"] for start in tools.started], [self.uid])
        self.assertEqual(watch.uids, {self.uid}, "a peer process ran under an account other than the room's")
        self.assertEqual(_room_processes(self.uid), [], "a process of the peer is alive on the room")
        self.assertEqual(self.gate.open_generation()["blocking"], [])
        from xenteck.seat_mcp import inspect
        listed = asyncio.run(inspect(path, "notes", "lookup", room=str(self.settings_file)))
        self.assertEqual((listed["input_schema_sha256"], listed["pin_status"]), (input_contract("lookup", SCHEMA)[1],
                                                                                 "match"))

        # 2. A changed schema is refused before any call, as in the light room.
        _, tools = self.tools("drift", risk="allow")
        engine, task = self.engine(tools, {0: call("mcp.notes.lookup", term="probe"), 1: say("done")}, "drift")
        self.assertEqual(self.run_task(engine, task)["state"], "COMPLETE")
        [result] = self.results(engine, task)
        self.assertEqual((result["status"], result["code"]), ("error", "SeatMcpError"))
        self.assertEqual(len(tools.started), 1)  # it started, listed a changed contract, and was never called
        self.assertEqual(_room_processes(self.uid), [])

        # 3. A peer the room's account could change never starts.
        channel = room.RoomChannel(self.settings)
        home = asyncio.run(self.room_text(channel, 'printf %s "$HOME"'))
        own = home + "/xt-own-peer-" + self.marker[-8:] + ".py"
        asyncio.run(self.room_text(channel, f"cp {self.peers / 'peer.py'} {own}"))
        self.addCleanup(lambda: asyncio.run(self.room_text(room.RoomChannel(self.settings),
                                                           f'rm -f {own}; rm -rf -- "$PWD"')))
        _, tools = self.tools("valid", script=own, risk="allow", watched=True)  # had it started, it would be seen
        engine, task = self.engine(tools, {0: call("mcp.notes.lookup", term="probe"), 1: say("done")}, "own")
        with Watch(self.marker, self.seen) as watch:
            self.assertEqual(self.run_task(engine, task)["state"], "COMPLETE")
        [result] = self.results(engine, task)
        self.assertEqual((result["status"], result["code"]), ("error", "RoomError"))  # the room refused it
        self.assertEqual(tools.started, [])
        self.assertEqual(watch.uids, set(), "the changeable peer ran")

        # 4. A hold during a call: the peer and the program it started are stopped on the room.
        _, tools = self.tools("hang", risk="allow")
        engine, task = self.engine(tools, {0: call("mcp.notes.lookup", term="probe"), 1: say("done")}, "hold")

        async def held():
            running = asyncio.ensure_future(engine.run(task, generation=self.gate.open_generation()["generation"]))
            end = time.monotonic() + 30
            while not alive(self.marker + "-called"):
                if time.monotonic() > end or running.done():
                    raise AssertionError("the call never reached the peer")
                await asyncio.sleep(0.05)
            self.assertEqual({os.stat(f"/proc/{pid}").st_uid for pid in alive(self.marker)}, {self.uid})
            await asyncio.to_thread(self.trip)
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(running, 60)

        asyncio.run(held())
        self.assertEqual(alive(self.marker), [], "a process of the peer is alive after the hold")
        self.assertEqual(_room_processes(self.uid), [], "a process of the seat is alive on the room after the hold")
        print(PASS)

    def test_a_peer_that_answers_at_once_is_seen_by_a_slow_watch(self):
        """The watch reads /proc only every 2 seconds here, as if the machine were very busy."""
        _, tools = self.tools("valid", risk="allow", watched=True)
        engine, task = self.engine(tools, {0: call("mcp.notes.lookup", term="probe"), 1: say("done")}, "slow")
        with Watch(self.marker, self.seen, pause=2) as watch:
            self.assertEqual(self.run_task(engine, task)["state"], "COMPLETE")
        [result] = self.results(engine, task)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(watch.uids, {self.uid})

    @staticmethod
    async def room_text(channel, command):
        class Collect:
            def __init__(self):
                self.data = bytearray()

            def feed(self, chunk):
                self.data += chunk

            def skip(self, count):
                pass
        out = Collect()
        code, _ = await channel.run(command, 30, [out])
        if code != 0:
            raise AssertionError(f"room command failed: {command}")
        return out.data.decode()


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
@unittest.skipUnless(NON_ROOT, "needs a non-root account")
class RealSolidSkills(unittest.TestCase):
    def setUp(self):
        env = os.environ
        self.root = Path(tempfile.mkdtemp(prefix="xt-real-room-skills-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.work = self.root / "work"
        self.work.mkdir()
        operator = self.root / "operator"
        operator.mkdir(mode=0o700)
        self.settings_file = operator / "room.json"
        self.settings_file.write_text(json.dumps({
            "host": env["XENTECK_TEST_ROOM_HOST"], "port": int(env["XENTECK_TEST_ROOM_PORT"]),
            "user": env["XENTECK_TEST_ROOM_USER"], "known_hosts": env["XENTECK_TEST_ROOM_KNOWN_HOSTS"],
            "identity": env["XENTECK_TEST_ROOM_IDENTITY"], "test_room": True,
            "network": env.get("XENTECK_TEST_ROOM_NETWORK", "open"), "workspace": "skills-" + os.urandom(4).hex()}))
        self.settings_file.chmod(0o600)
        self.channel = room.RoomChannel(room.RoomSettings.load(self.settings_file))
        self.installed = self.root / "installed"
        self.installed.mkdir(mode=0o700)

    def test_solid_skills_pass_line(self):
        for name, description in (("release-notes", "Write release notes the house way"),
                                  ("shared", "The operator's shared skill")):
            (self.installed / name).mkdir()
            (self.installed / name / "SKILL.md").write_text(skill_text(name, description, "Operator text."))
        (self.work / "skills" / "bench-only").mkdir(parents=True)  # the bench's checkout: never the seat's
        (self.work / "skills" / "bench-only" / "SKILL.md").write_text(skill_text("bench-only", "Not here", "No."))
        planted = {"skills/room-skill/SKILL.md": skill_text("room-skill", "Written in the room", "Room text."),
                   "skills/shared/SKILL.md": skill_text("shared", "The project's shared skill", "Project text."),
                   "skills/too-big/SKILL.md": skill_text("too-big", "Too big", "x" * 20_000)}
        script = ("import json, os, sys\nfor path, body in json.load(sys.stdin).items():\n"
                  "    os.makedirs(os.path.dirname(path), exist_ok=True)\n    open(path, 'w').write(body)\n"
                  "os.symlink('/etc', 'skills/linked')\n")
        import shlex
        code, _ = asyncio.run(self.channel.run("/usr/bin/python3 -I -c " + shlex.quote(script), 30, [],
                                               stdin=json.dumps(planted).encode()))
        self.assertEqual(code, 0)
        self.addCleanup(lambda: asyncio.run(self.channel.run('rm -rf -- "$PWD"', 30, [])))

        _, engine = build_runtime(self.root / "solid.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings_file), seat_skills=str(self.installed))
        listing = asyncio.run(engine.broker.specs[LIST].handler())
        ids = [item["id"] for item in listing["skills"]]
        self.assertEqual(ids, ["project:linked", "project:room-skill", "project:shared", "project:too-big",
                               "global:release-notes", "global:shared"])
        self.assertEqual([item.get("status") for item in listing["skills"]],
                         ["unavailable", None, None, "unavailable", None, None])
        self.assertEqual(listing["collisions"], ["shared"])
        self.assertNotIn("project:bench-only", ids)
        # The light room lists the same layout the same way: the planted files, laid out on the bench.
        twin = self.root / "twin"
        for path, body in planted.items():
            (twin / path).parent.mkdir(parents=True, exist_ok=True)
            (twin / path).write_text(body)
        (twin / "skills" / "linked").symlink_to("/etc")
        self.assertEqual(asyncio.run(SeatSkills(Workspace(twin), str(self.installed)).list()), listing)
        loaded = asyncio.run(engine.broker.specs[LOAD].handler(skill="project:room-skill"))
        self.assertEqual((loaded["id"], loaded["markdown"], loaded["untrusted"]), ("project:room-skill",
                                                                                  "Room text.\n", True))
        self.assertEqual(asyncio.run(engine.broker.specs[LOAD].handler(skill="project:shared"))["markdown"],
                         "Project text.\n")
        self.assertEqual(asyncio.run(engine.broker.specs[LOAD].handler(skill="global:shared"))["markdown"],
                         "Operator text.\n")
        for missing in ("project:bench-only", "project:linked", "project:too-big"):
            with self.subTest(missing), self.assertRaises((OSError, ValueError)):
                asyncio.run(engine.broker.specs[LOAD].handler(skill=missing))
        print(SKILLS_PASS)


if __name__ == "__main__":
    unittest.main()
