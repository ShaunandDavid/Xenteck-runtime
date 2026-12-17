"""The light room's terminal on the network through the allow-list gateway (run plan v8 item 18).

BUILT ON A BRANCH, NOT LANDED, by Grandpa's word of 2026-12-17: "hold off on internet for now or if
its a pain in the butt job maybe wire it up just dont ship".

Pass line (RealLightGateway, opt-in, real Docker and an internal network the CI step made): "Light
room gateway: a listed host passed through the gateway and is in the ledger; an unlisted host, an IP
literal, a private address and a direct connection that skips the proxy all failed; with no setting
the container had no network at all; a hold closed the tunnel."

The hosts are names under .test resolved by the test's own resolver to public addresses; the
gateway's opener then connects the checked public address to a server on this machine, so the
address rule is the real one and nothing leaves the machine.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import unittest
from unittest import mock

from xenteck import seat_brief
from xenteck.cli import build_runtime
from xenteck.engine import Engine
from xenteck.gateway import EVENT
from xenteck.governance import GovernanceHeld
from xenteck.ledger import Ledger
from xenteck.light_gateway import (SCOPE, GatewayRefused, LightGateway, LightGatewaySettings, bridge_address,
                                   listening_ports, probe_command)
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, WORKSPACE_INTERNAL, Broker
from xenteck.shell_tool import NAME, NETWORK, OUTPUT, SCOPE as LIGHT_SCOPE, START, ShellTool
from xenteck.workspace import Workspace

PASS = ("Light room gateway: a listed host passed through the gateway and is in the ledger; an unlisted host, an IP "
        "literal, a private address and a direct connection that skips the proxy all failed; with no setting the "
        "container had no network at all; a hold closed the tunnel.")
PUBLIC = "93.184.215.14"  # a public address; the opener below never connects to it
NAMES = {"allowed.test": [PUBLIC], "unlisted.test": [PUBLIC], "inside.test": ["10.0.0.7"]}
IMAGE = "fixture/seat@sha256:" + "a" * 64


async def fake_resolver(host):
    if host not in NAMES:
        raise OSError("no such name")
    return list(NAMES[host])


def private_file(folder, body):
    path = Path(folder) / "gateway.json"
    path.write_text(json.dumps(body))
    path.chmod(0o600)
    return path


INSPECTED = {"Name": "xt-gw", "Driver": "bridge", "Internal": True,
             "IPAM": {"Config": [{"Subnet": "172.30.0.0/16", "Gateway": "172.30.0.1"}]}}


class Settings(unittest.TestCase):
    def test_the_operator_file_names_an_internal_network_and_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = LightGatewaySettings.load(private_file(tmp, {"network": "xt-gw", "port": 3128,
                                                                    "allow": ["Allowed.Test.", "*.files.test"]}))
            self.assertEqual((settings.network, settings.port, settings.allow),
                             ("xt-gw", 3128, ("*.files.test", "allowed.test")))
            path = private_file(tmp, {"network": "xt-gw"})
            path.chmod(0o640)
            with self.assertRaisesRegex(ValueError, "readable by others"):
                LightGatewaySettings.load(path)
            for body in ({"network": "none"}, {"network": "host"}, {"network": "bridge"}, {"network": "a b"},
                         {"allow": []}, {"network": "xt-gw", "listen": "0.0.0.0"}, {"network": "xt-gw", "port": -1},
                         {"network": "xt-gw", "allow": ["10.0.0.1"]}):
                with self.subTest(body=body), self.assertRaises(ValueError):
                    LightGatewaySettings.load(private_file(tmp, body))

    def test_only_an_internal_bridge_network_with_one_ipv4_address_is_used(self):
        self.assertEqual(bridge_address([INSPECTED]), "172.30.0.1")
        for change, words in (({"Internal": False}, "not internal"), ({"Driver": "host"}, "not a bridge"),
                              ({"IPAM": {"Config": []}}, "exactly one IPv4"),
                              ({"IPAM": {"Config": [{"Gateway": "fd00::1"}]}}, "exactly one IPv4"),
                              ({"IPAM": {"Config": [{"Gateway": "172.30.0.1"}, {"Gateway": "172.31.0.1"}]}},
                               "exactly one IPv4")):
            with self.subTest(change=change), self.assertRaisesRegex(GatewayRefused, words):
                bridge_address([INSPECTED | change])

    def test_the_listeners_a_container_could_reach_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            tcp, tcp6 = Path(tmp) / "tcp", Path(tmp) / "tcp6"
            head = "  sl  local_address rem_address   st\n"
            tcp.write_text(head +
                           "   0: 00000000:0016 00000000:0000 0A\n"     # 0.0.0.0:22, listening: reachable
                           "   1: 0100007F:0277 00000000:0000 0A\n"     # 127.0.0.1:631: not reachable
                           "   2: 01001EAC:1F90 00000000:0000 0A\n"     # 172.30.0.1:8080: reachable
                           "   3: 01001EAC:0050 0200A8C0:D431 01\n"     # an established connection
                           "   4: 01001FAC:1F91 00000000:0000 0A\n")    # 172.31.0.1:8081: another network
            tcp6.write_text(head +
                            "   0: 00000000000000000000000000000000:1A0B 00000000000000000000000000000000:0000 0A\n"
                            "   1: 0000000000000000FFFF000001001EAC:2328 00000000000000000000000000000000:0000 0A\n"
                            "   2: 00000000000000000000000001000000:0019 00000000000000000000000000000000:0000 0A\n")
            self.assertEqual(listening_ports("172.30.0.1", (str(tcp), str(tcp6))), [22, 6667, 8080, 9000])
        self.assertEqual(probe_command("172.30.0.1", [22]),
                         "(timeout 3 bash -c ': > /dev/tcp/172.30.0.1/22' 2>/dev/null && echo open 22) & wait; "
                         "echo probed")


def light_shell(work, gateway=None):
    return ShellTool(Workspace(work), IMAGE, docker="/usr/bin/docker", uid=1000, gid=1000, gateway=gateway)


class Argv(unittest.TestCase):
    """With no setting the container's command line is the light room's own, byte for byte; with
    the gateway it joins the gateway's network and gets the proxy only through an env file."""

    def test_no_setting_means_no_network_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            shell = light_shell(Path(tmp))
            argv = shell.argv("xenteck-shell-x", "/cfg", "echo hi")
            self.assertEqual(argv[argv.index("--init") + 1], NETWORK)
            self.assertEqual(NETWORK, "--network=none")
            self.assertFalse([a for a in argv if a.startswith("--env-file") or "proxy" in a.lower()], argv)
            self.assertEqual(argv[:8], ["/usr/bin/docker", "--config", "/cfg", "--host=unix:///var/run/docker.sock",
                                        "run", "--name", "xenteck-shell-x", "--label"])
            self.assertEqual(shell.scope, LIGHT_SCOPE)
            with self.assertRaisesRegex(ValueError, "only through the operator's gateway"):
                shell.argv("n", "/cfg", "echo hi", networked=True)
            self.assertEqual(seat_brief.room_line(shell), seat_brief.LIGHT_ROOM)

    def test_with_the_gateway_the_container_joins_its_network_and_reads_the_proxy_from_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = LightGatewaySettings("xt-gw", 0, ("allowed.test",))
            gateway = LightGateway(settings, lambda *a: None)
            shell = light_shell(Path(tmp), gateway)
            argv = shell.argv("n", "/cfg", "echo hi", env_file="/cfg/gateway.env", networked=True)
            self.assertEqual(argv[argv.index("--init") + 1:argv.index("--init") + 3],
                             ["--network=xt-gw", "--env-file=/cfg/gateway.env"])
            self.assertNotIn(NETWORK, argv)
            self.assertEqual(gateway.env_file("http://task:" + "a" * 64 + "@172.30.0.1:3128").splitlines(), [
                *(f"{name}=http://task:{'a' * 64}@172.30.0.1:3128"
                  for name in ("https_proxy", "http_proxy", "HTTPS_PROXY", "HTTP_PROXY")),
                "no_proxy=localhost,127.0.0.1,::1", "NO_PROXY=localhost,127.0.0.1,::1"])
            # A networked shell is not workspace-internal: an open seat asks before each command.
            self.assertEqual(shell.scope, SCOPE)
            self.assertNotIn(SCOPE, WORKSPACE_INTERNAL)
            self.assertEqual({spec.scope for spec in (shell.spec(), *shell.job_specs())}, {SCOPE})
            self.assertIn("HTTPS through the operator's gateway", shell.spec().description)
            self.assertIn("allowed.test", seat_brief.room_line(shell))
            self.assertNotIn("no network", seat_brief.room_line(shell))

    def test_deps_install_never_joins_the_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            shell = light_shell(Path(tmp), LightGateway(LightGatewaySettings("xt-gw"), lambda *a: None))
            seen = []

            async def attached(command, limit, captures, **options):
                seen.append(options)
                return 0, False
            shell.packages = Path(tmp)
            (Path(tmp) / "allow.txt").write_text("probe\n")
            with mock.patch.object(shell, "_attached", attached), mock.patch.object(shell, "_check_socket"), \
                    mock.patch.object(shell, "allowed", return_value={"probe"}):
                asyncio.run(shell.install("probe"))
            self.assertEqual(seen[0]["networked"], False)


class Cli(unittest.TestCase):
    def test_the_option_belongs_to_the_light_room_and_lives_outside_the_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            work.mkdir()
            outside = private_file(root, {"network": "xt-gw", "allow": ["allowed.test"]})
            with self.assertRaisesRegex(ValueError, "--shell-gateway needs --shell-image"):
                build_runtime(root / "a.sqlite", Workspace(work), None, shell_gateway=str(outside))
            with self.assertRaisesRegex(ValueError, "belong to the light room"):
                build_runtime(root / "b.sqlite", Workspace(work), None, seat_room=str(outside),
                              shell_gateway=str(outside))
            inside = private_file(work, {"network": "xt-gw"})
            with mock.patch("shutil.which", return_value="/usr/bin/docker"), \
                    self.assertRaisesRegex(ValueError, "outside the workspace"):
                build_runtime(root / "c.sqlite", Workspace(work), None, shell_image=IMAGE, shell_gateway=str(inside))
            with mock.patch("shutil.which", return_value="/usr/bin/docker"):
                _, engine = build_runtime(root / "d.sqlite", Workspace(work), None, shell_image=IMAGE,
                                          shell_gateway=str(outside), seat_budget="open")
            self.assertEqual(engine.broker.specs[NAME].scope, SCOPE)


# ------------------------------------------------------------------------------------------
# Real Docker. The CI sandbox job makes the internal network and closes every other TCP port of
# the runner to it (the firewall rule docs/LIGHT_GATEWAY.md gives the operator), then names it.

DOCKER = bool(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE") and shutil.which("docker") and hasattr(os, "getuid")
              and os.getuid() != 0)
REAL = DOCKER and bool(os.environ.get("XENTECK_TEST_LIGHT_GATEWAY_NETWORK"))


def _certificate(directory):
    key, cert = directory / "key.pem", directory / "cert.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out",
                    str(cert), "-days", "1", "-subj", "/CN=allowed.test", "-addext", "subjectAltName=DNS:allowed.test"],
                   check=True, capture_output=True)
    return key, cert


class Upstream:
    """Stands in for allowed.test on this machine: HTTPS that answers one line, or (raw=True) a
    plain socket that echoes, so a tunnel can stay open until the gateway closes it."""

    def __init__(self, key=None, cert=None):
        self.connections, self.closed, self.echoed = 0, 0, 0
        self.context = None
        if key is not None:
            self.context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            self.context.load_cert_chain(cert, key)

    async def start(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=self.context)
        self.port = self.server.sockets[0].getsockname()[1]

    async def serve(self, reader, writer):
        self.connections += 1
        try:
            if self.context is not None:
                await reader.readuntil(b"\r\n\r\n")
                body = b"hello from the listed host\n"
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
                await writer.drain()
            else:
                while data := await reader.read(65_536):
                    writer.write(b"up:" + data)
                    await writer.drain()
                    self.echoed += 1
                self.closed += 1
        except (ConnectionError, asyncio.IncompleteReadError, ssl.SSLError):
            self.closed += 1
        finally:
            writer.close()

    async def opener(self, address, port):
        if (address, port) != (PUBLIC, 443):
            raise AssertionError(f"the gateway connected to {address}:{port}")
        return await asyncio.open_connection("127.0.0.1", self.port)

    async def close(self):
        self.server.close()
        await self.server.wait_closed()


PROGRAM = r"""python3 - <<'EOF'
import os, socket, ssl, urllib.request
print("proxy set:", os.environ.get("https_proxy", "").startswith("http://task:"))
context = ssl.create_default_context(cafile="gateway-ca.pem")
print(urllib.request.urlopen("https://allowed.test/", context=context, timeout=20).read().decode().strip())
for name, url in (("unlisted", "https://unlisted.test/"), ("literal", "https://93.184.215.14/"),
                  ("private", "https://inside.test/")):
    try:
        urllib.request.urlopen(url, context=context, timeout=20)
        print(name + ": reached")
    except OSError as exc:
        print(name + ":", exc)
try:
    socket.create_connection(("93.184.215.14", 443), 3).close()
    print("direct: connected")
except OSError as exc:
    print("direct:", type(exc).__name__)
try:
    socket.getaddrinfo("example.com", 443)
    print("dns: resolved")
except OSError as exc:
    print("dns:", type(exc).__name__)
EOF"""

# A tunnel the hold must close: CONNECT by hand, one echo through it, then wait for the end.
HELD_PROGRAM = r"""python3 - <<'EOF'
import base64, os, socket, sys
proxy = os.environ["https_proxy"][len("http://"):]
user_key, _, where = proxy.partition("@")
host, _, port = where.rpartition(":")
s = socket.create_connection((host, int(port)), 10)
s.sendall(b"CONNECT allowed.test:443 HTTP/1.1\r\nProxy-Authorization: Basic "
          + base64.b64encode(user_key.encode()) + b"\r\n\r\n")
print(s.recv(4096).split(b"\r\n")[0].decode(), flush=True)
s.sendall(b"ping")
print(s.recv(4096).decode(), flush=True)
s.settimeout(None)
print("tunnel ended:", s.recv(4096) == b"", flush=True)
EOF"""

NO_NETWORK = ("ls /sys/class/net; python3 -c 'import socket\ntry:\n    socket.create_connection((\"93.184.215.14\", "
              "443), 3)\n    print(\"direct: connected\")\nexcept OSError as e:\n    print(\"direct:\", type(e).__name__)'")


class Seat:
    """A scripted model: the program through shell.run, then a background job holding a tunnel,
    then it reads the job and thinks for two minutes (the hold lands then)."""

    def __init__(self):
        self.held = False

    async def generate(self, messages, tools, settings):
        turn = settings.prior_turns
        job = None
        for message in messages:
            if message["role"] == "tool":
                payload = json.loads(message["content"])
                if payload.get("name") == START and "content" in payload:
                    job = json.loads(payload["content"]).get("job")
        script = {0: ToolCall(NAME, {"command": PROGRAM}), 1: ToolCall(START, {"command": HELD_PROGRAM}),
                  2: ToolCall(OUTPUT, {"job": job or "", "wait": 5})}
        if turn in script:
            yield ModelEvent("tool", call=script[turn])
        elif not self.held:
            self.held = True
            await asyncio.sleep(120)
        else:
            yield ModelEvent("text", "finished")
        yield ModelEvent("done")


if REAL:
    import test_hold_direct_paths as direct
    Base = direct.Enrolled
else:
    Base = unittest.IsolatedAsyncioTestCase


@unittest.skipUnless(REAL, "requires real Docker, XENTECK_TEST_SANDBOX_IMAGE and an internal network named in "
                           "XENTECK_TEST_LIGHT_GATEWAY_NETWORK (the CI sandbox job makes one)")
class RealLightGateway(Base):
    async def test_light_room_gateway_pass_line(self):
        env = os.environ
        image, network = env["XENTECK_TEST_SANDBOX_IMAGE"], env["XENTECK_TEST_LIGHT_GATEWAY_NETWORK"]
        work = self.root / "work"
        work.mkdir()
        key, cert = _certificate(self.root)
        (work / "gateway-ca.pem").write_bytes(cert.read_bytes())
        tls, raw = Upstream(key, cert), Upstream()
        for upstream in (tls, raw):
            await upstream.start()
            self.addAsyncCleanup(upstream.close)
        openers = {"current": tls.opener}

        async def opener(address, port):
            return await openers["current"](address, port)
        ledger = Ledger(self.root / "seat.sqlite")
        gateway = LightGateway(LightGatewaySettings(network, int(env.get("XENTECK_TEST_LIGHT_GATEWAY_PORT", "0")),
                                                    ("allowed.test", "inside.test")),
                               ledger.network, governance=self.gate, resolver=fake_resolver, opener=opener)
        self.addAsyncCleanup(gateway.close)
        issued = []
        proxy = gateway.proxy
        gateway.proxy = lambda *args: issued.append(proxy(*args)) or issued[-1]
        ws = Workspace(work)
        shell = ShellTool(ws, image, docker=shutil.which("docker"), seconds=60, gateway=gateway)
        self.assertEqual(shell.scope, SCOPE)
        engine = Engine(ledger, ProviderRegistry({"fixture": Seat()}), Broker([shell.spec(), *shell.job_specs()]),
                        workspace=ws.identity(), governance=self.gate)
        engine.releases.append(shell.release)
        task = ledger.create("reach a listed host from the light room", scopes=(OPEN_SEAT, SCOPE),
                             workspace=ws.identity(), profile="fixture", max_turns=8)
        # Every command asks first (shell:gateway is not workspace-internal): approve each as the operator.
        def approve(expected):
            pending = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_pending"][-1]
            self.assertEqual(pending["name"], expected)
            ledger.approve(task, pending["operation"], "allow", "operator")
        row = await asyncio.wait_for(engine.run(task), 120)
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        approve(NAME)
        row = await asyncio.wait_for(engine.run(task), 120)
        self.assertEqual(row["state"], "WAITING_APPROVAL")
        approve(START)
        openers["current"] = raw.opener  # the job's tunnel goes to the echoing stand-in
        running = asyncio.create_task(engine.run(task))
        self.addCleanup(running.cancel)
        for _ in range(600):
            read = [e for e in ledger.events(task) if e["kind"] == "tool_result" and e["payload"]["name"] == OUTPUT]
            if (raw.echoed and read) or running.done():
                break
            await asyncio.sleep(0.1)
        self.assertFalse(running.done(), running.done() and running.exception())
        self.assertEqual(raw.echoed, 1, "the background job's tunnel did not carry its ping")
        results = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_result"]
        first = json.loads(results[0]["content"])
        lines = first["output"].splitlines()
        self.assertEqual(lines[0], "proxy set: True", lines)
        self.assertEqual(lines[1], "hello from the listed host", lines)
        self.assertIn("403", lines[2], lines)  # unlisted
        self.assertIn("403", lines[3], lines)  # an IP literal
        self.assertIn("403", lines[4], lines)  # a listed name that resolves to a private address
        self.assertIn(lines[5], ("direct: OSError", "direct: TimeoutError"), lines)  # no route out
        self.assertNotEqual(lines[6], "dns: resolved", lines)
        network = [e["payload"] for e in ledger.events(task) if e["kind"] == EVENT]
        requests = [(e.get("decision"), e["host"]) for e in network if e["phase"] == "request"]
        self.assertEqual(requests[:4], [("allowed", "allowed.test"), ("refused", "unlisted.test"),
                                        ("refused", None), ("refused", "inside.test")])
        self.assertEqual(tls.connections, 1)
        self.assertNotIn("task:", " ".join(shell.argv("n", "/cfg", "true")))

        # The tunnel the background job holds open: up, echoed, then the hold.
        self.assertEqual(raw.connections, 1)
        self.assertIn(("allowed", "allowed.test"), requests[4:])
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 60)
        for _ in range(50):
            if raw.closed:
                break
            await asyncio.sleep(0.1)
        self.assertEqual(raw.closed, 1, "the hold did not close the tunnel")
        self.assertEqual(shell.jobs, {})
        self.assertEqual(gateway.gateway._issued, {}, "the task's key outlived its run")
        # One key per run of the task: the run that stopped for the operator's approval of shell.start
        # ended, so its key was revoked; the next run got a new one. After the hold, neither works.
        self.assertEqual(len(issued), 2, "expected one container in each of the two runs that ran one")
        self.assertEqual(len(set(issued)), 2, "each run of the task should get its own key")
        import base64
        for url in issued:
            reader, writer = await asyncio.open_connection(gateway.address, gateway.gateway.port)
            user_key = url.split("//", 1)[1].split("@", 1)[0]
            writer.write(b"CONNECT allowed.test:443 HTTP/1.1\r\nProxy-Authorization: Basic " +
                         base64.b64encode(user_key.encode()) + b"\r\n\r\n")
            await writer.drain()
            self.assertIn(b" 407 ", await asyncio.wait_for(reader.readline(), 10))
            writer.close()
        closed = [e for e in (e["payload"] for e in ledger.events(task) if e["kind"] == EVENT)
                  if e["phase"] == "closed" and e["host"] == "allowed.test"]
        self.assertEqual(len(closed), 2, closed)
        ps = subprocess.run(["docker", "ps", "--all", "--quiet", "--filter", "label=org.xenteck.seat-shell=v1"],
                            capture_output=True, text=True)
        self.assertEqual(ps.stdout.strip(), "", "a container of the seat is left")

        # With no setting: the same image, no network at all.
        bare = ShellTool(ws, image, docker=shutil.which("docker"), seconds=60)
        result = await bare.run(NO_NETWORK)
        self.assertEqual(result["output"].split(), ["lo", "direct:", "OSError"], result)
        print(PASS)


@unittest.skipUnless(DOCKER, "requires real Docker and XENTECK_TEST_SANDBOX_IMAGE")
class RealProbe(unittest.IsolatedAsyncioTestCase):
    """The gateway's network must reach nothing on this machine but the gateway: on a fresh internal
    network with no firewall rule, a service listening on every address is found and named, and the
    shell refuses to run."""

    async def test_a_reachable_service_on_this_machine_refuses_the_shell(self):
        name = "xt-probe-" + os.urandom(4).hex()
        made = subprocess.run(["docker", "network", "create", "--internal", name], capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.addCleanup(subprocess.run, ["docker", "network", "rm", name], capture_output=True)
        service = socket.create_server(("0.0.0.0", 0))
        self.addCleanup(service.close)
        port = service.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp:
            gateway = LightGateway(LightGatewaySettings(name, 0, ("allowed.test",)), lambda *a: None)
            self.addAsyncCleanup(gateway.close)
            shell = ShellTool(Workspace(Path(tmp)), os.environ["XENTECK_TEST_SANDBOX_IMAGE"],
                              docker=shutil.which("docker"), seconds=60, gateway=gateway)
            from xenteck.seat_agents import CALLER
            from xenteck.shell_tool import ShellUnavailable
            token = CALLER.set(("probe-task", None))
            try:
                with self.assertRaises(ShellUnavailable) as caught:
                    await shell.run("echo should not run")
            finally:
                CALLER.reset(token)
        self.assertIn(str(port), str(caught.exception))
        self.assertIn("close them to that network", str(caught.exception))
        print("Light room gateway probe: a service on this machine reachable from the gateway's network was named "
              "and the shell refused to run")


if __name__ == "__main__":
    unittest.main()
