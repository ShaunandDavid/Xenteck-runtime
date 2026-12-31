"""Seat browser: a real headless Chromium with no network of its own; the runtime fetches the
approved origin's GET requests itself, refuses everything else and lists every request."""
import asyncio
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import time
import unittest
from uuid import uuid4

try:
    import httpx
except ImportError:
    httpx = None

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_agents import CALLER
from xenteck.seat_browser import SCOPE, BrowserError, SeatBrowser, startup_failure
from xenteck.seat_web import WebFetchError
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None


def installed_browser():
    """A Chromium or Chrome for these tests: XENTECK_SEAT_BROWSER, or one on PATH."""
    named = os.environ.get("XENTECK_SEAT_BROWSER")
    if named:
        return named
    # Packaged Chrome first: it ships Chromium's setuid sandbox helper, which bare Chromium builds lack.
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return os.path.abspath(found)
    return None


BROWSER = installed_browser()
RUNNABLE = BROWSER is not None and httpx is not None and hasattr(os, "geteuid") and os.geteuid() != 0
WHY = "needs httpx, a Chromium (XENTECK_SEAT_BROWSER or on PATH) and a non-root user"

PAGE = b"""<!doctype html><html><head><title>Seat notes</title><link rel="icon" href="data:,">
<link rel="stylesheet" href="/style.css"></head><body><h1>Seat notes</h1><p>Read in a real browser.</p>
<p id="late"></p><img src="https://images.example.net/pixel.png" alt="">
<a href="/more">more</a> <a href="https://other.example.com/x">other</a>
<script>
document.getElementById("late").textContent = "Script ran: " + (6 * 7);
fetch("https://tracker.example.net/beacon?from=seat").catch(() => {});
fetch("/save", {method: "POST", body: "workspace secrets"}).catch(() => {});
</script></body></html>"""


class Site:
    """The approved origin as the runtime's client sees it: records each request it is sent."""

    def __init__(self, pages=None):
        self.requests = []
        self.pages = {"/seat": (200, {"content-type": "text/html; charset=utf-8"}, PAGE),
                      "/style.css": (200, {"content-type": "text/css"}, b"h1 { color: #123456 }"),
                      **(pages or {})}

    def __call__(self, request):
        self.requests.append(request)
        status, headers, body = self.pages.get(request.url.path, (404, {"content-type": "text/plain"}, b"missing"))
        return httpx.Response(status, headers=headers, content=body)

    def transport(self):
        return httpx.MockTransport(self)


async def public_dns(host):
    return ["93.184.216.34"]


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


@unittest.skipIf(httpx is None, "requires httpx (the search extra)")
class SeatBrowserRules(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def test_runtime_flag_and_scopes(self):
        binary = self.root / "chromium"
        binary.write_text("#!/bin/sh\nexit 1\n")
        binary.chmod(0o755)
        _, engine = build_runtime(self.root / "rt.sqlite", self.ws, seat_browser=str(binary))
        spec = engine.broker.specs["browser.open"]
        self.assertEqual((spec.scope, spec.risk), (SCOPE, "ask"))
        self.assertIn(SCOPE, open_seat_scopes(engine))
        _, plain = build_runtime(self.root / "rt2.sqlite", self.ws)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        for bad in ("chromium", str(self.root / "absent"), str(self.root)):
            with self.subTest(bad), self.assertRaises(ValueError):
                build_runtime(self.root / "rt3.sqlite", self.ws, seat_browser=bad)

    def test_a_slow_first_start_cannot_eat_the_page_s_time(self):
        """Pass line (2026-12-16): the browser gets two starts of 30 s each before it must answer;
        the page keeps 40 s; the tool's bound covers both starts and the page."""
        import xenteck.seat_browser as seat_browser
        self.assertEqual(len(seat_browser.STARTS), 2)
        self.assertTrue(all(seconds >= 30 for seconds in seat_browser.STARTS))
        self.assertGreaterEqual(seat_browser.VISIT_SECONDS, 40)
        self.assertEqual(seat_browser.SECONDS, sum(seat_browser.STARTS) + seat_browser.VISIT_SECONDS + 5)
        browser = SeatBrowser(shutil.which("false") or "/bin/false", resolver=public_dns)
        self.assertEqual(browser.spec().timeout, seat_browser.SECONDS)

    def test_startup_failures_are_named_without_the_browser_s_own_words(self):
        log = self.root / "errors.log"
        log.write_text("[1:1:ERROR] No usable sandbox! secret-path /home/someone\n")
        self.assertTrue(startup_failure(str(log)).startswith("Chromium's sandbox is not available"))
        log.write_text("x" * 100_000 + "unrecognised trouble at /home/someone\n")
        self.assertEqual(startup_failure(str(log)), "the browser stopped while starting")
        self.assertEqual(startup_failure(str(self.root / "absent.log")), "the browser stopped while starting")
        # A hang and an exit read differently (row 10 hung twice in hosted CI with only the line above).
        absent = str(self.root / "absent.log")
        self.assertEqual(startup_failure(absent, timed_out=True, seconds=15),
                         "the browser did not answer within 15 seconds of starting")
        self.assertEqual(startup_failure(absent, status=1 << 8), "the browser exited with status 1 while starting")
        self.assertEqual(startup_failure(absent, status=9), "the browser was stopped by signal 9 while starting")
        log.write_text("[1:1:ERROR] No usable sandbox!\n")
        self.assertTrue(startup_failure(str(log), timed_out=True, seconds=15).startswith("Chromium's sandbox"))

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0 or not shutil.which("false")
                     or not shutil.which("sleep"), "the seat browser refuses root; this needs false(1) and sleep(1)")
    def test_a_browser_that_hangs_or_exits_while_starting_says_which(self):
        from unittest import mock
        import xenteck.seat_browser as seat_browser

        hangs = self.root / "hangs"
        hangs.write_text(f"#!/bin/sh\nexec {shutil.which('sleep')} 60\n")
        hangs.chmod(0o755)
        site = Site()
        with mock.patch.object(seat_browser, "STARTS", (1, 1)):
            for binary, sentence in ((str(hangs), "the browser did not answer within 1 seconds of starting (second "
                                                  "start; the first stayed silent for 1 seconds and was stopped)"),
                                     (shutil.which("false"), "the browser exited with status 1 while starting")):
                browser = SeatBrowser(binary, resolver=public_dns, transport=site.transport())
                with self.subTest(binary), self.assertRaises(BrowserError) as caught:
                    asyncio.run(browser.open("https://docs.example.org/seat"))
                self.assertEqual(str(caught.exception), sentence)
        self.assertEqual(site.requests, [])

    def fake(self, name, body):
        """A stand-in browser: a shell script that logs each start (its PID and profile) and then
        does `body`."""
        log = self.root / f"{name}.log"
        script = self.root / name
        script.write_text('#!/bin/sh\nfor a in "$@"; do case "$a" in --user-data-dir=*) profile="${a#*=}";; esac; done\n'
                          f'echo "$$ $profile" >> {log}\n{body}\n')
        script.chmod(0o755)
        return str(script), log

    @staticmethod
    def starts(log):
        return [line.split(" ", 1) for line in log.read_text().splitlines()] if log.exists() else []

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0 or not shutil.which("sleep"),
                     "the seat browser refuses root; this needs sleep(1)")
    def test_a_start_that_stays_silent_twice_is_stopped_twice_and_named(self):
        """Pass line (2026-12-16): a browser whose start stays silent past its budget is stopped
        and started once more with a new profile; when that start is silent too, the page fails
        with the named sentence, after exactly two starts, both stopped, both profiles removed,
        no request sent."""
        from unittest import mock
        import xenteck.seat_browser as seat_browser

        binary, log = self.fake("silent", f"exec {shutil.which('sleep')} 60")
        site = Site()
        browser = SeatBrowser(binary, resolver=public_dns, transport=site.transport())
        began = time()
        with mock.patch.object(seat_browser, "STARTS", (1, 2)), self.assertRaises(BrowserError) as caught:
            asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertEqual(str(caught.exception), "the browser did not answer within 2 seconds of starting (second "
                                                 "start; the first stayed silent for 1 seconds and was stopped)")
        self.assertGreaterEqual(time() - began, 3)
        starts = self.starts(log)
        self.assertEqual(len(starts), 2)
        self.assertNotEqual(starts[0][1], starts[1][1])  # each start had its own new profile
        for pid, profile in starts:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)
            self.assertFalse(os.path.exists(profile))
        self.assertEqual(site.requests, [])

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "the seat browser refuses root")
    def test_a_browser_that_ends_while_starting_is_not_started_again(self):
        """Pass line (2026-12-16): a browser that exits while starting is named by its exit and is
        never started a second time."""
        binary, log = self.fake("exits", "exit 1")
        site = Site()
        browser = SeatBrowser(binary, resolver=public_dns, transport=site.transport())
        with self.assertRaises(BrowserError) as caught:
            asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertEqual(str(caught.exception), "the browser exited with status 1 while starting")
        self.assertEqual(len(self.starts(log)), 1)
        self.assertEqual(site.requests, [])

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0 or not shutil.which("sleep"),
                     "the seat browser refuses root; this needs sleep(1)")
    def test_a_browser_that_closes_its_pipe_before_the_first_command_is_named(self):
        """Pass line (2026-12-16): when the browser has already closed its end of the pipe as the
        runtime sends its first command, the page fails with the browser's own exit sentence,
        never with a raw connection error, and the browser is not started again. (Found as a
        load-dependent "ConnectionResetError: Connection lost" in row 10's failure note test.)"""
        from unittest import mock
        import xenteck.seat_browser as seat_browser

        closed = self.root / "closed"
        binary, log = self.fake("closes", f"exec 3<&-\n: > {closed}\n{shutil.which('sleep')} 0.2\nexit 3")
        original = seat_browser._Pipe.call

        async def after_the_browser_closed_its_end(pipe, method, params=None, session=None):
            if method == "Browser.getVersion":  # the order a busy host can produce, made certain
                for _ in range(200):
                    if closed.exists():
                        break
                    await asyncio.sleep(0.01)
            return await original(pipe, method, params, session)

        site = Site()
        browser = SeatBrowser(binary, resolver=public_dns, transport=site.transport())
        with mock.patch.object(seat_browser._Pipe, "call", after_the_browser_closed_its_end), \
                self.assertRaises(BrowserError) as caught:
            asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertTrue(closed.exists())
        self.assertEqual(str(caught.exception), "the browser exited with status 3 while starting")
        self.assertEqual(len(self.starts(log)), 1)
        self.assertEqual(site.requests, [])

    def test_bad_urls_and_private_hosts_never_start_a_browser(self):
        site = Site()
        browser = SeatBrowser(str(self.root / "never-started"), resolver=public_dns, transport=site.transport())

        async def private(host):
            return ["93.184.216.34", "10.0.0.5"]

        for url in ("http://docs.example.org/seat", "https://docs.example.org:8443/", "https://u:p@docs.example.org/",
                    "file:///etc/passwd", "javascript:alert(1)"):
            with self.subTest(url), self.assertRaises((WebFetchError, BrowserError)):
                asyncio.run(browser.open(url))
        browser.resolver = private
        with self.assertRaises(WebFetchError):
            asyncio.run(browser.open("https://docs.example.org/seat"))
        self.assertEqual(site.requests, [])


@unittest.skipUnless(RUNNABLE, WHY)
class SeatBrowserLive(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def open(self, url, site, browser=None):
        browser = browser or SeatBrowser(BROWSER, resolver=public_dns, transport=site.transport())
        return asyncio.run(browser.open(url))

    def test_scripts_run_and_every_request_is_decided_and_listed(self):
        site = Site()
        result = self.open("https://docs.example.org/seat", site)
        self.assertTrue(result["untrusted"])
        self.assertEqual(result["title"], "Seat notes")
        self.assertIn("Read in a real browser.", result["content"])
        self.assertIn("Script ran: 42", result["content"])  # the page's own script ran
        self.assertEqual(result["links"][:2], ["https://docs.example.org/more", "https://other.example.com/x"])
        listed = {(r["method"], r["url"]): r for r in result["requests"]}
        self.assertEqual(listed[("GET", "https://docs.example.org/seat")]["decision"], "fetched")
        self.assertEqual(listed[("GET", "https://docs.example.org/style.css")]["decision"], "fetched")
        for request in site.requests:  # each says what the browser itself says it is, and no name of ours
            self.assertRegex(request.headers["user-agent"], r"^Mozilla/5\.0 .*Chrome/[0-9]")
            self.assertNotIn("xenteck", request.headers["user-agent"].lower())
        for refused in (("GET", "https://tracker.example.net/beacon?from=seat"),
                        ("GET", "https://images.example.net/pixel.png"), ("POST", "https://docs.example.org/save")):
            self.assertEqual(listed[refused]["decision"], "refused", refused)
        self.assertGreaterEqual(result["refused"], 3)
        # The runtime's client was sent exactly the fetched requests: same host, pinned address,
        # verified name, no cookies, never another origin, never a POST.
        fetched = sorted(r["url"] for r in result["requests"] if r["decision"] == "fetched")
        self.assertEqual(sorted(f"https://docs.example.org{r.url.raw_path.decode()}" for r in site.requests), fetched)
        for request in site.requests:
            self.assertEqual((request.method, request.url.host, request.headers["host"]),
                             ("GET", "93.184.216.34", "docs.example.org"))
            self.assertEqual(request.extensions["sni_hostname"], "docs.example.org")
            self.assertNotIn("cookie", request.headers)
        self.assertNotIn("restarted", result)  # one start was enough
        print("A real headless browser ran the page's script; the runtime fetched only its own origin's GETs "
              "and listed every request, refused ones included")

    def test_a_silent_first_start_is_stopped_and_the_browser_started_once_more(self):
        """Pass line (2026-12-16): hosted CI saw the first browser starts on a fresh runner stay
        silent past 30 s and the next one answer in about 23 s. A first start that stays silent
        past its budget is stopped, its profile removed, and the browser started once more with
        a new profile and its own budget; that start reads the page as usual and the result says
        the browser was started again."""
        from unittest import mock
        import xenteck.seat_browser as seat_browser

        root = self.root
        log, silent_once = root / "starts.log", root / "silent-once"
        silent_once.write_text(
            '#!/bin/sh\nfor a in "$@"; do case "$a" in --user-data-dir=*) profile="${a#*=}";; esac; done\n'
            f'if [ ! -e {root}/first ]; then : > {root}/first; echo "silent $$ $profile" >> {log}; '
            f'exec {shutil.which("sleep")} 60; fi\n'
            f'echo "browser $$ $profile" >> {log}\nexec {BROWSER} "$@"\n')
        silent_once.chmod(0o755)
        site = Site()
        with mock.patch.object(seat_browser, "STARTS", (1, seat_browser.STARTS[1])):
            result = self.open("https://docs.example.org/seat", site, SeatBrowser(
                str(silent_once), resolver=public_dns, transport=site.transport()))
        self.assertEqual(result["title"], "Seat notes")
        self.assertIn("Script ran: 42", result["content"])
        self.assertEqual(result["restarted"], "the browser's first start stayed silent for 1 seconds; it was "
                                              "stopped and the browser started once more")
        starts = [line.split(" ") for line in log.read_text().splitlines()]
        self.assertEqual([kind for kind, _, _ in starts], ["silent", "browser"])
        self.assertNotEqual(starts[0][2], starts[1][2])
        with self.assertRaises(ProcessLookupError):
            os.kill(int(starts[0][1]), 0)
        self.assertFalse(any(os.path.exists(profile) for _, _, profile in starts))
        self.assertEqual(sorted(r.url.path for r in site.requests), ["/seat", "/style.css"])
        print("A browser start that stayed silent was stopped and the browser started once more; "
              "the second start read the page")

    def test_a_page_that_cannot_be_reached_is_a_failure_to_load_not_a_refusal(self):
        """Both seats of 2026-12-31 saw a site that was out of reach listed as "refused" with the browser's own
        "blocked" error, and took it for the wall."""
        class Down(Site):
            def __call__(self, request):
                if request.url.path in {"/style.css", "/down"}:
                    self.requests.append(request)
                    raise httpx.ConnectError("All connection attempts failed")
                return super().__call__(request)
        words = "the site could not be reached; that is a failure to load, not a refusal"
        result = self.open("https://docs.example.org/seat", Down())
        listed = {(r["method"], r["url"]): r for r in result["requests"]}
        style = listed[("GET", "https://docs.example.org/style.css")]
        self.assertEqual((style["decision"], style["reason"], result["failed to load"]), ("failed", words, 1))
        self.assertIn("Read in a real browser.", result["content"])  # the page itself still opened
        self.assertEqual(listed[("POST", "https://docs.example.org/save")]["decision"], "refused")  # a rule is still a refusal
        # The page asked for, itself out of reach: the browser's own error is a connection error, not "blocked".
        result = self.open("https://docs.example.org/down", Down())
        self.assertEqual([(r["decision"], r["reason"]) for r in result["requests"]], [("failed", words)])
        self.assertIn("ERR_CONNECTION_FAILED", result["error"])
        self.assertNotIn("BLOCKED", result["error"])
        self.assertEqual(result["refused"], 0)
        print("A page out of reach was listed as failed to load, with the browser's own connection error, and a rule was still a refusal")

    def test_the_browser_has_no_network_of_its_own(self):
        connections = []

        async def scenario():
            async def count(reader, writer):
                connections.append(1)
                writer.close()

            server = await asyncio.start_server(count, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            page = (f"""<!doctype html><html><head><link rel="icon" href="data:,"></head><body><p>probe</p>
<img src="http://127.0.0.1:{port}/img.png"><iframe src="http://127.0.0.1:{port}/frame"></iframe>
<script>
try {{ new WebSocket("ws://127.0.0.1:{port}/ws"); }} catch (e) {{}}
const code = 'fetch("http://127.0.0.1:{port}/worker").catch(() => {{}}); fetch("https://1.1.1.1/").catch(() => {{}});';
try {{ new Worker(URL.createObjectURL(new Blob([code]))); }} catch (e) {{}}
try {{ window.open("http://127.0.0.1:{port}/popup"); }} catch (e) {{}}
navigator.sendBeacon && navigator.sendBeacon("http://127.0.0.1:{port}/beacon", "x");
</script></body></html>""").encode()
            site = Site({"/probe": (200, {"content-type": "text/html"}, page)})
            browser = SeatBrowser(BROWSER, resolver=public_dns, transport=site.transport())
            try:
                result = await browser.open("https://docs.example.org/probe")
                await asyncio.sleep(0.5)
            finally:
                server.close()
                await server.wait_closed()
            return result

        result = asyncio.run(scenario())
        self.assertIn("probe", result["content"])
        self.assertEqual(connections, [])
        refused = [r for r in result["requests"] if r["decision"] == "refused"]
        self.assertTrue(any("127.0.0.1" in r["url"] for r in refused))
        print("The browser reached nothing on its own: loopback, WebSocket, worker and popup requests all failed")

    def test_redirects_go_back_through_the_rules(self):
        site = Site({"/old": (302, {"location": "/seat"}, b""),
                     "/away": (302, {"location": "https://elsewhere.example.net/seat"}, b"")})
        moved = self.open("https://docs.example.org/old", site)
        self.assertIn("Script ran: 42", moved["content"])
        away = self.open("https://docs.example.org/away", site)
        self.assertIn("error", away)
        self.assertNotIn("content", away)
        self.assertEqual([r["decision"] for r in away["requests"]], ["fetched", "refused"])
        self.assertNotIn("elsewhere", " ".join(str(r.url) for r in site.requests))

    def test_open_seat_waits_for_approval_then_opens_once(self):
        site = Site()
        browser = SeatBrowser(BROWSER, resolver=public_dns, transport=site.transport())
        engine = Engine(Ledger(self.root / "ledger.sqlite"),
                        ProviderRegistry({"fixture": Seat({0: call("browser.open", url="https://docs.example.org/seat"),
                                                           1: say("read it")})}),
                        Broker([*self.ws.specs(), browser.spec()]), workspace=self.ws.identity())
        browser.engine = engine
        task = engine.ledger.create("research", scopes=("files:read", "files:write", OPEN_SEAT, SCOPE),
                                    workspace=self.ws.identity(), profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "WAITING_APPROVAL")
        self.assertEqual(site.requests, [])
        pending = next(e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_pending")
        engine.ledger.approve(task, pending["operation"], "allow", "operator")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        result = json.loads([e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"][0]["content"])
        self.assertIn("Script ran: 42", result["content"])
        self.assertTrue(site.requests)
        print("An open seat waited for the operator before opening a page, then opened the approved URL once")

    @unittest.skipIf(Ed25519PrivateKey is None, "requires the approval extra")
    def test_hold_committed_while_the_page_loads_stops_it(self):
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        generation = gate.open_generation()["generation"]
        site = Site()
        held = []

        def first_then_hold(request):
            response = site(request)
            if not held:  # the page itself arrives; a hold lands before anything else is fetched
                command = ControlCommand(system, generation, "trigger", "threshold_reached", uuid4().hex,
                                         int(time()) + 45)
                gate.submit(command, keys[0].sign(command.signable()))
                held.append(1)
            return response

        browser = SeatBrowser(BROWSER, type("E", (), {"governance": gate})(), resolver=public_dns,
                              transport=httpx.MockTransport(first_then_hold))

        async def scenario():
            token = CALLER.set(("task", generation))
            try:
                await browser.open("https://docs.example.org/seat")
            finally:
                CALLER.reset(token)

        with self.assertRaises(GovernanceHeld):
            asyncio.run(scenario())
        self.assertEqual([r.url.path for r in site.requests], ["/seat"])
        print("A hold committed while a page loaded stopped the browser before it fetched anything more")


if __name__ == "__main__":
    unittest.main()
