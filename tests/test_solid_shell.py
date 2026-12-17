"""The seat's shell in the solid room (run plan v7 A3; docs/SOLID_ROOM.md).

Pass line (RealSolidShell, opt-in, against a test room): "Solid shell: the seat ran, started,
fed, read and stopped programs on the room; nothing ran under the bench account; a hold stopped
the running job, after the hold committed no process of the seat was alive on the room, and the
task resumed after signed clearance."

SolidShellWiring runs everywhere and needs no room: one setting picks the room (P1), the solid
shell keeps the light shell's names, fields, limits and risks (P9), every other tool that runs a
program or touches a file refuses in the solid room and never runs on the bench (P5), and the
open seat runs room commands without asking only when the room's network is closed.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

import test_hold_direct_paths as direct
from test_room_channel import _alive, nap
from xenteck.cli import SOLID_ROOM_BENCH_SCOPES, add_seat_options, build_runtime, open_seat_scopes, seat_options
from xenteck.engine import Engine
from xenteck.governance import GovernanceHeld
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck import room_channel as room
from xenteck.shell_tool import INPUT, NAME, OUTPUT, START, STOP, ShellTool
from xenteck.solid_shell import CLOSED_SCOPE, SCOPE, NoSolidRoomVersionYet, SolidShell, refuse_outside_room
from xenteck.solid_files import TOOLS as ROOM_FILE_TOOLS
from xenteck.solid_git import SERVED as ROOM_GIT_TOOLS
from xenteck.workspace import Workspace

PASS = ("Solid shell: the seat ran, started, fed, read and stopped programs on the room; nothing ran under the "
        "bench account; a hold stopped the running job, after the hold committed no process of the seat was alive "
        "on the room, and the task resumed after signed clearance.")
SHELL = (NAME, START, OUTPUT, STOP, INPUT)


class SolidShellWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.keys = self.root / "keys"
        self.keys.mkdir(mode=0o700)
        known, identity = self.keys / "known-host", self.keys / "client"
        known.write_text("[127.0.0.1]:2222 ssh-ed25519 AAAA\n")
        identity.write_text("not a key\n")
        identity.chmod(0o600)
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "notes.txt").write_text("bench file\n")
        self.body = {"host": "127.0.0.1", "port": 2222, "user": "room", "known_hosts": str(known),
                     "identity": str(identity), "test_room": True}

    def settings_file(self, **change):
        path = self.keys / ("room-" + "-".join(f"{k}-{v}" for k, v in sorted(change.items())) + ".json")
        path.write_text(json.dumps(self.body | change))
        path.chmod(0o600)
        return str(path)

    def runtime(self, **options):
        if "seat_room" not in options:
            options["seat_room"] = self.settings_file()
        return build_runtime(self.root / "state.sqlite", Workspace(self.work), seat_budget="open", **options)

    def test_the_solid_shell_keeps_the_light_shells_names_fields_limits_and_risks(self):
        light = ShellTool(Workspace(self.work), "sha256:" + "0" * 64, docker="/usr/bin/docker")
        solid = SolidShell(room.RoomChannel(room.RoomSettings.load(Path(self.settings_file()))))
        pairs = zip([light.spec(), *light.job_specs()], [solid.spec(), *solid.job_specs()])
        for one, other in pairs:
            with self.subTest(one.name):
                self.assertEqual((one.name, one.fields, one.types, one.optional, one.risk, one.timeout),
                                 (other.name, other.fields, other.types, other.optional, other.risk, other.timeout))
                self.assertEqual((one.scope, other.scope), ("shell:run", SCOPE))
        self.assertEqual(sorted(spec.name for spec in [solid.spec(), *solid.job_specs()]), sorted(SHELL))

    def test_one_setting_picks_the_room(self):
        _, engine = self.runtime()
        self.assertEqual(engine.broker.specs[NAME].scope, SCOPE)
        self.assertNotIn("deps.install", engine.broker.specs)
        for clash in ({"shell_image": "sha256:" + "0" * 64}, {"shell_runtime": "runsc"}):
            with self.subTest(clash), self.assertRaises(ValueError):
                self.runtime(**clash)
        # The operator's wheelhouse is no longer a light-room-only flag: deps.install runs on the room (A6).
        _, engine = self.runtime(seat_packages=str(self.root))
        self.assertFalse(engine.broker.specs["deps.install"].description.startswith("Not available"))
        inside = self.work / "room.json"
        inside.write_text(json.dumps(self.body))
        inside.chmod(0o600)
        with self.assertRaises(ValueError):
            self.runtime(seat_room=str(inside))
        with self.assertRaises(ValueError):
            self.runtime(seat_room=self.settings_file(network="half"))
        _, light = build_runtime(self.root / "light.sqlite", Workspace(self.work), shell_image="sha256:" + "0" * 64)
        self.assertEqual(light.broker.specs[NAME].scope, "shell:run")

    def test_every_tool_without_a_room_version_refuses_and_leaves_the_bench_alone(self):
        _, engine = self.runtime(git_executable=shutil.which("git"), web_fetch=False,
                                 checkpoint_dir=str(self.root / "checkpoints"))
        refused = [spec for name, spec in engine.broker.specs.items()
                   if spec.description.startswith("Not available in the solid room yet")]
        names = {spec.name for spec in refused}
        self.assertTrue({"checkpoint.save", "checkpoint.restore"} <= names, names)
        self.assertEqual(names & {"skill.list", "skill.load"}, set(), "the skill tools have room versions (A9)")
        self.assertEqual(names & ROOM_FILE_TOOLS, set(), "the file tools have room versions (A4)")
        self.assertEqual(names & ROOM_GIT_TOOLS, set(), "the Git tools have room versions (A6)")
        self.assertTrue({"git.history", "git.commit"} <= set(engine.broker.specs))
        for spec in engine.broker.specs.values():
            if spec.name in SHELL or spec.name in ROOM_FILE_TOOLS or spec.name in ROOM_GIT_TOOLS:
                self.assertNotIn(spec, refused)
            elif spec.scope in SOLID_ROOM_BENCH_SCOPES or spec.scope.startswith("seat:agents") or \
                    spec.scope == "seat:messages":
                self.assertNotIn(spec, refused, spec.name)
        before = sorted(p.name for p in self.work.iterdir())
        for spec in refused:
            with self.subTest(spec.name), self.assertRaises(NoSolidRoomVersionYet):
                asyncio.run(spec.handler(**{field: "notes.txt" if field == "path" else "x" for field in spec.fields}))
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), before)
        self.assertEqual((self.work / "notes.txt").read_text(), "bench file\n")

    def test_the_open_seat_asks_for_room_commands_unless_the_rooms_network_is_closed(self):
        for network, scope, run in (("open", SCOPE, "ask"), ("closed", CLOSED_SCOPE, "allow")):
            with self.subTest(network):
                _, engine = self.runtime(seat_room=self.settings_file(network=network))
                scopes = open_seat_scopes(engine)
                self.assertIn(scope, scopes)
                self.assertNotIn("shell:run", scopes)
                for name, args, outcome in ((NAME, {"command": "true"}, run), (START, {"command": "true"}, run),
                                            (INPUT, {"job": "j", "text": "x"}, run),
                                            (OUTPUT, {"job": "j"}, "allow"), (STOP, {"job": "j"}, "allow")):
                    decision, _ = engine.broker.evaluate(ToolCall(name, args), scopes)
                    self.assertEqual(decision.outcome, outcome, (network, name))

    def test_the_cli_api_and_terminal_share_the_room_setting(self):
        parser = argparse.ArgumentParser()
        add_seat_options(parser)
        self.assertEqual(seat_options(parser.parse_args(["--seat-room", "/private/room.json"]))["seat_room"],
                         "/private/room.json")
        self.assertIsNone(seat_options(parser.parse_args([]))["seat_room"])


class Seat:
    """A scripted model that works the room the way the pass line says, reading each job id from the
    result the runtime gave it. Its eighth turn thinks for two minutes the first time (the hold lands
    then) and answers at once after the task resumes."""

    def __init__(self, marker):
        self.marker, self.held = marker, False

    @staticmethod
    def results(messages):
        found = []
        for message in messages:
            if message["role"] == "tool":
                payload = json.loads(message["content"])
                found.append(payload | ({"result": json.loads(payload["content"])} if "content" in payload else {}))
        return found

    async def generate(self, messages, tools, settings):
        turn, results = settings.prior_turns, self.results(messages)
        job = next((r["result"]["job"] for r in reversed(results) if r["name"] == START and "result" in r), None)
        probe = ("python3 -c 'import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM)"
                 ".sendto(b\"x\", (\"192.0.2.1\", 9))' 2>&1 | tail -n 1")
        script = {
            0: ToolCall(NAME, {"command": f"id -u; pwd; echo ran > ran.txt; {probe}"}),
            1: ToolCall(START, {"command": f"read line; echo got:$line; {nap(1061, self.marker)}"}),
            2: ToolCall(INPUT, {"job": job or "", "text": "hello\n"}),
            3: ToolCall(OUTPUT, {"job": job or "", "wait": 3}),
            4: ToolCall(STOP, {"job": job or ""}),
            5: ToolCall("file.read", {"path": "ran.txt"}),
            6: ToolCall(START, {"command": f"{nap(1071, self.marker)} & setsid {nap(1072, self.marker)} & "
                                           f"{nap(1073, self.marker)}"}),
        }
        if turn in script:
            yield ModelEvent("tool", call=script[turn])
        elif not self.held:
            self.held = True
            await asyncio.sleep(120)
        else:
            yield ModelEvent("text", "finished")
        yield ModelEvent("done")


def _room_processes(uid):
    """Live processes of the room account other than its SSH sessions, from /proc on this machine."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat(f"/proc/{name}").st_uid != uid:
                continue
            comm = Path(f"/proc/{name}/comm").read_text().strip()
            stat = Path(f"/proc/{name}/stat").read_text()
        except OSError:
            continue
        if stat[stat.rindex(")") + 2:].split()[0] != "Z" and not comm.startswith("sshd"):
            found.append((int(name), comm))
    return found


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RealSolidShell(direct.Enrolled):
    def setUp(self):
        super().setUp()
        env = os.environ
        self.uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.settings = room.RoomSettings(
            host=env["XENTECK_TEST_ROOM_HOST"], port=int(env["XENTECK_TEST_ROOM_PORT"]),
            user=env["XENTECK_TEST_ROOM_USER"], known_hosts=Path(env["XENTECK_TEST_ROOM_KNOWN_HOSTS"]),
            identity=Path(env["XENTECK_TEST_ROOM_IDENTITY"]), test_room=True,
            network=env.get("XENTECK_TEST_ROOM_NETWORK", "open"), workspace="solid-" + os.urandom(4).hex())
        self.work = self.root / "work"
        self.work.mkdir()
        self.marker = "xt-solid-" + os.urandom(4).hex()

    async def test_solid_shell_pass_line(self):
        self.assertEqual(self.settings.network, "closed", "the test room's network must be closed")
        self.assertNotEqual(self.uid, os.getuid())
        ws = Workspace(self.work)
        shell = SolidShell(room.RoomChannel(self.settings), seconds=60)
        keep = {spec.name for spec in (shell.spec(), *shell.job_specs())}
        engine = Engine(Ledger(self.root / "seat.sqlite"), ProviderRegistry({"fixture": Seat(self.marker)}),
                        Broker([*refuse_outside_room(ws.specs(), keep), shell.spec(), *shell.job_specs()]),
                        workspace=ws.identity(), governance=self.gate)
        engine.releases.append(shell.release)
        task = engine.ledger.create("work in the room", scopes=("files:read", "files:write", OPEN_SEAT, shell.scope),
                                    workspace=ws.identity(), profile="fixture", max_turns=20)
        bench_files = sorted(p.name for p in self.work.iterdir())
        running = asyncio.create_task(engine.run(task))
        self.addCleanup(running.cancel)
        numbers = (1071, 1072, 1073)
        await self.until(lambda: all(_alive(self.marker, self.uid, n) for n in numbers), 60,
                         "the second job's three programs on the room")
        self.assertEqual(_alive(self.marker, os.getuid()), [], "a program of the seat ran under the bench account")
        self.assertEqual(engine.ledger.get(task)["state"], "RUNNING")

        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 60)
        self.assertEqual(shell.jobs, {})
        self.assertEqual(_room_processes(self.uid), [], "a process of the seat is alive on the room after the hold")
        self.assertEqual(self.blocking(), [])  # the room confirmed the stop, so nothing waits for review
        with self.assertRaises(GovernanceHeld):  # held: resuming is refused and starts nothing
            await engine.run(task)
        self.assertEqual(_room_processes(self.uid), [])

        self.reconcile_and_clear([])
        row = await engine.run(task, generation=self.gate.open_generation()["generation"])
        events = engine.ledger.events(task)
        self.assertEqual(row["state"], "COMPLETE", [e["payload"] for e in events if e["kind"] == "failure"])
        results = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual([(r["name"], r["status"]) for r in results],
                         [(NAME, "ok"), (START, "ok"), (INPUT, "ok"), (OUTPUT, "ok"), (STOP, "ok"),
                          ("file.read", "error"), (START, "ok")])
        self.assertEqual(results[5]["code"], "NoSolidRoomVersionYet")
        ran = json.loads(results[0]["content"])
        lines = ran["output"].splitlines()
        self.assertEqual(ran["exit_code"], 0, ran)
        self.assertEqual(lines[0], str(self.uid))
        self.assertTrue(lines[1].endswith("/" + self.settings.workspace), lines)
        self.assertIn("PermissionError", lines[2])  # the room's network is closed to the seat's programs
        self.assertIn("got:hello", json.loads(results[3]["content"])["output"])
        self.assertTrue(json.loads(results[4]["content"])["stopped"])
        self.assertEqual(await shell.channel.get("ran.txt", 100), b"ran\n")
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), bench_files,
                         "the seat wrote in the bench workspace")
        self.assertEqual(_room_processes(self.uid), [])
        self.assertEqual(self.blocking(), [])
        print(PASS)

    async def test_a_same_size_edit_in_the_same_second_runs_the_new_code(self):
        """As in the light room's container (PYTHONPYCACHEPREFIX in its own /tmp), a room job's
        bytecode cache is its own, never the workspace's. Solid scoreboard row 7 went red on the
        runner (PR run 49961875792) when the tests' second run used the first run's cached calc.py."""
        shell = SolidShell(room.RoomChannel(self.settings), seconds=60)
        self.addAsyncCleanup(shell.channel.run, f'rm -rf -- "$HOME/{self.settings.workspace}"', 30, [])
        first = await shell.run("printf 'V = 1\\n' > m.py && python3 -c 'import m; print(m.V)' && ls -a")
        self.assertEqual(first["exit_code"], 0, first)
        self.assertEqual(first["output"].split()[0], "1")
        self.assertNotIn("__pycache__", first["output"], "the cache stayed out of the workspace")
        # The same size and the same modification second: only a fresh cache sees the change.
        second = await shell.run("stamp=$(stat -c %Y m.py); printf 'V = 2\\n' > m.py; touch -d @$stamp m.py; "
                                 "python3 -c 'import m; print(m.V)'")
        self.assertEqual((second["exit_code"], second["output"].split()), (0, ["2"]), second)


if __name__ == "__main__":
    unittest.main()
