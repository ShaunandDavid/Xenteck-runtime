"""The light room's terminal on the network, by operator opt-in only, through the allow-list gateway.

BUILT ON A BRANCH, NOT LANDED. Grandpa's word (2026-12-17, 9:56 AM Eastern): "hold off on internet for
now or if its a pain in the butt job maybe wire it up just dont ship" (decision
runtime_light_room_internet_word_20261217; run plan v8 item 18). Landing it needs a new word from him.

Without this setting nothing changes: the light room's containers run with --network=none, byte for
byte as before (shell_tool.ShellTool.argv).

With it (`--shell-gateway FILE`, a private settings file outside the workspace naming a Docker
network the operator made with `docker network create --internal NAME`, an optional port and the
hosts the seat may reach):
- The gateway is gateway.Gateway, the solid room's, unchanged: per-task key, listed host names only,
  port 443, public addresses only, every request a "network" event in the task's ledger, refused
  while the governance hold is in effect, the key revoked and every tunnel closed when the task's
  run ends. Nothing here is a second gateway.
- It listens on the internal network's own bridge address on this machine. An internal network has
  no route out, so a container on it reaches nothing beyond that network; the gateway is the one
  thing on it the runtime offers.
- Before the first container joins the network, the runtime checks it: the network must exist, be
  a bridge network marked internal, and have one IPv4 bridge address. Then one probe container on
  the network tries every TCP port this machine listens on for that address (from /proc/net/tcp and
  tcp6: wildcard listeners and ones on the bridge address), except the gateway's own; if any
  answers, the shell refuses to run until the operator closes it (the host guide's firewall rule).
  So "the only reachable thing is the gateway" is checked for TCP on this machine, not assumed.
- Each container gets its task's proxy URL (https_proxy, http_proxy and their capital forms, with
  this machine's loopback left out) through an --env-file in the container's private client
  folder, never on a command line.
- The shell's scope becomes shell:gateway, which is not workspace-internal (policy.py), so an open
  seat asks the operator before each command that runs (P9 keeps the tool names and fields).

What this does not promise: it does not look inside the TLS tunnel, so a listed host can be sent
anything; UDP to this machine's listeners is not probed; the probe sees this machine's listeners at
the moment of the check, not ones started later. No claim of absolute security.
"""
import asyncio
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import re

from .gateway import NO_PROXY, Gateway, GatewaySettings, list_entry
from .seat_web import resolve as _resolve

SCOPE = "shell:gateway"
# A Docker network name the operator chose (Docker's own rule, kept narrow).
_NETWORK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
_KEYS = frozenset({"network", "port", "allow"})
MAX_PROBED = 256
PROBE_SECONDS = 30


class GatewayRefused(RuntimeError):
    """The gateway's network is not what the light room needs; nothing ran on it."""


@dataclass(frozen=True)
class LightGatewaySettings:
    """The operator's light-room gateway: the internal Docker network the containers join, the port
    the gateway listens on there (0: any free port) and the hosts the seat may reach."""

    network: str
    port: int = 0
    allow: tuple = ()

    def __post_init__(self):
        if not isinstance(self.network, str) or not _NETWORK.fullmatch(self.network) or self.network in (
                "none", "host", "bridge", "default"):
            raise ValueError("name the internal Docker network you made for the gateway "
                             "(docker network create --internal NAME), not none, host or bridge")
        if type(self.port) is not int or not 0 <= self.port <= 65_535:
            raise ValueError("the gateway's port must be 0 to 65535")
        if not isinstance(self.allow, (list, tuple)):
            raise ValueError("the gateway's allow list is a list of host names")
        object.__setattr__(self, "allow", tuple(sorted({list_entry(entry) for entry in self.allow})))

    @classmethod
    def load(cls, path):
        """Read the operator's private settings file: JSON with network, and optionally port and allow."""
        from .room_channel import _operator_file
        path = _operator_file(Path(path), "settings file", True)
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("the gateway's settings file is not readable JSON") from None
        if not isinstance(body, dict) or not set(body) <= _KEYS or "network" not in body:
            raise ValueError("the gateway's settings file holds network, and optionally port and allow")
        return cls(network=body["network"], port=body.get("port", 0), allow=tuple(body.get("allow", ())))


def bridge_address(inspected):
    """The internal network's IPv4 bridge address from `docker network inspect`'s JSON, refusing a
    network that is not a bridge network marked internal."""
    if isinstance(inspected, list) and len(inspected) == 1:
        inspected = inspected[0]
    if not isinstance(inspected, dict):
        raise GatewayRefused("Docker did not describe the gateway's network")
    if inspected.get("Driver") != "bridge":
        raise GatewayRefused("the gateway's network is not a bridge network")
    if inspected.get("Internal") is not True:
        raise GatewayRefused("the gateway's network is not internal, so its containers could go around the "
                             "gateway; make it with docker network create --internal")
    found = []
    for config in ((inspected.get("IPAM") or {}).get("Config") or []):
        try:
            address = ipaddress.ip_address((config or {}).get("Gateway", ""))
        except ValueError:
            continue
        if address.version == 4:
            found.append(address)
    if len(found) != 1 or found[0].is_unspecified or found[0].is_loopback or found[0].is_multicast:
        raise GatewayRefused("the gateway's network needs exactly one IPv4 bridge address")
    return str(found[0])


def _hex_address(text):
    raw = bytes.fromhex(text)
    if len(raw) == 4:
        return ipaddress.ip_address(raw[::-1])
    words = [raw[i:i + 4][::-1] for i in range(0, 16, 4)]
    return ipaddress.ip_address(b"".join(words))


def listening_ports(address, tables=("/proc/net/tcp", "/proc/net/tcp6")):
    """This machine's TCP ports in LISTEN state that a container could reach at `address`: sockets
    bound to the wildcard address or to `address` itself (IPv4, IPv6 and IPv4-mapped forms)."""
    target = ipaddress.ip_address(address)
    ports = set()
    for table in tables:
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) < 4 or fields[3] != "0A":  # 0A: LISTEN
                continue
            host, _, port = fields[1].partition(":")
            try:
                bound = _hex_address(host)
            except ValueError:
                continue
            mapped = getattr(bound, "ipv4_mapped", None)
            if bound.is_unspecified or bound == target or mapped == target:
                ports.add(int(port, 16))
    return sorted(ports)


def probe_command(address, ports):
    """Bash, run in one container on the network: print "open PORT" for every port that answers."""
    checks = " ".join(f"(timeout 3 bash -c ': > /dev/tcp/{address}/{port}' 2>/dev/null && echo open {port}) &"
                      for port in ports)
    return f"{checks} wait; echo probed"


class LightGateway:
    """The light room's gateway: the solid room's Gateway on an internal Docker network's bridge
    address, checked before first use. record(task_id, payload) writes one ledger event."""

    def __init__(self, settings, record, *, governance=None, resolver=_resolve, opener=None):
        if not isinstance(settings, LightGatewaySettings):
            raise ValueError("configure the light room's gateway with LightGatewaySettings")
        self.settings, self.record, self.governance = settings, record, governance
        self.resolver, self.opener = resolver, opener
        self.gateway = None
        self.address = None
        self._checked = None  # the event loop the network was last checked in

    @property
    def network(self):
        return self.settings.network

    @property
    def allow(self):
        return self.settings.allow

    def env_file(self, proxy):
        """The --env-file body that gives a container its task's proxy URL."""
        lines = [f"{name}={proxy}" for name in ("https_proxy", "http_proxy", "HTTPS_PROXY", "HTTP_PROXY")]
        lines += [f"{name}={NO_PROXY}" for name in ("no_proxy", "NO_PROXY")]
        return "\n".join(lines) + "\n"

    async def ready(self, shell, config):
        """Check the network and listen on its bridge address, once per event loop. Raises
        GatewayRefused when the network is not what the light room needs."""
        loop = asyncio.get_running_loop()
        if self._checked is loop and self.gateway is not None and self.gateway._server is not None:
            return
        code, out = await shell._docker(config, "network", "inspect", self.network)
        if code:
            raise GatewayRefused(f"Docker has no network named {self.network}; make it with "
                                 f"docker network create --internal {self.network}")
        try:
            address = bridge_address(json.loads(out.decode("utf-8", errors="replace")))
        except ValueError:
            raise GatewayRefused("Docker did not describe the gateway's network") from None
        if self.gateway is None or self.address != address:
            options = {"governance": self.governance, "resolver": self.resolver}
            if self.opener is not None:
                options["opener"] = self.opener
            self.gateway = Gateway(GatewaySettings(address, self.settings.port, self.settings.allow), self.record,
                                   **options)
            self.address = address
        try:
            await self.gateway.start()
        except OSError:
            raise GatewayRefused(f"the gateway could not listen on the network's bridge address {address} "
                                 "(Docker must run on this machine, not in a separate virtual machine)") from None
        others = [port for port in listening_ports(address) if port != self.gateway.port][:MAX_PROBED]
        if others:
            capture = _Lines()
            await shell._attached(probe_command(address, others), PROBE_SECONDS, [capture], probe=True)
            answered = [line.split()[1] for line in capture.lines() if line.startswith("open ")]
            if "probed" not in capture.lines():
                raise GatewayRefused("the probe of the gateway's network did not finish")
            if answered:
                raise GatewayRefused("the gateway's network also reaches this machine's TCP port"
                                     f"{'s' if len(answered) > 1 else ''} {', '.join(sorted(answered, key=int))}; "
                                     "close them to that network (docs/LIGHT_GATEWAY.md) before the shell runs")
        self._checked = loop

    def proxy(self, task_id, generation=None):
        return self.gateway.proxy(task_id, generation)

    async def revoke(self, task_id):
        if self.gateway is not None:
            await self.gateway.revoke(task_id)

    async def close(self):
        if self.gateway is not None:
            await self.gateway.close()


class _Lines:
    def __init__(self):
        self.data = bytearray()

    def feed(self, chunk):
        if len(self.data) < 65_536:
            self.data += chunk[:65_536 - len(self.data)]

    def skip(self, count):
        pass

    def lines(self):
        return [line.strip() for line in self.data.decode("utf-8", errors="replace").splitlines()]

