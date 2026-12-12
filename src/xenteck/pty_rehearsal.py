"""Exercise a fixed Bash PTY protocol; never accept commands or project files."""
import argparse
import asyncio
from contextlib import nullcontext, suppress
import errno
import json
import os
from pathlib import Path
import pty
import re
import shutil
import sys
import tempfile
import tty
from uuid import uuid4

from . import governed_surface
from .governance import GovernanceHeld
from .execution_receipt import _private_dir, _read, _write, socket_identity
from .project_tests import ProjectTests
from .pty_evidence import LifecycleEvidence, read_evidence
from .pty_handoff import Continuation, WINDOW, submit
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
_BACKGROUND_SCRIPT = r"""
[[ -t 0 && -t 1 && $EUID == 65534 ]] || exit 78
nodes=(/sys/class/net/*)
[[ ${#nodes[@]} == 1 && ${nodes[0]} == /sys/class/net/lo ]] || exit 78
/usr/bin/stty -echo || exit 78

terminal_field() {
  IFS= read -rs -t 6 value || exit 22
  [[ $value =~ ^[A-Z0-9]{1,12}$ ]] || exit 21
}
child= reader= writer=
cleanup() {
  if [[ -n $writer ]]; then exec {writer}>&-; fi
  if [[ -n $reader ]]; then exec {reader}<&-; fi
  if [[ -n $child ]]; then wait "$child" 2>/dev/null || :; fi
}
trap cleanup EXIT
printf 'READY %s\n' "$$"
terminal_field
nonce=$value

# The coprocess can only wait for a fixed owner message and acknowledge it.
# It has no terminal input, path selection, or command evaluation.
coproc XT_BG {
  printf 'CHILD %s %s\n' "$BASHPID" "$nonce"
  IFS= read -r -t 8 decision || exit 24
  case "$decision" in
    WAIT) printf 'ACK %s %s WAIT\n' "$BASHPID" "$nonce"; exit 0 ;;
    CANCEL) printf 'ACK %s %s CANCEL\n' "$BASHPID" "$nonce"; exit 23 ;;
    *) exit 24 ;;
  esac
}
child=$XT_BG_PID
original_read=${XT_BG[0]} original_write=${XT_BG[1]}
exec {reader}<&"$original_read" {writer}>&"$original_write" || exit 78
exec {original_read}<&- {original_write}>&-
IFS= read -r -t 6 -u "$reader" child_record || exit 78
[[ $child_record == "CHILD $child $nonce" && -r /proc/$child/stat ]] || exit 78
printf 'BACKGROUND %s %s %s\n' "$$" "$child" "$nonce"

terminal_field
challenge=$value
[[ -r /proc/$child/stat ]] || exit 78
printf 'FOREGROUND %s %s %s %s\n' "$$" "$child" "$nonce" "$challenge"
terminal_field
case "$value" in
  WAIT) decision=WAIT; expected=0; shell_exit=0 ;;
  CANCEL) decision=CANCEL; expected=23; shell_exit=0 ;;
  *) decision=CANCEL; expected=23; shell_exit=21 ;;
esac
printf '%s\n' "$decision" >&"$writer" || exit 78
IFS= read -r -t 6 -u "$reader" child_record || exit 78
[[ $child_record == "ACK $child $nonce $decision" ]] || exit 78
completion=0
wait "$child" || completion=$?
[[ $completion == "$expected" && ! -e /proc/$child/stat ]] || exit 78
reaped=$child
child=
if [[ $shell_exit == 21 ]]; then
  printf 'REFUSED %s %s %s %s\n' "$$" "$reaped" "$nonce" "$completion"
else
  printf 'REAPED %s %s %s %s %s\n' "$$" "$reaped" "$nonce" "$decision" "$completion"
fi
exit "$shell_exit"
"""
_BACKGROUND_CMD = ["--noprofile", "--norc", "-c", _BACKGROUND_SCRIPT]
_BACKGROUND_CASES = {
    "background_wait": ("WAIT", "completed", 0, 0),
    "background_cancel": ("CANCEL", "cooperatively_cancelled", 23, 0),
    "background_refused": ("OTHER", "invalid_refused", 23, 21),
}
_SOCKET = "/var/run/docker.sock"
_BINDING = "pty-binding.json"
_NAME = re.compile(r"xenteck-pty-[0-9a-f]{32}")
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")


def _create(base, name, image, *, background=False):
    if not _NAME.fullmatch(name) or not re.fullmatch(_IMAGE, image):
        raise ValueError("expected a generated PTY name and pinned preloaded Python image")
    env = [part for key, val in _ENV.items() for part in ("--env", f"{key}={val}")]
    return [*base, "create", "--name", name, "--pull=never", "--label", _LABEL,
            "--interactive", "--tty", "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m", "--memory-swap=128m",
            "--cpus=0.5", "--user=65534:65534", "--log-driver=none", "--no-healthcheck",
            "--ulimit", "cpu=10:11", "--ulimit", "nofile=128:128", "--ulimit", "core=0:0",
            "--workdir=/", "--entrypoint=/bin/bash", *env, image, *(_BACKGROUND_CMD if background else _CMD)]


def _verified(doc, identity, name, image, *, completed=False, background=False):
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
                and config["Entrypoint"] == _ENTRY and config["Cmd"] == (_BACKGROUND_CMD if background else _CMD)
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
    def __init__(self, fd, fence=None):
        self.fd = fd
        self.fence = fence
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
                with self.fence.local_action() if self.fence is not None else nullcontext():
                    count = os.write(self.fd, data)
                data = data[count:]
            except BlockingIOError:
                continue


async def _exchange(terminal, scenario, first, second, observe=None):
    ready = re.fullmatch(r"READY ([1-9][0-9]{0,8})", await terminal.line())
    if not ready:
        raise SandboxUnavailable("PTY did not report an isolated Bash terminal")
    pid = ready[1]
    await terminal.send(first.encode("ascii") + b"\n")
    if await terminal.line() != f"FIRST {pid} {first}":
        raise SandboxUnavailable("PTY did not acknowledge the first input in the same Bash")
    if observe is not None:
        await observe("running")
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


async def _background_exchange(terminal, scenario, nonce, challenge):
    decision, outcome, child_code, shell_code = _BACKGROUND_CASES[scenario]
    if (not re.fullmatch(r"[A-F0-9]{10}", nonce) or not re.fullmatch(r"[A-F0-9]{10}", challenge)
            or nonce == challenge):
        raise ValueError("background PTY requires independent generated tokens")
    ready = re.fullmatch(r"READY ([1-9][0-9]{0,8})", await terminal.line())
    if not ready:
        raise SandboxUnavailable("background PTY could not verify the owner")
    owner = ready[1]
    await terminal.send(nonce.encode("ascii") + b"\n")
    bg = re.fullmatch(rf"BACKGROUND {owner} ([1-9][0-9]{{0,8}}) {nonce}", await terminal.line())
    if not bg or bg[1] == owner:
        raise SandboxUnavailable("background PTY could not verify the separate child handshake")
    child = bg[1]
    await terminal.send(challenge.encode("ascii") + b"\n")
    if await terminal.line() != f"FOREGROUND {owner} {child} {nonce} {challenge}":
        raise SandboxUnavailable("background PTY did not respond while the exact child was active")
    await terminal.send(decision.encode("ascii") + b"\n")
    expected = (f"REFUSED {owner} {child} {nonce} {child_code}" if shell_code
                else f"REAPED {owner} {child} {nonce} {decision} {child_code}")
    if await terminal.line() != expected:
        raise SandboxUnavailable("background PTY could not verify exact owner reaping")
    await terminal.finish()
    return {"outcome": outcome, "foreground_while_child_active": True, "child_exit_code": child_code,
            "child_reaped": True, "pty_exit_code": shell_code}


async def _attached(base, identity, scenario, observe=None, *, prefix="", fence=None):
    first, second = (prefix + uuid4().hex[:10].upper() for _ in range(2))
    master, slave = pty.openpty()
    proc = None
    try:
        tty.setraw(slave)
        os.set_blocking(master, False)
        if fence is not None:
            fence.check()
        proc = await asyncio.create_subprocess_exec(*base, "start", "--attach", "--interactive", identity,
                                                    env={}, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        slave = None
        if scenario in _BACKGROUND_CASES:
            while second == first:
                second = uuid4().hex[:10].upper()
            summary = await _background_exchange(_Terminal(master, fence), scenario, first, second)
        else:
            summary = await _exchange(_Terminal(master, fence), scenario, first, second, observe)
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


def _inspect_object(raw):
    try:
        rows = json.loads(raw)
        if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
            return rows[0]
    except (UnicodeError, ValueError):
        pass
    raise SandboxUnavailable("Docker did not provide a bounded PTY inspection record")


async def observe_session(directory, executable):
    """The local observer can inspect one fixed fixture, never start or attach."""
    directory = Path(directory).absolute()
    _private_dir(directory)
    try:
        binding = _read(directory, _BINDING)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid private PTY fixture binding") from exc
    formatters = {"name": _NAME, "container_id": _ID, "image_id": _IMAGE_ID, "endpoint_sha256": _ID}
    if (set(binding) != set(formatters)
            or any(not isinstance(binding[k], str) or not pattern.fullmatch(binding[k])
                   for k, pattern in formatters.items())):
        raise ValueError("invalid private PTY fixture binding")
    if not Path(executable).is_absolute():
        raise ValueError("use a local absolute Docker executable")
    identity, name = binding["container_id"], binding["name"]
    endpoint = binding["endpoint_sha256"]
    try:
        if socket_identity(_SOCKET) != endpoint:
            return "unknown"
        with tempfile.TemporaryDirectory(prefix="xenteck-pty-observer-") as empty:
            base = [executable, "--config", empty, "--host=unix://" + _SOCKET]
            async with asyncio.timeout(4):
                code, raw = await ProjectTests.docker([*base, "inspect", "--type=container", identity], 16_384)
                if socket_identity(_SOCKET) != endpoint:
                    return "unknown"
                if code:
                    for subject in (f"id={identity}", f"name=^/{name}$"):
                        code, candidates = await ProjectTests.docker([
                            *base, "ps", "--all", "--no-trunc", "--format={{.ID}}", "--filter", subject,
                        ], 4096)
                        if code or candidates.strip() or socket_identity(_SOCKET) != endpoint:
                            return "unknown"
                    return "not_listed"
            doc = _inspect_object(raw)
            _verified(doc, identity, name, binding["image_id"], completed=True)
            state = doc["State"].get("Status")
            return state if state in ("created", "running", "exited") else "unknown"
    except (OSError, SandboxUnavailable, TimeoutError, ValueError):
        return "unknown"


async def _check_observer(directory, expected):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "xenteck.pty_rehearsal", "--observe-session", str(directory),
        env={"PATH": os.defpath, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)},
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(5):
            try:
                await proc.stdout.readexactly(1025)
            except asyncio.IncompleteReadError as exc:
                raw = exc.partial
            else:
                raise SandboxUnavailable("independent observer exceeded its output limit")
            code = await proc.wait()
        if code or raw.strip() != json.dumps({"observed": expected}).encode():
            raise SandboxUnavailable("independent observer did not verify the expected PTY fixture state")
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()


class _Pair:
    """An in-memory rendezvous for the two fixed fixture members."""
    def __init__(self):
        self.identities = set()
        self.running = set()
        self.ready = asyncio.Event()

    def claim(self, slot, identity):
        if identity in self.identities or slot not in {"A", "B"}:
            raise SandboxUnavailable("paired PTY identity is not independent")
        self.identities.add(identity)

    async def reached(self, slot):
        if slot in self.running:
            raise SandboxUnavailable("repeated paired PTY readiness")
        self.running.add(slot)
        if self.running == {"A", "B"}:
            self.ready.set()
        await self.ready.wait()


async def _rehearse(base, socket, endpoint, image, image_id, scenario, observation_dir=None, evidence=None,
                    *, pair=None, slot="", handoff=None, announce=None, fence=None):
    name = "xenteck-pty-" + uuid4().hex
    identity = None
    container_verified = False
    states = []
    background = scenario in _BACKGROUND_CASES

    async def call(*arguments):
        if socket_identity(socket) != endpoint:
            raise SandboxUnavailable("local Docker socket changed; refusing the PTY operation")
        return await ProjectTests.docker([*base, *arguments], 16_384)

    async def observe(state):
        await _check_observer(observation_dir, state)
        states.append(state)
        if evidence is not None:
            evidence.observed(state)

    async def verify_running(state):
        code, raw = await call("inspect", "--type=container", identity)
        if code:
            raise SandboxUnavailable("fixture PTY was not inspectable at the barrier")
        doc = _inspect_object(raw)
        _verified(doc, identity, name, image_id, completed=True)
        if state != "running" or doc["State"].get("Status") != "running" or doc["State"].get("Running") is not True:
            raise SandboxUnavailable("fixture PTY did not reach its running barrier")

    async def overlap(state):
        await verify_running(state)
        await pair.reached(slot)

    async def pause(state):
        await verify_running(state)
        await handoff.wait(announce)
        await verify_running(state)

    try:
        async with asyncio.timeout(WINDOW + 12 if handoff is not None else 12):
            if fence is not None:
                fence.check()
                fence.dispatched = True
            code, out = await call(*_create([], name, image, background=background))
            if code or not re.fullmatch(rb"[0-9a-f]{64}", out.strip()):
                raise SandboxUnavailable("Docker refused the pinned PTY container")
            identity = out.strip().decode("ascii")
            code, raw = await call("inspect", "--type=container", identity)
            if code:
                raise SandboxUnavailable("Docker did not inspect the created PTY container")
            _verified(_inspect_object(raw), identity, name, image_id, background=background)
            if pair is not None:
                pair.claim(slot, identity)
            container_verified = True
            if observation_dir is not None:
                _write(observation_dir, _BINDING, {"name": name, "container_id": identity,
                                                  "image_id": image_id, "endpoint_sha256": endpoint})
                await observe("created")
            if socket_identity(socket) != endpoint:
                raise SandboxUnavailable("local Docker socket changed before PTY attach")
            callback = overlap if pair is not None else pause if handoff is not None else (
                observe if observation_dir is not None else None)
            summary = await _attached(base, identity, scenario, callback, prefix=slot, fence=fence)
            if scenario != "deadline":
                code, raw = await call("inspect", "--type=container", identity)
                if code:
                    raise SandboxUnavailable("Docker did not inspect the completed PTY container")
                observed = _inspect_object(raw)
                _verified(observed, identity, name, image_id, completed=True, background=background)
                status = observed["State"]
                exit_code = (_BACKGROUND_CASES[scenario][3] if background
                             else {"two_turns": 0, "eof": 20, "invalid": 21}[scenario])
                if (status.get("Status"), status.get("ExitCode")) != ("exited", exit_code):
                    raise SandboxUnavailable("Docker reported an unexpected PTY exit")
                if observation_dir is not None:
                    await observe("exited")
    except TimeoutError:
        raise SandboxUnavailable("PTY fixture exceeded the session deadline") from None
    finally:
        try:
            async with asyncio.timeout(5):
                if fence is not None or pair is not None or handoff is not None:
                    if container_verified:
                        await call("rm", "--force", identity)
                elif identity or not background:
                    await call("rm", "--force", identity or name)
                subjects = [f"name=^/{name}$"]
                if identity and (fence is not None or background or pair is not None or handoff is not None):
                    subjects.append(f"id={identity}")
                for subject in subjects:
                    code, remaining = await call("ps", "--all", "--quiet", "--filter", subject)
                    if code or remaining.strip():
                        raise SandboxUnavailable("could not verify disposable PTY container removal")
                if fence is not None and container_verified:
                    if socket_identity(socket) != endpoint:
                        raise SandboxUnavailable("local Docker socket changed during PTY cleanup")
                    fence.local_cleanup_confirmed()
        except TimeoutError:
            raise SandboxUnavailable("could not verify disposable PTY container removal before deadline") from None
    if observation_dir is not None:
        await observe("not_listed")
        summary["separate_client_states"] = states
    result = summary | {"container_removed": True}
    if evidence is not None:
        evidence.finish(result)
    if handoff is not None:
        result["continuation_consumed"] = True
    return result


async def _qualify_pair(base, socket, endpoint, image, image_id, *, rehearse=_rehearse):
    pair = _Pair()
    slots = {"A": "two_turns", "B": "invalid"}
    # Let each member finish its own verified cleanup, even when the peer fails.
    results = await asyncio.gather(*(
        rehearse(base, socket, endpoint, image, image_id, case, pair=pair, slot=slot)
        for slot, case in slots.items()), return_exceptions=True)
    if any(isinstance(result, BaseException) for result in results) or not pair.ready.is_set():
        raise SandboxUnavailable("paired PTY overlap, outcomes or cleanup could not be verified")
    return {"status": "isolated_bash_pty_pair_fixture", "overlap_verified": True,
            "operator_shell_enabled": False, "cases": dict(zip(slots.values(), results, strict=True))}


async def qualify(image, executable, socket=_SOCKET, *, observe_lifecycle=False, evidence_directory=None,
                  background_jobs=False, paired_sessions=False, handoff_directory=None, announce=None,
                  governance_config=None, generation=None):
    gate = governed_surface.selected_gate(governance_config)
    if gate is not None:
        if type(generation) is not int or not 0 <= generation < 2**62:
            raise GovernanceHeld("an enrolled PTY requires its reviewed governance generation")
        gate.admit(generation)
    elif generation is not None:
        raise GovernanceHeld("a generation requires enrolled governance")

    async def rehearse(*args, **kwargs):
        async def member(fence):
            return await _rehearse(*args, **kwargs, fence=fence)
        return await governed_surface.run(gate, "terminal", member, generation=generation, explicit_dispatch=True)

    if not re.fullmatch(_IMAGE, image) or not Path(executable).is_absolute() or not Path(socket).is_absolute():
        raise ValueError("use a locally preloaded digest-pinned Python image and absolute Docker paths")
    if handoff_directory is not None and (observe_lifecycle or evidence_directory is not None
                                          or paired_sessions or background_jobs or socket != _SOCKET
                                          or not callable(announce)):
        raise ValueError("handoff requires the standard local Docker socket and its own fixture mode")
    if evidence_directory is not None:
        observe_lifecycle = True
    if paired_sessions and (background_jobs or observe_lifecycle or socket != _SOCKET):
        raise ValueError("paired fixtures use only the standard Docker socket and no other modes")
    if background_jobs and (observe_lifecycle or socket != _SOCKET):
        raise ValueError("background fixtures use only the standard Docker socket and no external observer")
    if observe_lifecycle and socket != _SOCKET:
        raise ValueError("the separate observer only uses the standard local Docker socket")
    try:
        endpoint = socket_identity(socket)
    except OSError:
        raise SandboxUnavailable("the local Docker socket is unavailable") from None
    with tempfile.TemporaryDirectory(prefix="xenteck-pty-client-") as empty:
        base = [executable, "--config", empty, "--host=unix://" + socket]
        async with asyncio.timeout(5):
            code, raw = await ProjectTests.docker([*base, "image", "inspect", "--format={{.Id}}", image], 4096)
        image_id = raw.strip().decode("ascii", errors="replace")
        if code or not _IMAGE_ID.fullmatch(image_id):
            raise SandboxUnavailable("approved Python image is not available locally")
        if handoff_directory is not None:
            handoff = Continuation(handoff_directory)
            outcome = await rehearse(base, socket, endpoint, image, image_id, "two_turns",
                                      handoff=handoff, announce=announce)
            return {"status": "isolated_bash_pty_handoff_fixture", "operator_shell_enabled": False, **outcome}
        if paired_sessions:
            return await _qualify_pair(base, socket, endpoint, image, image_id, rehearse=rehearse)
        cases = {}
        for scenario in (_BACKGROUND_CASES if background_jobs else _CASES):
            if observe_lifecycle and scenario == "two_turns":
                with tempfile.TemporaryDirectory(prefix="xenteck-pty-binding-") as private:
                    evidence = LifecycleEvidence(evidence_directory) if evidence_directory is not None else None
                    cases[scenario] = await rehearse(base, socket, endpoint, image, image_id, scenario, Path(private), evidence)
            else:
                cases[scenario] = await rehearse(base, socket, endpoint, image, image_id, scenario)
    status = "isolated_bash_background_fixture" if background_jobs else "isolated_bash_pty_fixture"
    return {"status": status, "cases": cases, "operator_shell_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    governed_surface.add_options(parser, epoch=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--image")
    mode.add_argument("--observe-session", help="Read private known fixture status with no process control")
    mode.add_argument("--read-evidence", help="Reopen historical PTY evidence without Docker")
    mode.add_argument("--continue-turn", help="Submit the one fixed continuation in an existing private handoff")
    parser.add_argument("--expect", help="Exact private continuation pin from the waiting owner")
    parser.add_argument("--handoff-directory", help="Pause one fixed session for a second local CLI client")
    parser.add_argument("--evidence-directory", help="Write two-turn evidence to a fresh directory inside a private parent")
    parser.add_argument("--observe-lifecycle", action="store_true", help="Use a separate read-only fixture observer")
    parser.add_argument("--background-jobs", action="store_true", help="Run only the three fixed background PTY cases")
    parser.add_argument("--paired-sessions", action="store_true", help="Run two fixed concurrent PTY fixtures")
    args = parser.parse_args(argv)
    if args.handoff_directory and (not args.image or args.paired_sessions or args.background_jobs
                                   or args.evidence_directory or args.observe_lifecycle):
        parser.error("--handoff-directory requires --image and its own fixture mode")
    if (args.continue_turn is None) != (args.expect is None):
        parser.error("--continue-turn and --expect are required together")
    if args.paired_sessions and (not args.image or args.background_jobs or args.observe_lifecycle
                                 or args.evidence_directory is not None):
        parser.error("--paired-sessions requires --image and cannot be combined with other fixture modes")
    if args.background_jobs and (not args.image or args.observe_lifecycle or args.evidence_directory is not None):
        parser.error("--background-jobs requires --image and is separate from lifecycle observation")
    if (args.observe_lifecycle or args.evidence_directory is not None) and not args.image:
        parser.error("--observe-lifecycle and --evidence-directory require --image")
    if args.read_evidence:
        try:
            result = read_evidence(args.read_evidence)
        except (OSError, ValueError):
            parser.exit(2, "Invalid or inaccessible private PTY lifecycle evidence.\n")
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.continue_turn:
        try:
            gate = governed_surface.selected_gate(args.governance_config)
            if (gate is not None) != (args.governance_generation is not None):
                raise GovernanceHeld("enrolled PTY continuation requires its reviewed generation")
            with gate.admission(args.governance_generation) if gate is not None else nullcontext():
                result = submit(args.continue_turn, args.expect)
        except (GovernanceHeld, OSError, ValueError, RecursionError):
            parser.exit(2, "Invalid, unavailable, or already submitted private continuation.\n")
        print(json.dumps(result, sort_keys=True))
        return 0
    docker = shutil.which("docker")
    if not docker:
        parser.exit(2, "Local Docker is required for the fixed Bash PTY fixture.\n")
    try:
        result = ({"observed": asyncio.run(observe_session(args.observe_session, docker))}
                  if args.observe_session else asyncio.run(qualify(args.image, docker, observe_lifecycle=args.observe_lifecycle,
                                       governance_config=args.governance_config, generation=args.governance_generation,
                                       evidence_directory=args.evidence_directory, background_jobs=args.background_jobs,
                                       paired_sessions=args.paired_sessions, handoff_directory=args.handoff_directory,
                                       announce=lambda record: print(json.dumps(record, sort_keys=True), flush=True))))
    except (GovernanceHeld, SandboxUnavailable, OSError, TimeoutError, ValueError, RecursionError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
