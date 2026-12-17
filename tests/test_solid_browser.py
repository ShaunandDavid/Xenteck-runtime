"""The seat's browser in the solid room (run plan v7 A8; docs/SOLID_ROOM.md).

Pass line (RealSolidBrowser, opt-in, against a test room with Chrome or Chromium installed):
"Browser, solid room: the seat's page opened in headless Chromium started on the room as the
room's account, never under the bench's; the page's script ran; the runtime fetched only the
page's own origin and refused and listed everything else; a hold while the page loaded stopped
the browser, and no process or profile of it was left on the room."

SolidBrowserWiring runs everywhere and needs no room: with --seat-room, --seat-browser names the
browser's path on the room and browser.open keeps the light tool's name, fields, scope, risk and
description (P9), with the light time limit plus the room's round trips.

RoomHelperBrowser runs the room helper's browser operation on this machine as this account, with
/bin/sh standing in for the SSH client (Fixture-tested: no second account, no sshd): a start that
stays silent, a start that exits, a path with no browser, every process a browser started
(including ones that left its session) stopped, a browser whose bench closed its side or whose
time ran out ended by the room itself, a helper killed outright cleaned up by the job's stop, and
a real Chromium reading a page through the relay when one is installed.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import tempfile
import threading
import time
import unittest
from unittest import mock
from uuid import uuid4

try:
    import httpx
except ImportError:
    httpx = None

from test_seat_browser import BROWSER, Site, public_dns
from test_solid_shell import _room_processes
from xenteck import room_channel as room
from xenteck import seat_browser
from xenteck.cli import build_runtime
from xenteck.seat_agents import CALLER
from xenteck.seat_browser import SCOPE, BrowserError, SeatBrowser
from xenteck.solid_browser import LIFETIME, ROOM_SECONDS, SolidBrowser, room_browser_path
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

PASS = ("Browser, solid room: the seat's page opened in headless Chromium started on the room as the room's account, "
        "never under the bench's; the page's script ran; the runtime fetched only the page's own origin and refused "
        "and listed everything else; a hold while the page loaded stopped the browser, and no process or profile of "
        "it was left on the room.")
NON_ROOT = hasattr(os, "geteuid") and os.geteuid() != 0
CHROME_NAMES = ("chrome", "chromium", "headless_shell", "chrome_crashpad", "chrome-sandbox", "nacl_helper")


def operator_files(root):
    keys = root / "keys"
    keys.mkdir(mode=0o700)
    known, identity = keys / "known-host", keys / "client"
    known.write_text("[127.0.0.1]:2222 ssh-ed25519 AAAA\n")
    identity.write_text("not a key\n")
    identity.chmod(0o600)
    return keys, known, identity


def profiles(uid):
    """The browser profiles of one account in /tmp (the room's, or this machine's for the stand-in)."""
    found = []
    for name in os.listdir("/tmp"):
        if name.startswith("xenteck-browser-"):
            try:
                if os.lstat("/tmp/" + name).st_uid == uid:
                    found.append(name)
            except FileNotFoundError:
                pass
    return sorted(found)


def alive(marker):
    """Live processes on this machine whose command line carries marker."""
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if marker.encode() in Path(f"/proc/{name}/cmdline").read_bytes():
                stat = Path(f"/proc/{name}/stat").read_text()
                if stat[stat.rindex(")") + 2:].split()[0] != "Z":
                    found.append(int(name))
        except OSError:
            continue
    return found


@unittest.skipIf(httpx is None, "requires httpx (the search extra)")
class SolidBrowserWiring(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-solid-browser-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.keys, known, identity = operator_files(self.root)
        self.work = self.root / "work"
        self.work.mkdir()
        self.settings = self.keys / "room.json"
        self.settings.write_text(json.dumps({"host": "127.0.0.1", "port": 2222, "user": "room",
                                             "known_hosts": str(known), "identity": str(identity),
                                             "test_room": True, "network": "closed"}))
        self.settings.chmod(0o600)

    def runtime(self, name, **options):
        return build_runtime(self.root / f"{name}.sqlite", Workspace(self.work), seat_budget="open", **options)

    def test_with_the_room_the_browser_is_the_rooms_and_keeps_the_light_tool(self):
        on_room = "/opt/room-only/chrome"  # a path on the room; the bench has no such file
        _, engine = self.runtime("solid", seat_room=str(self.settings), seat_browser=on_room)
        spec = engine.broker.specs["browser.open"]
        self.assertIsInstance(spec.handler.__self__, SolidBrowser)
        self.assertEqual(spec.handler.__self__.binary, on_room)
        self.assertFalse(spec.description.startswith("Not available in the solid room"))
        light = SeatBrowser("/usr/bin/false").spec()
        self.assertEqual((spec.name, spec.fields, spec.types, spec.optional, spec.scope, spec.risk, spec.description),
                         (light.name, light.fields, light.types, light.optional, SCOPE, "ask", light.description))
        self.assertEqual(spec.timeout, light.timeout + ROOM_SECONDS)
        self.assertEqual(LIFETIME, light.timeout + ROOM_SECONDS)
        for bad in ("chrome", "relative/chrome", "/opt/../bin/chrome", "/opt/chrome with space", "/opt/chrome\0"):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.runtime("bad", seat_room=str(self.settings), seat_browser=bad)
        with self.assertRaises(ValueError):  # the light room still needs the browser on this machine
            self.runtime("light", seat_browser=on_room)
        _, plain = self.runtime("plain", seat_room=str(self.settings))
        self.assertNotIn("browser.open", plain.broker.specs)

    def test_room_browser_paths(self):
        self.assertEqual(room_browser_path("/usr/bin/google-chrome"), "/usr/bin/google-chrome")
        for bad in (None, "", "/", "x", "/a/../b", "/a b", "~/chrome", "/a\nb"):
            with self.subTest(bad), self.assertRaises(ValueError):
                room_browser_path(bad)


class StandIn:
    """The room helper on this machine as this account: /bin/sh stands in for the SSH client and
    the account's home is a scratch folder. Fixture tests only (P4: a real room is another machine)."""

    def __init__(self, root):
        self.home = root / "home"
        self.home.mkdir()
        _, known, identity = operator_files(root)
        self.settings = room.RoomSettings(host="127.0.0.1", port=2222, user="room", known_hosts=known,
                                          identity=identity, test_room=True, network="closed")
        self.patches = [mock.patch.object(room, "SSH", Path("/bin/sh")),
                        mock.patch.object(room, "ssh_argv", lambda settings, command: [
                            "/usr/bin/env", f"HOME={self.home}", "/bin/sh", "-c", command]),
                        mock.patch.object(room.RoomChannel, "check", self.check)]

    @staticmethod
    async def check(channel):
        return {"uid": os.getuid(), "network": "closed", "same_machine": True}

    def __enter__(self):
        for patch in self.patches:
            patch.start()
        return room.RoomChannel(self.settings)

    def __exit__(self, *exc):
        for patch in reversed(self.patches):
            patch.stop()

    def jobs(self):
        folder = self.home / room.BASE / "jobs"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


@unittest.skipUnless(NON_ROOT and httpx is not None and Path("/usr/bin/python3").exists(),
                     "needs httpx, /usr/bin/python3 and a non-root account")
class RoomHelperBrowser(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-room-browser-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.stand_in = StandIn(self.root)
        self.before = profiles(os.getuid())
        self.marker = "xt-room-browser-" + uuid4().hex[:8]

    def tearDown(self):
        for pid in alive(self.marker):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def fake(self, name, body):
        """A stand-in browser: logs each start (its PID and profile), then does body. In body, NAP
        sleeps 300 seconds with this test's marker in its command line, so alive() finds it. (Not
        a renamed copy of sleep(1): a multi-call coreutils, as on newer runners, refuses that name.)"""
        body = body.replace("NAP", f"/usr/bin/python3 -c 'import sys,time; time.sleep(int(sys.argv[1]))' 300 "
                                   f"{self.marker}")
        log = self.root / f"{name}.log"
        script = self.root / name
        script.write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in --user-data-dir=*) profile="${a#*=}";; esac; '
                          f'done\necho "$$ $profile" >> {log}\n{body}\n')
        script.chmod(0o755)
        return str(script), log

    def assert_nothing_left(self):
        self.assertEqual(alive(self.marker), [], "a process the browser started is still alive")
        self.assertEqual(self.stand_in.jobs(), [], "a browser job's folder is left on the room")
        self.assertEqual(profiles(os.getuid()), self.before, "a browser profile is left on the room")

    def test_a_start_that_stays_silent_twice_is_ended_on_the_room_twice(self):
        binary, log = self.fake("silent", "NAP & setsid NAP & exec NAP")
        site = Site()
        with self.stand_in as channel, mock.patch.object(seat_browser, "STARTS", (1, 1)), \
                self.assertRaises(BrowserError) as caught:
            asyncio.run(SolidBrowser(channel, binary, resolver=public_dns, transport=site.transport())
                        .open("https://docs.example.org/seat"))
        self.assertEqual(str(caught.exception), "the browser did not answer within 1 seconds of starting (second "
                                                 "start; the first stayed silent for 1 seconds and was stopped)")
        starts = [line.split(" ") for line in log.read_text().splitlines()]
        self.assertEqual(len(starts), 2)
        self.assertNotEqual(starts[0][1], starts[1][1])  # each start had its own new profile
        self.assertTrue(all(profile.startswith("/tmp/xenteck-browser-") for _, profile in starts))
        self.assertEqual(site.requests, [])
        self.assert_nothing_left()

    def test_a_browser_that_exits_while_starting_is_named_and_not_started_again(self):
        binary, log = self.fake("exits", "exit 1")
        with self.stand_in as channel, self.assertRaises(BrowserError) as caught:
            asyncio.run(SolidBrowser(channel, binary, resolver=public_dns, transport=Site().transport())
                        .open("https://docs.example.org/seat"))
        self.assertEqual(str(caught.exception), "the browser exited with status 1 while starting")
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.assert_nothing_left()

    def test_a_known_startup_failure_is_named_without_the_browsers_words(self):
        binary, _ = self.fake("nosandbox", "echo '[1:1:ERROR] No usable sandbox! /home/someone/secret' >&2; exit 1")
        with self.stand_in as channel, self.assertRaises(BrowserError) as caught:
            asyncio.run(SolidBrowser(channel, binary, resolver=public_dns, transport=Site().transport())
                        .open("https://docs.example.org/seat"))
        self.assertTrue(str(caught.exception).startswith("Chromium's sandbox is not available"), caught.exception)
        self.assertNotIn("secret", str(caught.exception))
        self.assert_nothing_left()

    def test_no_browser_at_that_path_on_the_room(self):
        with self.stand_in as channel, self.assertRaises(BrowserError) as caught:
            asyncio.run(SolidBrowser(channel, str(self.root / "absent"), resolver=public_dns,
                                     transport=Site().transport()).open("https://docs.example.org/seat"))
        self.assertEqual(str(caught.exception), "the room has no executable browser at that path")
        self.assert_nothing_left()

    def test_the_room_ends_the_browser_when_the_bench_closes_its_side_or_its_time_runs_out(self):
        binary, _ = self.fake("hangs", "NAP & exec NAP")

        async def scenario(channel, seconds, close):
            job = room.new_job_id()
            stream = await channel.browser(job, binary, seat_browser.FLAGS, seat_browser.STARTUP_MARKERS,
                                           seat_browser.ERRORS, seconds)
            facts = await asyncio.wait_for(stream.ready(), 20)
            await self.until(lambda: len(alive(self.marker)) == 2, "the browser's two programs")
            began = time.monotonic()
            if close:
                stream.close()
            else:  # the bench keeps its side open: the room's own time limit ends the browser
                await asyncio.wait_for(asyncio.shield(stream.demux), seconds + 10)
            end = await stream.finish(seconds + 10)
            took = time.monotonic() - began
            await channel.stop_confirmed(job)
            return facts, end, took

        with self.stand_in as channel:
            facts, end, took = asyncio.run(scenario(channel, 120, close=True))
            self.assertEqual(facts["uid"], os.getuid())
            self.assertEqual((end["ended"], end["remaining"], end["timed_out"]), (None, 0, False))
            self.assertLess(took, 10)
            self.assert_nothing_left()
            _, end, took = asyncio.run(scenario(channel, 2, close=False))
            self.assertEqual((end["ended"], end["remaining"], end["timed_out"]), (None, 0, True))
            self.assert_nothing_left()

    def test_a_helper_killed_outright_is_cleaned_up_by_the_jobs_stop(self):
        # Without its helper, the job's stop finds the browser's processes by its group and session
        # (as for a shell job whose supervisor died); one that left both is found only while the
        # helper, their subreaper, lives (the test above).
        binary, _ = self.fake("orphans", "NAP & exec NAP")

        async def scenario(channel):
            job = room.new_job_id()
            stream = await channel.browser(job, binary, seat_browser.FLAGS, seat_browser.STARTUP_MARKERS,
                                           seat_browser.ERRORS, 120)
            await asyncio.wait_for(stream.ready(), 20)
            await self.until(lambda: len(alive(self.marker)) == 2, "the browser's two programs")
            stream.kill()  # the helper itself dies (with SSH, a lost connection only closes its input)
            await asyncio.wait_for(stream.proc.wait(), 10)
            self.assertEqual(len(alive(self.marker)), 2)  # orphaned, still running
            await channel.stop_confirmed(job)

        with self.stand_in as channel:
            asyncio.run(scenario(channel))
        self.assertEqual(alive(self.marker), [])
        self.assertEqual(self.stand_in.jobs(), [])
        self.assertEqual(profiles(os.getuid()), self.before)

    @unittest.skipIf(BROWSER is None, "needs Chrome or Chromium (XENTECK_SEAT_BROWSER or on PATH)")
    def test_a_real_browser_reads_a_page_through_the_room_helper(self):
        site = Site()
        with self.stand_in as channel:
            browser = SolidBrowser(channel, BROWSER, resolver=public_dns, transport=site.transport())
            result = asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertEqual(result["title"], "Seat notes")
        self.assertIn("Script ran: 42", result["content"])
        listed = {(r["method"], r["url"]): r["decision"] for r in result["requests"]}
        self.assertEqual(listed[("GET", "https://docs.example.org/seat")], "fetched")
        self.assertEqual(listed[("GET", "https://tracker.example.net/beacon?from=seat")], "refused")
        self.assertEqual(listed[("POST", "https://docs.example.org/save")], "refused")
        self.assertEqual(sorted(r.url.path for r in site.requests), ["/seat", "/style.css"])
        self.assertEqual([start["uid"] for start in browser.started], [os.getuid()])
        self.assertEqual(self.stand_in.jobs(), [])
        self.assertEqual(profiles(os.getuid()), self.before)

    @staticmethod
    async def until(predicate, what, seconds=20):
        end = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > end:
                raise AssertionError(f"timed out waiting for {what}")
            await asyncio.sleep(0.05)


class Watch:
    """Every account that ran a Chrome or Chromium process on this machine while the watch was on."""

    def __init__(self):
        self.uids, self.stop = set(), threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        while not self.stop.is_set():
            for name in os.listdir("/proc"):
                if not name.isdigit():
                    continue
                try:
                    comm = Path(f"/proc/{name}/comm").read_text().strip()
                    if comm.startswith(CHROME_NAMES):
                        self.uids.add(os.stat(f"/proc/{name}").st_uid)
                except OSError:
                    continue
            self.stop.wait(0.02)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(5)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
@unittest.skipUnless(NON_ROOT and httpx is not None and BROWSER is not None and Ed25519PrivateKey is not None,
                     "needs httpx, the approval extra, Chrome or Chromium and a non-root account")
class RealSolidBrowser(unittest.TestCase):
    def setUp(self):
        env = os.environ
        self.uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.settings = room.RoomSettings(
            host=env["XENTECK_TEST_ROOM_HOST"], port=int(env["XENTECK_TEST_ROOM_PORT"]),
            user=env["XENTECK_TEST_ROOM_USER"], known_hosts=Path(env["XENTECK_TEST_ROOM_KNOWN_HOSTS"]),
            identity=Path(env["XENTECK_TEST_ROOM_IDENTITY"]), test_room=True,
            network=env.get("XENTECK_TEST_ROOM_NETWORK", "open"), workspace="browser-" + os.urandom(4).hex())
        self.root = Path(tempfile.mkdtemp(prefix="xt-real-room-browser-"))
        self.addCleanup(shutil.rmtree, self.root)

    def test_solid_browser_pass_line(self):
        self.assertEqual(self.settings.network, "closed", "the test room's network must be closed")
        self.assertNotEqual(self.uid, os.getuid())
        self.assertEqual(_room_processes(self.uid), [])
        before = profiles(self.uid)

        # 1. A page, read by Chromium on the room.
        site = Site()
        browser = SolidBrowser(room.RoomChannel(self.settings), BROWSER, resolver=public_dns,
                               transport=site.transport())
        with Watch() as watch:
            result = asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertEqual(result["title"], "Seat notes")
        self.assertIn("Script ran: 42", result["content"])
        listed = {(r["method"], r["url"]): r["decision"] for r in result["requests"]}
        self.assertEqual(listed[("GET", "https://docs.example.org/seat")], "fetched")
        self.assertEqual(listed[("GET", "https://docs.example.org/style.css")], "fetched")
        for refused in (("GET", "https://tracker.example.net/beacon?from=seat"),
                        ("GET", "https://images.example.net/pixel.png"), ("POST", "https://docs.example.org/save")):
            self.assertEqual(listed[refused], "refused", refused)
        fetched = sorted(r["url"] for r in result["requests"] if r["decision"] == "fetched")
        self.assertEqual(sorted(f"https://docs.example.org{r.url.raw_path.decode()}" for r in site.requests), fetched)
        self.assertEqual(watch.uids, {self.uid}, "Chromium ran under an account other than the room's")
        self.assertEqual([start["uid"] for start in browser.started], [self.uid])
        self.assertEqual(_room_processes(self.uid), [], "a process of the browser is alive on the room")
        self.assertEqual(profiles(self.uid), before, "a browser profile is left on the room")

        # 2. A hold while the page loads: the page's first request arrives, the hold lands.
        from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        generation = gate.open_generation()["generation"]
        held_site, held = Site(), []

        def first_then_hold(request):
            response = held_site(request)
            if not held:
                command = ControlCommand(system, generation, "trigger", "threshold_reached", uuid4().hex,
                                         int(time.time()) + 45)
                gate.submit(command, keys[0].sign(command.signable()))
                held.append(1)
            return response

        held_browser = SolidBrowser(room.RoomChannel(self.settings), BROWSER,
                                    type("E", (), {"governance": gate})(), resolver=public_dns,
                                    transport=httpx.MockTransport(first_then_hold))

        async def scenario():
            token = CALLER.set(("task", generation))
            try:
                await held_browser.open("https://docs.example.org/seat")
            finally:
                CALLER.reset(token)

        with Watch() as watch, self.assertRaises(GovernanceHeld):
            asyncio.run(scenario())
        self.assertEqual([r.url.path for r in held_site.requests], ["/seat"])
        self.assertEqual(watch.uids, {self.uid})
        self.assertEqual(_room_processes(self.uid), [], "a process of the browser is alive on the room after the hold")
        self.assertEqual(profiles(self.uid), before, "a browser profile is left on the room after the hold")
        print(PASS)


if __name__ == "__main__":
    unittest.main()
