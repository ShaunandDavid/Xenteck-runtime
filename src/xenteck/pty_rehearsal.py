"""Exercise a fixed Bash PTY protocol; never accept commands or project files."""
import argparse
import asyncio
from contextlib import suppress
import errno
import json
import os
from pathlib import Path
import pty
import re
import shutil
import tempfile
import tty
from uuid import uuid4

from .execution_receipt import socket_identity
from .project_tests import ProjectTests
from .sandbox import SandboxUnavailable

_LIMIT = 4_096
_MEMORY = 128 * 1024 * 1024
_IMAGE = r"(?:docker\.io/library/)?python@sha256:[0-9a-f]{64}"
_ID = re.compile(r"[0-9a-f]{64}")
_LABEL = "org.xenteck.purpose=terminal-pty-fixture"
_ENTRY = ["/bin/bash"]
_ENV = {"BASH_ENV": "/dev/null", "ENV": "/dev/null", "HOME": "/nonexistent",
        "PATH": "/usr/bin:/bin", "TERM": "dumb", "LC_ALL": "C"}
_SCRIPT = r"""
[[ -t 0 && -t 1 && $EUID == 65534 ]] || exit 78
nodes=(/sys/class/net/*)
[[ ${#nodes[@]} == 1 && ${nodes[0]} == /sys/class/net/lo ]] || exit 78
/usr/bin/stty -echo || exit 78
read_field() {
  IFS= read -rs value || { printf 'EOF\n'; exit 20; }
  [[ $value =~ ^[A-Z0-9]{1,12}$ ]] || { printf 'REFUSED\n'; exit 21; }
}
printf 'READY %s\n' "$$"
read_field
saved=$value
printf 'FIRST %s %s\n' "$$" "$saved"
read_field
printf 'DONE %s %s %s\n' "$$" "$saved" "$value"
"""
_CMD = ["--noprofile", "--norc", "-c", _SCRIPT]
_CASES = ("two_turns", "eof", "invalid", "deadline")


def _create(base, name, image):
    if not re.fullmatch(r"xenteck-pty-[0-9a-f]{32}", name) or not re.fullmatch(_IMAGE, image):
        raise ValueError("expected a generated PTY name and pinned preloaded Python image")
    env = [part for key, val in _ENV.items() for part in ("--env", f"{key}={val}")]
    return [*base, "create", "--name", name, "--pull=never", "--label", _LABEL,
            "--interactive", "--tty", "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m", "--memory-swap=128m",
            "--cpus=0.5", "--user=65534:65534", "--log-driver=none", "--no-healthcheck",
            "--ulimit", "cpu=10:11", "--ulimit", "nofile=128:128", "--ulimit", "core=0:0",
            "--workdir=/", "--entrypoint=/bin/bash", *env, image, *_CMD]


def _verified(doc, identity, name, image, *, completed=False):
    try:
        host, config, state = (doc[k] for k in ("HostConfig", "Config", "State"))
        env_list = config["Env"]
        env = dict(value.split("=", 1) for value in env_list)
        # The official Python base contributes metadata, not user- or Docker-client-supplied env.
        allowed = set(_ENV) | {"LANG", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256", "PYTHON_PIP_VERSION",
                              "PYTHON_SETUPTOOLS_VERSION", "PYTHON_GET_PIP_URL", "PYTHON_GET_PIP_SHA256"}
        good = (doc["Id"] == identity and doc["Image"] == image and doc["Name"] == "/" + name
                and env.keys() <= allowed and len(env) == len(env_list) and all(env.get(k) == v for k, v in _ENV.items())
                and (completed or state["Status"] == "created")
                and not doc["Mounts"] and not any(config.get(k) for k in ("Volumes", "ExposedPorts"))
                and config["Tty"] is True and config["OpenStdin"] is True and config["StdinOnce"] is True
                and config["User"] == "65534:65534" and config["WorkingDir"] == "/"
                and config["Entrypoint"] == _ENTRY and config["Cmd"] == _CMD
                and config["Labels"].get("org.xenteck.purpose") == "terminal-pty-fixture"
                and host["NetworkMode"] == "none" and host["IpcMode"] == "none" and host["ReadonlyRootfs"] is True
                and host["Privileged"] is False and host["CapDrop"] == ["ALL"]
                and host["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
                and host["PidsLimit"] == 32 and host["NanoCpus"] == 500_000_000
                and host["Memory"] == host["MemorySwap"] == _MEMORY
                and host["LogConfig"]["Type"] == "none" and host["PidMode"] != "host"
                and not any(host.get(k) for k in ("Binds", "Tmpfs", "Devices", "DeviceRequests", "CapAdd",
                                                      "PortBindings", "Links", "VolumesFrom")))
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise SandboxUnavailable("created PTY container did not satisfy its fixed isolation policy")


async def _ready(fd, writing=False):
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def signal():
        if not future.done():
            future.set_result(None)

    watch, unwatch = (loop.add_writer, loop.remove_writer) if writing else (loop.add_reader, loop.remove_reader)
    watch(fd, signal)
    try:
        await future
    finally:
        unwatch(fd)


class _Terminal:
    def __init__(self, fd):
        self.fd = fd
        self.pending = bytearray()
        self.received = 0

    async def _receive(self):
        await _ready(self.fd)
        try:
            chunk = os.read(self.fd, 1024)
        except BlockingIOError:
            return True
        except OSError as error:
            if error.errno != errno.EIO:  # Linux PTY end-of-stream.
                raise
            chunk = b""
        self.received += len(chunk)
        if self.received > _LIMIT:
            raise SandboxUnavailable("PTY output exceeded its byte budget")
        self.pending.extend(chunk)
        return bool(chunk)

    async def line(self):
        while True:
            index = self.pending.find(b"\n")
            if index >= 0:
                value = bytes(self.pending[:index]).removesuffix(b"\r")
                del self.pending[:index + 1]
                if not value:
                    continue
                if len(value) > 96 or any(not 32 <= b <= 126 for b in value):
                    raise SandboxUnavailable("PTY emitted unsupported terminal output")
                return value.decode("ascii")
            if not await self._receive():
                raise SandboxUnavailable("PTY ended before its next expected record")

    async def finish(self):
        while await self._receive():
            pass
        if self.pending.strip(b"\r\n"):
            raise SandboxUnavailable("PTY emitted unexpected trailing output")

    async def send(self, data):
        if not re.fullmatch(rb"(?:[A-Z0-9]{1,12}\n|\?\n|\x04)", data):
            raise ValueError("PTY input must be a fixed rehearsal record")
        while data:
            await _ready(self.fd, writing=True)
            try:
                data = data[os.write(self.fd, data):]
            except BlockingIOError:
                continue


async def _exchange(terminal, scenario, first, second):
    ready = re.fullmatch(r"READY ([1-9][0-9]{0,8})", await terminal.line())
    if not ready:
        raise SandboxUnavailable("PTY did not report an isolated Bash terminal")
    pid = ready[1]
    await terminal.send(first.encode("ascii") + b"\n")
    if await terminal.line() != f"FIRST {pid} {first}":
        raise SandboxUnavailable("PTY did not acknowledge the first input in the same Bash")
    if scenario == "deadline":
        try:
            async with asyncio.timeout(0.3):
                await terminal.line()
        except TimeoutError:
            return {"outcome": "deadline", "input_records": 1}
        raise SandboxUnavailable("PTY unexpectedly answered before receiving another input")
    if scenario == "eof":
        await terminal.send(b"\x04")
        expected, summary = "EOF", {"outcome": "eof", "input_records": 1}
    elif scenario == "invalid":
        await terminal.send(b"?\n")
        expected, summary = "REFUSED", {"outcome": "invalid_refused", "input_records": 2}
    else:
        await terminal.send(second.encode("ascii") + b"\n")
        expected = f"DONE {pid} {first} {second}"
        summary = {"outcome": "state_preserved", "input_records": 2}
    if await terminal.line() != expected:
        raise SandboxUnavailable("PTY did not return the exact expected synthetic record")
    await terminal.finish()
    return summary


async def _attached(base, identity, scenario):
    first, second = uuid4().hex[:10].upper(), uuid4().hex[:10].upper()
    master, slave = pty.openpty()
    proc = None
    try:
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = await asyncio.create_subprocess_exec(*base, "start", "--attach", "--interactive", identity,
                                                    env={}, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        slave = None
        summary = await _exchange(_Terminal(master), scenario, first, second)
        if scenario != "deadline":
            await proc.wait()
        return summary
    finally:
        if slave is not None:
            os.close(slave)
        if proc is not None:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
            await proc.wait()
        os.close(master)


async def _rehearse(base, socket, endpoint, image, image_id, scenario):
    name = "xenteck-pty-" + uuid4().hex
    identity = None

    async def call(*arguments):
        if socket_identity(socket) != endpoint:
            raise SandboxUnavailable("local Docker socket changed; refusing the PTY operation")
        return await ProjectTests.docker([*base, *arguments], 16_384)

    def object_from(raw):
        try:
            rows = json.loads(raw)
            if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
                return rows[0]
        except (UnicodeError, ValueError):
            pass
        raise SandboxUnavailable("Docker did not provide a bounded PTY inspection record")

    try:
        async with asyncio.timeout(12):
            code, out = await call(*_create([], name, image))
            if code or not re.fullmatch(rb"[0-9a-f]{64}", out.strip()):
                raise SandboxUnavailable("Docker refused the pinned PTY container")
            identity = out.strip().decode("ascii")
            code, raw = await call("inspect", "--type=container", identity)
            if code:
                raise SandboxUnavailable("Docker did not inspect the created PTY container")
            _verified(object_from(raw), identity, name, image_id)
            if socket_identity(socket) != endpoint:
                raise SandboxUnavailable("local Docker socket changed before PTY attach")
            summary = await _attached(base, identity, scenario)
            if scenario != "deadline":
                code, raw = await call("inspect", "--type=container", identity)
                if code:
                    raise SandboxUnavailable("Docker did not inspect the completed PTY container")
                observed = object_from(raw)
                _verified(observed, identity, name, image_id, completed=True)
                status = observed["State"]
                if (status.get("Status"), status.get("ExitCode")) != (
                    "exited", {"two_turns": 0, "eof": 20, "invalid": 21}[scenario]
                ):
                    raise SandboxUnavailable("Docker reported an unexpected PTY exit")
    except TimeoutError:
        raise SandboxUnavailable("PTY fixture exceeded the session deadline") from None
    finally:
        try:
            async with asyncio.timeout(5):
                await call("rm", "--force", identity or name)
                code, remaining = await call("ps", "--all", "--quiet", "--filter", f"name=^/{name}$")
                if code or remaining.strip():
                    raise SandboxUnavailable("could not verify disposable PTY container removal")
        except TimeoutError:
            raise SandboxUnavailable("could not verify disposable PTY container removal before deadline") from None
    return summary | {"container_removed": True}


async def qualify(image, executable, socket="/var/run/docker.sock"):
    if not re.fullmatch(_IMAGE, image) or not Path(executable).is_absolute() or not Path(socket).is_absolute():
        raise ValueError("use a locally preloaded digest-pinned Python image and absolute Docker paths")
    try:
        endpoint = socket_identity(socket)
    except OSError:
        raise SandboxUnavailable("the local Docker socket is unavailable") from None
    with tempfile.TemporaryDirectory(prefix="xenteck-pty-client-") as empty:
        base = [executable, "--config", empty, "--host=unix://" + socket]
        async with asyncio.timeout(5):
            code, raw = await ProjectTests.docker([*base, "image", "inspect", "--format={{.Id}}", image], 4096)
        image_id = raw.strip().decode("ascii", errors="replace")
        if code or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise SandboxUnavailable("approved Python image is not available locally")
        cases = {scenario: await _rehearse(base, socket, endpoint, image, image_id, scenario) for scenario in _CASES}
    return {"status": "isolated_bash_pty_fixture", "cases": cases, "operator_shell_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    args = parser.parse_args(argv)
    docker = shutil.which("docker")
    if not docker:
        parser.exit(2, "Local Docker is required for the fixed Bash PTY fixture.\n")
    try:
        result = asyncio.run(qualify(args.image, docker))
    except (SandboxUnavailable, OSError, TimeoutError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
