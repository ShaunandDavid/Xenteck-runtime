"""Model-callable Bash in a disposable, networkless container over the bound workspace.

The container sees only the workspace (read-write at /workspace), its .git read-only, and
nothing else from the host: no network, no Docker socket, no capabilities, a read-only root
filesystem and the host user's own uid. Because the network is off, the only lasting effect
of a command is on the workspace, which is why an open seat may run it without per-call
approval (see WORKSPACE_INTERNAL in policy.py). A network option must not share that rule.

shell.start runs the same container in the background and returns a job id; shell.output reads
what it printed since the last read (optionally waiting for it to finish), shell.input types text
into its standard input (only jobs have one; shell.run never does) and shell.stop removes it.
Jobs live in this runtime process, belong to the task that started them, are capped at
MAX_JOBS per task and are all stopped when that task's run ends (finished, cancelled, held or
timed out). A runtime that dies leaves containers the next sweep removes.

The one network option (light_gateway.py), off unless the operator turns it on:
with an operator's gateway, a task's containers join an internal Docker network whose only
reachable service is the allow-list gateway, get the task's proxy URL through an env file, and use
scope shell:gateway, which is not workspace-internal, so an open seat asks before each command.
Without it, every container runs with --network=none exactly as before.
"""
import asyncio
import os
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4

from .gateway import ANY
from .policy import ToolSpec
from .seat_agents import CALLER

NAME = "shell.run"
START, OUTPUT, STOP, INPUT = "shell.start", "shell.output", "shell.stop", "shell.input"
# Allow-listed Python packages from the operator's private wheelhouse (deps.install).
RUNTIMES = (None, "runsc")
DEPS = "deps.install"
DEPS_SCOPE = "seat:deps"
PACKAGES = ".seat-packages/python"
_PROJECT = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?", re.ASCII)
MAX_INPUT = 4_096
MAX_JOBS = 4
MAX_WAIT = 60
SCOPE = "shell:run"
LABEL = "org.xenteck.seat-shell"
MAX_COMMAND = 16_384
DEFAULT_SECONDS = 120
MAX_SECONDS = 3_600
OUTPUT_BYTES = 49_152
# A repository digest (name@sha256:...) or a local image id (sha256:...): both are immutable.
_IMAGE = re.compile(r"(?:[a-z0-9][a-z0-9./:_-]*@)?sha256:[0-9a-f]{64}")
_ROOT = re.compile(r"/[A-Za-z0-9_./@+-]+")
_MASKED_DIRS = (".ssh", ".aws", ".codex")
_MASKED_FILES = (".env",)
# Every other .env or .env.* entry at any depth is masked too (run plan v7 B4): files with
# /dev/null, folders with an empty tmpfs. A path the --mount syntax cannot carry refuses the shell.
_MOUNTABLE = re.compile(r"[A-Za-z0-9_./@+-]+")
_ENV_WALK_ENTRIES = 500_000
_ENV_MASKS = 256
NETWORK = "--network=none"
HOME = "/home/seat"  # inside the container, when the operator gives the terminal a home that lasts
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


class ShellUnconfirmed(ShellUnavailable):
    """Docker did not confirm that a shell container was removed, so it may still be running.

    The engine reads outcome_unknown: under an enrolled hold coordinator the lease of the tool
    call, or of the task that owned a background job, stays unverified until signed review."""

    outcome_unknown = True



def _canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


class ShellTool:
    def __init__(self, workspace, image, *, docker, socket="/var/run/docker.sock", seconds=DEFAULT_SECONDS,
                 output_bytes=OUTPUT_BYTES, uid=None, gid=None, packages=None, runtime=None, gateway=None, home=None,
                 whole=False, tmp=None):
        if not _IMAGE.fullmatch(image or ""):
            raise ValueError("configure a preloaded, pinned shell image (name@sha256:... or an image id sha256:...)")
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
        self.jobs = {}
        # gVisor puts its own kernel between the seat's code and the host's; None keeps Docker's own.
        if runtime not in RUNTIMES:
            raise ValueError("the shell runtime is runsc (gVisor) or none for Docker's default")
        self.runtime = runtime
        # The operator's light-room gateway (light_gateway.LightGateway), or None: no network at all.
        if gateway is not None:
            from .light_gateway import LightGateway
            if not isinstance(gateway, LightGateway):
                raise ValueError("configure the light room's gateway with LightGateway")
        self.gateway = gateway
        self.packages = None if packages is None else self._own_folder(packages, "package folder")
        # Tryout mode: a home folder that lasts, so what a command installs is there for the next one.
        # None (the default) keeps the home in the container's own /tmp, gone after each command.
        # Tryout mode: the workspace is the model's own, so .git and .env files in it are not held back.
        self.whole = whole
        self.home = None if home is None else self._own_folder(home, "terminal's home folder")
        # Tryout mode: a /tmp that lasts too, as on any computer; a model that saved a file there looked for
        # it in its next command (Grandpa's Santa runs, 2026-12-25). Never inside the home or the workspace:
        # a command could put a link in its place, and the next container would mount what it points at.
        self.tmp = None if tmp is None else self._own_folder(tmp, "terminal's temporary folder")
        if self.tmp is not None and self.home is not None and (self.tmp == self.home or self.tmp.is_relative_to(self.home)
                                                               or self.home.is_relative_to(self.tmp)):
            raise ValueError("the terminal's temporary folder must be outside its home folder")

    def _own_folder(self, path, what):
        path = Path(path).absolute()
        if path.resolve() != path or path.is_relative_to(self.workspace.root.resolve()):
            raise ValueError(f"the {what} must be a real folder outside the workspace")
        meta = path.stat()
        if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022
                or not _ROOT.fullmatch(str(path))):
            raise ValueError(f"the {what} must be the operator's own and not writable by others")
        return path

    def _home(self):
        if self.home is None:
            return ["--env=HOME=/tmp", "--env=PATH=" + _PATH]
        # The home lasts and every conversation shares it, so its programs come last: one a conversation put there
        # under the name of the image's own (git, python, ls) is not the one a later conversation runs. That is one
        # way in closed, not the wall between projects: a shell start file or a Python start-up file kept in the
        # home still runs for every conversation.
        return ["--env=HOME=" + HOME, f"--env=PATH={_PATH}:{HOME}/.local/bin", "--env=NPM_CONFIG_PREFIX=" + HOME + "/.local",
                # pip sees the read-only image and installs into this home by itself; PIP_USER would break venvs.
                "--env=PIP_DISABLE_PIP_VERSION_CHECK=1",
                "--mount", f"type=bind,src={self.home},dst={HOME},bind-propagation=rprivate"]

    def _tmp(self):
        # Python's bytecode cache is gone with the container, never in the workspace or a /tmp that lasts:
        # a same-size edit inside the same second would otherwise run the old cached code.
        if self.tmp is None:
            return ["--tmpfs=/tmp:rw,nosuid,nodev,size=1073741824,mode=1777", "--env=PYTHONPYCACHEPREFIX=/tmp/pycache"]
        return ["--mount", f"type=bind,src={self.tmp},dst=/tmp,bind-propagation=rprivate",
                "--tmpfs=/pycache:rw,nosuid,nodev,size=268435456,mode=1777", "--env=PYTHONPYCACHEPREFIX=/pycache"]

    @property
    def scope(self):
        """shell:run with no network; shell:gateway, which an open seat must ask for, with the gateway."""
        if self.gateway is None:
            return SCOPE
        from .light_gateway import SCOPE as GATEWAY_SCOPE
        return GATEWAY_SCOPE

    def _network_words(self):
        if self.gateway is None:
            return "there is no network"
        hosts = self.gateway.allow
        if ANY in hosts:
            return ("you have internet over HTTPS, to any public site, through the operator's gateway (already set as "
                    "https_proxy, so pip, npm, git over https and curl work); every request is recorded; plain http, "
                    "other ports and private addresses do not work")
        return ("the only network is HTTPS through the operator's gateway (already set as https_proxy) to " +
                ", ".join(hosts[:6]) + (f" and {len(hosts) - 6} more" if len(hosts) > 6 else "") +
                ", every request recorded" if hosts else
                "the only network is the operator's gateway, which lists no host, so nothing goes out")

    def _home_words(self):
        if self.home is None:
            return ""
        lasting = "/workspace and your home folder" if self.tmp is None else "/workspace, /tmp and your home folder"
        return (f", but {lasting} last, so what you install with pip or npm install -g stays installed" +
                ("; /tmp does not last" if self.tmp is None else ""))

    @property
    def brief_room(self):
        """The working brief's room line when the gateway is on (seat_brief.room_line); without it the
        brief keeps its own light-room line."""
        return ("Room: light. Your shell runs Bash in a throwaway container, the workspace mounted at /workspace; "
                f"{self._network_words()}. File tools reach only the workspace" + (
                    " and do not follow links out of it." if self.whole else
                    " and refuse private files (.env, .git, .ssh and the like) and links out of it."))

    def spec(self):
        return ToolSpec(NAME, "Run one Bash command in a disposable Linux container. The workspace is the working "
                              "directory /workspace and changes to it persist; "
                              f"{'' if self.whole else '.git is read-only; '}"
                              f"{self._network_words()}; each call is a fresh container{self._home_words()}. timeout is optional, in "
                              f"seconds, up to {self.seconds} (the default). Returns exit_code, timed_out, "
                              "truncated and the combined output.",
                        {"command": MAX_COMMAND, "timeout": self.seconds}, self.scope, "ask", self.run,
                        timeout=self.seconds + 30, types={"timeout": "integer"}, optional=frozenset({"timeout"}))

    def _mounts(self):
        root = Path(self.root)
        mounts = ["--mount", f"type=bind,src={root},dst=/workspace,bind-propagation=rprivate"]
        if self.whole:
            return mounts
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
        for rel, folder in self._env_entries(root):
            if folder:
                mounts += ["--mount", f"type=tmpfs,dst=/workspace/{rel},tmpfs-size=65536"]
            else:
                mounts += ["--mount", f"type=bind,src=/dev/null,dst=/workspace/{rel},readonly"]
        return mounts

    def _env_entries(self, root):
        """Every .env / .env.* file or folder below the top one, as (path, is folder), found
        without following links. A link of that name is left alone: in the container it can only
        point at what the container shows anyway, where the masks apply. The masked top-level
        folders are skipped: their contents are not shown."""
        found, seen, stack = [], 0, [""]
        while stack:
            rel = stack.pop()
            try:
                with os.scandir(root / rel if rel else root) as entries:
                    listing = list(entries)
            except PermissionError:
                if self.uid == os.getuid():
                    continue  # the container runs as this account: it cannot read it either
                raise ShellUnavailable("a workspace folder could not be checked for .env files") from None
            for entry in listing:
                seen += 1
                if seen > _ENV_WALK_ENTRIES:
                    raise ShellUnavailable(f"the workspace has more than {_ENV_WALK_ENTRIES} entries to check "
                                           "for .env files")
                path = f"{rel}/{entry.name}" if rel else entry.name
                folded = entry.name.casefold()
                if not rel and entry.name in _MASKED_DIRS + _MASKED_FILES:
                    continue
                if folded == ".env" or folded.startswith(".env."):
                    if entry.is_symlink():
                        continue
                    folder = entry.is_dir(follow_symlinks=False)
                    if not folder and not entry.is_file(follow_symlinks=False):
                        raise ShellUnavailable(f"the workspace {path} is not a plain file or folder")
                    if not _MOUNTABLE.fullmatch(path) or ".." in path.split("/"):
                        raise ShellUnavailable("a .env file sits at a path the container mount cannot carry")
                    found.append((path, folder))
                    if len(found) > _ENV_MASKS:
                        raise ShellUnavailable(f"the workspace has more than {_ENV_MASKS} .env files to mask")
                elif entry.is_dir(follow_symlinks=False):
                    stack.append(path)
        return sorted(found)

    def argv(self, name, config, command, interactive=False, extra=(), env_file=None, networked=False):
        """networked (the gateway's network) and env_file (the task's proxy URL) only with a gateway;
        without them the container has no network, as always."""
        if (networked or env_file is not None) and self.gateway is None:
            raise ValueError("a container joins a network only through the operator's gateway")
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("give one non-empty Bash command without NUL characters")
        if len(command.encode("utf-8")) > MAX_COMMAND:
            raise ValueError("shell command is too long")
        # A background job keeps its standard input open for shell.input; shell.run never does.
        return [self.docker, "--config", str(config), "--host=unix://" + self.socket, "run",
                "--name", name, "--label", LABEL + "=v1", "--label", OWNER + "=" + owner(),
                *(["--interactive"] if interactive else []), "--pull=never", "--init",
                NETWORK if not networked else "--network=" + self.gateway.network,
                *(["--env-file=" + str(env_file)] if env_file is not None else []),
                *(["--runtime=" + self.runtime] if self.runtime else []),
                "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=512", "--memory=4g",
                "--memory-swap=4g", "--cpus=2", f"--user={self.uid}:{self.gid}", "--read-only",
                *self._tmp(), "--env=TMPDIR=/tmp",
                "--env=LANG=C.UTF-8", *self._home(),
                # Packages deps.install put in the workspace are found without any setup.
                *(["--env=PYTHONPATH=/workspace/" + PACKAGES] if self.packages is not None else []),
                "--workdir=/workspace", "--log-driver=none",
                "--entrypoint=/bin/bash", *self._mounts(), *extra, self.image, "-c", command]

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
        try:
            await self._docker(config, "rm", "--force", name)
            code, remaining = await self._docker(config, "ps", "--all", "--quiet", "--no-trunc",
                                                 "--filter", "name=^/" + name + "$")
        except (ShellUnavailable, OSError):
            raise ShellUnconfirmed("could not confirm the shell container was removed") from None
        if code or remaining.strip():
            raise ShellUnconfirmed("could not confirm the shell container was removed")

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

    def _check_socket(self):
        try:
            if not stat.S_ISSOCK(Path(self.socket).stat().st_mode):
                raise ShellUnavailable("the configured Docker socket is not available")
        except OSError:
            raise ShellUnavailable("the configured Docker socket is not available") from None

    def _limit(self, timeout):
        if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= self.seconds):
            raise ValueError(f"timeout must be 1 to {self.seconds} seconds")
        return self.seconds if timeout is None else timeout

    def _proxy(self):
        """The calling task's gateway URL, or None with no gateway or outside a task (no network)."""
        caller = CALLER.get()
        if self.gateway is None or caller is None:
            return None
        return self.gateway.proxy(caller[0], caller[1])

    async def _attached(self, command, limit, captures, started=None, job=None, extra=(), networked=True,
                        probe=False):
        """Run one container to the end (or the limit), feeding its output to every capture.

        Returns (exit code or None, timed out). The container is removed even when cancelled,
        including a cancel that lands while Docker is still being launched. `started`, if given,
        is set once the Docker client process exists. A `job` gets the container's standard
        input as a pipe; every other run gets none. With the operator's gateway, a container a
        task starts joins the gateway's network with that task's proxy URL (networked=False keeps
        it off, as deps.install does; probe is the gateway's own check of its network)."""
        name = "xenteck-shell-" + uuid4().hex
        timed_out = False
        with tempfile.TemporaryDirectory(prefix="xt-shell-") as config:
            argv = self.argv(name, config, command, interactive=job is not None, extra=extra)
            if self.gateway is not None and networked and (probe or CALLER.get() is not None):
                env_file = None
                if not probe:
                    from .light_gateway import GatewayRefused
                    try:
                        await self.gateway.ready(self, config)
                    except GatewayRefused as exc:
                        raise ShellUnavailable(str(exc)) from None
                    env_file = Path(config) / "gateway.env"
                    fd = os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "w") as stream:
                        stream.write(self.gateway.env_file(self._proxy()))
                argv = self.argv(name, config, command, interactive=job is not None, extra=extra,
                                 env_file=env_file, networked=True)
            if not self.swept:
                await self.sweep(config)
                self.swept = True
            spawn = asyncio.ensure_future(asyncio.create_subprocess_exec(
                *argv, env={}, stdin=asyncio.subprocess.PIPE if job is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT))
            cancelled = None
            try:
                try:
                    proc = await asyncio.shield(spawn)
                except asyncio.CancelledError as exc:
                    # Let the launch finish so the container it may have started is removed below.
                    proc, cancelled = await spawn, exc
            except OSError:
                raise ShellUnavailable("could not start the configured Docker executable") from None
            if job is not None:
                job.stdin = proc.stdin
            if started is not None:
                started.set()
            try:
                if cancelled is not None:
                    raise cancelled
                try:
                    async with asyncio.timeout(limit):
                        while chunk := await proc.stdout.read(8_192):
                            for capture in captures:
                                capture.feed(chunk)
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
        return code, timed_out

    async def run(self, command, timeout=None):
        limit = self._limit(timeout)
        self._check_socket()
        capture = Capture(self.output_bytes)
        code, timed_out = await self._attached(command, limit, [capture])
        return {"exit_code": code, "timed_out": timed_out} | capture.render()

    def allowed(self):
        """The operator's allow list: canonical project names, one per line of allow.txt."""
        listing = self.packages / "allow.txt"
        fd = os.open(listing, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022:
                raise ShellUnavailable("the package allow list is not the operator's own file")
            text = stream.read(65_537).decode("utf-8")
        if len(text) > 65_536:
            raise ShellUnavailable("the package allow list is too long")
        return {_canonical(line) for line in (row.split("#", 1)[0].strip() for row in text.splitlines())
                if _PROJECT.fullmatch(line)}

    async def install(self, name):
        if not isinstance(name, str) or not _PROJECT.fullmatch(name):
            raise ValueError("give one package name, such as requests")
        project = _canonical(name)
        if project not in self.allowed():
            raise ValueError(f"{name} is not on the operator's package allow list")
        self._check_socket()
        capture = Capture(self.output_bytes)
        # Only the operator's wheelhouse, mounted read-only for this one container; no index, no network.
        command = ("python3 -m pip install --disable-pip-version-check --no-input --no-index --no-cache-dir "
                   f"--find-links /packages --target {PACKAGES} --upgrade {project}")
        code, timed_out = await self._attached(command, self.seconds, [capture], extra=[
            "--mount", f"type=bind,src={self.packages},dst=/packages,readonly,bind-propagation=rprivate"],
            networked=False)
        return {"package": project, "installed": code == 0 and not timed_out, "exit_code": code,
                "timed_out": timed_out, "where": PACKAGES} | capture.render()

    def deps_spec(self):
        return ToolSpec(DEPS, "Install a Python package from the operator's allow list into this workspace "
                              f"({PACKAGES}); shell.run and background jobs then find it with no setup. Packages "
                              "come only from the operator's own folder; anything not on the list is refused.",
                        {"name": 100}, DEPS_SCOPE, "allow", self.install, timeout=self.seconds + 30)

    # Background jobs: the same container, run while the seat keeps working.

    def job_specs(self):
        return [
            ToolSpec(START, "Start one Bash command as a background job in the same kind of disposable"
                            + (", networkless" if self.gateway is None else "") + " "
                            "container as shell.run, and return its job id at once. Use it for long test runs or "
                            f"builds while you keep working. At most {MAX_JOBS} jobs run at a time; every job is "
                            f"stopped when this task's run ends. timeout is optional, in seconds, up to "
                            f"{self.seconds} (the default).",
                     {"command": MAX_COMMAND, "timeout": self.seconds}, self.scope, "ask", self.start,
                     timeout=60, types={"timeout": "integer"}, optional=frozenset({"timeout"})),
            ToolSpec(OUTPUT, "Read a background job: whether it is still running, its exit code once finished, and "
                             "the output it printed since your last read of that job. wait is optional: up to "
                             f"{MAX_WAIT} seconds to wait for the job to finish first." + (
                                 f" Only for jobs started with {START}: {NAME} already returned its own output. "
                                 "Without job, it reads your newest one." if self.whole else ""),
                     {"job": 64, "wait": MAX_WAIT}, self.scope, "allow", self.output,
                     timeout=MAX_WAIT + 30, types={"wait": "integer"},
                     optional=frozenset({"wait", "job"} if self.whole else {"wait"})),
            ToolSpec(STOP, "Stop a background job and remove its container; returns its last unread output.",
                     {"job": 64}, self.scope, "allow", self.stop, timeout=60),
            ToolSpec(INPUT, "Type text into a running background job's standard input, as a person would at a "
                            "terminal; end a line with '\\n'. close is optional: true ends its input afterwards, "
                            "like Ctrl-D. Use it for programs that ask questions or read commands, then read "
                            f"the replies with {OUTPUT}. Up to {MAX_INPUT} bytes per call.",
                     {"job": 64, "text": MAX_INPUT, "close": 1}, self.scope, "ask", self.input,
                     timeout=30, types={"close": "boolean"}, optional=frozenset({"close"})),
        ]

    def _owner(self):
        caller = CALLER.get()
        if caller is None:
            raise ValueError("background jobs belong to a running task")
        return caller[0]

    def _job(self, job):
        found = self.jobs.get(job) if isinstance(job, str) else None
        if found is None or found.owner != self._owner():
            mine = self._mine() if self.whole else None
            raise ValueError("no such job for this task" + (
                "" if mine is None else "; its jobs: " + ", ".join(mine) if mine else
                f"; no background job was started. {NAME} runs a command and returns its output at once"))
        return found

    def _mine(self):
        """This task's own background jobs, oldest first."""
        owner = self._owner()
        return [name for name, job in self.jobs.items() if job.owner == owner]

    async def start(self, command, timeout=None):
        owner = self._owner()
        limit = self._limit(timeout)
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("give one non-empty Bash command without NUL characters")
        if sum(job.owner == owner and not job.task.done() for job in self.jobs.values()) >= MAX_JOBS:
            raise ValueError(f"at most {MAX_JOBS} background jobs run at a time; stop or finish one first")
        self._check_socket()
        identity = "job-" + uuid4().hex[:12]
        job = Job(owner, command, Capture(self.output_bytes))
        launched = asyncio.Event()
        job.task = asyncio.create_task(self._attached(command, limit, [job.fresh], launched, job=job))
        self.jobs[identity] = job  # registered first, so release() finds it even if this call is cancelled
        waiter = asyncio.ensure_future(launched.wait())
        try:
            await asyncio.wait({waiter, job.task}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if not launched.is_set():
            del self.jobs[identity]
            job.task.result()  # raises why it could not launch
        return {"job": identity, "running": not job.task.done()}

    async def output(self, job=None, wait=None):
        if job is None and self.whole:
            job = (self._mine() or [None])[-1]
        found = self._job(job)
        if wait is not None:
            if type(wait) is not int or not 1 <= wait <= MAX_WAIT:
                raise ValueError(f"wait must be 1 to {MAX_WAIT} seconds")
            await asyncio.wait({found.task}, timeout=wait)
        return {"job": job} | found.report()

    async def input(self, job, text, close=False):
        found = self._job(job)
        if not isinstance(text, str) or "\0" in text or len(text.encode("utf-8")) > MAX_INPUT:
            raise ValueError(f"give at most {MAX_INPUT} bytes of text without NUL characters")
        if type(close) is not bool:
            raise ValueError("close must be true or false")
        stdin = found.stdin
        if found.task.done() or stdin is None or stdin.is_closing():
            raise ValueError("this job is no longer reading input")
        data = text.encode("utf-8")
        try:
            stdin.write(data)
            await stdin.drain()
            if close:
                stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            raise ValueError("this job stopped reading input") from None
        return {"job": job, "written": len(data), "closed": close, "running": not found.task.done()}

    async def stop(self, job):
        found = self._job(job)
        if not found.task.done():
            found.stopped = True
            found.task.cancel()
            await asyncio.gather(found.task, return_exceptions=True)
        return {"job": job} | found.report()

    async def release(self, task_id):
        """Stop every job a task started; the engine calls this when the task's run ends.

        Returns False when the removal of any of the task's job containers was not
        confirmed, including a job that had already ended that way. The engine then leaves
        the task's lease unverified instead of reporting that its work stopped."""
        owned = [job for job in self.jobs.values() if job.owner == task_id]
        mine = [job for job in owned if not job.task.done()]
        for job in mine:
            job.stopped = True
            job.task.cancel()
        await asyncio.gather(*(job.task for job in mine), return_exceptions=True)
        for identity in [key for key, job in self.jobs.items() if job.owner == task_id]:
            del self.jobs[identity]
        if self.gateway is not None:  # the task's key stops working and every tunnel of it closes
            await self.gateway.revoke(task_id)
        return not any(job.unconfirmed() for job in owned)


class Capture:
    """Bounded head and tail of a byte stream; render() starts a fresh capture."""

    def __init__(self, limit):
        self.half = limit // 2
        self.head, self.tail, self.total = bytearray(), bytearray(), 0

    def feed(self, chunk):
        self.total += len(chunk)
        if len(self.head) < self.half:
            take = self.half - len(self.head)
            self.head.extend(chunk[:take])
            chunk = chunk[take:]
        self.tail.extend(chunk)
        del self.tail[:-self.half]

    def skip(self, count):
        """Count bytes that were dropped before they reached this capture (the solid room's spool)."""
        self.total += count

    def render(self):
        truncated = self.total > len(self.head) + len(self.tail)
        text = self.head.decode("utf-8", errors="replace")
        if truncated:
            text += f"\n[... {self.total - len(self.head) - len(self.tail)} bytes omitted ...]\n"
        text += self.tail.decode("utf-8", errors="replace")
        self.head, self.tail, self.total = bytearray(), bytearray(), 0
        return {"truncated": truncated, "output": text}


class Job:
    def __init__(self, owner, command, fresh):
        self.owner, self.command, self.fresh = owner, command, fresh
        self.task, self.stopped, self.stdin = None, False, None

    def unconfirmed(self):
        return (self.task.done() and not self.task.cancelled()
                and isinstance(self.task.exception(), ShellUnconfirmed))

    def report(self):
        result = {"running": not self.task.done(), "stopped": self.stopped}
        if self.task.done() and not self.task.cancelled():
            error = self.task.exception()
            if error is not None:
                result["error"] = type(error).__name__
            else:
                result["exit_code"], result["timed_out"] = self.task.result()
        return result | self.fresh.render()
