"""Seat web fetch: public https pages only, pinned to a checked address, approved per fetch."""
import asyncio
import json
import os
from pathlib import Path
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
from xenteck.seat_agents import CALLER, SeatAgents
from xenteck.seat_web import MAX_TEXT, SCOPE, WebFetch, WebFetchError, checked_url, public
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

PAGE = b"""<html><head><title>Physics notes</title><script>steal()</script><body>
<h1>Gravity</h1><p>Things   fall <a href="/down">down</a>.</p><style>p{}</style>
<a href="http://plain.example/x">plain</a><a href="https://other.example/y">other</a></body></html>"""


def call(name, **arguments):
    return (ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done"))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class Seat:
    def __init__(self, script):
        self.script = script

    async def generate(self, messages, tools, settings):
        item = say("child done") if messages[1]["content"] == "CHILD" else self.script.get(settings.prior_turns, say("done"))
        for event in item:
            yield event


class Site:
    """A mock transport that records each request it receives."""

    def __init__(self, status=200, body=PAGE, headers=None):
        self.requests = []
        self.status, self.body = status, body
        self.headers = {"content-type": "text/html; charset=utf-8"} | (headers or {})

    def __call__(self, request):
        self.requests.append(request)
        return httpx.Response(self.status, headers=self.headers, content=self.body)

    def transport(self):
        return httpx.MockTransport(self)


async def public_dns(host):
    return ["93.184.216.34"]


async def _later(value):
    return value


@unittest.skipIf(httpx is None, "requires httpx (the search extra)")
class SeatWeb(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def fetch(self, url, site, resolver=public_dns):
        return asyncio.run(WebFetch(resolver=resolver, transport=site.transport()).fetch(url))

    def test_url_rules(self):
        for bad in ("http://example.com/", "ftp://example.com/", "https://example.com:8443/",
                    "https://user:pw@example.com/", "https://exa mple.com/", "https:///nohost",
                    "https://example.com/" + "a" * 2100, "", None, "javascript:alert(1)"):
            with self.subTest(bad), self.assertRaises(WebFetchError):
                checked_url(bad)
        self.assertEqual(checked_url("https://Example.com/a?b=1#frag"), ("example.com", "https://Example.com/a?b=1"))

    def test_only_public_addresses(self):
        for address in ("127.0.0.1", "10.1.2.3", "192.168.0.9", "172.16.0.1", "169.254.169.254", "100.64.0.1",
                        "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "240.0.0.1"):
            with self.subTest(address):
                self.assertFalse(public(address))
        self.assertTrue(public("93.184.216.34"))
        self.assertTrue(public("2606:2800:220:1:248:1893:25c8:1946"))

    def test_the_address_used_is_one_this_machine_can_reach(self):
        """Grandpa's two seats, 2026-12-31: httpbin.org and httpbingo.org could not be reached by reader, browser
        or terminal, while his own Chrome reached them. Their addresses were sorted as text and only the first was
        tried: an IPv6 one, on a Linux side with no IPv6 way out."""
        from unittest import mock
        import socket
        from xenteck import seat_web
        bin_ = ["54.172.45.38", "3.221.253.123", "44.209.237.184", "2600:1f18:2da1:d400:5c03:f07e:e0be:7edd"]
        bingo = ["66.241.125.232", "2a09:8280:1:7fcb:9efa:a365:aa2a:d036"]
        only4, only6 = (lambda family: family == socket.AF_INET), (lambda family: family == socket.AF_INET6)
        self.assertEqual(sorted(bin_)[0], bin_[3])      # what was used before: the one it could not reach
        self.assertEqual(sorted(bingo)[0], bingo[1])
        self.assertEqual(seat_web.ordered(bin_, only4), ["3.221.253.123", "44.209.237.184", "54.172.45.38", bin_[3]])
        self.assertEqual(seat_web.ordered(bingo, only4)[0], "66.241.125.232")
        self.assertEqual(seat_web.ordered(bingo, lambda family: True)[0], "66.241.125.232")   # both ways out: the older kind first
        self.assertEqual(seat_web.ordered(bingo, only6)[0], bingo[1])                         # a machine with IPv6 only
        self.assertEqual(seat_web.ordered(bingo, lambda family: False)[0], "66.241.125.232")  # no way out seen: unchanged order
        self.assertEqual(seat_web.ordered(["not-an-address", *bingo, bingo[0]], only4), ["66.241.125.232", bingo[1], "not-an-address"])
        # The whole list still goes to the caller, so one private address among them still refuses the name.
        with self.assertRaises(WebFetchError):
            asyncio.run(seat_web.checked_address("x.test", lambda host: _later(seat_web.ordered([*bingo, "10.0.0.1"], only4))))
        self.assertEqual(asyncio.run(seat_web.checked_address("x.test", lambda host: _later(seat_web.ordered(bingo, only4)))), "66.241.125.232")

        async def looked_up():
            rows = [(socket.AF_INET6, 1, 6, "", (bingo[1], 443, 0, 0)), (socket.AF_INET, 1, 6, "", (bingo[0], 443))]
            with mock.patch.object(asyncio.get_running_loop(), "getaddrinfo", mock.AsyncMock(return_value=rows)), \
                    mock.patch.object(seat_web, "_way_out", only4):
                return await seat_web.resolve("httpbingo.test")
        self.assertEqual(asyncio.run(looked_up()), bingo)
        self.assertIn(seat_web._way_out(socket.AF_INET), (True, False))  # asks this machine, sends nothing, never raises
        self.assertIn(seat_web._way_out(socket.AF_INET6), (True, False))

    def test_a_page_that_did_not_load_is_said_as_that_and_which_way(self):
        from xenteck.seat_web import LoadFailed, load_failed
        for error, words in ((httpx.ConnectTimeout("slow"), "the site did not answer in time"),
                             (httpx.ReadTimeout("slow"), "the site did not answer in time"),
                             (httpx.ConnectError("All connection attempts failed"), "the site could not be reached"),
                             (httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"),
                              "the site's certificate was not accepted"),
                             (httpx.RemoteProtocolError("peer closed"), "the connection broke while the page was being read")):
            failed = load_failed(error)
            self.assertIsInstance(failed, LoadFailed)
            self.assertEqual(str(failed), f"{words}; that is a failure to load, not a refusal")

        def down(request):
            raise httpx.ConnectError("All connection attempts failed")
        with self.assertRaisesRegex(LoadFailed, "could not be reached; that is a failure to load, not a refusal"):
            asyncio.run(WebFetch(resolver=public_dns, transport=httpx.MockTransport(down)).fetch("https://example.com/"))

    def test_a_request_carries_no_name_of_ours(self):
        """Until 2026-12-31 every site a seat read was told "XenTeck-seat/0 (fetch approved by its operator)"."""
        from xenteck import connected_apps, hosted, seat_brief, seat_git, seat_github, seat_web
        site = Site()
        self.fetch("https://example.com/", site)
        (request,) = site.requests
        self.assertEqual(request.headers["user-agent"], f"python-httpx/{httpx.__version__}")
        self.assertEqual(seat_web.agent(), hosted._agent())  # a maker, GitHub and a connected app are told the same
        for name, value in request.headers.items():
            self.assertNotIn("xenteck", (name + value).lower())
        import inspect
        for module in (seat_web, seat_github, connected_apps, hosted):
            self.assertNotRegex(inspect.getsource(module), r"(?i)user-agent[\"']?\s*:\s*[\"'][^\"']*xenteck")
        # Nor is it in what a seat is told, which goes to its maker with every step, nor on what a seat pushes.
        for words in (seat_brief.SEAT, hosted.CHECK_SYSTEM, hosted.CHECK_PROMPT, seat_git.AUTHOR, seat_git.EMAIL):
            self.assertNotIn("xenteck", words.lower())
        self.assertEqual((seat_git.AUTHOR, seat_git.EMAIL), ("Seat", "seat@seat.invalid"))

    def test_fetch_pins_the_checked_address_and_returns_text(self):
        site = Site()
        result = self.fetch("https://example.com/physics?q=1", site)
        [request] = site.requests
        self.assertEqual(request.url.host, "93.184.216.34")
        self.assertEqual(request.headers["host"], "example.com")
        self.assertEqual(request.extensions["sni_hostname"], "example.com")
        self.assertNotIn("cookie", request.headers)
        self.assertEqual(result["status"], 200)
        self.assertTrue(result["untrusted"])
        self.assertTrue(result["content"].startswith("Physics notes"))  # </head> left out, as HTML allows
        self.assertIn("Gravity", result["content"])
        self.assertIn("Things fall down.", result["content"])
        self.assertNotIn("steal", result["content"])
        self.assertNotIn("p{}", result["content"])
        self.assertEqual(result["links"], ["https://example.com/down", "https://other.example/y"])

    def test_a_host_with_any_private_address_is_never_contacted(self):
        site = Site()

        async def mixed(host):
            return ["93.184.216.34", "10.0.0.5"]

        for resolver in (mixed,):
            with self.assertRaises(WebFetchError):
                self.fetch("https://example.com/", site, resolver)
        with self.assertRaises(WebFetchError):  # the real resolver, no network needed
            self.fetch("https://localhost/", site, resolver=__import__("xenteck.seat_web").seat_web.resolve)
        with self.assertRaises(WebFetchError):
            self.fetch("https://169.254.169.254/latest/meta-data/", site,
                       resolver=__import__("xenteck.seat_web").seat_web.resolve)
        self.assertEqual(site.requests, [])
        print("A web fetch never contacted a host that resolves to a private or loopback address")

    def test_redirects_are_reported_not_followed(self):
        site = Site(302, b"", {"location": "/elsewhere", "content-type": "text/html"})
        result = self.fetch("https://example.com/start", site)
        self.assertEqual(len(site.requests), 1)
        self.assertEqual(result["redirect"], "https://example.com/elsewhere")
        self.assertNotIn("content", result)

    def test_a_page_that_builds_itself_with_scripts_says_so(self):
        shell = b"<html><head><title>Santa</title><script src='/main.js'></script></head><body><div id=root></div></body></html>"
        result = self.fetch("https://example.com/", Site(body=shell))
        self.assertIn("browser.open", result["note"])
        words = b"<html><body><script>x()</script><p>" + b"Plenty to read here. " * 20 + b"</p></body></html>"
        self.assertNotIn("note", self.fetch("https://example.com/", Site(body=words)))
        self.assertNotIn("note", self.fetch("https://example.com/", Site(body=b"<html><body>Short.</body></html>")))

    def test_non_text_is_not_shown_and_text_is_bounded(self):
        binary = self.fetch("https://example.com/f.bin", Site(body=b"\x00" * 10,
                                                              headers={"content-type": "application/octet-stream"}))
        self.assertNotIn("content", binary)
        big = self.fetch("https://example.com/big.txt", Site(body=b"x" * (3 * 1024 * 1024),
                                                             headers={"content-type": "text/plain"}))
        self.assertTrue(big["clipped"])
        self.assertEqual(len(big["content"]), MAX_TEXT)

    def engine(self, script, web, governance=None):
        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": Seat(script)}),
                        Broker([*self.ws.specs(), web.spec()]), workspace=self.ws.identity(), governance=governance)
        web.engine = engine
        return engine

    def test_open_seat_waits_for_approval_then_fetches_once(self):
        site = Site()
        engine = self.engine({0: call("web.fetch", url="https://example.com/"), 1: say("read it")},
                             WebFetch(resolver=public_dns, transport=site.transport()))
        task = engine.ledger.create("research", scopes=("files:read", "files:write", OPEN_SEAT, SCOPE),
                                    workspace=self.ws.identity(), profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "WAITING_APPROVAL")
        self.assertEqual(site.requests, [])
        pending = next(e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_pending")
        engine.ledger.approve(task, pending["operation"], "allow", "operator")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual(len(site.requests), 1)
        result = json.loads([e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"][0]["content"])
        self.assertIn("Gravity", result["content"])
        print("An open seat waited for the operator before a web fetch, then fetched the approved URL once")

    def test_runtime_flag_and_children(self):
        _, engine = build_runtime(self.root / "rt.sqlite", self.ws, web_fetch=True)
        spec = engine.broker.specs["web.fetch"]
        self.assertEqual((spec.scope, spec.risk), (SCOPE, "ask"))
        self.assertIn(SCOPE, open_seat_scopes(engine))
        _, plain = build_runtime(self.root / "rt2.sqlite", self.ws)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        web = WebFetch(resolver=public_dns, transport=Site().transport())
        engine = self.engine({0: call("agent.run", prompt="CHILD", turns=2), 1: say("done")}, web)
        engine.broker.specs["agent.run"] = SeatAgents(engine).spec()
        task = engine.ledger.create("parent", scopes=(OPEN_SEAT, "seat:agents", SCOPE), workspace=self.ws.identity(),
                                    profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        child = json.loads([e["payload"] for e in engine.ledger.events(task)
                            if e["kind"] == "tool_result"][0]["content"])["task"]
        self.assertNotIn(SCOPE, json.loads(engine.ledger.get(child)["scopes"]))

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_hold_committed_before_sending_stops_the_fetch(self):
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        site = Site()
        generation = gate.open_generation()["generation"]

        async def held_dns(host):
            command = ControlCommand(system, generation, "trigger", "threshold_reached", uuid4().hex, int(time()) + 45)
            gate.submit(command, keys[0].sign(command.signable()))
            return ["93.184.216.34"]

        web = WebFetch(type("E", (), {"governance": gate})(), resolver=held_dns, transport=site.transport())

        async def scenario():
            token = CALLER.set(("task", generation))
            try:
                await web.fetch("https://example.com/")
            finally:
                CALLER.reset(token)

        with self.assertRaises(GovernanceHeld):
            asyncio.run(scenario())
        self.assertEqual(site.requests, [])
        print("A hold committed before a web fetch was sent stopped it")

    @unittest.skipUnless(os.environ.get("XENTECK_WEB_TEST") == "1", "set XENTECK_WEB_TEST=1 to fetch a real page")
    def test_real_public_page(self):
        result = asyncio.run(WebFetch().fetch("https://example.com/"))
        self.assertEqual(result["status"], 200)
        self.assertIn("Example Domain", result["content"])
        print("A real public page was fetched over verified TLS to its pinned address")
