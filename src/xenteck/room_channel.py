"""The solid room's channel: the bench runs programs and moves bounded files on the room over SSH.

The solid room (docs/SOLID_ROOM.md) is a separate Linux machine; the engine, ledger, hold store
and keys stay on the operator's machine, the bench. This module is the only way the bench
reaches the room:

- The system OpenSSH client with the strict option set of ssh_rehearsal.pinned_options: the
  pinned ed25519 host key in the operator's own known-hosts file and no global one, the named
  identity file only, no agent, no password or keyboard or host-based login, no proxy, no
  forwarding, no connection sharing, batch mode (P2). The room's host, port, account,
  known-hosts file and identity file are operator settings (RoomSettings), never the model's.
- On the room it runs one small Python program, HELPER, under /usr/bin/python3 in isolated mode,
  sent on standard input with every call. Its replies are data: the bench parses one JSON line
  and runs nothing the room sends back.
- Before anything else runs, check() asks the room who it is and refuses root, the bench's own
  account, and the bench's own machine unless the settings mark a test room (P4, P6). There is
  no fallback: when the room is not configured, not reachable or refused, nothing runs anywhere.

A command runs as a job under a supervisor on the room. The supervisor starts `bash -c` in its
own process group with a fixed environment in the room's workspace folder, makes itself the
subreaper of everything the job starts, and when the job ends, times out or is stopped it kills
every process of the job: its group, its session and every descendant, including ones that left
the group or the session. Ending the main command ends its background children too, as the
light room's container does. The room enforces the timeout itself, so a bench that goes away
does not leave a job running past it. Output goes to segment files on the room, at most
SPOOL_BYTES of unread output (the first unread segment and the newest ones; the bytes dropped
between them are counted as a gap), and the bench reads it in pieces of at most READ_BYTES into
its own bounded Capture. Files go to and from the room's workspace in one piece of at most
PUT_BYTES, through plain relative names, never following a symbolic link.

What the room says about itself is the room's word: it defends against a misconfigured bench,
not against a room machine whose own account was turned against the channel (see SOLID_ROOM.md,
"Not promised"). The room's host guide keeps the account's shell /bin/sh and its authorized
keys outside its own reach.
"""
import asyncio
import base64
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
from string import Template
import zlib

from .gateway import NO_PROXY, GatewaySettings
from .shell_tool import MAX_COMMAND, MAX_SECONDS, PACKAGES as SEAT_PACKAGES, owner as _process_owner
from .ssh_rehearsal import SSH, pinned_options

PROTOCOL = 1
BASE = ".xenteck-room"
SEGMENT_BYTES = 262_144
SPOOL_BYTES = 8_388_608
READ_BYTES = 1_048_576
PUT_BYTES = 8_388_608
INPUT_BYTES = 65_536
FILES_BYTES = 1_048_576  # one compressed file-tool request (the file modules plus the tool's arguments)
FILES_PLAIN_BYTES = 4_194_304  # the same request, uncompressed
FILES_REPLY_BYTES = 1_048_576
FILES_REPLY_MAX = 12_582_912  # the largest bound a caller may ask for (a seat branch's bundle, base64)
# The seat's browser on the room (solid_browser.py): one long call per browser start.
BROWSER_SECONDS = 600  # the most a browser may live on the room; the room ends it then by itself
BROWSER_REQUEST_BYTES = 16_384  # its request: the browser's path, switches and startup-failure markers
FRAME_BYTES = 65_536  # one frame of the browser's own output relayed to the bench
CONTROL_BYTES = 4_096  # the room's ready and end frames
PENDING_BYTES = 67_108_864  # bytes either side may leave unread before the room stops the browser
END_SECONDS = 10  # after the bench closes its side, how long it waits for the room's end frame
# The seat's MCP peers on the room (solid_mcp.py): one long call per peer call, the same frames.
PEER_SECONDS = 90  # the most a peer may live on the room; the room ends it then by itself
PEER_REQUEST_BYTES = 65_536  # its request: the peer's command, arguments and working folder
# The operator's room commands (room_admin.py): what "room fetch" brings back, compressed.
FETCH_BYTES = 8_388_608
ROOM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
MAX_WAIT = 30
CALL_SECONDS = 60
RUN_SLACK = 60
_ERR_BYTES = 16_384
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
_USER = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_FILE = re.compile(r"/[A-Za-z0-9_./@+-]+")
_JOB = re.compile(r"[0-9a-f]{24}")
_PEER_PATH = re.compile(r"/[A-Za-z0-9_./@+-]{0,4095}")  # a peer's command or working folder ("/" too)
_KEYS = frozenset({"host", "port", "user", "known_hosts", "identity", "test_room", "workspace", "network",
                   "gateway"})
# The proxy URL a job is started with when the room has a gateway (gateway.Gateway.proxy).
_PROXY = re.compile(r"http://task:[0-9a-f]{64}@(?:[0-9.]{7,15}|\[[0-9a-f:.]{2,45}\]):[0-9]{1,5}")
PROXY_BYTES = 160
NETWORKS = ("open", "closed")

# Started on the room as `python3 -I -S -c BOOT N op args...`; the first N bytes of standard input
# are HELPER, anything after them is the operation's own input.
BOOT = "import sys;exec(compile(sys.stdin.buffer.read(int(sys.argv[1])),'room-helper','exec'))"


class RoomError(RuntimeError):
    """The room could not do what was asked; the reason is the room helper's own sentence."""


class RoomUnavailable(RoomError):
    """The room could not be reached or did not answer as the room helper does."""


class RoomRefused(RoomUnavailable):
    """The bench refused the room, or the room refused the bench: nothing ran on it."""


class RoomUnconfirmed(RoomUnavailable):
    """The room did not confirm that every process of a job is gone, so it may still be running.

    Like ShellUnconfirmed, the engine reads outcome_unknown."""

    outcome_unknown = True


def room_path(path):
    """A path on the room: plain names joined by '/', relative to the room's workspace."""
    if not isinstance(path, str) or not path or "\0" in path or len(path.encode("utf-8")) > 4_096:
        raise ValueError("give a relative path of plain names inside the workspace")
    parts = path.split("/")
    if path.startswith("/") or any(p in ("", ".", "..") or len(p.encode("utf-8")) > 255 for p in parts):
        raise ValueError("give a relative path of plain names inside the workspace")
    return path


def _operator_file(path, what, private):
    path = Path(path) if isinstance(path, (str, Path)) else None
    if path is None or not path.is_absolute() or not _FILE.fullmatch(str(path)):
        raise ValueError(f"the room's {what} must be an absolute path of plain characters")
    try:
        meta = path.lstat()
    except OSError:
        raise ValueError(f"the room's {what} does not exist") from None
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid():
        raise ValueError(f"the room's {what} must be a plain file of the operator's own")
    if meta.st_mode & (0o077 if private else 0o022):
        raise ValueError(f"the room's {what} must not be {'readable' if private else 'writable'} by others")
    return path


def _loopback(host):
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


@dataclass(frozen=True)
class RoomSettings:
    """Where the room is and how the bench proves who it is. The operator's, kept outside any workspace."""

    host: str
    port: int
    user: str
    known_hosts: Path
    identity: Path
    test_room: bool = False
    workspace: str = "workspace"
    # "closed": the operator states that the room account has no outbound network (beyond its
    # own loopback), and check() probes it before the room is used. "open" makes no such claim.
    network: str = "open"
    # The bench's allow-list gateway (gateway.py): the only way the room's programs reach the
    # network. Needs a closed network, or the room's programs could go around it.
    gateway: GatewaySettings = None

    def __post_init__(self):
        host = self.host
        try:
            literal = isinstance(host, str) and bool(ipaddress.ip_address(host))
        except ValueError:
            literal = False
        if not isinstance(host, str) or not (literal or _HOST.fullmatch(host)) or len(host) > 253:
            raise ValueError("the room's host must be a host name or an IP address")
        if type(self.port) is not int or not 1 <= self.port <= 65_535:
            raise ValueError("the room's port must be 1 to 65535")
        if not isinstance(self.user, str) or not _USER.fullmatch(self.user) or self.user == "root":
            raise ValueError("the room's account must be an ordinary account name, not root")
        if type(self.test_room) is not bool:
            raise ValueError("test_room must be true or false")
        if self.network not in NETWORKS:
            raise ValueError("the room's network is 'open' or 'closed'")
        if _loopback(host) and not self.test_room:
            raise ValueError("a room on this machine's loopback is only for tests; mark it a test room")
        if self.gateway is not None:
            if not isinstance(self.gateway, GatewaySettings):
                raise ValueError("configure the room's gateway with GatewaySettings")
            if self.network != "closed":
                raise ValueError("a gateway needs a room whose network is closed; otherwise the room's programs "
                                 "could go around it")
            if self.gateway.loopback and not self.test_room:
                raise ValueError("a gateway on the bench's loopback is reachable only from a test room")
        room_path(self.workspace)
        if self.workspace.split("/")[0] == BASE:
            raise ValueError("the room's workspace cannot be the channel's own state folder")
        object.__setattr__(self, "known_hosts", _operator_file(self.known_hosts, "known-hosts file", False))
        object.__setattr__(self, "identity", _operator_file(self.identity, "identity file", True))

    @classmethod
    def load(cls, path):
        """Read the operator's private settings file (JSON with exactly the fields of this class)."""
        path = _operator_file(path, "settings file", True)
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ValueError("the room's settings file is not readable JSON") from None
        if not isinstance(body, dict) or not set(body) <= _KEYS or not {"host", "user", "known_hosts",
                                                                       "identity"} <= set(body):
            raise ValueError("the room's settings file has fields other than " + ", ".join(sorted(_KEYS)))
        return cls(host=body["host"], port=body.get("port", 22), user=body["user"],
                   known_hosts=Path(body["known_hosts"]), identity=Path(body["identity"]),
                   test_room=body.get("test_room", False), workspace=body.get("workspace", "workspace"),
                   network=body.get("network", "open"),
                   gateway=GatewaySettings.from_json(body["gateway"]) if "gateway" in body else None)


def ssh_argv(settings, command):
    """The exact OpenSSH client command line for one call to the room."""
    options = pinned_options(settings.known_hosts) | {
        "ClearAllForwardings": "yes", "PermitLocalCommand": "no", "RequestTTY": "no",
        "ServerAliveInterval": "10", "ServerAliveCountMax": "3", "LogLevel": "ERROR",
    }
    args = [str(SSH), "-F", "/dev/null", "-T", "-e", "none", "-p", str(settings.port), "-i", str(settings.identity)]
    for name, value in options.items():
        args += ["-o", f"{name}={value}"]
    return args + ["-l", settings.user, "--", settings.host, command]


def remote_command(op, *args):
    """The command line the room's login shell runs: the helper under its system Python, isolated."""
    words = ["/usr/bin/python3", "-I", "-S", "-c", BOOT, str(len(HELPER_BYTES)), op, *map(str, args)]
    return "exec " + " ".join(shlex.quote(word) for word in words)


def decode(text):
    return base64.b64decode(text, validate=True)


def new_job_id():
    return secrets.token_hex(12)


def _boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return None


def _ssh_failure(err):
    text = err.decode("utf-8", errors="replace")
    if "host key is known" in text:
        return RoomRefused("the room's host has no pinned key")
    if "Host key verification failed" in text or "IDENTIFICATION HAS CHANGED" in text:
        return RoomRefused("the room's host key is not the pinned key")
    if "Permission denied" in text:
        return RoomRefused("the room refused the bench's key")
    first = next((line.strip() for line in text.splitlines() if line.strip()), "no message")
    return RoomUnavailable("the room could not be reached: " + first[:200])


async def _read_bounded(stream, limit):
    data = bytearray()
    while chunk := await stream.read(65_536):
        data += chunk
        if len(data) > limit:
            raise RoomUnavailable("the room answered with more than the channel reads")
    return bytes(data)


async def _write_all(stream, data):
    try:
        stream.write(data)
        await stream.drain()
        stream.close()
    except (BrokenPipeError, ConnectionResetError):
        pass


class RoomChannel:
    """One room, reached with one set of settings. Every call is its own SSH connection."""

    def __init__(self, settings):
        if not isinstance(settings, RoomSettings):
            raise ValueError("configure the room with RoomSettings")
        self.settings = settings
        self._facts = None
        self.owner = f"{_boot_id()}:{_process_owner()}"

    async def _call(self, op, *args, payload=b"", reply_bytes=65_536, seconds=CALL_SECONDS):
        if not SSH.is_file():
            raise RoomUnavailable("the bench has no system OpenSSH client at " + str(SSH))
        argv = ssh_argv(self.settings, remote_command(op, *args))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError:
            raise RoomUnavailable("could not start the system OpenSSH client") from None
        try:
            async with asyncio.timeout(seconds):
                _, out, err = await asyncio.gather(_write_all(proc.stdin, HELPER_BYTES + payload),
                                                   _read_bounded(proc.stdout, reply_bytes),
                                                   _read_bounded(proc.stderr, _ERR_BYTES))
                code = await proc.wait()
        except TimeoutError:
            raise RoomUnavailable("the room did not answer in time") from None
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        if code == 255:
            raise _ssh_failure(err)
        try:
            reply = json.loads(out.splitlines()[-1])
        except (IndexError, ValueError):
            raise RoomUnavailable(f"the room did not answer as the room helper does (exit {code})") from None
        if not isinstance(reply, dict):
            raise RoomUnavailable("the room did not answer as the room helper does")
        if code == 3 and isinstance(reply.get("error"), str):
            raise RoomError(reply["error"][:500])
        if code != 0:
            raise RoomUnavailable(f"the room helper ended with exit {code}")
        return reply

    async def hello(self):
        """The room's own account and machine, as the room reports them. Runs nothing else."""
        return await self._call("hello")

    async def check(self):
        """Refuse a room that is root, the bench's own account, or the bench's own machine when not
        marked a test room. Only a room that passes is remembered; a refusal is asked again next time."""
        if self._facts is not None:
            return self._facts
        facts = await self.hello()
        if facts.get("protocol") != PROTOCOL or type(facts.get("uid")) is not int:
            raise RoomUnavailable("the room answered with another protocol")
        if facts["uid"] == 0:
            raise RoomRefused("the room account is root; the room must be an ordinary account")
        local = _boot_id()
        same = local is not None and facts.get("boot_id") == local
        if same and facts["uid"] == os.getuid():
            raise RoomRefused("the room account is the bench's own account")
        if same and not self.settings.test_room:
            raise RoomRefused("the room is the bench's own machine; only a room marked as a test room may be")
        if self.settings.network == "closed":
            probe = await self._call("netprobe")
            if probe.get("closed") is not True:
                raise RoomRefused("the room's settings say its network is closed, but the room's probe was not "
                                  "blocked: " + ", ".join(map(str, probe.get("results", [])))[:200])
        self._facts = facts | {"same_machine": same, "network": self.settings.network}
        return self._facts

    async def start(self, command, seconds, *, interactive=False, job=None, proxy=None, packages=False):
        """Start one Bash command as a job on the room and return its id once it runs. A caller
        that must know the id before the call is sent (to stop it if the call is cut short)
        passes its own from new_job_id(). proxy is the job's gateway URL (gateway.Gateway.proxy),
        sent on standard input, never on a command line; the job gets it as https_proxy and
        http_proxy, with the room's own loopback left out. packages: the job finds the Python
        packages deps.install put in the workspace (PYTHONPATH=<workspace>/PACKAGES), as the light
        room's container does when the operator offers deps.install."""
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("give one non-empty Bash command without NUL characters")
        data = command.encode("utf-8")
        if len(data) > MAX_COMMAND:
            raise ValueError("shell command is too long")
        if type(seconds) is not int or not 1 <= seconds <= MAX_SECONDS:
            raise ValueError(f"seconds must be 1 to {MAX_SECONDS}")
        if job is None:
            job = new_job_id()
        elif not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("a job id comes from new_job_id()")
        extra = b""
        if proxy is not None:
            if not isinstance(proxy, str) or not _PROXY.fullmatch(proxy) or len(proxy) > PROXY_BYTES:
                raise ValueError("a job's proxy comes from the room's gateway")
            extra = proxy.encode("ascii")
        if type(packages) is not bool:
            raise ValueError("packages is true or false")
        await self.check()
        await self._call("start", job, seconds, self.settings.workspace, self.owner, int(bool(interactive)),
                         len(data), len(extra), *(["1"] if packages else []), payload=data + extra)
        return job

    async def output(self, job, offset, *, wait=0, limit=READ_BYTES):
        """What the job printed from offset on (at most limit bytes), waiting up to wait seconds for
        some. done is true only when the job has ended and everything it printed was read."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("no such job")
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= READ_BYTES:
            raise ValueError("invalid output request")
        if not isinstance(wait, (int, float)) or not 0 <= wait <= MAX_WAIT:
            raise ValueError(f"wait must be 0 to {MAX_WAIT} seconds")
        reply = await self._call("output", job, offset, int(wait * 1000), limit,
                                 reply_bytes=limit * 4 // 3 + 4_096, seconds=MAX_WAIT + CALL_SECONDS)
        data = decode(reply["data"])
        if len(data) > limit or type(reply.get("offset")) is not int or reply["offset"] != offset + reply["gap"] + len(data):
            raise RoomUnavailable("the room's output reply does not add up")
        return reply | {"data": data}

    async def input(self, job, data, close=False):
        """Write bytes to a running job's standard input; close ends its input afterwards."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("no such job")
        if not isinstance(data, bytes) or len(data) > INPUT_BYTES or type(close) is not bool:
            raise ValueError(f"give at most {INPUT_BYTES} bytes")
        return await self._call("input", job, len(data), int(close), payload=data)

    async def stop(self, job):
        """Stop the job and every process of it; remaining counts the ones still alive after."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("no such job")
        return await self._call("stop", job)

    async def forget(self, job):
        """Remove an ended job's folder from the room."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("no such job")
        return await self._call("forget", job)

    async def stop_confirmed(self, job):
        """Stop the job and remove its folder; raise RoomUnconfirmed unless the room confirms that
        no process of it is left. A job the room never started ("no such job") is confirmed."""
        try:
            reply = await self.stop(job)
        except RoomError as exc:
            if str(exc) == "no such job" and not isinstance(exc, RoomUnavailable):
                return
            raise RoomUnconfirmed("could not confirm that the job stopped on the room") from None
        if reply.get("remaining") != 0:
            raise RoomUnconfirmed("the room reported processes of the job still alive after stopping it")
        try:
            await self.forget(job)
        except RoomError:
            pass

    async def run(self, command, seconds, captures, stdin=None):
        """Run one command on the room to the end (or its timeout), feeding its output to every
        capture as it arrives. Returns (exit code or None, timed out). Cancelled, or failed on the
        way, it stops the job and raises RoomUnconfirmed if the room does not confirm it stopped."""
        if stdin is not None and (not isinstance(stdin, bytes) or len(stdin) > INPUT_BYTES):
            raise ValueError(f"give at most {INPUT_BYTES} bytes of input")
        job = await self.start(command, seconds, interactive=stdin is not None)
        if stdin is not None:
            try:
                await self.input(job, stdin, close=True)
            except BaseException:
                cleanup = asyncio.ensure_future(self.stop_confirmed(job))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                raise
        return await self.follow(job, seconds, captures)

    async def follow(self, job, seconds, captures):
        """Feed a started job's output to every capture until it ends; returns (exit code or None,
        timed out) and removes its folder. Cancelled, or failed on the way, it stops the job and
        raises RoomUnconfirmed if the room does not confirm it stopped."""
        loop = asyncio.get_running_loop()
        try:
            offset, deadline = 0, loop.time() + seconds + RUN_SLACK
            while True:
                if loop.time() > deadline:
                    raise RoomUnavailable("the room did not end the command at its timeout")
                reply = await self.output(job, offset, wait=2)
                for capture in captures:
                    if reply["gap"]:
                        capture.skip(reply["gap"])
                    if reply["data"]:
                        capture.feed(reply["data"])
                offset = reply["offset"]
                if reply["done"]:
                    status = reply["status"]
                    break
        except BaseException:
            cleanup = asyncio.ensure_future(self.stop_confirmed(job))
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
            raise
        try:
            await self.forget(job)
        except RoomError:
            pass
        if status.get("remaining"):
            raise RoomUnconfirmed("the room reported processes of the command still alive after it ended")
        return status["exit_code"], status["timed_out"]

    async def put(self, path, data, mode=0o644):
        """Write one file in the room's workspace (parents created), replacing a plain file there."""
        room_path(path)
        if not isinstance(data, bytes) or len(data) > PUT_BYTES:
            raise ValueError(f"give at most {PUT_BYTES} bytes")
        if type(mode) is not int or mode & ~0o755:
            raise ValueError("a file's mode is at most 0o755")
        await self.check()
        return await self._call("put", self.settings.workspace, path, len(data), mode, payload=data)

    async def get(self, path, limit=PUT_BYTES):
        """Read one plain file from the room's workspace; refused when it is larger than limit."""
        room_path(path)
        if type(limit) is not int or not 1 <= limit <= PUT_BYTES:
            raise ValueError(f"limit must be 1 to {PUT_BYTES} bytes")
        await self.check()
        reply = await self._call("get", self.settings.workspace, path, limit, reply_bytes=limit * 4 // 3 + 4_096)
        data = decode(reply["data"])
        if len(data) != reply.get("size") or len(data) > limit:
            raise RoomUnavailable("the room's file reply does not add up")
        return data

    async def files(self, tool, args, modules, readonly=(), *, seconds=CALL_SECONDS, git=None,
                    reply_bytes=FILES_REPLY_BYTES):
        """Run one of the seat's file tools in the room's workspace with the bench's own file code
        (modules: name -> source of standard-library-only modules, among them "workspace").

        git: the room's own Git (an absolute path on the room); the modules then also carry the light
        room's Git tools (repository, seat_git), which the helper builds on the same workspace
        (solid_git.py, run plan v7 A6). reply_bytes bounds what the bench reads back.

        Returns the room helper's reply: {"result": ...} when the tool answered, or {"raised":
        class name, "message": ...} when it refused or failed. Either is the room's word, data only."""
        if not isinstance(tool, str) or not isinstance(args, dict) or not isinstance(modules, dict):
            raise ValueError("invalid file tool request")
        if git is not None and not (isinstance(git, str) and _FILE.fullmatch(git) and "/../" not in git + "/"):
            raise ValueError("the room's Git is an absolute path")
        if type(reply_bytes) is not int or not 1 <= reply_bytes <= FILES_REPLY_MAX:
            raise ValueError("invalid reply bound")
        body = json.dumps({"modules": modules, "tool": tool, "args": args, "readonly": sorted(readonly)}
                          | ({"git": git} if git is not None else {}), separators=(",", ":")).encode("utf-8")
        if len(body) > FILES_PLAIN_BYTES:
            raise ValueError("the file request is too large")
        payload = zlib.compress(body, 6)
        if len(payload) > FILES_BYTES:
            raise ValueError("the file request is too large")
        await self.check()
        reply = await self._call("files", self.settings.workspace, len(payload), payload=payload,
                                 reply_bytes=reply_bytes, seconds=seconds)
        if "result" in reply or (isinstance(reply.get("raised"), str) and isinstance(reply.get("message"), str)):
            return reply
        raise RoomUnavailable("the room did not answer as the room helper does")

    async def browser(self, job, binary, flags, markers, errors, seconds):
        """Start the seat's headless browser on the room as the room's account and return the
        BrowserStream that carries its DevTools pipe. binary is the browser's absolute path on the
        room; flags its switches; markers the startup-failure phrases the room may match in the
        browser's private error output (only the index of the first match comes back); errors that
        file's name in its private profile. The room ends the browser after seconds at the latest.

        The browser is a job on the room (job comes from new_job_id()): stop_confirmed(job) stops
        it and every process it started and removes its folder, whatever became of this call."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("a job id comes from new_job_id()")
        if not isinstance(binary, str) or not _FILE.fullmatch(binary) or ".." in binary.split("/"):
            raise ValueError("the room's browser must be an absolute path of plain characters")
        if (not isinstance(flags, (list, tuple)) or len(flags) > 64
                or not all(isinstance(f, str) and f.startswith("--") and "\0" not in f and len(f) < 512
                           for f in flags)):
            raise ValueError("invalid browser switches")
        if not isinstance(markers, (list, tuple)) or not all(isinstance(m, str) and m for m in markers):
            raise ValueError("invalid startup-failure markers")
        if not isinstance(errors, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", errors) or errors in (".", ".."):
            raise ValueError("invalid error file name")
        if type(seconds) is not int or not 1 <= seconds <= BROWSER_SECONDS:
            raise ValueError(f"seconds must be 1 to {BROWSER_SECONDS}")
        body = json.dumps({"binary": binary, "flags": list(flags), "markers": list(markers), "errors": errors},
                          separators=(",", ":")).encode("utf-8")
        if len(body) > BROWSER_REQUEST_BYTES:
            raise ValueError("the browser request is too large")
        await self.check()
        if not SSH.is_file():
            raise RoomUnavailable("the bench has no system OpenSSH client at " + str(SSH))
        argv = ssh_argv(self.settings, remote_command("browser", job, seconds, self.owner, len(body)))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError:
            raise RoomUnavailable("could not start the system OpenSSH client") from None
        stream = BrowserStream(proc, job)
        try:
            # Nothing else is sent until the room says the browser runs (see the helper's op_browser).
            proc.stdin.write(HELPER_BYTES + body)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the room's answer, or its absence, says why
        except BaseException:
            stream.kill()
            raise
        return stream

    async def peer(self, job, command, args, cwd, seconds):
        """Start one of the seat's MCP peers on the room as the room's account and return the
        PeerStream that carries its standard input and output. command is the peer's absolute path
        on the room, args its arguments, cwd its working folder there. The room refuses a peer
        whose command, working folder or argument paths the room's account could change (the
        helper's op_peer), and ends it after seconds at the latest.

        The peer is a job on the room (job comes from new_job_id()): stop_confirmed(job) stops it
        and every process it started and removes its folder, whatever became of this call."""
        if not isinstance(job, str) or not _JOB.fullmatch(job):
            raise ValueError("a job id comes from new_job_id()")
        for path in (command, cwd):
            if not isinstance(path, str) or not _PEER_PATH.fullmatch(path) or ".." in path.split("/"):
                raise ValueError("a peer's command and working folder are absolute paths of plain characters "
                                 "on the room")
        if (not isinstance(args, (list, tuple)) or len(args) > 32
                or not all(isinstance(a, str) and "\0" not in a and len(a.encode("utf-8")) <= 1024 for a in args)):
            raise ValueError("a peer's arguments are at most 32 strings of at most 1024 bytes")
        if type(seconds) is not int or not 1 <= seconds <= PEER_SECONDS:
            raise ValueError(f"seconds must be 1 to {PEER_SECONDS}")
        body = json.dumps({"command": command, "args": list(args), "cwd": cwd}, separators=(",", ":")).encode("utf-8")
        if len(body) > PEER_REQUEST_BYTES:
            raise ValueError("the peer request is too large")
        await self.check()
        if not SSH.is_file():
            raise RoomUnavailable("the bench has no system OpenSSH client at " + str(SSH))
        argv = ssh_argv(self.settings, remote_command("peer", job, seconds, self.owner, len(body)))
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"}, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError:
            raise RoomUnavailable("could not start the system OpenSSH client") from None
        stream = PeerStream(proc, job)
        try:
            # Nothing else is sent until the room says the peer runs (see the helper's op_peer).
            proc.stdin.write(HELPER_BYTES + body)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the room's answer, or its absence, says why
        except BaseException:
            stream.kill()
            raise
        return stream

    async def survey(self):
        """What the operator's 'room check' reads from the room: its Python, Git and other tools on
        the room's PATH, its free disk and the state of its workspace folder. Changes nothing."""
        return await self._call("survey", self.settings.workspace)

    async def reset(self):
        """Empty the room's workspace folder (the operator's 'room reset', between tasks). The room
        refuses while a job of any task is still running there. Returns {"removed": entries}."""
        return await self._call("reset", self.settings.workspace)

    async def fetch(self):
        """The room's workspace as data (the operator's 'room fetch'): a gzip tar of its regular
        files and folders, without .git anywhere and without links or special files, at most
        FETCH_BYTES compressed. Returns (archive bytes, files, skipped)."""
        reply = await self._call("fetch", self.settings.workspace, reply_bytes=FILES_REPLY_MAX)
        try:
            data = decode(reply["archive"])
            files, skipped = reply["files"], reply["skipped"]
        except (KeyError, TypeError, ValueError):
            raise RoomUnavailable("the room did not answer as the room helper does") from None
        if len(data) > FETCH_BYTES or type(files) is not int or type(skipped) is not int:
            raise RoomUnavailable("the room did not answer as the room helper does")
        return data, files, skipped


class BrowserStream:
    """One browser on the room, over one SSH connection. The bench writes the browser's DevTools
    commands to `writer` as they are; the room answers in frames (a kind byte, a four-byte length,
    the body): R once the browser runs ({"uid", "pid"}), D for the browser's own output, which is
    fed to `reader`, and E last ({"ended", "marker", "remaining", "timed_out"}, or {"error"} when the
    room refused to start it). Everything the room sends is data: the bench parses it and runs
    nothing it says."""

    def __init__(self, proc, job):
        self.proc, self.job = proc, job
        self.reader = asyncio.StreamReader(limit=16 * 1024 * 1024)
        self.end = None
        self._ready = asyncio.get_running_loop().create_future()
        self._errors = asyncio.ensure_future(_read_bounded(proc.stderr, _ERR_BYTES))
        self.demux = asyncio.ensure_future(self._demux())

    @property
    def writer(self):
        return self.proc.stdin

    async def ready(self):
        """{"uid", "pid"} as the room reports them once the browser runs, or {"error"} when the room
        refused to start it. Raises RoomError (the room helper's refusal) or RoomUnavailable."""
        return await asyncio.shield(self._ready)

    async def _demux(self):
        out, failure = self.proc.stdout, None
        try:
            while True:
                head = await out.readexactly(5)
                if head[:1] == b"{":  # the room helper refused before the browser op began: one JSON line
                    line = head + await out.readline()
                    try:
                        error = json.loads(line).get("error")
                    except (ValueError, AttributeError):
                        error = None
                    failure = RoomError(error[:500]) if isinstance(error, str) else None
                    break
                kind, size = head[:1], int.from_bytes(head[1:], "big")
                if kind not in (b"R", b"D", b"E") or size > (FRAME_BYTES if kind == b"D" else CONTROL_BYTES):
                    raise RoomUnavailable("the room did not answer as the room helper does")
                body = await out.readexactly(size)
                if kind == b"D":
                    if not self._ready.done():
                        raise RoomUnavailable("the room did not answer as the room helper does")
                    self.reader.feed_data(body)
                    continue
                try:
                    message = json.loads(body)
                except ValueError:
                    message = None
                if kind == b"R":
                    if (self._ready.done() or not isinstance(message, dict) or type(message.get("uid")) is not int
                            or type(message.get("pid")) is not int):
                        raise RoomUnavailable("the room did not answer as the room helper does")
                    self._ready.set_result({"uid": message["uid"], "pid": message["pid"]})
                    continue
                if not isinstance(message, dict):
                    raise RoomUnavailable("the room did not answer as the room helper does")
                self.end = message
                if not self._ready.done():
                    self._ready.set_result({"error": str(message.get("error", "the room did not start the browser"))
                                            [:300]})
                break
        except asyncio.IncompleteReadError:
            pass
        except RoomUnavailable as exc:
            failure = exc
        finally:
            self.reader.feed_eof()
        if not self._ready.done():
            if failure is None:
                try:
                    code = await asyncio.wait_for(self.proc.wait(), 5)
                    err = await asyncio.wait_for(self._errors, 5)
                except TimeoutError:
                    code, err = None, b""
                failure = _ssh_failure(err) if code == 255 else RoomUnavailable(
                    "the room did not answer as the room helper does" + ("" if code is None else f" (exit {code})"))
            self._ready.set_exception(failure)
            self._ready.exception()  # retrieved here; ready() raises it again for its caller

    def close(self):
        """End the bench's side: the room then stops the browser and every process it started."""
        if not self.proc.stdin.is_closing():
            self.proc.stdin.close()

    def kill(self):
        """Stop the SSH client of this call (the room ends the browser when its input closes)."""
        if self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass

    async def finish(self, seconds=END_SECONDS):
        """Close the bench's side and wait up to seconds for the room's end frame; the SSH client
        is stopped afterwards either way. Returns the end frame, or None when none came."""
        self.close()
        try:
            await asyncio.wait_for(asyncio.shield(self.demux), seconds)
        except (TimeoutError, Exception):
            pass
        self.kill()
        try:
            await asyncio.wait_for(self.proc.wait(), 5)
        except TimeoutError:
            pass
        if not self._errors.done():
            self._errors.cancel()
        await asyncio.gather(self._errors, return_exceptions=True)
        return self.end


class PeerStream(BrowserStream):
    """One MCP peer on the room, over one SSH connection, with the browser's frames: the bench
    writes the peer's standard input to `writer` as it is; the room sends R once the peer runs
    ({"uid", "pid"}), D for what the peer writes to its standard output, fed to `reader`, and E
    last ({"ended", "remaining", "timed_out"}, or {"error"} when the room refused to start it).
    Everything the room sends is data: the bench parses it and runs nothing it says."""


_HELPER = Template(r'''
import base64, ctypes, errno, fcntl, json, os, re, select, shutil, signal, stat, struct, sys, tempfile, time

PROTOCOL = $PROTOCOL
BASE = "$BASE"
SEGMENT = $SEGMENT
SPOOL = $SPOOL
READ = $READ
PUT = $PUT
INPUT = $INPUT
FILES = $FILES
FILES_PLAIN = $FILES_PLAIN
BROWSER_SECONDS = $BROWSER_SECONDS
BROWSER_REQUEST = $BROWSER_REQUEST
FRAME = $FRAME
PENDING = $PENDING
PEER_SECONDS = $PEER_SECONDS
FETCH = $FETCH
PEER_REQUEST = $PEER_REQUEST
MAX_SECONDS = $MAX_SECONDS
PATH = "$PATH"
PACKAGES = "$PACKAGES"
JOB = re.compile(r"[0-9a-f]{24}")
OWNER = re.compile(r"[A-Za-z0-9:._-]{1,160}")
PROXY = re.compile($PROXY_RE)
PROXY_BYTES = $PROXY_BYTES
NO_PROXY = $NO_PROXY
CLOSE = 0xFFFFFFFF


def reply(body, code=0):
    sys.stdout.write(json.dumps(body, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    os._exit(code)


def fail(message):
    reply({"error": message}, 3)


def number(text, low, high):
    if not re.fullmatch(r"[0-9]{1,12}", text) or not low <= int(text) <= high:
        fail("invalid room request")
    return int(text)


def home():
    return os.environ.get("HOME") or "/"


def plain_dir(path):
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    meta = os.lstat(path)
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid():
        fail("the room's state folder is not a plain folder of this account")
    return path


def base():
    root = plain_dir(os.path.join(home(), BASE))
    plain_dir(os.path.join(root, "jobs"))
    return root


def count_call():
    fd = os.open(os.path.join(base(), "calls"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    raw = os.read(fd, 32)
    calls = (int(raw) if raw.isdigit() else 0) + 1
    os.lseek(fd, 0, 0)
    os.ftruncate(fd, 0)
    os.write(fd, str(calls).encode())
    os.close(fd)
    return calls


def jobdir(job, create=False):
    if not JOB.fullmatch(job):
        fail("no such job")
    path = os.path.join(base(), "jobs", job)
    if create:
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            fail("that job id is already used")
    elif not os.path.isdir(path) or os.path.islink(path):
        fail("no such job")
    return path


def plain_parts(rel):
    parts = rel.split("/")
    if (not rel or "\0" in rel or rel.startswith("/") or len(rel.encode()) > 4096
            or any(p in ("", ".", "..") or len(p.encode()) > 255 for p in parts)):
        fail("give a relative path of plain names inside the workspace")
    return parts


def open_dir(rel, create):
    fd = os.open(home(), os.O_RDONLY | os.O_DIRECTORY)
    for part in plain_parts(rel):
        if create:
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
        try:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except OSError:
            os.close(fd)
            fail("the path leaves the workspace or does not exist")
        os.close(fd)
        fd = inner
    return fd


def walk(workspace, rel, create):
    parts = plain_parts(rel)
    fd = open_dir(workspace, True)
    for part in parts[:-1]:
        if create:
            try:
                os.mkdir(part, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
        try:
            inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except OSError:
            os.close(fd)
            fail("the path leaves the workspace or does not exist")
        os.close(fd)
        fd = inner
    return fd, parts[-1]


def read_exact(size):
    data = sys.stdin.buffer.read(size)
    if len(data) != size:
        fail("the room request was cut short")
    return data


def write_file(path, data):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)
    os.rename(tmp, path)


def read_small(path):
    try:
        with open(path, "rb") as stream:
            return stream.read(4096)
    except OSError:
        return None


def status_of(d):
    raw = read_small(os.path.join(d, "status.json"))
    return json.loads(raw) if raw else None


def table():
    rows = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/" + name + "/stat", "rb") as stream:
                raw = stream.read()
            tail = raw[raw.rindex(b")") + 2:].split()
            rows[int(name)] = (tail[0], int(tail[1]), int(tail[2]), int(tail[3]), tail[19])
        except (OSError, ValueError, IndexError):
            continue
    return rows


def started(pid):
    try:
        with open("/proc/%d/stat" % pid, "rb") as stream:
            raw = stream.read()
        tail = raw[raw.rindex(b")") + 2:].split()
        return None if tail[0] == b"Z" else tail[19].decode()
    except (OSError, ValueError, IndexError, TypeError):
        return None


def descends(rows, pid, root):
    for _ in range(4096):
        row = rows.get(pid)
        if row is None or row[1] <= 1:
            return False
        pid = row[1]
        if pid == root:
            return True
    return False


def members(rows, root, pgid, sid):
    me, found = os.getpid(), set()
    for pid, (state, ppid, group, session, _) in rows.items():
        if pid == me or pid == root or state == b"Z":
            continue
        if group == pgid or (sid and session == sid) or (root and descends(rows, pid, root)):
            found.add(pid)
    return found


def reap(child=None):
    status = None
    while True:
        try:
            pid, value = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            break
        if pid == child:
            status = value
    return status


def kill_all(root, pgid, sid, with_root=False, child=None):
    """Kill every live process of the job until none is left; returns (remaining, child status)."""
    status = None
    for _ in range(200):
        rows = table()
        targets = members(rows, root, pgid, sid)
        if with_root and root in rows and rows[root][0] != b"Z":
            targets.add(root)
        if not targets:
            return 0, status
        for pid in targets:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        status = reap(child) or status
        time.sleep(0.02)
    return len(members(table(), root, pgid, sid)), status


class Spool:
    def __init__(self, d):
        self.d, self.total, self.index, self.fd, self.kept = d, 0, -1, None, []

    def name(self, index):
        return os.path.join(self.d, "out.%08d" % index)

    def write(self, data):
        while data:
            index = self.total // SEGMENT
            if index != self.index:
                if self.fd is not None:
                    os.close(self.fd)
                self.fd = os.open(self.name(index), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
                self.index = index
                self.kept.append(index)
                self.trim()
            part, data = data[:SEGMENT - self.total % SEGMENT], data[SEGMENT - self.total % SEGMENT:]
            view = memoryview(part)
            while view:
                view = view[os.write(self.fd, view):]
            self.total += len(part)

    def trim(self):
        raw = read_small(os.path.join(self.d, "acked"))
        head = (int(raw) if raw and raw.isdigit() else 0) // SEGMENT
        for index in [i for i in self.kept if i < head]:
            self.drop(index)
        while len(self.kept) * SEGMENT > SPOOL and len(self.kept) > 2:
            self.drop(self.kept[1])

    def drop(self, index):
        self.kept.remove(index)
        try:
            os.unlink(self.name(index))
        except FileNotFoundError:
            pass

    def close(self):
        if self.fd is not None:
            os.close(self.fd)


def supervise(d, command, seconds, interactive, workdir, ready, proxy=None, packages=None):
    null = os.open("/dev/null", os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    try:
        ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
    except (OSError, AttributeError):
        pass
    wake_r, wake_w = os.pipe()
    for fd in (wake_r, wake_w):
        os.set_blocking(fd, False)
    signal.set_wakeup_fd(wake_w)
    stop = []
    for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number_, lambda *_: stop.append(True))
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    out_r, out_w = os.pipe()
    fifo = in_w = None
    if interactive:
        in_r, in_w = os.pipe()
        os.set_blocking(in_w, False)
        fifo = os.open(os.path.join(d, "stdin"), os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
    else:
        in_r = null
    env = {"HOME": home(), "PATH": PATH, "LANG": "C.UTF-8", "SHELL": "/bin/bash"}
    for name in ("USER", "LOGNAME"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    if proxy:
        for name in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY"):
            env[name] = proxy
        env["no_proxy"] = env["NO_PROXY"] = NO_PROXY
    if packages:
        env["PYTHONPATH"] = packages
    # As in the light room's container: Python's bytecode cache goes to this job's own folder (removed
    # with the job), never the workspace, where a same-size edit in the same second would otherwise
    # run the old cached code.
    env["PYTHONPYCACHEPREFIX"] = os.path.join(d, "pycache")
    child = os.fork()
    if child == 0:
        try:
            os.setpgid(0, 0)
            for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGCHLD, signal.SIGPIPE):
                signal.signal(number_, signal.SIG_DFL)
            signal.set_wakeup_fd(-1)
            os.dup2(in_r, 0)
            os.dup2(out_w, 1)
            os.dup2(out_w, 2)
            os.fchdir(workdir)
            os.closerange(3, 65536)
            os.execve("/bin/bash", ["bash", "-c", command], env)
        finally:
            os._exit(127)
    try:
        os.setpgid(child, child)
    except OSError:
        pass
    os.close(out_w)
    if interactive:
        os.close(in_r)
    sid = os.getsid(0)
    write_file(os.path.join(d, "supervisor"), ("%d %s %d %d" % (os.getpid(), started(os.getpid()), child, sid)).encode())
    os.write(ready, b"ok\n")
    os.close(ready)
    deadline = time.monotonic() + seconds
    spool, pending, frames, close_after, reason, status = Spool(d), b"", b"", False, None, None
    while True:
        rlist = [fd for fd in (out_r, wake_r, fifo) if fd is not None]
        wlist = [in_w] if pending and in_w is not None else []
        try:
            ready_r, ready_w, _ = select.select(rlist, wlist, [], max(0.0, min(0.5, deadline - time.monotonic())))
        except InterruptedError:
            ready_r, ready_w = [], []
        if wake_r in ready_r:
            try:
                os.read(wake_r, 512)
            except BlockingIOError:
                pass
        if out_r is not None and out_r in ready_r:
            data = os.read(out_r, 65536)
            if data:
                spool.write(data)
            else:
                os.close(out_r)
                out_r = None
        if fifo is not None and fifo in ready_r:
            try:
                frames += os.read(fifo, 65536)
            except BlockingIOError:
                pass
            while len(frames) >= 4:
                size = struct.unpack(">I", frames[:4])[0]
                if size == CLOSE:
                    close_after, frames = True, frames[4:]
                    continue
                if len(frames) < 4 + size:
                    break
                pending, frames = pending + frames[4:4 + size], frames[4 + size:]
        if in_w is not None and in_w in ready_w:
            try:
                pending = pending[os.write(in_w, pending):]
            except BlockingIOError:
                pass
            except OSError:
                pending, close_after = b"", True
        if in_w is not None and close_after and not pending:
            os.close(in_w)
            in_w = None
            write_file(os.path.join(d, "stdin.closed"), b"")
        status = reap(child) if status is None else status
        if status is not None:
            break
        if stop:
            reason = "stopped"
            break
        if time.monotonic() >= deadline:
            reason = "timed_out"
            break
    remaining, late = kill_all(os.getpid(), child, sid, child=child)
    status = status if status is not None else late
    end = time.monotonic() + 2
    while out_r is not None and time.monotonic() < end:
        ready_r, _, _ = select.select([out_r], [], [], max(0.0, end - time.monotonic()))
        if not ready_r:
            continue
        data = os.read(out_r, 65536)
        if not data:
            break
        spool.write(data)
    if status is None:
        status = reap(child)
    spool.close()
    code = None
    if reason is None and status is not None:
        code = os.waitstatus_to_exitcode(status)
        code = 128 - code if code < 0 else code
    write_file(os.path.join(d, "status.json"), json.dumps({
        "exit_code": code, "timed_out": reason == "timed_out", "stopped": reason == "stopped",
        "remaining": remaining, "written": spool.total}).encode())
    os._exit(0)


def op_hello():
    def first(path):
        raw = read_small(path)
        return raw.decode().strip() if raw else None
    import pwd
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = None
    reply({"protocol": PROTOCOL, "uid": os.getuid(), "gid": os.getgid(), "user": user, "home": home(),
           "machine_id": first("/etc/machine-id"), "boot_id": first("/proc/sys/kernel/random/boot_id"),
           "python": sys.version.split()[0], "calls": CALLS})


def op_start(job, seconds, workspace, owner, interactive, size, proxy_size="0", packages="0"):
    seconds, interactive, size = number(seconds, 1, MAX_SECONDS), number(interactive, 0, 1), number(size, 1, 1 << 20)
    proxy_size, packages = number(proxy_size, 0, PROXY_BYTES), number(packages, 0, 1)
    if not OWNER.fullmatch(owner):
        fail("invalid room request")
    command = read_exact(size).decode("utf-8")
    proxy = read_exact(proxy_size).decode("ascii") if proxy_size else None
    if proxy is not None and not PROXY.fullmatch(proxy):
        fail("invalid room request")
    workdir = open_dir(workspace, True)
    d = jobdir(job, create=True)
    write_file(os.path.join(d, "owner"), owner.encode())
    if interactive:
        os.mkfifo(os.path.join(d, "stdin"), 0o600)
    ready_r, ready_w = os.pipe()
    first = os.fork()
    if first == 0:
        os.close(ready_r)
        os.setsid()
        if os.fork():
            os._exit(0)
        try:
            supervise(d, command, seconds, bool(interactive), workdir, ready_w, proxy,
                      os.path.join(home(), workspace, PACKAGES) if packages else None)
        finally:
            os._exit(0)
    os.close(ready_w)
    os.waitpid(first, 0)
    answer = b""
    while True:
        chunk = os.read(ready_r, 64)
        if not chunk:
            break
        answer += chunk
    if answer != b"ok\n":
        fail("the room could not start the job")
    reply({"job": job, "running": True})


def segments(d):
    found = []
    for name in os.listdir(d):
        if name.startswith("out.") and name[4:].isdigit():
            found.append(int(name[4:]))
    return sorted(found)


def spooled(d):
    """Bytes the job's output has reached, from its newest segment."""
    found = segments(d)
    if not found:
        return 0
    return found[-1] * SEGMENT + os.path.getsize(os.path.join(d, "out.%08d" % found[-1]))


def read_from(d, offset, limit):
    data, gap = b"", 0
    while len(data) < limit:
        index = offset // SEGMENT
        try:
            fd = os.open(os.path.join(d, "out.%08d" % index), os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            if data:
                break
            later = [i for i in segments(d) if i > index]
            if not later:
                break
            gap += later[0] * SEGMENT - offset
            offset = later[0] * SEGMENT
            continue
        try:
            os.lseek(fd, offset % SEGMENT, 0)
            piece = os.read(fd, min(limit - len(data), SEGMENT - offset % SEGMENT))
        finally:
            os.close(fd)
        if not piece:
            break
        data += piece
        offset += len(piece)
    return data, gap, offset


def op_output(job, offset, wait, limit):
    d = jobdir(job)
    offset, wait, limit = number(offset, 0, 1 << 50), number(wait, 0, 60000), number(limit, 1, READ)
    acked = read_small(os.path.join(d, "acked"))
    if not (acked and acked.isdigit() and int(acked) >= offset):
        write_file(os.path.join(d, "acked"), str(offset).encode())
    end = time.monotonic() + wait / 1000.0
    while True:
        status = status_of(d)
        data, gap, new = read_from(d, offset, limit)
        if data or gap or status is not None or time.monotonic() >= end:
            break
        time.sleep(0.05)
    if status is not None and not data and not gap:
        data, gap, new = read_from(d, offset, limit)
    done = status is not None and new >= status["written"]
    reply({"offset": new, "gap": gap, "data": base64.b64encode(data).decode(), "done": done,
           "status": status if done else None})


def op_input(job, size, close):
    d = jobdir(job)
    size, close = number(size, 0, INPUT), number(close, 0, 1)
    data = read_exact(size)
    if status_of(d) is not None or os.path.exists(os.path.join(d, "stdin.closed")):
        fail("this job is no longer reading input")
    try:
        fd = os.open(os.path.join(d, "stdin"), os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        fail("this job has no input")
    except OSError as exc:
        if exc.errno == errno.ENXIO:
            fail("this job is no longer reading input")
        raise
    frame = (struct.pack(">I", len(data)) + data if data else b"") + (struct.pack(">I", CLOSE) if close else b"")
    view, end = memoryview(frame), time.monotonic() + 10
    try:
        while view:
            try:
                view = view[os.write(fd, view):]
            except BlockingIOError:
                if time.monotonic() > end:
                    fail("this job is not reading its input")
                time.sleep(0.02)
    finally:
        os.close(fd)
    reply({"written": len(data), "closed": bool(close)})


def supervisor_of(d):
    raw = read_small(os.path.join(d, "supervisor"))
    try:
        pid, start, pgid, sid = raw.decode().split()
        return int(pid), start, int(pgid), int(sid)
    except (AttributeError, ValueError):
        fail("the job's record on the room is damaged")


def op_stop(job):
    d = jobdir(job)
    pid, start, pgid, sid = supervisor_of(d)
    alive = started(pid) == start
    if status_of(d) is None:
        if alive:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            end = time.monotonic() + 10
            while status_of(d) is None and time.monotonic() < end:
                time.sleep(0.02)
        if status_of(d) is None:
            alive = started(pid) == start
            remaining, _ = kill_all(pid if alive else None, pgid, sid, with_root=alive)
            write_file(os.path.join(d, "status.json"), json.dumps({
                "exit_code": None, "timed_out": False, "stopped": True, "remaining": remaining,
                "written": spooled(d)}).encode())
    end = time.monotonic() + 5
    while started(pid) == start and time.monotonic() < end:
        time.sleep(0.02)
    rows = table()
    remaining = len(members(rows, pid if started(pid) == start else None, pgid, sid))
    remaining += 1 if started(pid) == start else 0
    reply({"stopped": True, "remaining": remaining, "status": status_of(d)})


def op_forget(job):
    d = jobdir(job)
    pid, start, _, _ = supervisor_of(d)
    if status_of(d) is None or started(pid) == start:
        fail("the job is still running; stop it first")
    profile = read_small(os.path.join(d, "profile"))  # a browser job's private profile (op_browser)
    if profile and re.fullmatch(rb"/tmp/xenteck-browser-[A-Za-z0-9_]{8}", profile):
        try:
            meta = os.lstat(profile)
            if stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.getuid():
                shutil.rmtree(profile)
        except FileNotFoundError:
            pass
    shutil.rmtree(d)
    reply({"forgotten": True})


def op_put(workspace, rel, size, mode):
    size, mode = number(size, 0, PUT), number(mode, 0, 0o755)
    data = read_exact(size)
    fd, name = walk(workspace, rel, True)
    try:
        try:
            meta = os.lstat(name, dir_fd=fd)
        except FileNotFoundError:
            meta = None
        if meta is not None and not stat.S_ISREG(meta.st_mode):
            fail("the path is not a plain file")
        tmp = ".xt-put-%s" % os.urandom(8).hex()
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode & 0o755, dir_fd=fd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(out, view):]
            os.fsync(out)
        finally:
            os.close(out)
        os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        os.close(fd)
    reply({"written": size})


def op_get(workspace, rel, limit):
    limit = number(limit, 1, PUT)
    fd, name = walk(workspace, rel, False)
    try:
        try:
            src = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        except OSError:
            fail("the path is not a plain file in the workspace")
    finally:
        os.close(fd)
    try:
        meta = os.fstat(src)
        if not stat.S_ISREG(meta.st_mode):
            fail("the path is not a plain file in the workspace")
        if meta.st_size > limit:
            fail("the file is larger than %d bytes" % limit)
        data = b""
        while len(data) <= limit:
            piece = os.read(src, limit + 1 - len(data))
            if not piece:
                break
            data += piece
    finally:
        os.close(src)
    if len(data) > limit:
        fail("the file is larger than %d bytes" % limit)
    reply({"data": base64.b64encode(data).decode(), "size": len(data)})


def op_netprobe():
    """Send one UDP datagram to a documentation address nobody routes (TEST-NET-1 and 2001:db8::).
    On an open network the send succeeds (the packet leaves and is lost upstream); when the
    room's firewall drops the account's outbound packets, the kernel refuses it at once (EPERM or
    EACCES). IPv6 may instead be absent or unrouted. Closed means IPv4 refused by the firewall
    and IPv6 refused or unavailable."""
    import socket
    results = []
    for family, address in ((socket.AF_INET, ("192.0.2.1", 9)), (socket.AF_INET6, ("2001:db8::1", 9))):
        try:
            sock = socket.socket(family, socket.SOCK_DGRAM)
        except OSError as exc:
            results.append(errno.errorcode.get(exc.errno, str(exc.errno)))
            continue
        try:
            sock.sendto(b"x", address)
            results.append("sent")
        except OSError as exc:
            results.append(errno.errorcode.get(exc.errno, str(exc.errno)))
        finally:
            sock.close()
    closed = results[0] in ("EPERM", "EACCES") and results[1] in ("EPERM", "EACCES", "ENETUNREACH",
                                                                    "EAFNOSUPPORT", "EADDRNOTAVAIL")
    reply({"closed": closed, "results": results})


def op_files(workspace, size):
    """Run one of the seat's file tools in the room's workspace with the light room's own code.

    The request (zlib-compressed JSON) carries the bench's standard-library file modules, the
    tool's name, its arguments and the workspace's read-only prefixes. They are loaded from
    memory as one package, the light room's Workspace is built on the room's workspace folder,
    and the tool's own handler runs: the same path rules, limits and results as in the light
    room. Nothing is written to the room but what the tool itself writes. A tool that raises
    answers with the exception's class name and message (exit 0); this helper's own refusals
    (fail, exit 3) all come before the tool runs.

    With "git" (the room's own Git, an absolute path) and the light room's Git modules
    (repository, seat_git) in the request, the light room's Git tools are built on the same
    workspace with that Git, plus the solid room's own two steps, git.seed and git.export
    (seat_git.py). A room without that Git says so and runs nothing. With the light room's skill
    modules (local_paths, local_skills, seat_skills), skill.list and skill.load read the project's
    skills in the same workspace."""
    import asyncio, importlib, importlib.abc, importlib.util, zlib
    size = number(size, 1, FILES)
    raw = read_exact(size)
    try:
        inflate = zlib.decompressobj()
        body = inflate.decompress(raw, FILES_PLAIN)
        if not inflate.eof or inflate.unconsumed_tail:
            fail("the file request is too large")
        request = json.loads(body)
        modules, tool, args, readonly = request["modules"], request["tool"], request["args"], request["readonly"]
        git = request.get("git")
    except (ValueError, KeyError, TypeError, AttributeError, zlib.error):
        fail("invalid room request")
    if (not isinstance(modules, dict) or not all(isinstance(k, str) and re.fullmatch(r"[a-z_]{1,40}", k)
                                                  and isinstance(v, str) for k, v in modules.items())
            or not isinstance(tool, str) or not isinstance(args, dict)
            or not all(isinstance(k, str) for k in args) or not isinstance(readonly, list)
            or not all(isinstance(p, str) for p in readonly) or "workspace" not in modules
            or (git is not None and (not isinstance(git, str) or not re.fullmatch(r"/[A-Za-z0-9_.@+-]+(?:/[A-Za-z0-9_.@+-]+)*", git)
                                     or "/../" in git + "/" or not {"repository", "seat_git"} <= set(modules)))):
        fail("invalid room request")
    if git is not None and not (os.path.isfile(git) and os.access(git, os.X_OK)):
        fail("the room has no Git at %s" % git)
    os.close(open_dir(workspace, True))
    root = os.path.join(home(), workspace)
    package = "xenteck_room_files"

    class Bundle(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, name, path=None, target=None):
            leaf = name[len(package) + 1:] if name.startswith(package + ".") else None
            if name == package or leaf in modules:
                return importlib.util.spec_from_loader(name, self, is_package=name == package)
            return None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            if module.__name__ != package:
                leaf = module.__name__[len(package) + 1:]
                exec(compile(modules[leaf], "room-files/" + leaf + ".py", "exec"), module.__dict__)

    sys.meta_path.insert(0, Bundle())
    try:
        tools = importlib.import_module(package + ".workspace")
        finder = importlib.import_module(package + ".seat_find") if "seat_find" in modules else None
    except ImportError as exc:
        fail("the room's python3 %s cannot load the seat's file tools (%s); the solid room needs 3.11 or newer"
             % (sys.version.split()[0], type(exc).__name__))
    space = tools.Workspace(root, readonly_prefixes=tuple(readonly))
    specs = {spec.name: spec.handler for spec in space.specs() + ([finder.spec(space)] if finder else [])}
    if git is not None:
        specs.update(dict.fromkeys(("git.tracked", "git.history", "git.inspect", "git.worktree", "git.commit",
                                    "git.seed", "git.export")))
    if {"local_paths", "local_skills", "seat_skills"} <= set(modules):
        # The project's skills in this workspace, read by the light room's own skill code; the
        # operator's private skills stay on the bench (solid_skills.py).
        skills = importlib.import_module(package + ".seat_skills").SeatSkills(space)
        specs.update({spec.name: spec.handler for spec in skills.specs()})
    if tool not in specs:
        fail("no such file tool")

    async def run():
        handler = specs[tool]
        if handler is None:  # a Git tool: the light room's own, built on this workspace with the room's Git
            repository = importlib.import_module(package + ".repository").Repository(space, git)
            seat = importlib.import_module(package + ".seat_git").SeatGit(space, git)
            handler = ({spec.name: spec.handler for spec in repository.specs() + seat.specs()}
                       | {"git.seed": seat.seed, "git.export": seat.export})[tool]
        return await handler(**args)
    try:
        text = json.dumps({"result": asyncio.run(run())}, separators=(",", ":"))
    except Exception as exc:
        text = json.dumps({"raised": type(exc).__name__, "message": str(exc)[:500]}, separators=(",", ":"))
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    os._exit(0)


def frame(out, kind, body):
    """Append one frame for the bench: a kind byte, a four-byte length, the body."""
    data = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode()
    out += struct.pack(">cI", kind, len(data)) + data


def flush(out, seconds):
    """Write what is left for the bench, for at most seconds; a bench that went away gets nothing."""
    end = time.monotonic() + seconds
    while out and time.monotonic() < end:
        try:
            _, ready, _ = select.select([], [1], [], max(0.0, end - time.monotonic()))
            if ready:
                del out[:os.write(1, out)]
        except (BlockingIOError, InterruptedError):
            pass
        except OSError:
            return


def relay_once(wake_r, commands_w, replies_r, inbound, out, child, status, deadline, stop, bench_open, browser_open):
    """One turn of op_browser's relay. Returns (go on, status, reason, bench_open, browser_open)."""
    rlist = [wake_r]
    if bench_open and len(inbound) < PENDING:
        rlist.append(0)
    if browser_open and len(out) < PENDING:
        rlist.append(replies_r)
    wlist = ([commands_w] if inbound else []) + ([1] if out else [])
    try:
        ready_r, ready_w, _ = select.select(rlist, wlist, [], max(0.0, min(0.5, deadline - time.monotonic())))
    except InterruptedError:
        ready_r, ready_w = [], []
    if wake_r in ready_r:
        try:
            os.read(wake_r, 512)
        except BlockingIOError:
            pass
    if 0 in ready_r:
        data = os.read(0, FRAME)
        if data:
            inbound += data
        else:
            bench_open = False  # the bench closed its side: the browser ends
    if commands_w in ready_w:
        try:
            del inbound[:os.write(commands_w, inbound)]
        except BlockingIOError:
            pass
        except OSError:
            inbound.clear()  # the browser stopped reading: it closed its pipe or ended
    if replies_r in ready_r:
        data = os.read(replies_r, FRAME)
        if data:
            frame(out, b"D", data)
        else:
            browser_open = False
    if 1 in ready_w:
        try:
            del out[:os.write(1, out)]
        except BlockingIOError:
            pass
        except OSError:
            out.clear()
            bench_open = False  # the bench went away
    status = reap(child) if status is None else status
    if not bench_open or not browser_open or status is not None:
        return False, status, None, bench_open, browser_open
    if stop:
        return False, status, "stopped", bench_open, browser_open
    if time.monotonic() >= deadline:
        return False, status, "timed_out", bench_open, browser_open
    return True, status, None, bench_open, browser_open


def op_browser(job, seconds, owner, size):
    """Run the seat's headless browser on the room, as this account, for one browser start.

    The request names the browser's absolute path, its switches and the startup-failure phrases to
    look for in its error output. The browser starts in a session of its own with a new private
    profile inside the job's folder, its DevTools pipe on descriptors 3 (commands in) and 4 (replies
    out), standard input and output on /dev/null and its error output in the profile. This helper
    stays its parent and subreaper: it relays the bench's bytes to descriptor 3 as they come and
    the browser's replies back in D frames. When the bench closes its side, the browser closes its
    pipe or exits, the job is stopped (op_stop), or the time runs out, every process of the browser
    is killed, the profile removed and the end frame sent: whether the browser had ended by itself
    (its wait status), which known startup failure its error output showed (an index, never its
    words), and how many of its processes are still alive. The bench sends nothing after the
    request until the ready frame, so standard input holds nothing beyond it in Python's buffer."""
    seconds, size = number(seconds, 1, BROWSER_SECONDS), number(size, 1, BROWSER_REQUEST)
    if not OWNER.fullmatch(owner):
        fail("invalid room request")
    try:
        request = json.loads(read_exact(size))
        binary, flags, markers, errors = request["binary"], request["flags"], request["markers"], request["errors"]
    except (ValueError, KeyError, TypeError):
        fail("invalid room request")
    if (not isinstance(binary, str) or not re.fullmatch(r"/[A-Za-z0-9_./@+-]{1,4095}", binary)
            or ".." in binary.split("/") or not isinstance(flags, list) or len(flags) > 64
            or not all(isinstance(f, str) and f.startswith("--") and "\0" not in f and len(f) < 512 for f in flags)
            or not isinstance(markers, list) or not all(isinstance(m, str) and m for m in markers)
            or not isinstance(errors, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", errors)
            or errors in (".", "..")):
        fail("invalid room request")
    d = jobdir(job, create=True)
    me = os.getpid()
    # Recorded first, so op_stop can always find and stop this browser and what it starts. Until
    # the browser runs, its group and session are this helper's pid, which no other process has.
    write_file(os.path.join(d, "supervisor"), ("%d %s %d %d" % (me, started(me), me, me)).encode())
    write_file(os.path.join(d, "owner"), owner.encode())
    # Chromium's singleton socket lives in its profile and a socket's path is at most 107 bytes, so
    # the profile is a short private folder in /tmp, as in the light room, recorded in the job's
    # folder: op_forget removes it too if this helper did not get to.
    profile = tempfile.mkdtemp(prefix="xenteck-browser-", dir="/tmp")
    write_file(os.path.join(d, "profile"), profile.encode())
    out = bytearray()

    def ended_early(message, remaining=0):
        shutil.rmtree(profile, ignore_errors=True)
        write_file(os.path.join(d, "status.json"), json.dumps({
            "exit_code": None, "timed_out": False, "stopped": True, "remaining": remaining, "written": 0}).encode())
        frame(out, b"E", {"error": message, "remaining": remaining})
        flush(out, 5)
        os._exit(0)

    if not (os.path.isfile(binary) and os.access(binary, os.X_OK)):
        ended_early("the room has no executable browser at that path")
    try:
        ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
    except (OSError, AttributeError):
        pass
    wake_r, wake_w = os.pipe()
    for fd in (wake_r, wake_w):
        os.set_blocking(fd, False)
    signal.set_wakeup_fd(wake_w)
    stop = []
    for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number_, lambda *_: stop.append(True))
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    commands_r, commands_w = os.pipe()  # bench -> browser, its descriptor 3
    replies_r, replies_w = os.pipe()  # browser -> bench, its descriptor 4
    exec_r, exec_w = os.pipe()  # closed by a successful exec; carries the errno of a failed one
    null = os.open("/dev/null", os.O_RDWR)
    log = os.open(os.path.join(profile, errors), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    env = {"HOME": profile, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": profile}
    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGCHLD, signal.SIGPIPE):
                signal.signal(number_, signal.SIG_DFL)
            signal.set_wakeup_fd(-1)
            # Above every descriptor the dups below write, so none of them meets itself.
            high = [fcntl.fcntl(fd, fcntl.F_DUPFD, 100) for fd in (null, log, commands_r, replies_w)]
            report = fcntl.fcntl(exec_w, fcntl.F_DUPFD_CLOEXEC, 200)
            for target, fd in zip((0, 1, 2, 3, 4), (high[0], high[0], high[1], high[2], high[3])):
                os.dup2(fd, target)
            os.closerange(5, report)
            os.closerange(report + 1, 65536)
            os.chdir(profile)
            os.execve(binary, [binary, *flags, "--user-data-dir=" + profile, "about:blank"], env)
        except BaseException as exc:
            try:
                os.write(report, str(getattr(exc, "errno", 0) or 0).encode())
            except BaseException:
                pass
        finally:
            os._exit(127)
    for fd in (commands_r, replies_w, exec_w, null, log):
        os.close(fd)
    write_file(os.path.join(d, "supervisor"), ("%d %s %d %d" % (me, started(me), child, child)).encode())
    failed = b""
    while True:
        try:
            piece = os.read(exec_r, 64)
        except InterruptedError:
            continue
        if not piece:
            break
        failed += piece
    os.close(exec_r)
    if failed:
        remaining, _ = kill_all(me, child, child, child=child)
        ended_early("the browser could not be started", remaining)
    for fd in (commands_w, 1):
        os.set_blocking(fd, False)
    frame(out, b"R", {"ready": True, "uid": os.getuid(), "pid": child})
    inbound = bytearray()
    deadline = time.monotonic() + seconds
    status = reason = None
    bench_open = browser_open = True
    try:
        relay = True
        while relay:
            relay, status, reason, bench_open, browser_open = relay_once(
                wake_r, commands_w, replies_r, inbound, out, child, status, deadline, stop, bench_open, browser_open)
    except Exception:
        reason = "failed"
    if status is None and not browser_open:  # it closed its pipe: give it a moment to end by itself
        for _ in range(20):
            status = reap(child)
            if status is not None:
                break
            time.sleep(0.05)
    remaining, _ = kill_all(me, child, child, child=child)
    marker = None
    try:
        with open(os.path.join(profile, errors), "rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 65536))
            text = stream.read().decode("utf-8", "replace")
        marker = next((index for index, phrase in enumerate(markers) if phrase in text), None)
    except OSError:
        pass
    shutil.rmtree(profile, ignore_errors=True)
    write_file(os.path.join(d, "status.json"), json.dumps({
        "exit_code": None, "timed_out": reason == "timed_out", "stopped": True, "remaining": remaining,
        "written": 0}).encode())
    frame(out, b"E", {"ended": status, "marker": marker, "remaining": remaining, "timed_out": reason == "timed_out"})
    flush(out, 5)
    os._exit(0)


def changeable(path):
    """Whether this account could change what path names: the file or folder itself, a sibling
    planted next to it (a script's folder is where Python imports from), or any folder on the way
    to it, as written or through its links. A folder on the way that this account may write
    (such as /tmp) counts only when it lacks the sticky bit or this account owns it or the entry
    in it on the way, since the sticky bit lets nobody else rename or remove that entry."""
    me = os.getuid()
    for form in (os.path.abspath(path), os.path.realpath(path)):
        parts = [part for part in form.split("/") if part]
        if os.access(form, os.W_OK):
            return True
        if not os.path.isdir(form) and os.access(os.path.dirname(form) or "/", os.W_OK):
            return True  # a file's folder: a sibling could be planted next to it
        folder = "/"
        for part in parts:
            entry = os.path.join(folder, part)
            try:
                meta, holder = os.lstat(entry), os.lstat(folder)
            except OSError:
                return True
            if os.access(folder, os.W_OK) and (not holder.st_mode & stat.S_ISVTX or me in (meta.st_uid, holder.st_uid)):
                return True
            folder = entry
    return False


def op_peer(job, seconds, owner, size):
    """Run one of the seat's MCP peers on the room, as this account, for one peer call.

    The request names the peer's absolute command, its arguments and its working folder. The
    operator approved them on the bench; the room makes sure the seat cannot have changed them:
    the command, the working folder and every argument that names an existing path must be ones
    this account cannot change (changeable), and the command must be an executable file. The peer
    starts in a session of its own with the minimal environment the MCP SDK gives a local peer
    (HOME, PATH, LANG, SHELL, USER, LOGNAME) and Python's bytecode cache in the job's folder, its
    standard input and output relayed to the bench in frames (as op_browser relays the browser's
    pipe) and its error output on /dev/null. This helper stays its parent and subreaper. When the
    bench closes its side, the peer closes its output or exits, the job is stopped (op_stop), or the
    time runs out, every process of the peer is killed and the end frame sent: whether the peer
    had ended by itself (its wait status) and how many of its processes are still alive. The bench
    sends nothing after the request until the ready frame, so standard input holds nothing beyond
    it in Python's buffer."""
    seconds, size = number(seconds, 1, PEER_SECONDS), number(size, 1, PEER_REQUEST)
    if not OWNER.fullmatch(owner):
        fail("invalid room request")
    try:
        request = json.loads(read_exact(size))
        command, args, cwd = request["command"], request["args"], request["cwd"]
    except (ValueError, KeyError, TypeError):
        fail("invalid room request")
    plain = r"/[A-Za-z0-9_./@+-]{0,4095}"
    if (not isinstance(command, str) or not re.fullmatch(plain, command) or ".." in command.split("/")
            or not isinstance(cwd, str) or not re.fullmatch(plain, cwd) or ".." in cwd.split("/")
            or not isinstance(args, list) or len(args) > 32
            or not all(isinstance(a, str) and "\0" not in a and len(a.encode("utf-8")) <= 1024 for a in args)):
        fail("invalid room request")
    d = jobdir(job, create=True)
    me = os.getpid()
    # Recorded first, so op_stop can always find and stop this peer and what it starts. Until the
    # peer runs, its group and session are this helper's pid, which no other process has.
    write_file(os.path.join(d, "supervisor"), ("%d %s %d %d" % (me, started(me), me, me)).encode())
    write_file(os.path.join(d, "owner"), owner.encode())
    out = bytearray()

    def ended_early(message, remaining=0):
        write_file(os.path.join(d, "status.json"), json.dumps({
            "exit_code": None, "timed_out": False, "stopped": True, "remaining": remaining, "written": 0}).encode())
        frame(out, b"E", {"error": message, "remaining": remaining})
        flush(out, 5)
        os._exit(0)

    if not (os.path.isfile(command) and os.access(command, os.X_OK)):
        ended_early("the room has no executable peer command at that path")
    if not os.path.isdir(cwd):
        ended_early("the peer's working folder is not a folder on the room")
    named = [cwd, command] + [piece for arg in args for piece in (arg, arg.split("=", 1)[-1])
                              if "/" in piece and os.path.exists(piece)]
    if any(changeable(path) for path in named):
        ended_early("the room's account could change the peer's command, working folder or argument paths")
    try:
        ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
    except (OSError, AttributeError):
        pass
    wake_r, wake_w = os.pipe()
    for fd in (wake_r, wake_w):
        os.set_blocking(fd, False)
    signal.set_wakeup_fd(wake_w)
    stop = []
    for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(number_, lambda *_: stop.append(True))
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    commands_r, commands_w = os.pipe()  # bench -> peer, its standard input
    replies_r, replies_w = os.pipe()  # peer -> bench, its standard output
    exec_r, exec_w = os.pipe()  # closed by a successful exec; carries the errno of a failed one
    null = os.open("/dev/null", os.O_RDWR)
    env = {"HOME": home(), "PATH": PATH, "LANG": "C.UTF-8", "SHELL": "/bin/sh",
           "PYTHONPYCACHEPREFIX": os.path.join(d, "pycache")}
    for name in ("USER", "LOGNAME"):
        if os.environ.get(name):
            env[name] = os.environ[name]
    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            for number_ in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGCHLD, signal.SIGPIPE):
                signal.signal(number_, signal.SIG_DFL)
            signal.set_wakeup_fd(-1)
            high = [fcntl.fcntl(fd, fcntl.F_DUPFD, 100) for fd in (commands_r, replies_w, null)]
            report = fcntl.fcntl(exec_w, fcntl.F_DUPFD_CLOEXEC, 200)
            for target, fd in zip((0, 1, 2), high):
                os.dup2(fd, target)
            os.closerange(3, report)
            os.closerange(report + 1, 65536)
            os.chdir(cwd)
            os.execve(command, [command, *args], env)
        except BaseException as exc:
            try:
                os.write(report, str(getattr(exc, "errno", 0) or 0).encode())
            except BaseException:
                pass
        finally:
            os._exit(127)
    for fd in (commands_r, replies_w, exec_w, null):
        os.close(fd)
    write_file(os.path.join(d, "supervisor"), ("%d %s %d %d" % (me, started(me), child, child)).encode())
    failed = b""
    while True:
        try:
            piece = os.read(exec_r, 64)
        except InterruptedError:
            continue
        if not piece:
            break
        failed += piece
    os.close(exec_r)
    if failed:
        remaining, _ = kill_all(me, child, child, child=child)
        ended_early("the peer could not be started", remaining)
    for fd in (commands_w, 1):
        os.set_blocking(fd, False)
    frame(out, b"R", {"ready": True, "uid": os.getuid(), "pid": child})
    inbound = bytearray()
    deadline = time.monotonic() + seconds
    status = reason = None
    bench_open = peer_open = True
    try:
        relay = True
        while relay:
            relay, status, reason, bench_open, peer_open = relay_once(
                wake_r, commands_w, replies_r, inbound, out, child, status, deadline, stop, bench_open, peer_open)
    except Exception:
        reason = "failed"
    if status is None and not peer_open:  # it closed its output: give it a moment to end by itself
        for _ in range(20):
            status = reap(child)
            if status is not None:
                break
            time.sleep(0.05)
    remaining, _ = kill_all(me, child, child, child=child)
    write_file(os.path.join(d, "status.json"), json.dumps({
        "exit_code": None, "timed_out": reason == "timed_out", "stopped": True, "remaining": remaining,
        "written": 0}).encode())
    frame(out, b"E", {"ended": status, "remaining": remaining, "timed_out": reason == "timed_out"})
    flush(out, 5)
    os._exit(0)


def op_survey(workspace):
    """What a room needs for the seat (the operator's 'room check'). Changes nothing."""
    plain_parts(workspace)
    tools = {name: shutil.which(name, path=PATH) is not None for name in ("bash", "git", "node", "pwsh")}
    disk = os.statvfs(home())
    path = os.path.join(home(), workspace)
    try:
        meta = os.lstat(path)
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.getuid():
            state = "not a plain folder of this account"
        else:
            state = "empty" if not os.listdir(path) else "in use"
    except FileNotFoundError:
        state = "absent"
    reply({"python": "%d.%d.%d" % sys.version_info[:3], "python_ok": sys.version_info[:2] >= (3, 11),
           "git": os.access("/usr/bin/git", os.X_OK), "tools": tools, "free": disk.f_bavail * disk.f_frsize,
           "workspace": state})


def running_jobs():
    """Job folders whose supervisor still runs."""
    folder = os.path.join(base(), "jobs")
    found = []
    for name in os.listdir(folder):
        d = os.path.join(folder, name)
        if not JOB.fullmatch(name) or not os.path.isdir(d) or os.path.islink(d):
            continue
        raw = read_small(os.path.join(d, "supervisor"))
        try:
            pid, start = raw.decode().split()[:2]
        except (AttributeError, ValueError):
            continue
        if started(int(pid)) == start:
            found.append(name)
    return found


def op_reset(workspace):
    """Empty the room's workspace folder, refusing while any job runs. Links are removed, never
    followed (shutil.rmtree with the folder's descriptor)."""
    if running_jobs():
        fail("a job is still running on the room; stop it first")
    fd = open_dir(workspace, True)
    removed = 0
    try:
        for name in os.listdir(fd):
            meta = os.lstat(name, dir_fd=fd)
            if stat.S_ISDIR(meta.st_mode):
                shutil.rmtree(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)
            removed += 1
    finally:
        os.close(fd)
    reply({"removed": removed})


def op_fetch(workspace):
    """The workspace as a gzip tar of its regular files and folders (no .git anywhere, no links,
    no special files), for the bench to unpack as data. Refuses past FETCH bytes compressed."""
    import io, tarfile
    os.close(open_dir(workspace, False))
    root = os.path.join(home(), workspace)
    buffer, files, skipped = io.BytesIO(), 0, 0
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for top, folders, names in os.walk(root, followlinks=False):
            kept = []
            for name in sorted(folders):
                if name == ".git" or os.path.islink(os.path.join(top, name)):
                    skipped += 1
                    continue
                kept.append(name)
            folders[:] = kept
            relative = os.path.relpath(top, root)
            if relative != ".":
                tar.add(top, arcname=relative, recursive=False)
            for name in sorted(names):
                path = os.path.join(top, name)
                meta = os.lstat(path)
                if name == ".git" or not stat.S_ISREG(meta.st_mode):
                    skipped += 1
                    continue
                with open(path, "rb") as stream:
                    info = tar.gettarinfo(arcname=os.path.normpath(os.path.join(relative, name)), fileobj=stream)
                    tar.addfile(info, stream)
                files += 1
                if buffer.tell() > FETCH:
                    fail("the workspace is larger than one fetch carries (%d bytes compressed)" % FETCH)
    data = buffer.getvalue()
    if len(data) > FETCH:
        fail("the workspace is larger than one fetch carries (%d bytes compressed)" % FETCH)
    reply({"archive": base64.b64encode(data).decode("ascii"), "files": files, "skipped": skipped})


OPS = {"hello": op_hello, "netprobe": op_netprobe, "start": op_start, "output": op_output, "input": op_input, "stop": op_stop,
       "forget": op_forget, "put": op_put, "get": op_get, "files": op_files, "browser": op_browser, "peer": op_peer,
       "survey": op_survey, "reset": op_reset, "fetch": op_fetch}
try:
    CALLS = count_call()
    operation = OPS.get(sys.argv[2]) if len(sys.argv) > 2 else None
    if operation is None:
        fail("unknown room operation")
    operation(*sys.argv[3:])
except TypeError:
    fail("invalid room request")
except SystemExit:
    raise
except Exception as exc:
    fail("the room helper failed: %s" % type(exc).__name__)
''')

HELPER = _HELPER.substitute(PACKAGES=SEAT_PACKAGES, PROTOCOL=PROTOCOL, BASE=BASE, SEGMENT=SEGMENT_BYTES, SPOOL=SPOOL_BYTES,
                            PROXY_RE=repr(_PROXY.pattern), PROXY_BYTES=PROXY_BYTES, NO_PROXY=repr(NO_PROXY),
                            READ=READ_BYTES, PUT=PUT_BYTES, INPUT=INPUT_BYTES, MAX_SECONDS=MAX_SECONDS,
                            PATH=ROOM_PATH, FILES=FILES_BYTES, FILES_PLAIN=FILES_PLAIN_BYTES,
                            BROWSER_SECONDS=BROWSER_SECONDS, BROWSER_REQUEST=BROWSER_REQUEST_BYTES,
                            FRAME=FRAME_BYTES, PENDING=PENDING_BYTES,
                            PEER_SECONDS=PEER_SECONDS, PEER_REQUEST=PEER_REQUEST_BYTES,
                            FETCH=FETCH_BYTES)
HELPER_BYTES = HELPER.encode("utf-8")
