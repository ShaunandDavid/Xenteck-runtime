"""Model-callable Bash in a disposable, networkless container over the bound workspace.

The container sees only the workspace (read-write at /workspace), its .git read-only, and
nothing else from the host: no network, no Docker socket, no capabilities, a read-only root
filesystem and the host user's own uid. Because the network is off, the only lasting effect
of a command is on the workspace, which is why an open seat may run it without per-call
approval (see WORKSPACE_INTERNAL in policy.py). A network option must not share that rule.
"""
import asyncio
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4

from .policy import ToolSpec

NAME = "shell.run"
SCOPE = "shell:run"
LABEL = "org.xenteck.seat-shell"
MAX_COMMAND = 16_384
DEFAULT_SECONDS = 120
MAX_SECONDS = 3_600
OUTPUT_BYTES = 49_152
_IMAGE = re.compile(r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}")
_ROOT = re.compile(r"/[A-Za-z0-9_./@+-]+")
_MASKED_DIRS = (".ssh", ".aws", ".codex")
_MASKED_FILES = (".env",)
NETWORK = "--network=none"
_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


OWNER = LABEL + ".owner"


def _started(pid):
    """Kernel start time of a live process, so a reused pid does not look like the old owner."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        return raw[raw.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        return None


def owner():
    return f"{os.getpid()}:{_started(os.getpid())}"


def owner_alive(value):
    pid, _, started = (value or "").partition(":")
    return pid.isdigit() and started not in ("", "None") and _started(int(pid)) == started


class ShellUnavailable(RuntimeError):
    """The operator's container backend could not run the command; the model cannot fix this."""


class ShellTool:
    def __init__(self, workspace, image, *, docker, socket="/var/run/docker.sock", seconds=DEFAULT_SECONDS,
                 output_bytes=OUTPUT_BYTES, uid=None, gid=None):
        if not _IMAGE.fullmatch(image or ""):
            raise ValueError("configure a preloaded, digest-pinned shell image (name@sha256:...)")
        if not docker or not Path(docker).is_absolute() or not Path(socket).is_absolute():
            raise ValueError("configure an absolute Docker executable and socket")
        if type(seconds) is not int or not 1 <= seconds <= MAX_SECONDS:
            raise ValueError(f"shell seconds must be 1 to {MAX_SECONDS}")
        if type(output_bytes) is not int or not 1_024 <= output_bytes <= 1_048_576:
            raise ValueError("invalid shell output limit")
        uid = os.getuid() if uid is None else uid
        gid = os.getgid() if gid is None else gid
        if uid == 0 or gid == 0:
            raise ValueError("refusing to run the seat shell as root; start the runtime as an ordinary user")
        root = str(workspace.root.resolve())
        if not _ROOT.fullmatch(root):
            raise ValueError("the workspace path has characters the container mount cannot carry")
        self.workspace, self.image, self.docker, self.socket = workspace, image, docker, socket
        self.seconds, self.output_bytes, self.uid, self.gid, self.root = seconds, output_bytes, uid, gid, root
        self.swept = False

    def spec(self):
        return ToolSpec(NAME, "Run one Bash command in a disposable Linux container. The workspace is the working "
                              "directory /workspace and changes to it persist; .git is read-only; there is no "
                              f"network; each call is a fresh container. timeout is optional, in seconds, up to "
                              f"{self.seconds} (the default). Returns exit_code, timed_out, truncated and the "
                              "combined output.",
                        {"command": MAX_COMMAND, "timeout": self.seconds}, SCOPE, "ask", self.run,
                        timeout=self.seconds + 30, types={"timeout": "integer"}, optional=frozenset({"timeout"}))

    def _mounts(self):
        root = Path(self.root)
        mounts = ["--mount", f"type=bind,src={root},dst=/workspace,bind-propagation=rprivate"]
        git = root / ".git"
        if os.path.lexists(git):
            if git.is_symlink():
                raise ShellUnavailable("the workspace .git is a symbolic link")
            mounts += ["--mount", f"type=bind,src={git},dst=/workspace/.git,readonly,bind-propagation=rprivate"]
        for name in _MASKED_DIRS:
            path = root / name
            if os.path.lexists(path):
                if not stat.S_ISDIR(path.lstat().st_mode):
                    raise ShellUnavailable(f"the workspace {name} is not a plain directory")
                mounts += ["--mount", f"type=tmpfs,dst=/workspace/{name},tmpfs-size=65536"]
        for name in _MASKED_FILES:
            path = root / name
            if os.path.lexists(path):
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise ShellUnavailable(f"the workspace {name} is not a plain file")
                mounts += ["--mount", f"type=bind,src=/dev/null,dst=/workspace/{name},readonly"]
        return mounts

    def argv(self, name, config, command):
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("give one non-empty Bash command without NUL characters")
        if len(command.encode("utf-8")) > MAX_COMMAND:
            raise ValueError("shell command is too long")
        return [self.docker, "--config", str(config), "--host=unix://" + self.socket, "run",
                "--name", name, "--label", LABEL + "=v1", "--label", OWNER + "=" + owner(),
                "--pull=never", "--init", NETWORK,
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=512", "--memory=4g",
                "--memory-swap=4g", "--cpus=2", f"--user={self.uid}:{self.gid}", "--read-only",
                "--tmpfs=/tmp:rw,nosuid,nodev,size=1073741824,mode=1777", "--env=HOME=/tmp", "--env=TMPDIR=/tmp",
                "--env=PATH=" + _PATH, "--env=LANG=C.UTF-8", "--workdir=/workspace", "--log-driver=none",
                "--entrypoint=/bin/bash", *self._mounts(), self.image, "-c", command]

    async def _docker(self, config, *args):
        proc = await asyncio.create_subprocess_exec(self.docker, "--config", str(config),
                                                    "--host=unix://" + self.socket, *args, env={},
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(15):
                out, _ = await proc.communicate()
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise ShellUnavailable("local Docker did not answer during cleanup") from None
        return proc.returncode, out

    async def _remove(self, config, name):
        await self._docker(config, "rm", "--force", name)
        code, remaining = await self._docker(config, "ps", "--all", "--quiet", "--no-trunc",
                                             "--filter", "name=^/" + name + "$")
        if code or remaining.strip():
            raise ShellUnavailable("could not confirm the shell container was removed")

    async def sweep(self, config):
        """Remove shell containers whose owning runtime process has died, such as a killed worker.

        Containers owned by a live process, including other workers, are left alone."""
        code, raw = await self._docker(config, "ps", "--all", "--no-trunc", "--filter", "label=" + LABEL + "=v1",
                                       "--format", "{{.ID}} {{.Label \"" + OWNER + "\"}}")
        if code:
            raise ShellUnavailable("could not list earlier shell containers")
        removed = 0
        for line in raw.decode("utf-8", errors="replace").splitlines():
            identity, _, value = line.strip().partition(" ")
            if identity and not owner_alive(value.strip()):
                await self._docker(config, "rm", "--force", identity)
                removed += 1
        return removed

    async def run(self, command, timeout=None):
        if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= self.seconds):
            raise ValueError(f"timeout must be 1 to {self.seconds} seconds")
        limit = self.seconds if timeout is None else timeout
        try:
            if not stat.S_ISSOCK(Path(self.socket).stat().st_mode):
                raise ShellUnavailable("the configured Docker socket is not available")
        except OSError:
            raise ShellUnavailable("the configured Docker socket is not available") from None
        name = "xenteck-shell-" + uuid4().hex
        half = self.output_bytes // 2
        head, tail, total, timed_out = bytearray(), bytearray(), 0, False
        with tempfile.TemporaryDirectory(prefix="xt-shell-") as config:
            argv = self.argv(name, config, command)
            if not self.swept:
                await self.sweep(config)
                self.swept = True
            try:
                proc = await asyncio.create_subprocess_exec(*argv, env={}, stdin=asyncio.subprocess.DEVNULL,
                                                            stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.STDOUT)
            except OSError:
                raise ShellUnavailable("could not start the configured Docker executable") from None
            try:
                try:
                    async with asyncio.timeout(limit):
                        while chunk := await proc.stdout.read(8_192):
                            total += len(chunk)
                            if len(head) < half:
                                take = half - len(head)
                                head.extend(chunk[:take])
                                chunk = chunk[take:]
                            tail.extend(chunk)
                            del tail[:-half]
                        code = await proc.wait()
                except TimeoutError:
                    timed_out, code = True, None
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
                # Killing the client does not stop the container; remove it even when cancelled.
                # No --rm: the daemon's own auto-remove would race this removal and its check.
                cleanup = asyncio.ensure_future(self._remove(config, name))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise
        if code == 125:
            raise ShellUnavailable("local Docker refused to start the shell container")
        truncated = total > len(head) + len(tail)
        text = head.decode("utf-8", errors="replace")
        if truncated:
            text += f"\n[... {total - len(head) - len(tail)} bytes omitted ...]\n"
        text += tail.decode("utf-8", errors="replace")
        return {"exit_code": code, "timed_out": timed_out, "truncated": truncated, "output": text}
