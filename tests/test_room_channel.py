"""The solid room's channel: the bench runs programs and moves bounded files on the room over key-pinned SSH.

Pass line (RealTestRoom, opt-in): "Room channel ran a command on the room account, streamed its
output, returned its exit status, stopped a running job and every child of it, and refused a wrong
host key, a wrong client key and an unpinned host."

Three layers, each with real processes:
- RoomSettingsAndArgs: settings a room may have, and the exact OpenSSH command line (no network).
- RoomHelperOnThisAccount: the program the channel runs on the room, started directly as a child
  of this test (never through the channel), so its job supervisor, process-tree stop, spool and
  bounded file put and get are checked wherever the suite runs.
- AsyncsshRefusals: the system OpenSSH client against an in-process AsyncSSH server: a wrong host
  key, a wrong client key and an unpinned host are refused before any command runs; a room that
  answers as the bench's own account on the bench's own machine is refused after it says so.
- RealTestRoom (XENTECK_TEST_ROOM=1, set up by `sudo bash scripts/test_room.sh up ...`): a second
  ordinary account on this machine behind a real sshd, marked a test room (docs/SOLID_ROOM.md, P4).
"""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from xenteck import room_channel as room
from xenteck.shell_tool import Capture

PASS = ("Room channel ran a command on the room account, streamed its output, returned its exit status, "
        "stopped a running job and every child of it, and refused a wrong host key, a wrong client key "
        "and an unpinned host")


def _private(path, data=b"x", mode=0o600):
    path.write_bytes(data)
    path.chmod(mode)
    return path


class RoomSettingsAndArgs(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="xt-room-settings-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.known = _private(self.dir / "known-host", b"[192.0.2.7]:2222 ssh-ed25519 AAAA\n", 0o644)
        self.identity = _private(self.dir / "client")

    def settings(self, **change):
        values = dict(host="192.0.2.7", port=2222, user="room", known_hosts=self.known, identity=self.identity)
        values.update(change)
        return room.RoomSettings(**values)

    def test_the_ssh_command_is_the_pinned_option_set_and_names_the_room_only_after_the_options(self):
        args = room.ssh_argv(self.settings(), "exec true")
        self.assertEqual(args[:6], ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-e", "none"])
        for flag in ("StrictHostKeyChecking=yes", "IdentityAgent=none", "IdentitiesOnly=yes", "BatchMode=yes",
                     "GlobalKnownHostsFile=/dev/null", "UpdateHostKeys=no", "ProxyCommand=none",
                     "ControlMaster=no", "ForwardAgent=no", "ForwardX11=no", "ClearAllForwardings=yes",
                     "PermitLocalCommand=no", "HostKeyAlgorithms=ssh-ed25519",
                     f'UserKnownHostsFile="{self.known}"'):
            self.assertIn(flag, args)
        self.assertEqual(args[-5:], ["-l", "room", "--", "192.0.2.7", "exec true"])
        self.assertEqual(args[args.index("-i") + 1], str(self.identity))
        self.assertEqual(args[args.index("-p") + 1], "2222")
        for forbidden in ("-A", "-X", "-Y", "-L", "-R", "-D", "-W", "-M", "-S", "-J", "-t"):
            self.assertNotIn(forbidden, args)

    def test_settings_refuse_root_odd_names_loose_keys_and_a_loopback_room_not_marked_for_tests(self):
        refused = [
            dict(user="root"), dict(user="Room;rm"), dict(user=""), dict(host="-oProxyCommand=x"),
            dict(host="a b"), dict(host="room@x"), dict(port=0), dict(port="22"), dict(port=70000),
            dict(known_hosts=Path("known-host")), dict(identity=Path("client")),
            dict(known_hosts=self.dir / "missing"), dict(workspace="/abs"), dict(workspace="../up"),
            dict(workspace=".xenteck-room"), dict(host="127.0.0.1"), dict(host="localhost"), dict(host="::1"),
        ]
        for change in refused:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.settings(**change)
        self.settings(host="127.0.0.1", test_room=True)
        self.settings(host="room.example.org")
        loose = _private(self.dir / "loose", b"x", 0o640)
        with self.assertRaises(ValueError):
            self.settings(identity=loose)
        writable = _private(self.dir / "writable", b"x", 0o666)
        with self.assertRaises(ValueError):
            self.settings(known_hosts=writable)
        link = self.dir / "link"
        link.symlink_to(self.identity)
        with self.assertRaises(ValueError):
            self.settings(identity=link)

    def test_a_settings_file_is_read_only_when_it_is_the_operators_private_file(self):
        path = self.dir / "room.json"
        body = {"host": "192.0.2.7", "port": 2222, "user": "room", "known_hosts": str(self.known),
                "identity": str(self.identity)}
        _private(path, json.dumps(body).encode(), 0o600)
        loaded = room.RoomSettings.load(path)
        self.assertEqual((loaded.host, loaded.port, loaded.user, loaded.test_room), ("192.0.2.7", 2222, "room", False))
        path.chmod(0o666)
        with self.assertRaises(ValueError):
            room.RoomSettings.load(path)
        path.chmod(0o600)
        _private(path, json.dumps(body | {"shell": "host"}).encode(), 0o600)
        with self.assertRaises(ValueError):
            room.RoomSettings.load(path)

    def test_paths_for_files_on_the_room_are_plain_relative_names(self):
        for bad in ("", "/etc/passwd", "../x", "a/../b", "a//b", "./a", "a/.", "a\0b", "x" * 300, 7):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                room.room_path(bad)
        self.assertEqual(room.room_path("src/app.py"), "src/app.py")


def _helper(home, op, *args, payload=b"", timeout=30):
    """Run the room helper directly on this account, exactly as sshd would start it, with HOME set."""
    source = room.HELPER.encode("utf-8")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "LC_ALL": "C"}
    proc = subprocess.run(["/bin/sh", "-c", room.remote_command(op, *args)], input=source + payload,
                          capture_output=True, timeout=timeout, env=env, cwd=home)
    lines = proc.stdout.decode().splitlines()
    return proc.returncode, (json.loads(lines[-1]) if lines else None), proc.stderr


def nap(number, marker):
    """A shell word list that sleeps `number` seconds with the number and marker in its command line."""
    return f"python3 -c 'import sys,time; time.sleep(int(sys.argv[1]))' {number} {marker}"


def _alive(marker, uid=None, number=None):
    """Live (not zombie) processes whose command line contains marker, read from /proc. With a
    number, only the process whose arguments are that number followed by the marker."""
    needle = (f"{number}\0{marker}" if number is not None else marker).encode()
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            raw = Path(f"/proc/{name}/cmdline").read_bytes()
            stat = Path(f"/proc/{name}/stat").read_text()
            owner = os.stat(f"/proc/{name}").st_uid
        except OSError:
            continue
        state = stat[stat.rindex(")") + 2:].split()[0]
        if needle in raw and state != "Z" and (uid is None or owner == uid):
            found.append(int(name))
    return found


@unittest.skipUnless(Path("/usr/bin/python3").is_file(), "the room helper runs under /usr/bin/python3")
class RoomHelperOnThisAccount(unittest.TestCase):
    """The helper's own behaviour, started as a child of this test with a private HOME."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="xt-room-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.marker = "xt-room-test-" + os.urandom(4).hex()
        self.addCleanup(self.kill_leftovers)

    def kill_leftovers(self):
        for pid in _alive(self.marker):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def start(self, command, seconds=60, interactive=False, job=None):
        job = job or room.new_job_id()
        data = command.encode()
        code, reply, err = _helper(self.home, "start", job, str(seconds), "workspace", "test-owner",
                                   "1" if interactive else "0", str(len(data)), payload=data)
        self.assertEqual(code, 0, (reply, err))
        return job, reply

    def drain(self, job, deadline=30):
        offset, data, gap, end = 0, b"", 0, time.monotonic() + deadline
        while time.monotonic() < end:
            code, reply, err = _helper(self.home, "output", job, str(offset), "500", str(room.READ_BYTES))
            self.assertEqual(code, 0, (reply, err))
            data += room.decode(reply["data"])
            gap += reply["gap"]
            offset = reply["offset"]
            if reply["done"]:
                return data, gap, reply["status"]
        self.fail("job did not finish")

    def test_hello_names_the_account_and_the_machine(self):
        code, reply, _ = _helper(self.home, "hello")
        self.assertEqual(code, 0)
        self.assertEqual(reply["uid"], os.getuid())
        self.assertEqual(reply["boot_id"], Path("/proc/sys/kernel/random/boot_id").read_text().strip())
        self.assertEqual(reply["protocol"], room.PROTOCOL)

    def test_a_job_runs_in_the_workspace_with_a_fixed_environment_and_returns_its_exit_status(self):
        job, _ = self.start("pwd; echo out; echo err >&2; printf '%s|%s' \"$PATH\" \"${SSH_CLIENT-unset}\"; exit 7")
        data, gap, status = self.drain(job)
        lines = data.decode().splitlines()
        self.assertEqual(lines[0], str(self.home / "workspace"))
        self.assertIn("out", lines)
        self.assertIn("err", lines)
        self.assertEqual(lines[-1], room.ROOM_PATH + "|unset")
        self.assertEqual((status["exit_code"], status["timed_out"], status["stopped"], gap), (7, False, False, 0))

    def test_stop_ends_the_job_and_every_child_however_it_left_the_group(self):
        command = (f"{nap(1001, self.marker)} & setsid {nap(1002, self.marker)} & "
                   f"({nap(1003, self.marker)} &); nohup {nap(1004, self.marker)} >/dev/null 2>&1 & "
                   f"python3 -c 'import os,sys,time; os.fork() or (os.setsid(), os.fork() or time.sleep(1005))' "
                   f"1005 {self.marker} & echo ready; {nap(1006, self.marker)}")
        job, _ = self.start(command)
        numbers = (1001, 1002, 1003, 1004, 1005, 1006)
        deadline = time.monotonic() + 15
        while not all(_alive(self.marker, number=n) for n in numbers) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(all(_alive(self.marker, number=n) for n in numbers),
                        [n for n in numbers if not _alive(self.marker, number=n)])
        code, reply, err = _helper(self.home, "stop", job)
        self.assertEqual(code, 0, (reply, err))
        self.assertEqual((reply["remaining"], reply["status"]["stopped"]), (0, True), reply)
        self.assertEqual(_alive(self.marker), [])
        code, reply, _ = _helper(self.home, "forget", job)
        self.assertEqual(code, 0, reply)
        self.assertFalse((self.home / room.BASE / "jobs" / job).exists())

    def test_the_main_command_ending_ends_its_background_children_like_a_container(self):
        job, _ = self.start(f"{nap(1011, self.marker)} & echo started")
        data, _, status = self.drain(job)
        self.assertEqual((data, status["exit_code"]), (b"started\n", 0))
        self.assertEqual(_alive(self.marker), [])

    def test_the_room_enforces_the_timeout_itself(self):
        job, _ = self.start(f"echo begin; {nap(1021, self.marker)}", seconds=1)
        started = time.monotonic()
        data, _, status = self.drain(job)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((data, status["exit_code"], status["timed_out"]), (b"begin\n", None, True))
        self.assertEqual(_alive(self.marker), [])

    def test_input_reaches_the_job_and_close_ends_its_input(self):
        job, _ = self.start("read a; echo got:$a; cat; echo end", interactive=True)
        for text, close in ((b"one\n", False), (b"two\n", False), (b"three", True)):
            code, reply, err = _helper(self.home, "input", job, str(len(text)), "1" if close else "0", payload=text)
            self.assertEqual(code, 0, (reply, err))
        data, _, status = self.drain(job)
        self.assertEqual((data, status["exit_code"]), (b"got:one\ntwo\nthreeend\n", 0))
        code, reply, _ = _helper(self.home, "input", job, "1", "0", payload=b"x")
        self.assertEqual((code, reply["error"]), (3, "this job is no longer reading input"))

    def test_unread_output_on_the_room_is_capped_and_the_gap_is_counted(self):
        total = room.SPOOL_BYTES * 3
        job, _ = self.start(f"head -c {total} /dev/zero | tr '\\0' a; echo; echo tail-line")
        deadline = time.monotonic() + 30
        while not (self.home / room.BASE / "jobs" / job / "status.json").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        on_disk = sum(p.stat().st_size for p in (self.home / room.BASE / "jobs" / job).glob("out.*"))
        self.assertLessEqual(on_disk, room.SPOOL_BYTES + room.SEGMENT_BYTES)
        data, gap, status = self.drain(job)
        self.assertEqual(len(data) + gap, total + len(b"\ntail-line\n"))
        self.assertGreater(gap, 0)
        self.assertTrue(data.endswith(b"a\ntail-line\n"))
        self.assertTrue(data.startswith(b"a" * room.SEGMENT_BYTES))
        self.assertEqual(status["exit_code"], 0)

    def test_put_and_get_are_bounded_and_stay_inside_the_workspace(self):
        body = os.urandom(70_000)
        code, reply, err = _helper(self.home, "put", "workspace", "src/deep/file.bin", str(len(body)), "420",
                                   payload=body)
        self.assertEqual(code, 0, (reply, err))
        self.assertEqual((self.home / "workspace/src/deep/file.bin").read_bytes(), body)
        code, reply, _ = _helper(self.home, "get", "workspace", "src/deep/file.bin", str(len(body)))
        self.assertEqual((code, room.decode(reply["data"])), (0, body))
        code, reply, _ = _helper(self.home, "get", "workspace", "src/deep/file.bin", str(len(body) - 1))
        self.assertEqual((code, reply["error"]), (3, f"the file is larger than {len(body) - 1} bytes"))
        outside = self.home / "outside.txt"
        outside.write_text("bench secret")
        (self.home / "workspace/link").symlink_to(outside)
        (self.home / "workspace/dirlink").symlink_to(self.home)
        for path in ("link", "dirlink/outside.txt", "../outside.txt", "/etc/hostname"):
            code, reply, _ = _helper(self.home, "get", "workspace", path, "100")
            self.assertEqual(code, 3, (path, reply))
            code, reply, _ = _helper(self.home, "put", "workspace", path, "1", "420", payload=b"y")
            self.assertEqual(code, 3, (path, reply))
        self.assertEqual(outside.read_text(), "bench secret")

    def test_the_network_probe_calls_an_open_account_open(self):
        code, reply, _ = _helper(self.home, "netprobe")
        self.assertEqual(code, 0, reply)
        if reply["results"][0] in ("EPERM", "EACCES"):
            self.skipTest("this account's own outbound network is closed by a firewall")
        self.assertEqual(reply["closed"], False, reply)

    def test_a_helper_from_a_different_protocol_or_an_unknown_operation_is_refused(self):
        code, reply, _ = _helper(self.home, "shell")
        self.assertEqual((code, reply["error"]), (3, "unknown room operation"))
        code, reply, _ = _helper(self.home, "output", "not-a-job", "0", "0", "10")
        self.assertEqual((code, reply["error"]), (3, "no such job"))


class ClosedNetworkClaim(unittest.IsolatedAsyncioTestCase):
    """check() believes a room's "network": "closed" only when the room's own probe was refused."""

    async def test_a_room_that_claims_a_closed_network_is_refused_when_its_probe_gets_through(self):
        folder = Path(tempfile.mkdtemp(prefix="xt-room-claim-"))
        self.addCleanup(shutil.rmtree, folder)
        settings = room.RoomSettings(host="192.0.2.7", port=22, user="room", network="closed",
                                     known_hosts=_private(folder / "known", b"x", 0o644),
                                     identity=_private(folder / "client"))
        answers = {"hello": {"protocol": room.PROTOCOL, "uid": os.getuid() + 1, "boot_id": "another machine"},
                   "netprobe": {"closed": False, "results": ["sent", "EAFNOSUPPORT"]}}
        asked = []

        async def answer(op, *args, **kwargs):
            asked.append(op)
            return answers[op]

        channel = room.RoomChannel(settings)
        channel._call = answer
        with self.assertRaises(room.RoomRefused) as caught:
            await channel.check()
        self.assertTrue(str(caught.exception).startswith("the room's settings say its network is closed"))
        answers["netprobe"] = {"closed": True, "results": ["EPERM", "EAFNOSUPPORT"]}
        self.assertEqual((await channel.check())["network"], "closed")
        self.assertEqual(asked, ["hello", "netprobe", "hello", "netprobe"])
        open_room = room.RoomChannel(room.RoomSettings(host="192.0.2.7", port=22, user="room",
                                                       known_hosts=settings.known_hosts, identity=settings.identity))
        open_room._call = answer
        self.assertEqual((await open_room.check())["network"], "open")  # no claim, no probe
        self.assertEqual(asked[-1], "hello")


class _Peer:
    """An in-process AsyncSSH server for the refusal cases. Commands it is asked to run are recorded;
    only when `run_commands` is set does it run one, under this test's own account."""

    def __init__(self, asyncssh, run_commands=False):
        self.asyncssh, self.run_commands = asyncssh, run_commands
        self.host = asyncssh.generate_private_key("ssh-ed25519")
        self.client = asyncssh.generate_private_key("ssh-ed25519")
        self.commands = []

    async def __aenter__(self):
        asyncssh, client_key, commands, run = self.asyncssh, self.client.export_public_key(), self.commands, \
            self.run_commands

        class Server(asyncssh.SSHServer):
            def begin_auth(self, username):
                return True

            def public_key_auth_supported(self):
                return True

            def validate_public_key(self, username, key):
                return username == "room" and key.export_public_key() == client_key

        async def respond(process):
            commands.append(process.command)
            if not run:
                process.exit(1)
                return
            proc = await asyncio.create_subprocess_exec(
                "/bin/sh", "-c", process.command, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={"PATH": "/usr/bin:/bin", "HOME": self.home})
            await process.redirect(stdin=proc.stdin, stdout=proc.stdout, stderr=proc.stderr)
            process.exit(await proc.wait())

        self.home = tempfile.mkdtemp(prefix="xt-room-peer-")
        self.listener = await asyncssh.listen("127.0.0.1", 0, server_factory=Server, server_host_keys=[self.host],
                                              process_factory=respond, encoding=None, allow_pty=False,
                                              password_auth=False, kbdint_auth=False, agent_forwarding=False,
                                              x11_forwarding=False, login_timeout=5)
        self.port = self.listener.get_port()
        return self

    async def __aexit__(self, *exc):
        self.listener.close()
        await self.listener.wait_closed()
        shutil.rmtree(self.home, True)


@unittest.skipUnless(room.SSH.is_file() and importlib.util.find_spec("asyncssh"),
                     "needs the system OpenSSH client and the test-ssh extra")
class AsyncsshRefusals(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import asyncssh
        self.asyncssh = asyncssh
        self.dir = Path(tempfile.mkdtemp(prefix="xt-room-keys-"))
        self.addCleanup(shutil.rmtree, self.dir)

    def files(self, peer, name="right", *, host_key=None, client=None, pin=True):
        known = self.dir / f"{name}-known-host"
        line = f"[127.0.0.1]:{peer.port} ".encode() + (host_key or peer.host).export_public_key()
        _private(known, line if pin else f"[127.0.0.1]:{peer.port + 1} ".encode() + peer.host.export_public_key(),
                 0o644)
        identity = _private(self.dir / f"{name}-client", (client or peer.client).export_private_key("openssh"))
        return room.RoomSettings(host="127.0.0.1", port=peer.port, user="room", known_hosts=known,
                                 identity=identity, test_room=True)

    async def test_a_wrong_host_key_a_wrong_client_key_and_an_unpinned_host_are_refused_before_any_command(self):
        async with _Peer(self.asyncssh) as peer:
            other = self.asyncssh.generate_private_key("ssh-ed25519")
            cases = {
                "wrong host key": (self.files(peer, "host", host_key=other), "the room's host key is not the pinned key"),
                "wrong client key": (self.files(peer, "client", client=other), "the room refused the bench's key"),
                "unpinned host": (self.files(peer, "unpinned", pin=False), "the room's host has no pinned key"),
            }
            for name, (settings, message) in cases.items():
                with self.subTest(name):
                    with self.assertRaises(room.RoomRefused) as caught:
                        await room.RoomChannel(settings).hello()
                    self.assertEqual(str(caught.exception), message)
            self.assertEqual(peer.commands, [])
            # Control: with the right keys the same peer is asked to run the helper (and refuses to).
            with self.assertRaises(room.RoomUnavailable):
                await room.RoomChannel(self.files(peer)).hello()
            self.assertEqual(len(peer.commands), 1)

    async def test_the_right_keys_reach_the_room_and_a_room_that_is_the_bench_itself_is_refused(self):
        async with _Peer(self.asyncssh, run_commands=True) as peer:
            channel = room.RoomChannel(self.files(peer))
            facts = await channel.hello()
            self.assertEqual((facts["uid"], len(peer.commands)), (os.getuid(), 1))
            self.assertTrue(peer.commands[0].startswith("exec /usr/bin/python3 -I -S -c "))
            with self.assertRaises(room.RoomRefused) as caught:
                await channel.check()
            self.assertEqual(str(caught.exception), "the room account is the bench's own account")
            with self.assertRaises(room.RoomRefused):
                await channel.run("echo never", 5, [Capture(1024)])
            self.assertEqual(len(peer.commands), 3)  # hello twice (check is not cached after a refusal), never start


def _real_settings(known="KNOWN_HOSTS", identity="IDENTITY"):
    env = os.environ
    return room.RoomSettings(
        host=env["XENTECK_TEST_ROOM_HOST"], port=int(env["XENTECK_TEST_ROOM_PORT"]), user=env["XENTECK_TEST_ROOM_USER"],
        known_hosts=Path(env["XENTECK_TEST_ROOM_" + known]), identity=Path(env["XENTECK_TEST_ROOM_" + identity]),
        test_room=True)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RealTestRoom(unittest.IsolatedAsyncioTestCase):
    """A second ordinary account on this machine behind a real sshd, marked a test room."""

    async def asyncSetUp(self):
        self.settings = _real_settings()
        self.channel = room.RoomChannel(self.settings)
        self.uid = int(os.environ["XENTECK_TEST_ROOM_UID"])
        self.marker = "xt-room-real-" + os.urandom(4).hex()

    async def test_room_channel_pass_line(self):
        facts = await self.channel.check()
        self.assertNotEqual(self.uid, os.getuid(), "the test room must be another account")
        self.assertEqual((facts["uid"], facts["user"], facts["same_machine"]), (self.uid, self.settings.user, True))

        # A command on the room account; its output streams to the bench while it runs.
        seen = []

        class Timed(Capture):
            def feed(self, chunk):
                seen.append((time.monotonic(), chunk))
                super().feed(chunk)

        capture = Timed(8192)
        code, timed_out = await self.channel.run("id -u; echo first; sleep 2; echo second; exit 7", 30, [capture])
        finished = time.monotonic()
        out = capture.render()["output"].splitlines()
        self.assertEqual((code, timed_out, out), (7, False, [str(self.uid), "first", "second"]))
        first = next(when for when, chunk in seen if b"first" in chunk)
        self.assertGreater(finished - first, 1.5, "the first line arrived only when the command ended")

        # Standard input, and the room's own timeout.
        capture = Capture(8192)
        self.assertEqual(await self.channel.run("tr a-z A-Z", 30, [capture], stdin=b"quiet\n"), (0, False))
        self.assertEqual(capture.render()["output"], "QUIET\n")
        started = time.monotonic()
        self.assertEqual(await self.channel.run(f"{nap(1031, self.marker)}", 2, [Capture(1024)]), (None, True))
        self.assertLess(time.monotonic() - started, 15)
        self.assertEqual(_alive(self.marker, self.uid), [])

        # A long job, fed and read, then stopped with every child of it.
        command = (f"{nap(1041, self.marker)} & setsid {nap(1042, self.marker)} & ({nap(1043, self.marker)} &); "
                   f"nohup {nap(1044, self.marker)} >/dev/null 2>&1 & read line; echo got:$line; {nap(1045, self.marker)}")
        job = await self.channel.start(command, 120, interactive=True)
        await self.channel.input(job, b"hello\n")
        text, offset = b"", 0
        numbers = (1041, 1042, 1043, 1044, 1045)
        for _ in range(40):
            reply = await self.channel.output(job, offset, wait=1)
            text, offset = text + reply["data"], reply["offset"]
            if b"got:hello" in text and all(_alive(self.marker, self.uid, n) for n in numbers):
                break
        self.assertIn(b"got:hello", text)
        self.assertTrue(all(_alive(self.marker, self.uid, n) for n in numbers))
        result = await self.channel.stop(job)
        self.assertEqual((result["remaining"], result["status"]["stopped"]), (0, True))
        self.assertEqual(_alive(self.marker, self.uid), [], "a child of the stopped job is still alive")
        capture = Capture(8192)
        pattern = f"[{self.marker[0]}]{self.marker[1:]}"  # never matches this command's own line
        await self.channel.run(f"pgrep -u $(id -u) -f '{pattern}' || echo none", 30, [capture])
        self.assertEqual(capture.render()["output"], "none\n")
        await self.channel.forget(job)

        # Bounded files in the room's workspace.
        body = os.urandom(50_000)
        await self.channel.put("notes/data.bin", body)
        self.assertEqual(await self.channel.get("notes/data.bin", 50_000), body)
        with self.assertRaises(room.RoomError):
            await self.channel.get("notes/data.bin", 49_999)
        with self.assertRaises(ValueError):
            await self.channel.put("../escape", b"x")

        # Refusals against the real sshd: nothing more runs on the room.
        before = await self.room_logins()
        refusals = {
            "the room's host key is not the pinned key": _real_settings(known="WRONG_KNOWN_HOSTS"),
            "the room refused the bench's key": _real_settings(identity="WRONG_IDENTITY"),
            "the room's host has no pinned key": _real_settings(known="UNPINNED_KNOWN_HOSTS"),
        }
        for message, settings in refusals.items():
            with self.subTest(message), self.assertRaises(room.RoomRefused) as caught:
                await room.RoomChannel(settings).check()
            self.assertEqual(str(caught.exception), message)
        self.assertEqual(await self.room_logins(), before + 1, "only this count's own login reached the room")
        print(PASS + ".")

    async def room_logins(self):
        """How many helper calls the room has answered, counted by the room itself."""
        return (await self.channel.hello())["calls"]


if __name__ == "__main__":
    unittest.main()
