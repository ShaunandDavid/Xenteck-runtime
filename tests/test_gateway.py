"""The solid room's allow-list gateway (run plan v7 A7; docs/SOLID_ROOM.md P7; src/xenteck/gateway.py).

Pass line (RealGateway, runs everywhere, a real proxy on loopback with real client connections):
"Allow-list gateway: a real proxy on the bench let an allowed domain through and refused an unlisted
domain, an IP literal and a host with a private address, each recorded in the task's ledger; a
request without the task's key and a request that is not CONNECT were refused and recorded."

Pass line (RoomGateway, opt-in, against a test room whose network is closed): "Allow-list gateway,
solid room: the seat's program on the room account reached an allowed domain only through the
bench's gateway with its task's key, an unlisted domain was refused, both requests are in the
task's ledger, a direct connection from the room was dropped by its firewall, and the task's key
stopped working when its run ended."

The hosts are names under .test resolved by the test's own resolver to public addresses; the
gateway's opener then connects the checked public address to a server on this machine, so the
address rule is the real one and nothing leaves the machine.
"""
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import unittest

from xenteck import room_channel as room
from xenteck.engine import Engine
from xenteck.gateway import EVENT, MAX_HOSTS, Gateway, GatewaySettings, host_name, list_entry
from xenteck.governance import GovernanceHeld
from xenteck.ledger import Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.shell_tool import NAME
from xenteck.solid_shell import CLOSED_SCOPE, SolidShell
from test_room_channel import _helper as helper

PASS = ("Allow-list gateway: a real proxy on the bench let an allowed domain through and refused an unlisted domain, "
        "an IP literal and a host with a private address, each recorded in the task's ledger; a request without the "
        "task's key and a request that is not CONNECT were refused and recorded.")
PASS_ROOM = ("Allow-list gateway, solid room: the seat's program on the room account reached an allowed domain only "
             "through the bench's gateway with its task's key, an unlisted domain was refused, both requests are in "
             "the task's ledger, a direct connection from the room was dropped by its firewall, and the task's key "
             "stopped working when its run ended.")
PUBLIC = "93.184.215.14"  # a public address; the opener below never connects to it
NAMES = {
    "allowed.test": [PUBLIC],
    "pkg.files.test": [PUBLIC],
    "files.test": [PUBLIC],
    "unlisted.test": [PUBLIC],
    "inside.test": ["10.0.0.7"],
    "metadata.test": ["169.254.169.254"],
    "mapped.test": ["::ffff:192.168.1.1"],
    "linklocal.test": ["fe80::1"],
    "loop.test": ["127.0.0.1"],
    "mixed.test": [PUBLIC, "10.0.0.8"],
}
LIST = ["allowed.test", "*.files.test", "inside.test", "metadata.test", "mapped.test", "linklocal.test",
        "loop.test", "mixed.test", "nowhere.test"]


async def fake_resolver(host):
    if host not in NAMES:
        raise OSError("no such name")
    return list(NAMES[host])


async def head(reader):
    data = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
    status = int(data.split(b" ", 2)[1])
    length = next((int(line.split(b":")[1]) for line in data.split(b"\r\n")
                   if line.lower().startswith(b"content-length:")), 0)
    body = await asyncio.wait_for(reader.readexactly(length), 10) if length else b""
    return status, body.decode()


def authorization(proxy_url):
    user_key = proxy_url.split("//", 1)[1].split("@", 1)[0]
    return "Basic " + base64.b64encode(user_key.encode()).decode()


class Upstream:
    """A plain TCP server standing in for the listed host: it answers each chunk with 'up:' + chunk."""

    def __init__(self):
        self.connections = 0

    async def start(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def serve(self, reader, writer):
        self.connections += 1
        while data := await reader.read(65_536):
            writer.write(b"up:" + data)
            await writer.drain()
        writer.close()

    async def opener(self, address, port):
        if (address, port) != (PUBLIC, 443):
            raise AssertionError(f"the gateway connected to {address}:{port}")
        return await asyncio.open_connection("127.0.0.1", self.port)

    async def close(self):
        self.server.close()
        await self.server.wait_closed()


class Settings(unittest.TestCase):
    def test_list_entries_and_matching(self):
        self.assertEqual(host_name("Example.ORG."), "example.org")
        self.assertEqual(list_entry("*.Files.Test"), "*.files.test")
        self.assertEqual(host_name("bücher.example"), "xn--bcher-kva.example")
        for bad in ("10.0.0.1", "::1", "[::1]", "localhost", "a..b", "-a.test", "a_b.test", "", "x" * 300 + ".test",
                    "*.10.0.0.1", "a.test:443", "a.123", "*", "*.", "a.*.test"):
            with self.subTest(bad), self.assertRaises(ValueError):
                list_entry(bad)
        settings = GatewaySettings("127.0.0.1", 0, ("allowed.test", "*.files.test", "allowed.test"))
        self.assertEqual(settings.allow, ("*.files.test", "allowed.test"))
        for host, allowed in (("allowed.test", True), ("x.allowed.test", False), ("files.test", False),
                              ("pkg.files.test", True), ("a.b.files.test", True), ("evilfiles.test", False),
                              ("unlisted.test", False)):
            self.assertEqual(settings.allows(host), allowed, host)
        self.assertEqual(GatewaySettings("127.0.0.1").allow, ())
        for bad in (dict(listen="0.0.0.0"), dict(listen="::"), dict(listen="bench.example"), dict(listen="224.0.0.1"),
                    dict(listen="127.0.0.1", port=70_000), dict(listen="127.0.0.1", allow="allowed.test"),
                    dict(listen="127.0.0.1", allow=[f"h{n}.test" for n in range(MAX_HOSTS + 1)])):
            with self.subTest(bad), self.assertRaises(ValueError):
                GatewaySettings(**bad)
        with self.assertRaises(ValueError):
            GatewaySettings.from_json({"listen": "127.0.0.1", "deny": []})

    def test_the_room_settings_carry_the_gateway_only_with_a_closed_network(self):
        root = Path(tempfile.mkdtemp(prefix="xt-gw-settings-"))
        self.addCleanup(shutil.rmtree, root)
        known, identity = root / "known", root / "client"
        known.write_text("[192.0.2.7]:22 ssh-ed25519 AAAA\n")
        identity.write_text("key")
        identity.chmod(0o600)
        base = {"host": "192.0.2.7", "user": "room", "known_hosts": str(known), "identity": str(identity),
                "network": "closed", "gateway": {"listen": "192.0.2.1", "port": 3128, "allow": ["pypi.org"]}}

        def load(**change):
            path = root / "room.json"
            path.write_text(json.dumps(base | change))
            path.chmod(0o600)
            return room.RoomSettings.load(path)

        settings = load()
        self.assertEqual(settings.gateway, GatewaySettings("192.0.2.1", 3128, ("pypi.org",)))
        self.assertEqual(load(gateway={"listen": "192.0.2.1"}).gateway.allow, ())  # default: nothing allowed
        with self.assertRaises(ValueError):  # the room's programs could go around a gateway on an open network
            load(network="open")
        with self.assertRaises(ValueError):  # a loopback gateway is reachable only from a test room
            load(gateway={"listen": "127.0.0.1"})
        loop = load(host="127.0.0.1", test_room=True, gateway={"listen": "127.0.0.1"})
        self.assertTrue(loop.gateway.loopback)
        with self.assertRaises(ValueError):
            load(gateway={"listen": "192.0.2.1", "allow": ["10.0.0.1"]})
        without = dict(base)
        del without["gateway"]
        path = root / "plain.json"
        path.write_text(json.dumps(without))
        path.chmod(0o600)
        self.assertIsNone(room.RoomSettings.load(path).gateway)
        # The shell's gateway is the one the settings name, and a room with one cannot run without it.
        channel = room.RoomChannel(settings)
        with self.assertRaises(ValueError):
            SolidShell(channel)
        shell = SolidShell(channel, gateway=Gateway(settings.gateway, lambda *_: None))
        self.assertIn("pypi.org", shell.brief_room)
        self.assertIn("https_proxy", shell.brief_room)
        self.assertIn("where your file tools work too", shell.brief_room)
        with self.assertRaises(ValueError):
            SolidShell(room.RoomChannel(room.RoomSettings.load(path)), gateway=Gateway(settings.gateway,
                                                                                       lambda *_: None))


class EventLoops(unittest.TestCase):
    def test_a_new_event_loop_listens_again_on_the_same_port_and_drops_the_old_keys(self):
        gateway = Gateway(GatewaySettings("127.0.0.1", 0, ("allowed.test",)), lambda *_: None)

        async def listen():
            await gateway.start()
            return gateway.port, gateway.proxy("task-1")

        first_port, first_url = asyncio.run(listen())
        fixed = Gateway(GatewaySettings("127.0.0.1", first_port, ("allowed.test",)), lambda *_: None)
        second_port, second_url = asyncio.run(listen())
        self.assertNotEqual(first_url.split("@")[0], second_url.split("@")[0], "a key outlived its event loop")

        async def listen_fixed():
            await fixed.start()
            return fixed.port

        port = asyncio.run(listen_fixed())
        self.assertEqual(asyncio.run(listen_fixed()), port)
        asyncio.run(fixed.close())
        asyncio.run(gateway.close())


@unittest.skipUnless(Path("/usr/bin/python3").is_file(), "the room helper runs under /usr/bin/python3")
class JobEnvironment(unittest.TestCase):
    """The room helper started directly on this account (as test_room_channel does): a job started
    with a gateway URL gets it as https_proxy and http_proxy with the room's loopback left out; a
    job started without one gets no proxy at all; anything else is refused before a job starts."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="xt-gw-home-"))
        self.addCleanup(shutil.rmtree, self.home, True)

    def run_job(self, proxy):
        command = b"env | grep -i _proxy | sort; true"
        job, extra = room.new_job_id(), proxy.encode()
        code, reply, err = helper(self.home, "start", job, "30", "workspace", "test-owner", "0", str(len(command)),
                                  str(len(extra)), payload=command + extra)
        if code != 0:
            return code, reply
        for _ in range(100):
            code, reply, err = helper(self.home, "output", job, "0", "500", str(room.READ_BYTES))
            if reply["done"]:
                return code, room.decode(reply["data"]).decode().splitlines()
        self.fail("the job did not finish")

    def test_the_job_gets_its_gateway_and_nothing_else(self):
        url = "http://task:" + "ab" * 32 + "@192.0.2.1:3128"
        code, lines = self.run_job(url)
        self.assertEqual(code, 0)
        self.assertEqual(lines, sorted([f"HTTPS_PROXY={url}", f"HTTP_PROXY={url}", f"https_proxy={url}",
                                        f"http_proxy={url}", "NO_PROXY=localhost,127.0.0.1,::1",
                                        "no_proxy=localhost,127.0.0.1,::1"]))
        self.assertEqual(self.run_job(""), (0, []))
        for bad in ("http://task:short@192.0.2.1:3128", "http://evil.example:3128", url + "\nX=1"):
            code, reply = self.run_job(bad)
            self.assertEqual((code, reply["error"]), (3, "invalid room request"), bad)

    def test_the_channel_sends_only_a_gateway_url(self):
        root = Path(tempfile.mkdtemp(prefix="xt-gw-chan-"))
        self.addCleanup(shutil.rmtree, root)
        known, identity = root / "known", root / "client"
        known.write_text("[192.0.2.7]:22 ssh-ed25519 AAAA\n")
        identity.write_text("key")
        identity.chmod(0o600)
        channel = room.RoomChannel(room.RoomSettings(host="192.0.2.7", port=22, user="room", known_hosts=known,
                                                     identity=identity))
        for bad in ("http://task:x@192.0.2.1:1", "socks5://192.0.2.1:1080", 7):
            with self.subTest(bad), self.assertRaises(ValueError):
                asyncio.run(channel.start("true", 5, proxy=bad))


class RealGateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="xt-gateway-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.ledger = Ledger(self.root / "state.sqlite")
        self.task = self.ledger.create("reach the listed hosts", workspace="w")
        self.upstream = Upstream()
        await self.upstream.start()
        self.addAsyncCleanup(self.upstream.close)
        self.gateway = self.make()
        await self.gateway.start()
        self.addAsyncCleanup(self.gateway.close)
        self.url = self.gateway.proxy(self.task, None)
        self.key = authorization(self.url)

    def make(self, **options):
        options.setdefault("resolver", fake_resolver)
        options.setdefault("opener", self.upstream.opener)
        return Gateway(GatewaySettings("127.0.0.1", 0, tuple(LIST)), self.ledger.network, **options)

    async def request(self, line, key=None, gateway=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", (gateway or self.gateway).port)
        extra = f"Proxy-Authorization: {key}\r\n" if key else ""
        writer.write(f"{line}\r\nHost: x\r\n{extra}\r\n".encode())
        await writer.drain()
        status, body = await head(reader)
        return status, body, reader, writer

    async def refused(self, line, key=None, status=403):
        got, body, _, writer = await self.request(line, key if key is not None else self.key)
        writer.close()
        self.assertEqual(got, status, (line, body))
        return body

    def network(self, task=None):
        return [e["payload"] for e in self.ledger.events(task or self.task) if e["kind"] == EVENT]

    async def until_closed(self, count):
        for _ in range(200):
            if sum(e["phase"] == "closed" for e in self.network()) >= count:
                return
            await asyncio.sleep(0.02)
        self.fail("the tunnel's end was not recorded")

    async def test_gateway_pass_line(self):
        status, _, reader, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", self.key)
        self.assertEqual(status, 200)
        writer.write(b"hello")
        await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.readexactly(8), 10), b"up:hello")
        writer.close()
        await self.until_closed(1)
        self.assertEqual(self.upstream.connections, 1)

        self.assertIn("not on the operator's list", await self.refused("CONNECT unlisted.test:443 HTTP/1.1"))
        self.assertIn("IP address", await self.refused("CONNECT 93.184.215.14:443 HTTP/1.1"))
        self.assertIn("IP address", await self.refused("CONNECT [2606:4700::1111]:443 HTTP/1.1"))
        for private in ("inside.test", "metadata.test", "mapped.test", "linklocal.test", "loop.test", "mixed.test"):
            self.assertIn("not public", await self.refused(f"CONNECT {private}:443 HTTP/1.1"))
        self.assertIn("no live task key", await self.refused("CONNECT allowed.test:443 HTTP/1.1", "", 407))
        wrong = "Basic " + base64.b64encode(b"task:" + b"0" * 64).decode()
        await self.refused("CONNECT allowed.test:443 HTTP/1.1", wrong, 407)
        self.assertIn("only HTTPS CONNECT", await self.refused("GET http://allowed.test/ HTTP/1.1", status=405))
        self.assertEqual(self.upstream.connections, 1, "a refused request reached the upstream")

        events = self.network()
        allowed = [e for e in events if e.get("decision") == "allowed"]
        self.assertEqual(allowed, [{"phase": "request", "decision": "allowed", "method": "CONNECT",
                                    "host": "allowed.test", "port": 443, "address": PUBLIC, "status": 200,
                                    "attributed": True}])
        closed = [e for e in events if e["phase"] == "closed"]
        self.assertEqual([(c["host"], c["sent"], c["received"]) for c in closed], [("allowed.test", 5, 8)])
        refused = [(e["host"], e["status"], e["attributed"]) for e in events if e.get("decision") == "refused"]
        self.assertEqual(refused, [
            ("unlisted.test", 403, True), (None, 403, True), (None, 403, True),
            ("inside.test", 403, True), ("metadata.test", 403, True), ("mapped.test", 403, True),
            ("linklocal.test", 403, True), ("loop.test", 403, True), ("mixed.test", 403, True),
            ("allowed.test", 407, False), ("allowed.test", 407, False), (None, 405, True)])
        self.assertEqual(self.gateway.unattributed, 0)
        print(PASS)

    async def test_other_refusals(self):
        self.assertIn("only port 443", await self.refused("CONNECT allowed.test:22 HTTP/1.1"))
        await self.refused("CONNECT files.test:443 HTTP/1.1")  # *.files.test is not files.test itself
        status, _, reader, writer = await self.request("CONNECT pkg.files.test:443 HTTP/1.1", self.key)
        self.assertEqual(status, 200)
        writer.close()
        self.assertIn("did not resolve", await self.refused("CONNECT nowhere.test:443 HTTP/1.1", status=502))
        await self.refused("CONNECT allowed.test HTTP/1.1", status=400)
        await self.refused("CONNECT bad_name.test:443 HTTP/1.1", status=400)
        reader, writer = await asyncio.open_connection("127.0.0.1", self.gateway.port)
        writer.write(b"CONNECT allowed.test:443 HTTP/1.1\r\nX: " + b"a" * 9_000 + b"\r\n\r\n")
        await writer.drain()
        self.assertEqual((await head(reader))[0], 400)
        writer.close()
        reasons = [e["reason"] for e in self.network() if e.get("decision") == "refused"]
        self.assertEqual(len(reasons), 6, reasons)
        self.assertEqual(self.upstream.connections, 1)

    async def test_a_hold_refuses_new_tunnels(self):
        class Held:
            def __init__(self):
                self.held = False

            def admit(self, generation):
                if self.held:
                    raise GovernanceHeld("held")
                return generation

        governance = Held()
        gateway = self.make(governance=governance)
        await gateway.start()
        self.addAsyncCleanup(gateway.close)
        key = authorization(gateway.proxy(self.task, 7))
        status, _, _, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", key, gateway)
        self.assertEqual(status, 200)
        writer.close()
        governance.held = True
        status, body, _, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", key, gateway)
        writer.close()
        self.assertEqual((status, body.strip()), (403, "xenteck gateway: the governance hold is in effect"))
        self.assertIn("the governance hold is in effect", [e.get("reason") for e in self.network()])

    async def test_revoking_a_task_closes_its_tunnels_and_its_key(self):
        status, _, reader, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", self.key)
        self.assertEqual(status, 200)
        await asyncio.wait_for(self.gateway.revoke(self.task), 10)  # closes the tunnel, does not wait it out
        self.assertEqual(await asyncio.wait_for(reader.read(), 10), b"")
        writer.close()
        await self.until_closed(1)
        status, body, _, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", self.key)
        writer.close()
        self.assertEqual(status, 407)
        # No task holds a key now: the refusal is counted on the gateway, not lost silently.
        self.assertEqual(self.gateway.unattributed, 1)
        self.assertNotEqual(self.gateway.proxy(self.task), self.url, "a revoked key came back")

    async def test_a_request_that_cannot_be_recorded_is_not_allowed(self):
        def broken(task_id, payload):
            raise OSError("disk full")
        gateway = Gateway(GatewaySettings("127.0.0.1", 0, tuple(LIST)), broken, resolver=fake_resolver,
                          opener=self.upstream.opener)
        await gateway.start()
        self.addAsyncCleanup(gateway.close)
        key = authorization(gateway.proxy(self.task))
        status, body, _, writer = await self.request("CONNECT allowed.test:443 HTTP/1.1", key, gateway)
        writer.close()
        self.assertEqual(status, 503, body)
        self.assertEqual(self.upstream.connections, 0)
        # A finished task takes no more network events.
        self.ledger.cancel(self.task)
        with self.assertRaises(Conflict):
            self.ledger.network(self.task, {"phase": "request"})


def _certificate(directory):
    key, cert = directory / "key.pem", directory / "cert.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out",
                    str(cert), "-days", "1", "-subj", "/CN=allowed.test", "-addext", "subjectAltName=DNS:allowed.test"],
                   check=True, capture_output=True)
    return key, cert


class TlsUpstream(Upstream):
    """An HTTPS server for allowed.test answering every request with one line."""

    def __init__(self, key, cert):
        super().__init__()
        self.context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        self.context.load_cert_chain(cert, key)

    async def start(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=self.context)
        self.port = self.server.sockets[0].getsockname()[1]

    async def serve(self, reader, writer):
        self.connections += 1
        try:
            await reader.readuntil(b"\r\n\r\n")
            body = b"hello from the listed host\n"
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
            await writer.drain()
        finally:
            writer.close()


class RoomSeat:
    """A scripted model: one shell.run on the room, then a text answer."""

    def __init__(self, command):
        self.command = command

    async def generate(self, messages, tools, settings):
        if settings.prior_turns == 0:
            yield ModelEvent("tool", call=ToolCall(NAME, {"command": self.command}))
        else:
            yield ModelEvent("text", "done")
        yield ModelEvent("done")


ROOM_PROGRAM = r"""id -u; python3 - <<'EOF'
import os, socket, ssl, urllib.request
print("proxy set:", os.environ.get("https_proxy", "").startswith("http://task:"))
context = ssl.create_default_context(cafile="gateway-ca.pem")
print(urllib.request.urlopen("https://allowed.test/", context=context, timeout=20).read().decode().strip())
try:
    urllib.request.urlopen("https://unlisted.test/", context=context, timeout=20)
    print("unlisted: reached")
except OSError as exc:
    print("unlisted:", exc)
try:
    socket.create_connection(("93.184.215.14", 443), 3).close()
    print("direct: connected")
except OSError as exc:
    print("direct:", type(exc).__name__)
EOF"""


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1",
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class RoomGateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        env = os.environ
        self.root = Path(tempfile.mkdtemp(prefix="xt-room-gateway-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.settings = room.RoomSettings(
            host=env["XENTECK_TEST_ROOM_HOST"], port=int(env["XENTECK_TEST_ROOM_PORT"]),
            user=env["XENTECK_TEST_ROOM_USER"], known_hosts=Path(env["XENTECK_TEST_ROOM_KNOWN_HOSTS"]),
            identity=Path(env["XENTECK_TEST_ROOM_IDENTITY"]), test_room=True,
            network=env.get("XENTECK_TEST_ROOM_NETWORK", "open"), workspace="gateway-" + os.urandom(4).hex(),
            gateway=GatewaySettings("127.0.0.1", 0, ("allowed.test",)))
        key, cert = _certificate(self.root)
        self.cert = cert.read_bytes()
        self.upstream = TlsUpstream(key, cert)
        await self.upstream.start()
        self.addAsyncCleanup(self.upstream.close)

    async def test_room_gateway_pass_line(self):
        self.assertEqual(self.settings.network, "closed", "the test room's network must be closed")
        self.assertNotEqual(self.uid, os.getuid())
        ledger = Ledger(self.root / "seat.sqlite")
        gateway = Gateway(self.settings.gateway, ledger.network, resolver=fake_resolver, opener=self.upstream.opener)
        self.addAsyncCleanup(gateway.close)
        issued, proxy = [], gateway.proxy
        gateway.proxy = lambda *args: issued.append(proxy(*args)) or issued[-1]
        shell = SolidShell(room.RoomChannel(self.settings), seconds=60, gateway=gateway)
        self.assertEqual(shell.scope, CLOSED_SCOPE)
        await shell.channel.put("gateway-ca.pem", self.cert)
        engine = Engine(ledger, ProviderRegistry({"fixture": RoomSeat(ROOM_PROGRAM)}),
                        Broker([shell.spec(), *shell.job_specs()]), workspace="room")
        engine.releases.append(shell.release)
        task = ledger.create("reach a listed host from the room", scopes=(OPEN_SEAT, shell.scope),
                             workspace="room", profile="fixture", max_turns=4)
        row = await asyncio.wait_for(engine.run(task), 120)
        events = ledger.events(task)
        self.assertEqual(row["state"], "COMPLETE", [e["payload"] for e in events if e["kind"] == "failure"])
        result = next(json.loads(e["payload"]["content"]) for e in events if e["kind"] == "tool_result")
        lines = result["output"].splitlines()
        self.assertEqual(lines[0], str(self.uid), lines)
        self.assertEqual(lines[1], "proxy set: True", lines)
        self.assertEqual(lines[2], "hello from the listed host", lines)
        self.assertIn("403", lines[3])
        # The room's firewall, not the gateway: an owner-match DROP refuses a datagram at once (EPERM)
        # and leaves a TCP connection unanswered (a timeout). "connected" would mean it got through.
        self.assertIn(lines[4], ("direct: PermissionError", "direct: TimeoutError"), lines)
        network = [e["payload"] for e in events if e["kind"] == EVENT]
        self.assertEqual([(e["phase"], e.get("decision"), e["host"]) for e in network if e["phase"] == "request"],
                         [("request", "allowed", "allowed.test"), ("request", "refused", "unlisted.test")])
        self.assertEqual(self.upstream.connections, 1)
        self.assertEqual(len(set(issued)), 1, issued)
        self.assertEqual(gateway._issued, {}, "the task's key outlived its run")
        reader, writer = await asyncio.open_connection("127.0.0.1", gateway.port)
        writer.write(b"CONNECT allowed.test:443 HTTP/1.1\r\nProxy-Authorization: " +
                     authorization(issued[0]).encode() + b"\r\n\r\n")
        await writer.drain()
        self.assertEqual((await head(reader))[0], 407)
        writer.close()
        print(PASS_ROOM)


if __name__ == "__main__":
    unittest.main()
