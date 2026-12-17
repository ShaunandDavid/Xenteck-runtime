"""deps.install in the solid room (run plan v7 A6, part 2; docs/SOLID_ROOM.md).

Pass line (RealSolidDeps, opt-in, against a test room): "Solid dependencies: the seat installed an
allow-listed package from the operator's wheelhouse into the room's workspace with pip run on the
room and no network; the seat's commands and background jobs on the room imported it; a package not
on the list was refused before anything was sent; the wheels did not stay on the room and the
bench's workspace was untouched."

Layers:
- SolidDepsWiring (no room): with --seat-room and --seat-packages, deps.install is served from the
  room with the light tool's description, field, scope and risk (P9), its time limit plus 30 s for
  sending the wheels, and never refuses as NoSolidRoomVersionYet; the operator's wheelhouse folder
  keeps the light room's rules; a name not on the allow list, or not a package name, is refused
  before the room is asked; an unreachable room changes nothing; the hold is checked before any
  wheel is sent; a wheel that is not the operator's own plain file stops the install.
- RealSolidDeps (XENTECK_TEST_ROOM=1): the seat as the command line builds it with --seat-room,
  against a second account behind a real sshd, marked a test room, its network closed (P4, P7, P10).
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402
from seat_acceptance import call, room_settings, say  # noqa: E402
from xenteck import room_channel as room  # noqa: E402
from xenteck import solid_shell  # noqa: E402
from xenteck.cli import build_runtime  # noqa: E402
from xenteck.governance import GovernanceHeld  # noqa: E402
from xenteck.shell_tool import DEPS, PACKAGES, ShellTool  # noqa: E402
from xenteck.solid_shell import NoSolidRoomVersionYet, SolidShell  # noqa: E402
from xenteck.wheel_fixture import _assemble  # noqa: E402
from xenteck.workspace import Workspace  # noqa: E402

PASS = ("Solid dependencies: the seat installed an allow-listed package from the operator's wheelhouse into the "
        "room's workspace with pip run on the room and no network; the seat's commands and background jobs on the "
        "room imported it; a package not on the list was refused before anything was sent; the wheels did not stay "
        "on the room and the bench's workspace was untouched.")


def wheelhouse(folder):
    folder.mkdir(mode=0o755)
    for project, value in (("allowed-probe", "allowed by the operator"), ("other-probe", "never installed")):
        module = project.replace("-", "_")
        (folder / f"{module}-1.0-py3-none-any.whl").write_bytes(
            _assemble(project, module, "1.0", f"VALUE = {value!r}\n".encode()))
    (folder / "allow.txt").write_text("allowed-probe\n")
    return folder


def snapshot(root):
    found = {}
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(folder) / name
            meta = path.lstat()
            found[str(path.relative_to(root))] = (meta.st_mode, meta.st_size, meta.st_mtime_ns,
                                                  path.read_bytes() if path.is_file() else None)
    return found


class SolidDepsWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-deps-"))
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
        self.packages = wheelhouse(self.root / "packages")

    def solid(self, **options):
        _, engine = build_runtime(self.root / "solid.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings), seat_packages=str(self.packages), **options)
        return engine.broker.specs

    def test_deps_install_is_served_from_the_room_with_the_light_tools_contract(self):
        light = ShellTool(Workspace(self.work), "sha256:" + "0" * 64, docker="/usr/bin/docker",
                          packages=self.packages).deps_spec()
        solid = self.solid()[DEPS]
        self.assertEqual((light.description, light.fields, light.types, light.optional, light.scope, light.risk),
                         (solid.description, solid.fields, solid.types, solid.optional, solid.scope, solid.risk))
        self.assertEqual(solid.timeout, light.timeout + solid_shell.ROOM_SECONDS)
        self.assertFalse(solid.description.startswith("Not available in the solid room"))
        _, engine = build_runtime(self.root / "none.sqlite", Workspace(self.work), seat_budget="open",
                                  seat_room=str(self.settings))
        self.assertNotIn(DEPS, engine.broker.specs, "no wheelhouse, no deps.install, as in the light room")

    def test_the_wheelhouse_keeps_the_light_rooms_folder_rules(self):
        inside = wheelhouse(self.work / "packages")
        with self.assertRaises(ValueError):
            build_runtime(self.root / "a.sqlite", Workspace(self.work), seat_room=str(self.settings),
                          seat_packages=str(inside))
        self.packages.chmod(0o777)
        try:
            with self.assertRaises(ValueError):
                self.solid()
        finally:
            self.packages.chmod(0o755)
        with self.assertRaises(ValueError):  # the light room's flags still do not mix with the room
            self.solid(shell_image="sha256:" + "0" * 64)

    def shell(self, answers=None):
        channel = room.RoomChannel(room.RoomSettings.load(self.settings))
        sent = []

        async def check():
            return {}

        async def put(path, data, mode=0o644):
            sent.append(("put", path))

        async def start(command, seconds, *, interactive=False, job=None, proxy=None, packages=False):
            sent.append(("start", command, packages))
            return job

        async def follow(job, seconds, captures):
            for capture in captures:
                capture.feed(b"Successfully installed allowed-probe-1.0\n")
            return 0, False
        channel.check, channel.put, channel.start, channel.follow = check, put, start, follow
        return SolidShell(channel, packages=self.packages, workspace=Workspace(self.work)), sent

    def test_the_allow_list_and_the_hold_come_before_anything_is_sent(self):
        shell, sent = self.shell()
        for name in ("other-probe", "../x", "", "allowed probe"):
            with self.subTest(name), self.assertRaises(ValueError):
                asyncio.run(shell.install(name))
        with mock.patch.object(solid_shell, "check_connector", side_effect=GovernanceHeld("hold in effect")):
            with self.assertRaises(GovernanceHeld):
                asyncio.run(shell.install("allowed-probe"))
        self.assertEqual(sent, [], "nothing was sent")
        result = asyncio.run(shell.install("Allowed_Probe"))
        self.assertEqual((result["package"], result["installed"], result["where"]), ("allowed-probe", True, PACKAGES))
        puts = [path for kind, path, *_ in sent if kind == "put"]
        self.assertEqual(sorted(Path(path).name for path in puts),
                         ["allowed_probe-1.0-py3-none-any.whl", "other_probe-1.0-py3-none-any.whl"],
                         "the whole wheelhouse goes, as the light room mounts the whole folder")
        folder = {str(Path(path).parent) for path in puts}
        self.assertEqual(len(folder), 1)
        (_, command, packages), = [item for item in sent if item[0] == "start"]
        folder = folder.pop()
        self.assertTrue(folder.startswith(".xenteck-wheels-"))
        self.assertIn(f"--no-index --no-cache-dir --find-links {folder} --target {PACKAGES} --upgrade allowed-probe",
                      command)
        self.assertIn(f"trap 'rm -rf -- {folder}' EXIT", command)
        self.assertTrue(packages, "room jobs find the installed packages")

    def test_a_wheel_that_is_not_the_operators_plain_file_stops_the_install(self):
        shell, sent = self.shell()
        (self.packages / "evil-1.0-py3-none-any.whl").symlink_to("/etc/passwd")
        with self.assertRaises(room.RoomRefused):
            asyncio.run(shell.install("allowed-probe"))
        self.assertEqual(sent, [])

    def test_an_unreachable_room_changes_nothing_and_leaves_nothing_unknown(self):
        spec = self.solid()[DEPS]
        before = snapshot(self.work), snapshot(self.packages)
        with self.assertRaises(room.RoomUnavailable) as caught:
            asyncio.run(spec.handler(name="allowed-probe"))
        self.assertNotIsInstance(caught.exception, room.RoomUnconfirmed)
        self.assertNotIsInstance(caught.exception, NoSolidRoomVersionYet)
        self.assertEqual((snapshot(self.work), snapshot(self.packages)), before)

    def test_a_wheel_whose_upload_was_not_answered_is_outcome_unknown(self):
        shell, sent = self.shell()

        async def put(path, data, mode=0o644):
            raise room.RoomUnavailable("the room did not answer in time")
        shell.channel.put = put
        with self.assertRaises(room.RoomUnconfirmed) as caught:
            asyncio.run(shell.install("allowed-probe"))
        self.assertTrue(caught.exception.outcome_unknown)
        self.assertEqual([item for item in sent if item[0] == "start"], [], "pip never started")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RealSolidDeps(unittest.TestCase):
    def test_solid_deps_pass_line(self):
        uid = int(os.environ["XENTECK_TEST_ROOM_UID"])
        self.assertNotEqual(uid, os.getuid())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.chmod(root, 0o700)
            settings = room_settings(root / "private", "deps-" + os.urandom(4).hex() + "/work")
            rig = seat_acceptance.Rig(root, git=False, governance=seat_acceptance.Ed25519PrivateKey is not None,
                                      seat_room=str(settings))
            try:
                asyncio.run(self.run_deps(rig, uid))
            finally:
                rig.close()
                asyncio.run(rig.leave_room())

    async def run_deps(self, rig, uid):
        bench = snapshot(rig.work)
        script = {
            0: [call(DEPS, name="allowed-probe")],
            1: [call("shell.run", command="python3 -c 'import allowed_probe; print(allowed_probe.VALUE)'; "
                                          f"stat -c %u {PACKAGES}/allowed_probe/__init__.py; ls -a")],
            2: [call("shell.start", command="python3 -c 'import allowed_probe; print(\"job:\", allowed_probe.VALUE)'")],
            3: lambda started: [call("shell.output", job=started["job"], wait=30)],
            4: [call(DEPS, name="other-probe")],
            5: [say("done")],
        }
        task, row = await rig.run("install in the room", script)
        self.assertEqual(row["state"], "COMPLETE", row)
        results = rig.results(task)
        self.assertEqual([r["name"] for r in results], [DEPS, "shell.run", "shell.start", "shell.output", DEPS])
        installed = json.loads(results[0]["content"])
        self.assertTrue(installed["installed"], installed)
        ran = json.loads(results[1]["content"])
        lines = ran["output"].split("\n")
        self.assertEqual((ran["exit_code"], lines[0], lines[1]), (0, "allowed by the operator", str(uid)), ran)
        self.assertNotIn(".xenteck-wheels-", ran["output"], "the wheels did not stay in the room's workspace")
        read = json.loads(results[3]["content"])
        self.assertIn("job: allowed by the operator", read["output"], read)
        self.assertEqual((results[4]["status"], results[4]["code"]), ("error", "ValueError"),
                         "refused by the allow list, before anything was sent")
        self.assertIsNone(await rig.text(f"{PACKAGES}/other_probe/__init__.py"))
        self.assertEqual(snapshot(rig.work), bench, "the bench's workspace was untouched")
        self.assertEqual(rig.launches(), [], "no container ran")
        print(PASS)

if __name__ == "__main__":
    unittest.main()
