"""The solid room's allow-list gateway: the only way the room's programs reach the network.

Run plan v7 A7; docs/SOLID_ROOM.md, P7 ("the room's shell has no outbound network except through
the bench's allow-list gateway; by default nothing is allowed"). The rule taken from Codex:
nothing goes out unless the operator switches it on, and then only to the domains listed.

The gateway is an HTTPS CONNECT proxy on the bench (the operator's machine), standard library
only. The room machine's firewall lets the room account reach this one address and nothing else
(the host guide, docs/SEAT_HOST.md; Unverified until a real room exists); the room's jobs are
started with https_proxy and http_proxy pointing here, with their task's own key.

What it does with each request, in order, and records in the ledger of the task whose key came
with it (an event of kind "network"):
- A request without a live task key is refused (407). Keys are issued per task when the solid
  shell starts a job for it and revoked, with every tunnel of that task closed, when the task's
  run ends (held, cancelled, waiting or finished). A request with no live key cannot be tied to
  one task, so it is recorded on every task that holds a live key at that moment (P6: one task
  tree per room), or counted on the gateway when none does.
- Only CONNECT is served (405 otherwise): the room speaks TLS end to end and the gateway sees
  only the host name and port.
- After a governance hold commits, the task's grant no longer admits it (403).
- Only port 443, only a host name (an IP address is refused), only a host on the operator's list
  (exact names, or "*.example.org" for the names under example.org, not example.org itself).
- The host is resolved once on the bench, every address must be public (the same rule as
  web.fetch: no loopback, private, link-local, multicast, reserved or unspecified address, an
  IPv4-mapped IPv6 address judged by its IPv4 form, so cloud metadata at 169.254.169.254 is
  refused), and the connection goes to that checked address, so a second DNS answer cannot
  point the tunnel inside the network.
- An allowed request is recorded before the tunnel opens; if it cannot be recorded, it is
  refused (503). When the tunnel ends, its byte counts are recorded.

It does not look inside the tunnel and does not promise anything about what is sent to a listed
host: listing a host lets the room's programs send it anything. That is the operator's choice
each time they list one.
"""
import asyncio
import base64
from dataclasses import dataclass
import ipaddress
import re
import secrets
import socket
import time

from .governance import GovernanceHeld
from .seat_web import public, resolve as _resolve

EVENT = "network"
ANY = "any-public-site"  # a word of its own, so a stray "*" in a list is still refused
PORT = 443
HEAD_BYTES = 8_192
HEAD_SECONDS = 10
CONNECT_SECONDS = 10
IDLE_SECONDS = 300
MAX_TUNNELS = 64
MAX_HOSTS = 256
USER = "task"
NO_PROXY = "localhost,127.0.0.1,::1"
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_KEY = re.compile(r"[0-9a-f]{64}")
_REASONS = {400: "Bad Request", 403: "Forbidden", 405: "Method Not Allowed",
            407: "Proxy Authentication Required", 502: "Bad Gateway", 503: "Service Unavailable"}


class Refused(Exception):
    """One request the gateway will not serve: its HTTP status and the reason it records."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status, self.reason = status, reason


def _literal(text):
    try:
        ipaddress.ip_address(text.strip("[]"))
        return True
    except ValueError:
        return False


def host_name(text):
    """A host name in the gateway's one form: lower case, IDNA, no trailing dot, at least two
    labels. An IP address is not a host name here."""
    if not isinstance(text, str) or not text or len(text) > 253 or _literal(text):
        raise ValueError("give a host name, not an IP address")
    text = text[:-1] if text.endswith(".") else text
    try:
        text = text.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise ValueError("the host name is not valid") from None
    labels = text.split(".")
    if len(labels) < 2 or not all(_LABEL.fullmatch(label) for label in labels) or labels[-1].isdigit():
        raise ValueError("the host name is not valid")
    return text


def list_entry(text):
    """One entry of the operator's list: a host name, "*." and a host name for the names under it, or
    ANY: every public host. ANY lifts only the list: port 443, host names only, public addresses
    only (never this machine or its network), the task key, the hold and the record all stay."""
    if text == ANY:
        return ANY
    if isinstance(text, str) and text.startswith("*."):
        return "*." + host_name(text[2:])
    return host_name(text)


@dataclass(frozen=True)
class GatewaySettings:
    """The operator's gateway: the bench address it listens on (and the room connects to), its port
    (0: any free port) and the hosts the room may reach. Kept in the room's private settings file."""

    listen: str
    port: int = 0
    allow: tuple = ()

    def __post_init__(self):
        try:
            address = ipaddress.ip_address(self.listen) if isinstance(self.listen, str) else None
        except ValueError:
            address = None
        if address is None or address.is_unspecified or address.is_multicast:
            raise ValueError("the gateway listens on one IP address of the bench that the room can reach")
        if type(self.port) is not int or not 0 <= self.port <= 65_535:
            raise ValueError("the gateway's port must be 0 to 65535")
        if not isinstance(self.allow, (list, tuple)) or len(self.allow) > MAX_HOSTS:
            raise ValueError(f"the gateway's allow list holds at most {MAX_HOSTS} host names")
        object.__setattr__(self, "listen", str(address))
        object.__setattr__(self, "allow", tuple(sorted({list_entry(entry) for entry in self.allow})))

    @property
    def loopback(self):
        return ipaddress.ip_address(self.listen).is_loopback

    @classmethod
    def from_json(cls, body):
        if not isinstance(body, dict) or not set(body) <= {"listen", "port", "allow"} or "listen" not in body:
            raise ValueError("the gateway's settings are listen, port and allow")
        return cls(listen=body["listen"], port=body.get("port", 0), allow=tuple(body.get("allow", ())))

    def allows(self, host):
        for entry in self.allow:
            if entry == ANY or entry == host or (entry.startswith("*.") and host.endswith(entry[1:])):
                return True
        return False


async def _open(address, port):
    return await asyncio.open_connection(address, port)


class Gateway:
    """One room's gateway on the bench. record(task_id, payload) writes one ledger event."""

    def __init__(self, settings, record, *, governance=None, resolver=_resolve, opener=_open):
        if not isinstance(settings, GatewaySettings):
            raise ValueError("configure the gateway with GatewaySettings")
        self.settings, self.record, self.governance = settings, record, governance
        self.resolver, self.opener = resolver, opener
        self._server = self._loop = self._sock = None
        self.port = None
        self._keys = {}    # key -> (task_id, generation, key)
        self._issued = {}  # task_id -> key
        self._tunnels = {}  # task_id -> set of tasks piping that task's tunnels
        self.unattributed = 0

    async def start(self):
        """Listen, once per event loop (the CLI runs one loop per command). A new loop means the
        old one ended: its listening socket is closed and every key it issued is dropped, since
        no run of that loop can still revoke them."""
        loop = asyncio.get_running_loop()
        if self._server is not None and self._loop is loop:
            return
        if self._sock is not None:
            self._sock.close()
            self._server = self._sock = None
            self._keys.clear()
            self._issued.clear()
            self._tunnels.clear()
        family = socket.AF_INET6 if ":" in self.settings.listen else socket.AF_INET
        self._sock = socket.create_server((self.settings.listen, self.settings.port), family=family)
        self._server = await asyncio.start_server(self._serve, sock=self._sock, limit=HEAD_BYTES)
        self._loop = loop
        self.port = self._sock.getsockname()[1]

    async def close(self):
        for task_id in list(self._issued):
            await self.revoke(task_id)
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = self._sock = None

    def proxy(self, task_id, generation=None):
        """The proxy URL a job of this task is started with (its key in the user part)."""
        if self.port is None:
            raise RuntimeError("the gateway is not listening")
        key = self._issued.get(task_id)
        if key is None:
            key = secrets.token_hex(32)
            self._keys[key], self._issued[task_id] = (task_id, generation, key), key
        host = f"[{self.settings.listen}]" if ":" in self.settings.listen else self.settings.listen
        return f"http://{USER}:{key}@{host}:{self.port}"

    async def revoke(self, task_id):
        """The task's run ended: its key stops working and every tunnel of it is closed."""
        key = self._issued.pop(task_id, None)
        self._keys.pop(key, None)
        pipes = self._tunnels.pop(task_id, set())
        for pipe in pipes:
            pipe.cancel()
        await asyncio.gather(*pipes, return_exceptions=True)

    def _note(self, task_id, payload):
        """Record one event; returns False when it could not be recorded."""
        try:
            self.record(task_id, payload)
            return True
        except Exception:
            return False

    def _refusal(self, task, refused, host=None, port=None, method=None):
        payload = {"phase": "request", "decision": "refused", "method": method, "host": host, "port": port,
                   "status": refused.status, "reason": refused.reason, "attributed": task is not None}
        if task is not None and self._note(task[0], payload):
            return
        holders = [t for t in self._issued if task is None or t != task[0]]
        recorded = [t for t in holders if self._note(t, payload | {"attributed": False})]
        if not recorded:
            self.unattributed += 1

    def _task_of(self, value):
        if not isinstance(value, str) or not value.startswith("Basic "):
            return None
        try:
            user, _, key = base64.b64decode(value[6:].strip(), validate=True).decode("ascii").partition(":")
        except (ValueError, UnicodeError):
            return None
        if user != USER or not _KEY.fullmatch(key):
            return None
        return self._keys.get(key)

    @staticmethod
    async def _answer(writer, status, reason=""):
        body = (f"xenteck gateway: {reason}\n" if reason else "").encode("utf-8")
        head = f"HTTP/1.1 {status} {_REASONS.get(status, 'Connection Established')}\r\n"
        if status == 407:
            head += 'Proxy-Authenticate: Basic realm="xenteck-gateway"\r\n'
        if status != 200:
            head += f"Content-Type: text/plain; charset=utf-8\r\nContent-Length: {len(body)}\r\nConnection: close\r\n"
        try:
            writer.write(head.encode("ascii") + b"\r\n" + body)
            await writer.drain()
        except (ConnectionError, OSError):
            pass

    @staticmethod
    def _target(target):
        host, colon, port = target.rpartition(":")
        if not colon or not host or not port.isdigit() or len(port) > 5:
            raise Refused(400, "the CONNECT target is not host:port")
        port = int(port)
        if _literal(host):
            raise Refused(403, "the target is an IP address; only host names on the operator's list are reached")
        try:
            name = host_name(host)
        except ValueError:
            raise Refused(400, "the target is not a valid host name") from None
        return name, port

    def _admitted(self, task):
        if self.governance is None or task[1] is None:
            return
        try:
            self.governance.admit(task[1])
        except GovernanceHeld:
            raise Refused(403, "the governance hold is in effect") from None
        except Exception:
            raise Refused(503, "the governance hold could not be read") from None

    async def _address(self, host):
        try:
            addresses = await self.resolver(host)
        except Exception:
            raise Refused(502, "the host name did not resolve") from None
        if not addresses or not all(public(address) for address in addresses):
            raise Refused(403, "the host resolves to an address that is not public")
        return addresses[0]

    async def _serve(self, reader, writer):
        task = host = port = method = None
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
                lines = head.decode("latin-1").split("\r\n")
                method, target, version = lines[0].split(" ")
                headers = {}
                for line in lines[1:]:
                    if line:
                        name, sep, value = line.partition(":")
                        if not sep:
                            raise ValueError
                        headers.setdefault(name.strip().lower(), value.strip())
                if not version.startswith("HTTP/1."):
                    raise ValueError
            except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError, ConnectionError,
                    OSError, ValueError):
                raise Refused(400, "no complete request head within the gateway's limits") from None
            task = self._task_of(headers.get("proxy-authorization"))
            if method != "CONNECT":
                raise Refused(405, "only HTTPS CONNECT is served")
            host, port = self._target(target)
            if task is None:
                raise Refused(407, "no live task key came with the request")
            self._admitted(task)
            if port != PORT:
                raise Refused(403, f"only port {PORT} is reached")
            if not self.settings.allows(host):
                raise Refused(403, "the host is not on the operator's list")
            if sum(len(pipes) for pipes in self._tunnels.values()) >= MAX_TUNNELS:
                raise Refused(503, f"at most {MAX_TUNNELS} tunnels are open at a time")
            address = await self._address(host)
            if self._issued.get(task[0]) != task[2]:
                raise Refused(407, "no live task key came with the request")
            allowed = {"phase": "request", "decision": "allowed", "method": method, "host": host, "port": port,
                       "address": address, "status": 200, "attributed": True}
            if not self._note(task[0], allowed):
                raise Refused(503, "the request could not be recorded, so it is not allowed")
            try:
                upstream = await asyncio.wait_for(self.opener(address, port), CONNECT_SECONDS)
            except (OSError, TimeoutError):
                self._note(task[0], {"phase": "closed", "host": host, "port": port, "sent": 0, "received": 0,
                                     "seconds": 0.0, "error": "could not connect"})
                await self._answer(writer, 502, "could not connect to the host")
                await self._finish(reader, writer)
                return
        except Refused as refused:
            self._refusal(task, refused, host, port, method)
            await self._answer(writer, refused.status, refused.reason)
            await self._finish(reader, writer)
            return
        await self._tunnel(task, host, port, reader, writer, *upstream)

    async def _tunnel(self, task, host, port, reader, writer, up_reader, up_writer):
        counts, began, task_id = {"sent": 0, "received": 0}, time.monotonic(), task[0]
        pipe = asyncio.current_task()
        if self._issued.get(task_id) != task[2]:  # revoked while connecting
            await self._close(up_writer, writer)
            self._note(task_id, {"phase": "closed", "host": host, "port": port, "sent": 0, "received": 0,
                                 "seconds": 0.0, "error": "revoked before the tunnel opened"})
            return
        self._tunnels.setdefault(task_id, set()).add(pipe)
        try:
            await self._answer(writer, 200)
            await self._splice(reader, writer, up_reader, up_writer, counts)
        except asyncio.CancelledError:
            pass
        finally:
            self._tunnels.get(task_id, set()).discard(pipe)
            await self._close(up_writer, writer)
            self._note(task_id, {"phase": "closed", "host": host, "port": port, "sent": counts["sent"],
                                 "received": counts["received"], "seconds": round(time.monotonic() - began, 3)})

    @staticmethod
    async def _splice(reader, writer, up_reader, up_writer, counts):
        async def copy(source, sink, name):
            while True:
                data = await asyncio.wait_for(source.read(65_536), IDLE_SECONDS)
                if not data:
                    break
                counts[name] += len(data)
                sink.write(data)
                await sink.drain()
            if sink.can_write_eof():
                sink.write_eof()

        both = [asyncio.ensure_future(copy(reader, up_writer, "sent")),
                asyncio.ensure_future(copy(up_reader, writer, "received"))]
        try:
            pending = set(both)
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                if any(not part.cancelled() and part.exception() is not None for part in done):
                    break  # one side failed or went idle: the tunnel ends
        finally:
            for part in both:
                part.cancel()
            await asyncio.gather(*both, return_exceptions=True)

    @classmethod
    async def _finish(cls, reader, writer):
        """End a refused request gracefully: stop writing, then read and drop what the client still
        sends (at most a little, briefly), so closing does not reset the connection before the
        client has read the answer."""
        try:
            if writer.can_write_eof():
                writer.write_eof()
            async with asyncio.timeout(1):
                for _ in range(16):
                    if not await reader.read(65_536):
                        break
        except (TimeoutError, ConnectionError, OSError, ValueError, asyncio.LimitOverrunError):
            pass
        await cls._close(writer)

    @staticmethod
    async def _close(*writers):
        for writer in writers:
            try:
                writer.close()
                await writer.wait_closed()
            except (ConnectionError, OSError):
                pass
