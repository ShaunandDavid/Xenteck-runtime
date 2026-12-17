"""The seat's shell in the solid room: the light shell's tools, served on the room machine.

shell.run, shell.start, shell.output, shell.input and shell.stop keep the names, fields, bounds
and time limits of shell_tool.ShellTool (P9 in docs/SOLID_ROOM.md), so the model and the
scoreboard see one seat. What changes is where a command runs: as the room's ordinary account,
in the room's workspace folder, through room_channel.RoomChannel (key-pinned SSH), never on the
operator's machine (P3, P4). There is no fallback: when the room is not configured, not
reachable or refused, the tool fails and nothing runs anywhere.

The scope is never shell:run. The light shell's commands have no network, which is why an open
seat may run them without asking (policy.WORKSPACE_INTERNAL). A room's network is its own
machine's business, so:
- a room whose settings make no claim (network "open") gets scope shell:room: every call that
  runs something asks the operator, open seat or not;
- a room whose settings say its network is closed, and whose probe from the room confirmed it
  (room_channel.RoomChannel.check), gets scope shell:room-closed, which an open seat may run
  without asking: its effects stay on the room machine, as the light shell's stay in the
  workspace, except what goes through the bench's allow-list gateway (gateway.py) when the
  operator configured one: HTTPS to the hosts the operator listed, every request recorded in the
  task's ledger. With no gateway, "closed" means nothing out at all.
Reading and stopping a job ask nothing, as in the light room.

With a gateway, every job is started with its task's gateway URL (https_proxy, http_proxy) and
the task's key is revoked, with every tunnel of it closed, when the task's run ends.

deps.install (run plan v7 A6, part 2) keeps the light tool's name, field, scope, risk and
contract: a package on the operator's allow list, from the operator's own wheelhouse folder on the
bench, into the workspace's .seat-packages/python, where every later command and job finds it
(PYTHONPATH, as in the light room's container). The wheelhouse stays on the bench; for each
install its wheels travel to a fresh folder in the room's workspace as data (the light room
mounts the same folder read-only), pip runs on the room with no index and no network, and the
folder is removed when pip ends.

Background jobs belong to the task that started them, at most MAX_JOBS at a time, and all are
stopped when that task's run ends (finished, cancelled, held or timed out). A job is stopped
with every process it started (the room's job supervisor); when the room does not confirm that,
the call raises RoomUnconfirmed (outcome_unknown) and release() returns False, so the engine
leaves the lease unverified for signed review, as it does for an unconfirmed container. Just
before a command or input is sent, the hold is checked again (governed_surface.check_connector).
"""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
import stat

from .governed_surface import check_connector
from .policy import ToolSpec
from .room_channel import PUT_BYTES, RoomChannel, RoomRefused, RoomUnavailable, RoomUnconfirmed, new_job_id
from .seat_agents import CALLER
from .shell_tool import (_PROJECT, _ROOT, DEFAULT_SECONDS, INPUT, MAX_COMMAND, MAX_INPUT, MAX_JOBS, MAX_SECONDS,
                         MAX_WAIT, NAME, OUTPUT, OUTPUT_BYTES, PACKAGES, START, STOP, Capture, Job, ShellTool,
                         _canonical)

SCOPE = "shell:room"
CLOSED_SCOPE = "shell:room-closed"
# The operator's wheelhouse, sent to the room for each install: at most this many wheels and bytes.
MAX_WHEELS = 64
WHEELS_BYTES = 33_554_432
ROOM_SECONDS = 30


class RoomJob(Job):
    """A light-room Job record whose process is a job on the room."""

    def __init__(self, owner, command, fresh, room_id):
        super().__init__(owner, command, fresh)
        self.room_id, self.closed = room_id, False

    def unconfirmed(self):
        return (self.task.done() and not self.task.cancelled()
                and getattr(self.task.exception(), "outcome_unknown", False))


class SolidShell:
    def __init__(self, channel, *, seconds=DEFAULT_SECONDS, output_bytes=OUTPUT_BYTES, gateway=None, packages=None,
                 workspace=None):
        """packages: the operator's wheelhouse folder on the bench (deps.install); workspace: the
        bench's workspace, which the wheelhouse must sit outside of, as in the light room."""
        if not isinstance(channel, RoomChannel):
            raise ValueError("the solid shell needs a room channel")
        if (gateway is None) != (channel.settings.gateway is None) or (
                gateway is not None and gateway.settings != channel.settings.gateway):
            raise ValueError("the solid shell's gateway is the one the room's settings name")
        if type(seconds) is not int or not 1 <= seconds <= MAX_SECONDS:
            raise ValueError(f"shell seconds must be 1 to {MAX_SECONDS}")
        if type(output_bytes) is not int or not 1_024 <= output_bytes <= 1_048_576:
            raise ValueError("invalid shell output limit")
        self.channel, self.seconds, self.output_bytes, self.gateway = channel, seconds, output_bytes, gateway
        self.scope = CLOSED_SCOPE if channel.settings.network == "closed" else SCOPE
        self.jobs = {}
        self.packages = None
        if packages is not None:
            packages = Path(packages).absolute()
            if packages.resolve() != packages or (workspace is not None
                                                  and packages.is_relative_to(workspace.root.resolve())):
                raise ValueError("the package folder must be a real folder outside the workspace")
            meta = packages.stat()
            if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022
                    or not _ROOT.fullmatch(str(packages))):
                raise ValueError("the package folder must be the operator's own and not writable by others")
            self.packages = packages

    @property
    def brief_room(self):
        """The room line of the open seat's working brief (seat_brief.room_line)."""
        network = ("its network is closed" if self.scope == CLOSED_SCOPE else
                   "its network is not stated closed, so each command waits for the operator's approval")
        if self.gateway is not None:
            hosts = self.gateway.settings.allow
            network += (" except HTTPS through the operator's gateway (already set as https_proxy) to " +
                        ", ".join(hosts[:6]) + (f" and {len(hosts) - 6} more" if len(hosts) > 6 else "") +
                        ", every request recorded" if hosts else
                        "; the operator's gateway lists no host, so nothing goes out")
        return ("Room: solid. Your shell runs Bash on a separate Linux machine as an ordinary account, in its "
                f"workspace folder, which persists and where your file tools work too; {network}. A tool not "
                "available in the solid room refuses every call.")

    def spec(self):
        return ToolSpec(NAME, "Run one Bash command on the solid room: a separate Linux machine where you work as "
                              "an ordinary account in its workspace folder, which is the working directory; "
                              "changes there persist. timeout is optional, in "
                              f"seconds, up to {self.seconds} (the default). Returns exit_code, timed_out, truncated "
                              "and the combined output.",
                        {"command": MAX_COMMAND, "timeout": self.seconds}, self.scope, "ask", self.run,
                        timeout=self.seconds + 30, types={"timeout": "integer"}, optional=frozenset({"timeout"}))

    def job_specs(self):
        return [
            ToolSpec(START, "Start one Bash command as a background job on the solid room, in the same workspace "
                            "folder as shell.run, and return its job id at once. Use it for long test runs or "
                            f"builds while you keep working. At most {MAX_JOBS} jobs run at a time; every job is "
                            f"stopped when this task's run ends. timeout is optional, in seconds, up to "
                            f"{self.seconds} (the default).",
                     {"command": MAX_COMMAND, "timeout": self.seconds}, self.scope, "ask", self.start,
                     timeout=60, types={"timeout": "integer"}, optional=frozenset({"timeout"})),
            ToolSpec(OUTPUT, "Read a background job: whether it is still running, its exit code once finished, and "
                             "the output it printed since your last read of that job. wait is optional: up to "
                             f"{MAX_WAIT} seconds to wait for the job to finish first.",
                     {"job": 64, "wait": MAX_WAIT}, self.scope, "allow", self.output,
                     timeout=MAX_WAIT + 30, types={"wait": "integer"}, optional=frozenset({"wait"})),
            ToolSpec(STOP, "Stop a background job and every process it started; returns its last unread output.",
                     {"job": 64}, self.scope, "allow", self.stop, timeout=60),
            ToolSpec(INPUT, "Type text into a running background job's standard input, as a person would at a "
                            "terminal; end a line with '\\n'. close is optional: true ends its input afterwards, "
                            "like Ctrl-D. Use it for programs that ask questions or read commands, then read "
                            f"the replies with {OUTPUT}. Up to {MAX_INPUT} bytes per call.",
                     {"job": 64, "text": MAX_INPUT, "close": 1}, self.scope, "ask", self.input,
                     timeout=30, types={"close": "boolean"}, optional=frozenset({"close"})),
        ]

    def _limit(self, timeout):
        if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= self.seconds):
            raise ValueError(f"timeout must be 1 to {self.seconds} seconds")
        return self.seconds if timeout is None else timeout

    @staticmethod
    def _command(command):
        if not isinstance(command, str) or not command.strip() or "\0" in command:
            raise ValueError("give one non-empty Bash command without NUL characters")
        if len(command.encode("utf-8")) > MAX_COMMAND:
            raise ValueError("shell command is too long")
        return command

    async def _proxy(self):
        """The calling task's gateway URL, or None with no gateway or outside a task (no network)."""
        caller = CALLER.get()
        if self.gateway is None or caller is None:
            return None
        await self.gateway.start()
        return self.gateway.proxy(caller[0], caller[1])

    async def _launch(self, command, limit, room_id, interactive, proxy=None):
        """Start the room job. A cancel that lands meanwhile lets the start finish, then stops
        it; a connection lost while the start was on its way stops whatever it may have started.
        A room that refused, or a room helper that answered with a reason, started nothing.
        The caller checks the hold (check_connector) in its own dispatch task first."""
        launch = asyncio.ensure_future(self.channel.start(command, limit, interactive=interactive, job=room_id,
                                                          proxy=proxy, packages=self.packages is not None))
        try:
            await asyncio.shield(launch)
        except asyncio.CancelledError:
            try:
                await launch
            except Exception:
                pass
            await self.channel.stop_confirmed(room_id)
            raise
        except RoomRefused:
            raise
        except RoomUnavailable:
            await self.channel.stop_confirmed(room_id)
            raise

    async def run(self, command, timeout=None):
        limit = self._limit(timeout)
        self._command(command)
        room_id = new_job_id()
        await self.channel.check()
        proxy = await self._proxy()
        check_connector()
        await self._launch(command, limit, room_id, interactive=False, proxy=proxy)
        capture = Capture(self.output_bytes)
        code, timed_out = await self.channel.follow(room_id, limit, [capture])
        return {"exit_code": code, "timed_out": timed_out} | capture.render()

    # deps.install: the light tool's contract, the wheelhouse sent to the room as data.

    allowed = ShellTool.allowed  # the operator's allow.txt, read with the light room's own rules

    def _wheels(self):
        """The operator's wheelhouse as data: every plain *.whl file of the operator's own, not
        writable by others, at most MAX_WHEELS files and WHEELS_BYTES in all."""
        wheels, total = [], 0
        for entry in sorted(os.scandir(self.packages), key=lambda entry: entry.name):
            if not entry.name.endswith(".whl"):
                continue
            meta = entry.stat(follow_symlinks=False)
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o022
                    or not _ROOT.fullmatch("/" + entry.name)):
                raise RoomRefused("the wheelhouse holds a wheel that is not the operator's own plain file")
            total += meta.st_size
            if len(wheels) >= MAX_WHEELS or meta.st_size > PUT_BYTES or total > WHEELS_BYTES:
                raise RoomRefused(f"the wheelhouse is larger than the solid room sends ({MAX_WHEELS} wheels, "
                                  f"{WHEELS_BYTES} bytes)")
            fd = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                data = stream.read(PUT_BYTES + 1)
            if len(data) != meta.st_size:
                raise RoomRefused("a wheel changed while it was read")
            wheels.append((entry.name, data))
        return wheels

    async def install(self, name):
        if self.packages is None:
            raise ValueError("no package folder is configured")
        if not isinstance(name, str) or not _PROJECT.fullmatch(name):
            raise ValueError("give one package name, such as requests")
        project = _canonical(name)
        if project not in self.allowed():
            raise ValueError(f"{name} is not on the operator's package allow list")
        wheels = self._wheels()
        room_id = new_job_id()
        folder = f".xenteck-wheels-{room_id[:16]}"
        await self.channel.check()
        check_connector()
        for wheel, data in wheels:
            try:
                await self.channel.put(f"{folder}/{wheel}", data, 0o644)
            except RoomRefused:
                raise
            except RoomUnavailable:
                raise RoomUnconfirmed("could not confirm what reached the room's workspace") from None
        # The light room's own pip command: only the operator's wheels, no index, no network.
        command = (f"trap 'rm -rf -- {folder}' EXIT; python3 -m pip install --disable-pip-version-check --no-input "
                   f"--no-index --no-cache-dir --find-links {folder} --target {PACKAGES} --upgrade {project}")
        check_connector()
        await self._launch(command, self.seconds, room_id, interactive=False)
        capture = Capture(self.output_bytes)
        code, timed_out = await self.channel.follow(room_id, self.seconds, [capture])
        return {"package": project, "installed": code == 0 and not timed_out, "exit_code": code,
                "timed_out": timed_out, "where": PACKAGES} | capture.render()

    def deps_spec(self):
        """The light tool's spec; its time limit gains ROOM_SECONDS for sending the wheels."""
        light = ShellTool.deps_spec(self)
        return replace(light, handler=self.install, timeout=light.timeout + ROOM_SECONDS)

    def _owner(self):
        caller = CALLER.get()
        if caller is None:
            raise ValueError("background jobs belong to a running task")
        return caller[0]

    def _job(self, job):
        found = self.jobs.get(job) if isinstance(job, str) else None
        if found is None or found.owner != self._owner():
            raise ValueError("no such job for this task")
        return found

    async def start(self, command, timeout=None):
        owner = self._owner()
        limit = self._limit(timeout)
        self._command(command)
        if sum(job.owner == owner and not job.task.done() for job in self.jobs.values()) >= MAX_JOBS:
            raise ValueError(f"at most {MAX_JOBS} background jobs run at a time; stop or finish one first")
        identity = "job-" + new_job_id()[:12]
        job = RoomJob(owner, command, Capture(self.output_bytes), new_job_id())
        await self.channel.check()
        proxy = await self._proxy()
        check_connector()
        launched = asyncio.ensure_future(self._launch(command, limit, job.room_id, interactive=True, proxy=proxy))
        job.task = launched  # registered first, so release() waits for a launch this call leaves behind
        self.jobs[identity] = job
        try:
            await asyncio.shield(launched)
        except BaseException:
            if not launched.done():
                launched.cancel()
            await asyncio.gather(launched, return_exceptions=True)
            if not launched.cancelled() and launched.exception() is None:
                # The room job started, but this call was cut short before it could be followed.
                job.task = asyncio.ensure_future(self.channel.stop_confirmed(job.room_id))
                await asyncio.gather(job.task, return_exceptions=True)
            if not job.unconfirmed():
                del self.jobs[identity]
            raise
        job.task = asyncio.create_task(self.channel.follow(job.room_id, limit, [job.fresh]))
        return {"job": identity, "running": not job.task.done()}

    async def output(self, job, wait=None):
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
        if found.task.done() or found.closed:
            raise ValueError("this job is no longer reading input")
        data = text.encode("utf-8")
        check_connector()
        try:
            await self.channel.input(found.room_id, data, close=close)
        except RoomRefused:
            raise
        except RoomUnavailable:
            raise RoomUnconfirmed("could not confirm whether the input reached the job") from None
        except Exception as exc:
            if "no longer reading input" in str(exc) or "not reading its input" in str(exc):
                raise ValueError("this job is no longer reading input") from None
            raise
        found.closed = close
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

        Returns False when the room did not confirm that every process of the task's jobs is
        gone, including a job that had already ended that way. With a gateway, the task's key is
        revoked and its tunnels closed first, so nothing of it reaches the network meanwhile."""
        if self.gateway is not None:
            await self.gateway.revoke(task_id)
        owned = [job for job in self.jobs.values() if job.owner == task_id]
        mine = [job for job in owned if not job.task.done()]
        for job in mine:
            job.stopped = True
            job.task.cancel()
        await asyncio.gather(*(job.task for job in mine), return_exceptions=True)
        for identity in [key for key, job in self.jobs.items() if job.owner == task_id]:
            del self.jobs[identity]
        return not any(job.unconfirmed() for job in owned)


class NoSolidRoomVersionYet(RuntimeError):
    """The tool has no solid-room version yet, so in the solid room it refuses (P5)."""


def refuse_outside_room(specs, keep):
    """P5: in the solid room, every tool not named in keep keeps its name and fields, says in its
    description that it refuses, and refuses every call. It never runs on the operator's machine
    and never falls back to the light room. The model sees the error code NoSolidRoomVersionYet."""
    refused = []
    for spec in specs:
        if spec.name in keep:
            refused.append(spec)
            continue

        async def refuse(*_args, **_kwargs):
            raise NoSolidRoomVersionYet("this tool has no solid-room version yet")

        refused.append(replace(spec, handler=refuse, description=(
            "Not available in the solid room yet: every call is refused (NoSolidRoomVersionYet). "
            + spec.description)))
    return refused
