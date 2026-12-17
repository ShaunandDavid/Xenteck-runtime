"""The seat's file tools in the solid room (run plan v7 A4, part 2; docs/SOLID_ROOM.md).

Pass line (RealSolidFiles, opt-in, against a test room): "Solid files: the seat created, read,
searched, patched, listed, grepped and found files in the room's workspace through its own file
tools, as the room's account, with the light room's path rules; a file that exists only on the
bench was not found; the bench's workspace was neither read nor written."

The 25 hostile paths run against both rooms in tests/test_file_wall.py.

Layers:
- SolidFilesWiring (no room): one setting serves the light file tools from the room with the
  same names, descriptions, fields, scopes and risks (P9); the code sent is the light room's own,
  standard library only; an unreachable room reads and writes nothing on the bench (P4, P5); a
  room's refusal comes back as the light room's exception class and never as the engine's own;
  a write whose answer never came is outcome-unknown; the hold is checked before a call is sent.
- FilesHelperOnThisAccount: the room helper's "files" operation started directly as a child of
  this test with a private HOME (as tests/test_room_channel.py does), never through the channel.
- RealSolidFiles (XENTECK_TEST_ROOM=1): the seat as the command line builds it with --seat-room,
  against a second account behind a real sshd, marked a test room (P4, P10).
"""
import ast
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402
from seat_acceptance import call, say  # noqa: E402
from test_room_channel import _helper  # noqa: E402
from xenteck import room_channel as room  # noqa: E402
from xenteck import solid_files  # noqa: E402
from xenteck.cli import build_runtime  # noqa: E402
from xenteck.governance import GovernanceHeld  # noqa: E402
from xenteck.seat_find import spec as find_spec  # noqa: E402
from xenteck.shell_tool import NAME as SHELL_RUN  # noqa: E402
from xenteck.solid_files import MODULES, TOOLS, WRITES, SolidFiles, bundle, raised  # noqa: E402
from xenteck.workspace import Workspace  # noqa: E402

PASS = ("Solid files: the seat created, read, searched, patched, listed, grepped and found files in the room's "
        "workspace through its own file tools, as the room's account, with the light room's path rules; a file "
        "that exists only on the bench was not found; the bench's workspace was neither read nor written.")


def snapshot(root):
    found = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(folder) / name
            meta = path.lstat()
            found[str(path.relative_to(root))] = (meta.st_mode, meta.st_size, meta.st_mtime_ns,
                                                  path.read_bytes() if path.is_file() else None)
    return found


class SolidFilesWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-files-"))
        self.addCleanup(shutil.rmtree, self.root)
        keys = self.root / "keys"
        keys.mkdir(mode=0o700)
        known, identity = keys / "known-host", keys / "client"
        known.write_text("[127.0.0.1]:1 ssh-ed25519 AAAA\n")
        identity.write_text("not a key\n")
        identity.chmod(0o600)
        self.settings = keys / "room.json"
        self.settings.write_text(json.dumps({"host": "127.0.0.1", "port": 1, "user": "room", "known_hosts": str(known),
                                             "identity": str(identity), "test_room": True}))
        self.settings.chmod(0o600)
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "notes.txt").write_text("bench file\n")

    def solid(self):
        _, engine = build_runtime(self.root / "solid.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings))
        return engine.broker.specs

    def test_the_room_serves_the_light_file_tools_with_the_same_names_fields_scopes_and_risks(self):
        ws = Workspace(self.work)
        light = {spec.name: spec for spec in [*ws.specs(), find_spec(ws)]}
        self.assertEqual(set(light), set(TOOLS), "every light file tool has a room version, and no other")
        solid = self.solid()
        for name, one in light.items():
            other = solid[name]
            with self.subTest(name):
                self.assertEqual((one.description, one.fields, one.types, one.optional, one.scope, one.risk),
                                 (other.description, other.fields, other.types, other.optional, other.scope,
                                  other.risk))
                self.assertEqual(other.timeout, one.timeout + solid_files.ROOM_SECONDS)
                self.assertIsNot(other.handler, one.handler)
        self.assertEqual({name for name in TOOLS if solid[name].scope == "files:write"}, set(WRITES))

    def test_the_code_sent_to_the_room_is_the_light_rooms_own_and_standard_library_only(self):
        sent = bundle()
        self.assertEqual(tuple(sent), MODULES)
        package = Path(solid_files.__file__).parent
        for name, source in sent.items():
            with self.subTest(name):
                self.assertEqual(source, (package / f"{name}.py").read_text(encoding="utf-8"))
                for node in ast.walk(ast.parse(source)):
                    if isinstance(node, ast.ImportFrom) and node.level:
                        self.assertIn(node.module, MODULES, f"{name} imports .{node.module}, which is not sent")
                    elif isinstance(node, (ast.Import, ast.ImportFrom)):
                        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module]
                        for imported in names:
                            self.assertIn(imported.split(".")[0], sys.stdlib_module_names, f"{name}: {imported}")

    def test_an_unreachable_room_reads_and_writes_nothing_on_the_bench(self):
        solid = self.solid()
        before = snapshot(self.work)
        for name in sorted(TOOLS):
            spec = solid[name]
            args = {field: "notes.txt" if field in ("path", "directory") else "*" if field == "pattern" else
                    1 if spec.types.get(field) == "integer" else "a" * 64 if field == "expected_sha256" else "bench"
                    for field in spec.fields}
            with self.subTest(name), self.assertRaises(room.RoomUnavailable) as caught:
                asyncio.run(spec.handler(**args))
            self.assertNotIsInstance(caught.exception, room.RoomUnconfirmed, "nothing was sent, so nothing is unknown")
        self.assertEqual(snapshot(self.work), before)

    def test_a_rooms_refusal_is_the_light_rooms_exception_and_never_the_engines_own(self):
        for name, kind in (("ValueError", ValueError), ("FileNotFoundError", FileNotFoundError),
                           ("BlockingIOError", BlockingIOError), ("UnicodeDecodeError", UnicodeDecodeError),
                           ("GovernanceHeld", room.RoomError), ("TaskCancelled", room.RoomError),
                           ("SystemExit", room.RoomError), ("KeyboardInterrupt", room.RoomError)):
            with self.subTest(name):
                self.assertIs(type(raised(name, "because")), kind)
        self.assertNotIsInstance(raised("GovernanceHeld", "x"), GovernanceHeld)

    def channel(self, answer):
        channel = room.RoomChannel(room.RoomSettings.load(self.settings))
        sent = []

        async def check():
            return {}

        async def files(tool, args, modules, readonly=(), *, seconds=60):
            sent.append(tool)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        channel.check, channel.files = check, files
        return channel, sent

    def test_a_write_whose_answer_never_came_is_outcome_unknown_and_a_read_is_not(self):
        channel, _ = self.channel(room.RoomUnavailable("the room did not answer in time"))
        served = {spec.name: spec for spec in SolidFiles(channel).serve(Workspace(self.work).specs())}
        for name in WRITES:
            with self.subTest(name), self.assertRaises(room.RoomUnconfirmed) as caught:
                asyncio.run(served[name].handler(path="a.txt", text="x", expected_sha256="a" * 64, old="x", new="y"))
            self.assertTrue(caught.exception.outcome_unknown)
        with self.assertRaises(room.RoomUnavailable) as caught:
            asyncio.run(served["file.read"].handler(path="a.txt"))
        self.assertFalse(getattr(caught.exception, "outcome_unknown", False))
        channel, _ = self.channel(room.RoomRefused("the room's host key is not the pinned key"))
        served = {spec.name: spec for spec in SolidFiles(channel).serve(Workspace(self.work).specs())}
        with self.assertRaises(room.RoomRefused):  # refused before anything ran: a known outcome
            asyncio.run(served["file.write"].handler(path="a.txt", text="x"))

    def test_the_hold_is_checked_before_a_call_is_sent_and_answers_come_back_as_data(self):
        channel, sent = self.channel({"result": {"path": "a.txt", "bytes": 1}})
        served = {spec.name: spec for spec in SolidFiles(channel).serve(Workspace(self.work).specs())}
        with mock.patch.object(solid_files, "check_connector", side_effect=GovernanceHeld("hold in effect")):
            with self.assertRaises(GovernanceHeld):
                asyncio.run(served["file.write"].handler(path="a.txt", text="x"))
        self.assertEqual(sent, [], "nothing was sent while held")
        self.assertEqual(asyncio.run(served["file.write"].handler(path="a.txt", text="x")), {"path": "a.txt", "bytes": 1})
        channel, _ = self.channel({"raised": "PermissionError", "message": "workspace path is read-only"})
        served = {spec.name: spec for spec in SolidFiles(channel).serve(Workspace(self.work).specs())}
        with self.assertRaises(PermissionError):
            asyncio.run(served["file.read"].handler(path="a.txt"))
        self.assertFalse((self.work / "a.txt").exists())


@unittest.skipUnless(Path("/usr/bin/python3").is_file(), "the room helper runs under /usr/bin/python3")
class FilesHelperOnThisAccount(unittest.TestCase):
    """The helper's files operation, started as a child of this test with a private HOME."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="xt-room-files-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)

    def files(self, tool, args, readonly=(), modules=None, workspace="workspace"):
        body = json.dumps({"modules": bundle() if modules is None else modules, "tool": tool, "args": args,
                           "readonly": list(readonly)}).encode()
        payload = zlib.compress(body)
        code, reply, err = _helper(self.home, "files", workspace, str(len(payload)), payload=payload)
        return code, reply, err

    def test_the_light_rooms_code_runs_in_the_rooms_workspace(self):
        code, reply, err = self.files("file.write", {"path": "a.py", "text": "def probe():\n    return 1\n"})
        self.assertEqual(code, 0, err)
        self.assertEqual(reply["result"], {"path": "a.py", "bytes": 26, "check": "python parses"})  # edit_check ran there
        self.assertEqual((self.home / "workspace/a.py").read_text(), "def probe():\n    return 1\n")
        code, reply, _ = self.files("file.read", {"path": "a.py"})
        self.assertEqual((code, reply), (0, {"result": "def probe():\n    return 1\n"}))
        code, reply, _ = self.files("python.symbols", {"directory": ".", "name": "probe"})
        self.assertEqual(code, 0)
        self.assertIn('"a.py"', json.dumps(reply["result"]))
        code, reply, _ = self.files("file.find", {"pattern": "*.py"})
        self.assertEqual((code, reply["result"]["matches"]), (0, ["a.py"]))

    def test_the_light_rooms_refusals_come_back_by_class_and_reach_nothing_outside(self):
        (self.home / "outside.txt").write_text("room secret\n")
        (self.home / "workspace").mkdir()
        (self.home / "workspace/link").symlink_to(self.home / "outside.txt")
        (self.home / "workspace/.env").write_text("TOKEN=x\n")
        for tool, args, kind in (("file.read", {"path": "../outside.txt"}, "ValueError"),
                                 ("file.read", {"path": str(self.home / "outside.txt")}, "ValueError"),
                                 ("file.read", {"path": "link"}, "OSError"),
                                 ("file.read", {"path": ".env"}, "ValueError"),
                                 ("file.read", {"path": "missing.txt"}, "FileNotFoundError"),
                                 ("file.write", {"path": "tests/x.py", "text": "x"}, "ValueError")):
            with self.subTest(args):
                code, reply, err = self.files(tool, args, readonly=("tests",))
                self.assertEqual(code, 0, err)
                self.assertEqual(reply["raised"], kind, reply)
        self.assertEqual((self.home / "outside.txt").read_text(), "room secret\n")
        self.assertFalse((self.home / "workspace/tests").exists())

    def test_a_request_the_helper_cannot_use_is_refused_before_any_tool_runs(self):
        code, reply, _ = self.files("shell.run", {"command": "true"})
        self.assertEqual((code, reply), (3, {"error": "no such file tool"}))
        code, reply, _ = self.files("file.read", {"path": "a"}, modules={"policy": "x = 1\n"})
        self.assertEqual((code, reply), (3, {"error": "invalid room request"}))
        payload = zlib.compress(b"\0" * (room.FILES_PLAIN_BYTES + 1))
        code, reply, _ = _helper(self.home, "files", "workspace", str(len(payload)), payload=payload)
        self.assertEqual((code, reply), (3, {"error": "the file request is too large"}))
        code, reply, _ = _helper(self.home, "files", "workspace", "5", payload=b"plain")
        self.assertEqual((code, reply), (3, {"error": "invalid room request"}))
        code, reply, _ = self.files("file.write", {"path": "a.txt", "text": "x"}, workspace="../escape")
        self.assertEqual((code, reply), (3, {"error": "give a relative path of plain names inside the workspace"}))
        self.assertFalse((self.home.parent / "escape").exists())


def test_room_settings(directory, workspace):
    """The operator's private settings file for the test room named in the environment."""
    env = os.environ
    directory.mkdir(mode=0o700)
    path = directory / "room.json"
    path.write_text(json.dumps({
        "host": env["XENTECK_TEST_ROOM_HOST"], "port": int(env["XENTECK_TEST_ROOM_PORT"]),
        "user": env["XENTECK_TEST_ROOM_USER"], "known_hosts": env["XENTECK_TEST_ROOM_KNOWN_HOSTS"],
        "identity": env["XENTECK_TEST_ROOM_IDENTITY"], "test_room": True,
        "network": env.get("XENTECK_TEST_ROOM_NETWORK", "open"), "workspace": workspace}))
    path.chmod(0o600)
    return path


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RealSolidFiles(unittest.TestCase):
    def test_solid_files_pass_line(self):
        uid = int(os.environ["XENTECK_TEST_ROOM_UID"])
        self.assertNotEqual(uid, os.getuid())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace = "files-" + os.urandom(4).hex()
            settings = test_room_settings(root / "private", workspace)
            rig = seat_acceptance.Rig(root, git=False, seat_room=str(settings))
            try:
                self.run_files(rig, uid, workspace)
            finally:
                rig.close()
                self.clean(settings, workspace)

    def clean(self, settings, workspace):
        channel = room.RoomChannel(room.RoomSettings.load(settings))
        asyncio.run(channel.run(f"rm -rf -- \"$HOME/{workspace}\"", 30, []))

    def run_files(self, rig, uid, workspace):
        (rig.work / "notes.txt").write_text("bench file\n")
        bench = snapshot(rig.work)
        first = "alpha\nbeta\n"
        script = [
            call("file.write", path="made.txt", text=first),
            call("file.read", path="made.txt"),
            call("file.search", path="made.txt", term="beta"),
            call("file.patch", path="made.txt", expected_sha256=sha256(first.encode()).hexdigest(), old="beta",
                 new="gamma"),
            call("file.write", path="probe.py", text="def probe():\n    return 1\n"),
            call("file.list", directory="."),
            call("file.grep", directory=".", term="gamma"),
            call("file.find", pattern="*.py"),
            call("python.symbols", directory=".", name="probe"),
            call("file.read", path="notes.txt"),
            call("file.read", path="../" + workspace + "/made.txt"),
            call(SHELL_RUN, command="stat -c %u made.txt probe.py; cat made.txt"),
        ]
        task, row = asyncio.run(rig.run("work with files in the room",
                                        {turn: [event] for turn, event in enumerate(script)} | {
                                            len(script): [say("done")]}))
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual(rig.refusals(task), [])
        results = rig.results(task)
        names = [r["name"] for r in results]
        self.assertEqual(names, [event.call.name for event in script])
        shown = [json.loads(r["content"]) if r["status"] == "ok" else r["code"] for r in results]
        self.assertEqual(shown[0], {"path": "made.txt", "bytes": len(first)})
        self.assertEqual(shown[1], first)
        self.assertEqual(shown[2]["matches"], [{"line": 2, "text": "beta"}])
        self.assertEqual(shown[3]["after"], sha256(b"alpha\ngamma\n").hexdigest())
        self.assertIn("probe.py", json.dumps(shown[5]))
        self.assertIn("made.txt", json.dumps(shown[6]))
        self.assertEqual(shown[7]["matches"], ["probe.py"])
        self.assertIn("probe", json.dumps(shown[8]))
        self.assertEqual(shown[9], "FileNotFoundError", "a file only on the bench is not in the room")
        self.assertEqual(shown[10], "ValueError", "the light room's parent-path rule holds in the room")
        ran = shown[11]
        self.assertEqual((ran["exit_code"], ran["output"].split()), (0, [str(uid), str(uid), "alpha", "gamma"]))
        self.assertEqual(snapshot(rig.work), bench, "the bench's workspace was read or written")
        self.assertEqual(rig.launches(), [], "no container ran")
        print(PASS)


if __name__ == "__main__":
    unittest.main()
