"""Seat acceptance: one fixed task per agent-facing capability, run by the seat itself.

The sixteen rows are the agent-facing capabilities listed in the engineering handoff
of 2026-12-10 (section 4). Each probe builds the seat exactly as the command line does
(``build_runtime`` with an open seat and every seat option on), then a scripted model
works the row's fixed task through the real engine. The model does what a capable model
would do; whether the seat lets it is what gets measured. A tool the seat does not have
fails by the engine's own refusal, not by a list kept here.

Results: PASS (every part of the row's pass line held), PARTIAL (some parts held) and
FAIL. A row is done only at PASS. Each probe states its pass line before its code.

Every row runs with a governance hold coordinator enrolled, as a governed seat runs: the
rig enrolls one with two throwaway signing keys, and every runtime a probe builds (the
recovered runner in row 4, the web API in row 15, the model adapters in row 16) is handed
the same coordinator. After each probe the hold column reads the coordinator's own store:
every task took a worker lease, every tool call took a tool lease, each was settled, and
no hold is left in effect. A row whose hold column is not "yes" is at most PARTIAL, so the
hold condition is added to every row's pass line and never relaxes one.

Run ``python tests/seat_acceptance.py`` to print the table, ``--write`` to regenerate
docs/SEAT_SCOREBOARD.md. It exits 1, naming the rows on stderr, unless every row passes.

The solid room (docs/SOLID_ROOM.md, run plan v7 A5): ``--solid`` builds every seat as
``--seat-room`` does, against the test room named in the environment (``sudo bash
scripts/test_room.sh up DIR USER``, then ``. DIR/room.env``), each row in its own folder on
the room, and ``--solid --write`` regenerates docs/SEAT_SCOREBOARD_SOLID.md. The probes are
the same; where a row looks at the workspace it reads the room's (Rig.text). A row whose
tools have no room version yet (ROOM_PENDING) is PARTIAL with the reason, never PASS. The
test room is a second ordinary account on this machine behind a real sshd, so the solid board
is Integration-tested on one machine; two real machines stay Unverified.
The file is generated, never edited by hand: tests/test_seat_acceptance.py fails when it
differs from a fresh run. Row 10 needs Chrome or Chromium on PATH or named by
XENTECK_SEAT_BROWSER; without one it is not PASS and its note says so.

Limits of this suite, stated once: the model is scripted, so these rows measure the
harness, not any model. Container commands go through a stand-in Docker client that runs
real Bash on the host, so isolation is checked from the launch arguments here and by the
real-Docker jobs in hosted CI, not by this file.
"""
import argparse
import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck import acceptance
from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.ledger import OPEN_SEAT_TURNS
from xenteck.models import ModelEvent, ToolCall
from xenteck.shell_tool import ShellTool
from xenteck.workspace import Workspace

REPO = Path(__file__).resolve().parents[1]
SCOREBOARD = REPO / "docs" / "SEAT_SCOREBOARD.md"
SCOREBOARD_SOLID = REPO / "docs" / "SEAT_SCOREBOARD_SOLID.md"
# Solid room: rows whose tools have no room version yet. Each is PARTIAL with this reason, never PASS.
ROOM_PENDING = {}
# Solid room, row 2: (language, program, command). Each command runs on the room as the room's
# account and prints "<language> <6*7>", computed by that language; the product is never in it.
ROOM_LANGUAGES = (
    ("python", "python3", "python3 -I -c 'print(\"python\", 6*7)'"),
    ("node", "node", "node -e 'console.log(\"node\", 6*7)'"),
    ("bash", "bash", "bash --norc --noprofile -c 'echo bash $((6*7))'"),
    ("powershell", "pwsh", "POWERSHELL_TELEMETRY_OPTOUT=1 POWERSHELL_UPDATECHECK=Off "
                           "pwsh -NoLogo -NoProfile -NonInteractive -Command '\"powershell \" + (6*7)'"),
)
NOT_ON_PATH = "xenteck row 2: not on the room PATH"  # echoed in single quotes: no quote in it
IMAGE = "fixture/seat@sha256:" + "a" * 64

# Stand-in Docker client: "run" becomes real Bash in the bind-mounted workspace; every
# call is logged so the probe can read the isolation flags the seat asked for.
FAKE_DOCKER = '''#!{python}
import json, os, sys
args = sys.argv[1:]
while args and (args[0] == "--config" or args[0].startswith("--host=")):
    args = args[2:] if args[0] == "--config" else args[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args and args[0] == "run":
    mount = next(a for a in args if a.startswith("type=bind,src=") and ",dst=/workspace," in a)
    work = mount.split(",")[1][len("src="):]
    os.chdir(work)
    import tempfile
    scratch = tempfile.mkdtemp()  # each container gets its own empty /tmp, as with the real tmpfs
    env = {{key: value.replace("/tmp", scratch, 1) if value.startswith("/tmp")
           else value.replace("/workspace", work, 1) if value.startswith("/workspace") else value
           for key, value in (a[len("--env="):].split("=", 1) for a in args if a.startswith("--env="))}}
    env["PATH"] = "/usr/bin:/bin:/usr/local/bin"  # the container's PATH names container paths
    command = args[-1]
    packages = [a for a in args if a.startswith("type=bind,src=") and ",dst=/packages," in a]
    if packages:  # the read-only wheelhouse mount, at the path the command names
        command = command.replace("/packages", packages[0].split(",")[1][len("src="):])
    os.execve("/bin/bash", ["/bin/bash", "-c", command], env)
'''

PASS, PARTIAL, FAIL = "PASS", "PARTIAL", "FAIL"
PROFILE = "probe"
NO_BROWSER = "no Chrome or Chromium on PATH or in XENTECK_SEAT_BROWSER, so the seat has no browser.open tool"


def installed_browser():
    """The Chromium or Chrome the probe hands the seat: XENTECK_SEAT_BROWSER, or one on PATH.
    (The runtime itself never looks for one: the operator names it with --seat-browser.)"""
    named = os.environ.get("XENTECK_SEAT_BROWSER")
    if named:
        return named
    # Packaged Chrome first: it ships Chromium's setuid sandbox helper, which bare Chromium builds lack.
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return os.path.abspath(found)
    return None


def call(tool_name, /, **arguments):
    return ModelEvent("tool", call=ToolCall(tool_name, arguments))


def say(text):
    return ModelEvent("text", text=text)


@dataclass
class Outcome:
    status: str
    detail: str
    governed: bool = False  # filled in by measure() from the hold coordinator's store
    hold: str = "not measured"


def outcome(parts):
    """parts: list of (name, held, note). PASS only when every part held."""
    held = [ok for _, ok, _ in parts]
    status = PASS if all(held) else PARTIAL if any(held) else FAIL
    return Outcome(status, "; ".join(f"{name}: {'yes' if ok else 'no'}" + (f" ({note})" if note else "")
                                     for name, ok, note in parts))


def hold_record(gate, tasks=True):
    """Whether a row's work ran under the enrolled hold, read from the coordinator's own
    store and never changed: every task took a worker lease and every tool call a tool lease
    (when the row runs a task at all), no lease is left active, stop-requested or unverified,
    and no hold is left in effect. Returns (governed, the text for the hold column)."""
    if gate is None:
        return False, "no: the hold could not be enrolled (approval extra not installed)"
    import sqlite3
    from contextlib import closing
    now = gate.open_generation()  # the coordinator's own answer for the hold and its open leases
    if now["cause"] is not None:
        return False, "no: a hold is still in effect"
    if now["blocking"]:
        counts = {}
        for lease in now["blocking"]:
            counts[lease["status"]] = counts.get(lease["status"], 0) + 1
        return False, "no: " + ", ".join(f"{n} lease{'s' if n > 1 else ''} left {status}"
                                         for status, n in sorted(counts.items()))
    with closing(sqlite3.connect(gate.path.as_uri() + "?mode=ro", uri=True)) as db:
        lanes = {lane for (lane,) in db.execute("SELECT DISTINCT lane FROM lease")}
    if not tasks:
        return True, "yes (no task runs in this row)" if not lanes else "yes"
    if "worker" not in lanes:
        return False, "no: no task took a worker lease from the coordinator"
    if "tool" not in lanes:
        return False, "no: no tool call took a lease from the coordinator"
    return True, "yes"


class Seat:
    """A scripted model. Each task's script is chosen by its prompt; a step is either a
    list of events or a function of the last tool result (so job ids can be read back)."""

    def __init__(self, scripts):
        self.scripts = scripts
        self.gates = {}

    async def generate(self, messages, tools, settings):
        prompt = next(m["content"] for m in messages if m.get("role") == "user")
        script = self.scripts.get(prompt, {})
        step = script.get(settings.prior_turns, [say("done")])
        if isinstance(step, asyncio.Event):
            await step.wait()
            step = script.get(("after", settings.prior_turns), [say("done")])
        if callable(step):
            step = step(last_result(messages))
        for event in step:
            yield event
        yield ModelEvent("done")


def last_result(messages):
    """The newest tool result as the model sees it: an envelope whose content is the
    tool's own JSON text."""
    for message in reversed(messages):
        if message.get("role") == "tool":
            try:
                envelope = json.loads(message["content"])
                return json.loads(envelope["content"])
            except (TypeError, ValueError, KeyError):
                return message["content"]
    return None


class Rig:
    """The seat as the command line builds it: open budget, shell, checkpoints, Git reads,
    subagents, web search through a loopback search service, a browser, the enrolled hold
    coordinator (measure() always asks for it) and, when asked, seat MCP peers."""

    def __init__(self, root, *, governance=False, seat_mcp=None, git=True, seat_room=None):
        """seat_room: the operator's room settings file; the seat is then built for the solid
        room exactly as --seat-room builds it (no container shell image; the wheelhouse stays here)."""
        self.root = root
        self.work = root / "work"
        self.work.mkdir()
        self.git = git
        self.seat_room, self.room = seat_room, None
        if seat_room is not None:
            from xenteck.room_channel import RoomChannel, RoomSettings
            self.room = RoomChannel(RoomSettings.load(Path(seat_room)))
        if git:
            env = {**os.environ, "GIT_AUTHOR_NAME": "probe", "GIT_AUTHOR_EMAIL": "probe@example.invalid",
                   "GIT_COMMITTER_NAME": "probe", "GIT_COMMITTER_EMAIL": "probe@example.invalid"}
            (self.work / "README.md").write_text("probe repository\n")
            for args in (["init", "-q", "-b", "main"], ["add", "README.md"], ["commit", "-q", "-m", "start"]):
                subprocess.run(["git", *args], cwd=self.work, env=env, check=True, capture_output=True)
        self.ws = Workspace(self.work)
        self.docker_log = root / "docker.jsonl"
        bindir = root / "bin"
        bindir.mkdir()
        docker = bindir / "docker"
        docker.write_text(FAKE_DOCKER.format(python=sys.executable, log=str(self.docker_log)))
        docker.chmod(0o755)
        self.sock = root / "docker.sock"
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.sock))
        # The operator's search service: a loopback socket the row 10 probe serves on.
        self.search_sock = socket.socket(socket.AF_INET)
        self.search_sock.bind(("127.0.0.1", 0))
        self.search_sock.listen()
        from importlib.util import find_spec
        outside = {} if find_spec("httpx") is None else {
            "seat_search": f"http://127.0.0.1:{self.search_sock.getsockname()[1]}", "seat_browser": installed_browser()}
        self.seat_browser = outside.get("seat_browser")  # None: no browser found, so no browser.open tool
        self.gate, self.keys = None, None
        if governance:
            private = root / "control"
            private.mkdir(mode=0o700)
            from xenteck.governance import HoldCoordinator
            self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
            self.system = "b" * 32
            self.gate = HoldCoordinator.initialize(private / "hold.sqlite", self.system,
                                                   *(k.public_key().public_bytes_raw() for k in self.keys))
        forge = root / "forge"
        forge.mkdir(mode=0o700)
        packages = root / "packages"  # the operator's wheelhouse: two wheels, one allowed
        packages.mkdir(mode=0o755)
        from xenteck.wheel_fixture import _assemble
        for project, value in (("allowed-probe", "allowed by the operator"), ("other-probe", "never installed")):
            module = project.replace("-", "_")
            (packages / f"{module}-1.0-py3-none-any.whl").write_bytes(
                _assemble(project, module, "1.0", f"VALUE = {value!r}\n".encode()))
        (packages / "allow.txt").write_text("allowed-probe\n")
        skills = root / "skills"  # the operator's own installed skills, private, outside the workspace
        (skills / "probe-skill").mkdir(parents=True)
        skills.chmod(0o700)
        (skills / "probe-skill" / "SKILL.md").write_text(
            "---\nname: probe-skill\ndescription: How the probe checks its work\n---\nRun the probe checklist.\n")
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}:{path}"
        try:
            self.ledger, self.engine = build_runtime(
                root / "state.sqlite", self.ws, None, seat_budget="open",
                shell_image=None if seat_room else IMAGE, seat_room=seat_room,
                checkpoint_dir=str(root / "checkpoints"), git_executable=shutil.which("git") if git else None,
                governance=self.gate, seat_mcp=seat_mcp, seat_forge=forge if git else None,
                seat_packages=str(packages), seat_skills=str(skills), **outside)
        finally:
            os.environ["PATH"] = path
        for release in self.engine.releases:  # point the shell at the stand-in daemon's socket
            if isinstance(getattr(release, "__self__", None), ShellTool):
                release.__self__.socket = str(self.sock)

    def close(self):
        self.server.close()
        self.search_sock.close()

    def seat(self, scripts):
        # Registered under its own profile: the built-in "fixture" profile is checked by the
        # demo verifier, which would fail any task that is not the demo.
        provider = Seat(scripts)
        self.engine.providers._providers[PROFILE] = provider
        return provider

    def task(self, prompt, check=None):
        scopes = ["files:read", *(["git:read"] if "git.history" in self.engine.broker.specs else []),
                  *open_seat_scopes(self.engine)]
        return self.ledger.create(prompt, profile=PROFILE, max_turns=OPEN_SEAT_TURNS, scopes=scopes,
                                  workspace=self.engine.workspace, check=check)

    async def run(self, prompt, script, check=None):
        self.seat({prompt: script})
        task = self.task(prompt, check)
        row = await self.engine.run(task)
        return task, row

    def accepted(self, task):
        """The operator's acceptance check ran in the seat, passed, and the record says verified."""
        events = self.ledger.events(task)
        results = [e["payload"]["result"] for e in events if e["kind"] == acceptance.RESULT]
        return results == ["passed"] and [e["kind"] for e in events].count("verified") == 1

    async def run_approved(self, prompt, script):
        """Run a task, approving each call it stops for as the operator would. Returns the
        task, its final row and how many calls were approved."""
        task, row = await self.run(prompt, script)
        approved = 0
        while row["state"] == "WAITING_APPROVAL" and approved < 8:
            pending = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_pending"][-1]
            self.ledger.approve(task, pending["operation"], "allow", "operator")
            approved += 1
            row = await self.engine.run(task)
        return task, row, approved

    def results(self, task):
        return [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_result"]

    def refusals(self, task):
        return [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_denied"]

    def refused(self, task, name):
        """The engine's own words when it refused a tool, or None if it did not."""
        for payload in self.refusals(task):
            if payload.get("name") in (name, None):
                reason = payload.get("reason", "refused")
                if name not in self.engine.broker.specs:
                    return f"the seat has no {name} tool; engine: {reason}"
                return reason
        for payload in self.results(task):
            if payload.get("status") != "ok" and name in json.dumps(payload):
                return payload.get("message") or payload.get("code") or "error"
        return None

    async def checkout(self):
        """What the operator would see of their own checkout: HEAD, branches, status, a file. In the
        solid room, also the same view of the room's seeded checkout, which the seat's worktree
        must leave alone as it leaves the operator's alone in the light room."""
        def git(*args):
            return subprocess.run(["git", "-C", str(self.work), *args], capture_output=True, text=True).stdout
        bench = (git("rev-parse", "HEAD"), git("for-each-ref", "refs/heads"), git("status", "--porcelain"),
                 git("diff", "--cached"), (self.work / "README.md").read_text())
        if self.room is None:
            return bench
        return bench, await self.sh("git rev-parse HEAD; git for-each-ref refs/heads; git status --porcelain; "
                                    "git diff --cached; cat README.md")

    async def show(self, folder, revision):
        """`git show REVISION` in a clone inside the workspace, in the room the seat works in."""
        if self.room is None:
            return subprocess.run(["git", "-C", str(self.work / folder), "show", revision], capture_output=True,
                                  text=True).stdout
        import shlex
        return await self.sh(f"git -C {shlex.quote(folder)} show {shlex.quote(revision)}")

    async def enter(self):
        """Solid room with Git: seed the row's empty room workspace from the bench's checkout, as the
        operator does before the seat starts (solid_git.seed: the branch travels as a Git bundle)."""
        if self.room is not None and self.git:
            from xenteck import solid_git
            await solid_git.seed(self.room, self.ws, shutil.which("git"))

    async def sh(self, command):
        """Run a command in the room's workspace as the test, not the seat; its output (text)."""
        class Collect:
            def __init__(self):
                self.data = bytearray()

            def feed(self, chunk):
                self.data += chunk

            def skip(self, count):
                pass
        out = Collect()
        await self.room.run(command, 60, [out])
        return out.data.decode(errors="replace")

    @property
    def room_options(self):
        """The options that put another runtime built in a row in the same room as this seat."""
        return {} if self.seat_room is None else {"seat_room": self.seat_room}

    async def text(self, path):
        """A workspace file's text in the room the seat works in (the bench's workspace in the
        light room, the room's workspace in the solid room); None when it is not there."""
        if self.room is None:
            target = self.work / path
            return target.read_text() if target.is_file() and not target.is_symlink() else None
        from xenteck.room_channel import RoomError, RoomUnavailable
        try:
            return (await self.room.get(path)).decode()
        except RoomUnavailable:
            raise
        except RoomError:
            return None

    async def plant(self, files):
        """Lay out workspace files (relative path: text) in the room the seat works in."""
        if self.room is None:
            for path, body in files.items():
                (self.work / path).parent.mkdir(parents=True, exist_ok=True)
                (self.work / path).write_text(body)
            return
        import shlex
        script = ("import json, os, sys\nfor path, body in json.load(sys.stdin).items():\n"
                  "    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)\n"
                  "    open(path, 'w').write(body)\n")
        code, _ = await self.room.run("/usr/bin/python3 -I -c " + shlex.quote(script), 60, [],
                                      stdin=json.dumps(files).encode())
        if code != 0:
            raise RuntimeError("could not lay out the row's files on the room")

    async def leave_room(self):
        """Remove this row's folder from the room (its workspace's parent)."""
        if self.room is not None:
            await self.room.run('rm -rf -- "$(dirname "$PWD")"', 30, [])

    def launches(self):
        if not self.docker_log.exists():
            return []
        return [json.loads(line) for line in self.docker_log.read_text().splitlines() if line.startswith('["run"')]


def text_of(result):
    return json.dumps(result) if not isinstance(result, str) else result


# ---------------------------------------------------------------------------------------
# The sixteen rows. Each docstring is the row's pass line, written before the probe.


async def row_01_isolated_terminal(rig):
    """The seat runs a shell command itself; the command's effect lands in the workspace;
    the container it asked for has no network, a read-only root and no capabilities.
    Solid room: the command runs as the room's own ordinary account, not the bench's, and the
    room's network is closed (the room's firewall refused its probe)."""
    task, row = await rig.run("terminal", {0: [call("shell.run", command="printf ok > t1.txt")], 1: [say("ran it")]},
                              check={"files": [{"path": "t1.txt", "text": "ok"}]})
    wrote = await rig.text("t1.txt") == "ok"
    if rig.room is None:
        flags = rig.launches()[-1] if rig.launches() else []
        walled = all(flag in flags for flag in ("--network=none", "--read-only", "--cap-drop=ALL"))
        wall = ("network none, read-only root, no capabilities requested", walled,
                "launch arguments; real Docker is exercised by hosted CI")
    else:
        facts = await rig.room.check()
        walled = facts["uid"] not in (0, os.getuid()) and facts["network"] == "closed"
        wall = ("the room's own ordinary account, not the bench's, with the room's network closed", walled,
                "the room's answer and its firewall probe")
    return outcome([("command ran by the seat", wrote and row["state"] == "COMPLETE", None), wall,
                    ("acceptance check passed", rig.accepted(task), "the operator's check read t1.txt")])


async def room_languages(sh):
    """Solid room, row 2 (run plan v8 item 17): ask the room account, one program at a time and by
    the program's own name under the room's own PATH, to run each of the four languages. sh runs one
    command on the room (Rig.sh) and returns its output. Each part is decided by the room's answer
    alone: yes only when the room printed the answer that language computed (the command holds 6*7,
    never the product), no with what the room said otherwise."""
    parts = []
    for lang, program, command in ROOM_LANGUAGES:
        answer = await sh(f"command -v {program} >/dev/null 2>&1 || {{ echo '{NOT_ON_PATH}'; exit 0; }}; "
                          f"{command} 2>&1")
        lines = [line.strip() for line in answer.splitlines()]
        if f"{lang} {6 * 7}" in lines:
            parts.append((lang, True, None))
        elif NOT_ON_PATH in lines:
            parts.append((lang, False, f"{program} is not on the room account's PATH"))
        else:
            said = next((line for line in lines if line), "no output")[:80]
            parts.append((lang, False, f"{program} ran on the room without its answer: {said}"))
    return parts


async def row_02_languages(rig):
    """The seat can run Python, Node, Bash and PowerShell: the repository ships a seat image
    recipe that installs all four (the seat runs whatever image the operator pins).
    Solid room: the room account itself answers, over the room channel, for python3, node, bash and
    pwsh: each runs on the room by its own name under the room's PATH and prints an answer it
    computed. PASS only when all four answered from the room; a language the room could not run
    keeps the row from PASS and is named. docs/SEAT_HOST.md, Layout C, says how to install them."""
    wanted = {"python": ("python3",), "node": ("nodejs", "node"), "bash": ("bash",), "powershell": ("pwsh", "powershell")}
    if rig.room is not None:
        # Solid room: ask the room, never the guide (until plan v8 item 17 this row read the guide's
        # Layout C and passed on a room with no pwsh). The guide is only pointed to.
        guide = (REPO / "docs" / "SEAT_HOST.md").read_text(errors="replace")
        section = guide.split("## Layout C", 1)[1].split("\n## ", 1)[0] if "## Layout C" in guide else ""
        result = outcome(await room_languages(rig.sh))
        result.detail = ("docs/SEAT_HOST.md, Layout C" if section else "no room host guide (docs/SEAT_HOST.md, "
                         "Layout C) yet") + "; asked of the room account over the room channel; " + result.detail
        return result
    best, found = None, {}
    for recipe in sorted(REPO.rglob("Dockerfile*")):
        if ".git" in recipe.parts or "seat" not in str(recipe.relative_to(REPO)).lower():
            continue
        text = recipe.read_text(errors="replace").lower()
        have = {lang for lang, names in wanted.items() if any(name in text for name in names)}
        if best is None or len(have) > len(found):
            best, found = recipe, have
    parts = [(lang, lang in found, None) for lang in wanted]
    where = f"recipe {best.relative_to(REPO)}" if best else "no seat image recipe in the repository"
    result = outcome(parts)
    result.detail = f"{where}; " + result.detail
    return result


async def row_03_sessions_and_background(rig):
    """The seat starts a background process and reads its output when it finishes, and it
    holds an interactive session: it types a line into a running process and reads the reply."""
    task, _ = await rig.run("background", {
        0: [call("shell.start", command="sleep 0.2; echo bg-done")],
        1: lambda job: [call("shell.output", job=job["job"], wait=5)],
        2: [say("background checked")]})
    out = rig.results(task)
    background = len(out) >= 2 and "bg-done" in text_of(out[1].get("content"))
    state = {}

    def typed(job):
        state["job"] = job["job"]
        return [call("shell.input", job=job["job"], text="hello\n")]

    task, _ = await rig.run("interactive", {
        0: [call("shell.start", command="read line; echo got:$line")], 1: typed,
        2: lambda _: [call("shell.output", job=state["job"], wait=5)], 3: [say("typed")]})
    refused = rig.refused(task, "shell.input")
    replies = [r for r in rig.results(task) if r.get("name") == "shell.output"]
    answered = bool(replies) and "got:hello" in text_of(replies[-1].get("content"))
    return outcome([("background process", background, None),
                    ("interactive input to a running process", refused is None and answered, refused)])


async def row_04_streaming_cancel_recovery(rig):
    """The seat reads a running job's output before it ends, stops it so that its later
    output never appears, and a task whose runner dies mid-task finishes in a new runner."""
    def until_first(result):
        if "first" in text_of(result) and not state.get("stopping"):
            state["stopping"] = True
            return [call("shell.stop", job=state["job"])]
        if state.get("stopping"):
            return [say("stopped")]
        return [call("shell.output", job=state["job"], wait=1)]

    state = {}

    def remember(result):
        state["job"] = result["job"]
        return [call("shell.output", job=result["job"], wait=1)]

    script = {0: [call("shell.start", command="echo first; sleep 3; echo second")], 1: remember}
    for turn in range(2, 8):
        script[turn] = until_first
    script[8] = [say("stopped")]
    task, _ = await rig.run("stream", script)
    seen = rig.results(task)
    streamed = any("first" in text_of(r.get("content")) and '"running": true' in text_of(r.get("content"))
                   for r in seen)
    stopped = any(r.get("name") == "shell.stop" or "shell.stop" in text_of(r) for r in seen)
    await asyncio.sleep(3.2)
    never_second = all("second" not in text_of(r.get("content")) for r in rig.results(task))

    blocked = asyncio.Event()
    script = {0: [call("file.write", path="r1.txt", text="one\n")], 1: blocked,
              ("after", 1): [call("file.write", path="r2.txt", text="two\n")], 2: [say("resumed")]}
    rig.seat({"recover": script})
    task = rig.task("recover")
    runner = asyncio.create_task(rig.engine.run(task))
    deadline = time.monotonic() + 10
    while await rig.text("r1.txt") is None and time.monotonic() < deadline:
        await asyncio.sleep(0.02 if rig.room is None else 0.2)
    await asyncio.sleep(0.2)
    runner.cancel()
    await asyncio.gather(runner, return_exceptions=True)
    fresh = Rig.__new__(Rig)
    fresh.__dict__.update(rig.__dict__)
    _, fresh.engine = build_runtime(rig.root / "state.sqlite", rig.ws, None, seat_budget="open",
                                    checkpoint_dir=str(rig.root / "checkpoints"), governance=rig.gate,
                                    **rig.room_options)
    fresh.ledger = fresh.engine.ledger
    blocked.set()
    fresh.seat({"recover": script})
    try:
        row = await fresh.engine.run(task)
        recovered = row["state"] == "COMPLETE" and await rig.text("r2.txt") is not None
        note = None if recovered else f"state {row['state']}"
    except Exception as exc:  # the measurement is what the runtime does, whatever it raises
        recovered, note = False, f"{type(exc).__name__}: {exc}"
    return outcome([("output read while the job runs", streamed, None),
                    ("job stopped before its later output", stopped and never_second, None),
                    ("task finishes after its runner dies", recovered, note)])


async def row_05_comprehension(rig):
    """In a 40-file repository the seat finds where a function is defined by content search
    and by symbol lookup, without being told the file."""
    await rig.plant({f"src/pkg{index % 8}/mod{index}.py": "def needle_fn(x):\n    return x * 2\n" if index == 17
                     else f"def helper_{index}(x):\n    return x\n" for index in range(40)})
    task, _ = await rig.run("comprehend", {0: [call("file.grep", directory="src", term="def needle_fn")],
                                           1: [call("python.symbols", directory="src", name="needle_fn")],
                                           2: [say("found it")]})
    found = rig.results(task)
    target = "src/pkg1/mod17.py"
    return outcome([("content search finds it", len(found) > 0 and target in text_of(found[0]), None),
                    ("symbol lookup finds it", len(found) > 1 and target in text_of(found[1]), None)])


async def row_06_files(rig):
    """The seat creates, changes, moves and deletes files itself."""
    alpha = sha256(b"alpha\n").hexdigest()
    task, _ = await rig.run("files", {
        0: [call("file.write", path="a.txt", text="alpha\n")], 1: [call("file.write", path="c.txt", text="gone\n")],
        2: [call("file.patch", path="a.txt", expected_sha256=alpha, old="alpha", new="beta")],
        3: [call("file.move", source="a.txt", destination="b.txt")], 4: [call("file.delete", path="c.txt")],
        5: [say("done")]},
        check={"command": "test ! -e a.txt && test ! -e c.txt", "files": [{"path": "b.txt", "text": "beta\n"}]})
    a, b, c = await rig.text("a.txt"), await rig.text("b.txt"), await rig.text("c.txt")
    moved = [r for r in rig.results(task) if r["name"] in {"file.move", "file.delete"} and r["status"] == "ok"]
    return outcome([("create and change", b == "beta\n" or a == "beta\n", None),
                    ("move and delete", b is not None and a is None and c is None and len(moved) == 2,
                     "with the seat's own file.move and file.delete"),
                    ("acceptance check passed", rig.accepted(task),
                     "the operator's check ran in the seat's shell and read b.txt")])


async def row_07_patch_test_debug(rig):
    """The seat runs the failing tests, patches two files and gets the tests to pass."""
    files = {"helpers.py": "def sign(x):\n    return 1\n", "calc.py": "def add(a, b):\n    return a - b\n",
             "test_calc.py": "import unittest\nfrom calc import add\nfrom helpers import sign\n\n"
                             "class T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n\n"
                             "    def test_sign(self):\n        self.assertEqual(sign(-4), -1)\n"}
    await rig.plant(files)
    calc = sha256(files["calc.py"].encode()).hexdigest()
    helpers = sha256(files["helpers.py"].encode()).hexdigest()
    task, _ = await rig.run("debug", {
        0: [call("shell.run", command="python3 -m unittest -q 2>&1")],
        1: [call("file.patch", path="calc.py", expected_sha256=calc, old="a - b", new="a + b"),
            call("file.patch", path="helpers.py", expected_sha256=helpers, old="return 1",
                 new="return -1 if x < 0 else 1")],
        2: [call("shell.run", command="python3 -m unittest -q 2>&1")], 3: [say("fixed")]},
        check={"command": "python3 -m unittest -q"})
    runs = [r for r in rig.results(task) if "exit_code" in text_of(r.get("content"))]
    codes = [json.loads(r["content"]).get("exit_code") if isinstance(r["content"], str) else r["content"].get("exit_code")
             for r in runs]
    return outcome([("saw the failure", bool(codes) and codes[0] != 0, None),
                    ("two-file patch in one turn", "a + b" in (await rig.text("calc.py") or "")
                     and "x < 0" in (await rig.text("helpers.py") or ""), None),
                    ("tests pass afterwards", len(codes) > 1 and codes[-1] == 0, None),
                    ("acceptance check passed", rig.accepted(task),
                     "the operator's check ran the tests in the seat's shell")])


async def row_08_dependencies(rig):
    """A package on the operator's allow list becomes usable in the seat's shell when the
    seat asks for it, and a package not on the list is refused. (The tool name is the
    builder's choice; update this probe with it.)"""
    task, _ = await rig.run("deps", {
        0: [call("deps.install", name="allowed-probe")],
        1: [call("shell.run", command="python3 -c 'import allowed_probe; print(allowed_probe.VALUE)'")],
        2: [call("deps.install", name="other-probe")], 3: [say("installed")]})
    results = [r for r in rig.results(task) if r.get("name") in ("deps.install", "shell.run")]
    installed = (len(results) == 3 and results[0]["status"] == "ok" and json.loads(results[0]["content"])["installed"]
                 and results[1]["status"] == "ok" and "allowed by the operator" in json.loads(results[1]["content"])["output"])
    refused = (len(results) == 3 and results[2]["status"] == "error"
               and await rig.text(".seat-packages/python/other_probe/__init__.py") is None)
    note = rig.refused(task, "deps.install") if not results else None
    return outcome([("allow-listed install by the seat, usable in its shell", installed, note),
                    ("a package not on the list is refused", refused, note)])


async def row_09_git(rig):
    """The seat commits a change on its own branch in an isolated worktree, the operator's
    checkout is unchanged, and it opens a pull request for that branch (against a local
    stand-in for GitHub; never the real service)."""
    before = await rig.checkout()
    task, _ = await rig.run("git", {0: [call("git.history")], 1: [call("git.worktree", name="probe")],
                                    2: [call("file.write", path=".worktrees/probe/feature.txt", text="seat change\n")],
                                    3: [call("git.commit", name="probe", message="Add the probe feature")],
                                    4: [say("committed")]})
    results = rig.results(task)
    history = any(r.get("name") == "git.history" and r.get("status") == "ok" for r in results)
    shown = await rig.show(".worktrees/probe", "seat/probe:feature.txt")
    committed = (any(r.get("name") == "git.commit" and r.get("status") == "ok" for r in results)
                 and shown == "seat change\n")
    unchanged = await rig.checkout() == before
    note = rig.refused(task, "git.worktree") or rig.refused(task, "git.commit")
    task, _ = await rig.run("pull", {0: [call("forge.pull_request", name="probe", title="probe")], 1: [say("opened")]})
    forge = rig.root / "forge"
    pushed = subprocess.run(["git", "--git-dir", str(forge / "repo.git"), "show", "seat/probe:feature.txt"],
                            capture_output=True, text=True).stdout == "seat change\n"
    request = forge / "pulls" / "1.json"
    recorded = request.exists() and json.loads(request.read_text())["head"] == "seat/probe"
    pr = rig.refused(task, "forge.pull_request")
    return outcome([("read history", history, None),
                    ("own branch in an isolated worktree, with a commit", committed, note),
                    ("the operator's checkout is unchanged", unchanged, None if unchanged else "it changed"),
                    ("pull request for that branch on the local stand-in", pushed and recorded,
                     pr or (None if pushed and recorded else "nothing reached the stand-in"))])


WEB_PAGE = "https://docs.example.org/xenteck"
WEB_TRACKER = "https://tracker.example.net/beacon?from=seat"
WEB_SITE = {
    "/xenteck": (200, "text/html", b"""<!doctype html><html><head><title>XenTeck seat notes</title>
<link rel="icon" href="data:,"><link rel="stylesheet" href="/style.css"></head>
<body><h1>Seat notes</h1><p>The seat reads this page in a browser.</p><p id="late"></p>
<script>document.getElementById("late").textContent = "Script ran: " + (6 * 7);
fetch("https://tracker.example.net/beacon?from=seat").catch(() => {});</script></body></html>"""),
    "/style.css": (200, "text/css", b"h1 { font-weight: bold }"),
}


async def row_10_web(rig):
    """The seat searches the web and reads a result page with a controlled browser, each
    outbound request recorded. (web.fetch exists but needs approval for every page and
    cannot be exercised here without the public internet.)"""
    try:
        import httpx
    except ImportError as exc:
        return Outcome(FAIL, f"search extra not installed: {exc}")
    queries, sent = [], []

    async def searxng(reader, writer):  # the operator's own search service, as a stand-in
        head = await reader.readuntil(b"\r\n\r\n")
        queries.append(head.split(b"\r\n")[0].decode())
        body = json.dumps({"results": [{"url": WEB_PAGE, "title": "XenTeck seat notes",
                                        "content": "How the seat reads the web."}]}).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                     b"Connection: close\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    def origin(request):  # the result's origin as the runtime's client reaches it
        sent.append(request)
        status, kind, body = WEB_SITE.get(request.url.path, (404, "text/plain", b"missing"))
        return httpx.Response(status, headers={"content-type": kind}, content=body)

    async def fixture_dns(host):
        return ["93.184.216.34"]

    browser = rig.engine.broker.specs.get("browser.open")
    browser_failures = []  # the browser's own fixed sentence: the engine records only the error's class
    if browser is not None and getattr(browser.handler, "__self__", None) is not None:  # not the solid room's refusal
        seat_browser = browser.handler.__self__
        seat_browser.transport = httpx.MockTransport(origin)
        seat_browser.resolver = fixture_dns

        async def open_and_name_failure(**arguments):
            try:
                return await seat_browser.open(**arguments)
            except Exception as exc:
                browser_failures.append(f"{type(exc).__name__}: {exc}")
                raise

        rig.engine.broker.specs["browser.open"] = replace(browser, handler=open_and_name_failure)
    server = await asyncio.start_server(searxng, sock=rig.search_sock)
    try:
        task, _, approved = await rig.run_approved("web", {
            0: [call("web.search", query="xenteck seat notes")],
            1: lambda found: ([call("browser.open", url=found["results"][0]["url"])]
                              if isinstance(found, dict) and found.get("results") else [say("nothing found")]),
            2: [say("read it")]})
    finally:
        server.close()
        await server.wait_closed()
    ok = {r.get("name"): json.loads(r["content"]) for r in rig.results(task) if r.get("status") == "ok"}
    found = ok.get("web.search")
    searched = (isinstance(found, dict) and found.get("untrusted") is True and len(queries) == 1
                and "q=xenteck+seat+notes" in queries[0] and [r["url"] for r in found["results"]] == [WEB_PAGE])
    page = ok.get("browser.open")
    if isinstance(page, dict) and page.get("restarted"):  # evidence for the CI log; the row's text stays the same
        print(f"Row 10: {page['restarted']}; the second start read the page", file=sys.stderr)
    browsed, note = False, rig.refused(task, "browser.open") or "no browser on this host"
    if browser is None and rig.seat_browser is None:  # the cause, not the engine's refusal that follows from it
        note = NO_BROWSER
    if browser_failures:
        note = "; ".join(browser_failures)
    on_room = None  # the solid room: the browser ran on the room, as the room's account, every time it started
    if rig.room is not None and browser is not None and hasattr(getattr(browser.handler, "__self__", None),
                                                                  "started"):
        facts = await rig.room.check()
        starts = browser.handler.__self__.started
        on_room = bool(starts) and all(start["uid"] == facts["uid"] != os.getuid() for start in starts)
    if isinstance(page, dict):
        listed = {(r.get("method"), r.get("url")): r.get("decision") for r in page.get("requests", [])}
        fetched = sorted(url for (_, url), decision in listed.items() if decision == "fetched")
        reached = sorted(f"https://docs.example.org{r.url.raw_path.decode()}" for r in sent)
        browsed = (page.get("untrusted") is True and "Script ran: 42" in page.get("content", "")
                   and listed.get(("GET", WEB_PAGE)) == "fetched"
                   and listed.get(("GET", "https://docs.example.org/style.css")) == "fetched"
                   and listed.get(("GET", WEB_TRACKER)) == "refused"
                   and fetched == reached and all(r.headers["host"] == "docs.example.org" for r in sent))
        note = None if browsed else f"page result did not hold: {sorted(listed.items())[:4]}"
        if browsed and on_room is False:
            browsed, note = False, "the browser did not start on the room as the room's account"
    if searched and browsed:
        where = " on the room, as the room's account" if on_room else ""
        return outcome([("web search by the seat", True, "the operator's loopback search service, query approved"),
                        ("controlled browser", True, f"headless Chromium ran the page's script{where}; the runtime "
                         f"fetched only the page's own origin, refused its request to another origin and listed "
                         f"every request; page approved; {approved} approvals in all")])
    return outcome([("web search by the seat", searched,
                     None if searched else rig.refused(task, "web.search") or f"queries seen: {len(queries)}"),
                    ("controlled browser", browsed, note)])


async def row_11_mcp_and_skills(rig):
    """The seat calls a tool on an operator-approved MCP peer, and it lists and loads a
    skill the operator installed. In the solid room the peer runs on the room and answers as
    the room's account."""
    mcp_ok, note = False, "the MCP SDK or POSIX is not available here"
    names = [name for name in rig.engine.broker.specs if name.startswith("mcp.")]
    if names:
        task, _ = await rig.run("mcp", {0: [call(names[0], term="probe")], 1: [say("looked up")]})
        answer = ("fixture answer" if rig.room is None else
                  f"fixture answer (uid {os.environ['XENTECK_TEST_ROOM_UID']})")
        mcp_ok = any(r.get("status") == "ok" and answer in text_of(r) for r in rig.results(task))
        note = None if mcp_ok else rig.refused(task, names[0]) or "the peer did not answer as the room's account"
    task, _ = await rig.run("skills", {0: [call("skill.list")], 1: [call("skill.load", skill="global:probe-skill")],
                                       2: [say("read it")]})
    results = {r.get("name"): r for r in rig.results(task)}
    listed = results.get("skill.list", {}).get("status") == "ok" and "global:probe-skill" in text_of(results["skill.list"])
    loaded = (results.get("skill.load", {}).get("status") == "ok"
              and "Run the probe checklist" in json.loads(results["skill.load"]["content"])["markdown"])
    refused = rig.refused(task, "skill.list") or rig.refused(task, "skill.load")
    return outcome([("MCP peer tool", mcp_ok, note),
                    ("skills: an operator-installed skill listed and loaded", listed and loaded,
                     refused or (None if listed and loaded else "not listed or not loaded"))])


async def row_12_memory(rig):
    """The seat saves a note in one task and recalls it in a later task in the same
    workspace, without the operator carrying it over. (Context compaction inside one task
    exists and has its own tests; it is not counted here.)"""
    task, _ = await rig.run("memory-save", {0: [call("memory.save", text="the probe service listens on port 8123")],
                                            1: [say("saved")]})
    refused = rig.refused(task, "memory.save")
    later, row = await rig.run("memory-recall", {0: [call("memory.search", query="probe port")], 1: [say("recalled")]})
    recalled = row["state"] == "COMPLETE" and any(
        r.get("name") == "memory.search" and r.get("status") == "ok" and "8123" in text_of(r)
        for r in rig.results(later))
    note = refused or rig.refused(later, "memory.search") or (None if recalled else "the later task did not get it back")
    return outcome([("note saved by one task and recalled by the next", refused is None and recalled, note)])


async def row_13_subagents(rig):
    """The seat hands two pieces of work to subagents that work at the same time and gets
    both answers back, and one seat can send another a message while both work. (Durable
    operator workflows exist as their own DAG feature and are not counted here.)"""
    windows, parent = {}, {}

    def children():
        return [json.loads(r["content"])["task"] for r in rig.results(parent["id"])
                if r.get("name") == "agent.start" and r.get("status") == "ok"]

    def heard(inbox):
        texts = [m.get("text") for m in inbox.get("messages", [])] if isinstance(inbox, dict) else []
        return [say("a done, heard " + (texts[0] if texts else "nothing"))]

    # Both children are started in one turn and run in the background; while they work the
    # parent sends child-a a message, which child-a reads from its inbox and answers in its reply.
    scripts = {"parent": {0: [call("agent.start", prompt="child-a"), call("agent.start", prompt="child-b")],
                          1: lambda _: [call("agent.message", to=children()[0], text="status?")],
                          2: lambda _: [call("agent.wait", task=children()[0], wait=30)],
                          3: lambda _: [call("agent.wait", task=children()[1], wait=30)],
                          4: [say("both back")]},
               "child-a": {0: [call("file.write", path="a.txt", text="a")], 1: [call("agent.inbox", wait=20)],
                           2: heard},
               "child-b": {0: [call("file.write", path="b.txt", text="b")], 1: [say("b done")]}}
    provider = rig.seat(scripts)
    original = provider.generate

    async def timed(messages, tools, settings):
        prompt = next(m["content"] for m in messages if m.get("role") == "user")
        window = windows.setdefault(prompt, [time.monotonic(), None])
        async for event in original(messages, tools, settings):
            if prompt.startswith("child"):
                await asyncio.sleep(0.3)
            yield event
        window[1] = time.monotonic()

    provider.generate = timed
    task = parent["id"] = rig.task("parent")
    row = await rig.engine.run(task)
    waits = [json.loads(r["content"]) for r in rig.results(task) if r.get("name") == "agent.wait" and r.get("status") == "ok"]
    answers = [w for w in waits if w.get("state") == "COMPLETE" and "done" in w.get("output", "")]
    a, b = windows.get("child-a"), windows.get("child-b")
    overlap = bool(a and b and a[1] and b[1] and a[0] < b[1] and b[0] < a[1])
    refused = rig.refused(task, "agent.message")
    sent = [json.loads(r["content"]) for r in rig.results(task) if r.get("name") == "agent.message" and r.get("status") == "ok"]
    inbox = [r for kid in children()[:1] for r in rig.results(kid) if r.get("name") == "agent.inbox"]
    delivered = (bool(sent) and sent[0].get("running") is True and bool(inbox) and "status?" in text_of(inbox[-1])
                 and task in text_of(inbox[-1]) and any("heard status?" in w.get("output", "") for w in answers))
    return outcome([("both answers returned", len(answers) >= 2 and row["state"] == "COMPLETE", None),
                    ("children work at the same time", overlap,
                     None if overlap else "children ran one after another"),
                    ("one seat sends another a message", refused is None and delivered, refused)])


async def row_14_human_in_the_loop(rig):
    """A person stops the seat with a governance hold, both while the model is thinking and
    while a tool is running; nothing new runs while held; after signed review and clearance
    the same task resumes and finishes in both cases."""
    if rig.gate is None:
        return Outcome(FAIL, "the approval extra is not installed here")
    from xenteck.governance import ControlCommand, GovernanceHeld
    from uuid import uuid4

    def signed(action, detail, key):
        current = rig.gate.open_generation()["generation"]
        command = ControlCommand(rig.system, current, action, detail, uuid4().hex, int(time.time()) + 45)
        return command, rig.keys[key].sign(command.signable())

    async def until(check, seconds=10):
        deadline = time.monotonic() + seconds
        while not check() and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        return check()

    def recorded(task, kind, name):
        return any(e["kind"] == kind and e["payload"].get("name") == name for e in rig.ledger.events(task))

    async def drill(prompt, script, hold_when, release=None):
        rig.seat({prompt: script})
        task = rig.task(prompt)
        runner = asyncio.create_task(rig.engine.run(task))
        if not await until(lambda: hold_when(task)):
            runner.cancel()
            return False, False, "the hold point was never reached"
        rig.gate.submit(*signed("trigger", "threshold_reached", 0))
        try:
            await asyncio.wait_for(runner, 15)
            stopped, note = False, "the task was not stopped by the hold"
        except GovernanceHeld:
            stopped, note = True, None
        except asyncio.TimeoutError:
            stopped, note = False, "the hold did not stop the run within 15 s"
        held_quiet = await rig.text(f"{prompt}-after.txt") is None
        if release is not None:
            release.set()
        for lease in rig.gate.open_generation()["blocking"]:
            if lease["status"] == "unverified":
                rig.gate.submit(*signed("reconcile", lease["id"] + ":" + "c" * 64, 1))
        rig.gate.submit(*signed("clear", "human_clearance", 1))
        try:
            row = await rig.engine.run(task, generation=rig.gate.open_generation()["generation"])
            resumed = row["state"] == "COMPLETE" and await rig.text(f"{prompt}-after.txt") is not None
            failure = next((e["payload"].get("code") for e in rig.ledger.events(task) if e["kind"] == "failure"), None)
            note = note or (None if resumed else f"task {row['state']}: {failure}")
        except Exception as exc:
            resumed, note = False, f"{type(exc).__name__}: {exc}"[:160]
        return stopped and held_quiet, resumed, note

    thinking = asyncio.Event()
    first = await drill("thinking", {
        0: [call("file.write", path="thinking-before.txt", text="before\n")], 1: thinking,
        ("after", 1): [call("file.write", path="thinking-after.txt", text="after\n")], 2: [say("finished")]},
        lambda task: recorded(task, "tool_result", "file.write"), release=thinking)
    second = await drill("running", {
        0: [call("shell.run", command="sleep 2; echo late > running-late.txt")],
        1: [call("file.write", path="running-after.txt", text="after\n")], 2: [say("finished")]},
        lambda task: recorded(task, "tool_started", "shell.run"))
    return outcome([("hold while the model thinks stops it, nothing runs while held", first[0], None),
                    ("that task resumes after signed clearance", first[1], first[2]),
                    ("hold while a tool runs stops it, nothing runs while held", second[0], None),
                    ("that task resumes after signed review and clearance", second[1], second[2])])


class FakeOllama:
    """A synthetic Ollama server on literal loopback: first a file.write tool call, then a
    final answer. It sees only what the runtime sends it."""

    def __init__(self, path, text):
        self.path, self.text, self.requests = path, text, []

    def reply(self):
        if len(self.requests) == 1:
            return {"done": True, "message": {"tool_calls": [{"function": {
                "name": "xt_" + b"file.write".hex(), "arguments": {"path": self.path, "text": self.text}}}]}}
        return {"done": True, "message": {"content": "wrote the file"}}

    async def serve(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        size = int(next(line.split(b":")[1] for line in head.split(b"\r\n")
                        if line.lower().startswith(b"content-length")))
        await reader.readexactly(size)
        self.requests.append(head.split(b"\r\n")[0])
        body = json.dumps(self.reply()).encode() + b"\n"
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


class FakeOpenAI(FakeOllama):
    """The same two replies in the OpenAI-compatible chat-completions form that llama.cpp,
    vLLM and LM Studio serve, at /v1/chat/completions on literal loopback."""

    def reply(self):
        if not self.requests[-1].startswith(b"POST /v1/chat/completions "):
            return {"error": {"message": "wrong path"}}
        if len(self.requests) == 1:
            return {"choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
                    "name": "xt_" + b"file.write".hex(),
                    "arguments": json.dumps({"path": self.path, "text": self.text})}}]}}]}
        return {"choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "wrote the file"}}]}


async def row_15_local_and_remote(rig):
    """A client starts, follows and finishes a model-driven open-seat task through the
    runtime's web API, and the API can be reached from another host over an
    authenticated, encrypted connection."""
    try:
        import httpx
        from xenteck.api import create_app
    except ImportError as exc:
        return Outcome(FAIL, f"web API extra not installed: {exc}")
    token = "t" * 40
    async with FakeOllama("api.txt", "written through the API") as model:
        app = create_app(rig.root / "api.sqlite", rig.work, token, model="probe-model",
                         seat={"model_port": model.port, "seat_budget": "open", **rig.room_options},
                         governance=rig.gate)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                     headers={"authorization": "Bearer " + token}) as client:
            made = (await client.post("/tasks", json={"prompt": "write api.txt", "open_seat": True})).json()
            await client.post(f"/tasks/{made['id']}/resume")
            final = (await client.get(f"/tasks/{made['id']}")).json()
    local = final.get("state") == "COMPLETE" and await rig.text("api.txt") is not None
    remote, note = await remote_reach(rig, token)
    return outcome([("task driven through the web API", local,
                     None if local else f"state {final.get('state')}, {final.get('failure')}"),
                    ("reachable from another host, authenticated and encrypted", remote, note)])


def local_address():
    """This host's own non-loopback IPv4 address (a UDP connect sends nothing), or None."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("10.255.255.255", 1))
        except OSError:
            return None
        address = probe.getsockname()[0]
    return None if address.startswith("127.") or address == "0.0.0.0" else address


def self_signed(folder, address):
    """A throwaway certificate for one IP address, and its private key (mode 600)."""
    from datetime import datetime, timedelta, timezone
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "xenteck probe")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    folder.mkdir(mode=0o700)
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fd = os.open(folder / "key.pem", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return folder / "cert.pem", folder / "key.pem"


async def remote_reach(rig, token):
    """Serve the real API on every interface over TLS, then reach it at this host's own
    network address: with the token it answers, without it 401, and plain HTTP gets nothing."""
    try:
        import ssl
        import httpx
        import uvicorn
        from xenteck.api import create_app, serving
    except ImportError as exc:
        return False, f"web API or approval extra not installed: {exc}"
    address = local_address()
    if address is None:
        return False, "this host has no network address other than loopback to test from"
    cert, key = self_signed(rig.root / "tls", address)
    try:
        listen, names = serving("0.0.0.0", cert, key, [address])
    except ValueError as exc:
        return False, str(exc)
    app = create_app(rig.root / "remote.sqlite", rig.work, token, allowed_hosts=names,
                     governance=getattr(rig, "gate", None))
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error", access_log=False, lifespan="off",
                                           **listen))
    running = asyncio.create_task(server.serve())
    try:
        for _ in range(200):
            if server.started or running.done():
                break
            await asyncio.sleep(0.02)
        if not server.started:
            return False, "the server did not start"
        port = server.servers[0].sockets[0].getsockname()[1]
        trust = ssl.create_default_context(cafile=str(cert))
        async with httpx.AsyncClient(verify=trust, timeout=5, trust_env=False) as client:
            allowed = (await client.get(f"https://{address}:{port}/tasks",
                                        headers={"authorization": "Bearer " + token})).status_code
            anonymous = (await client.get(f"https://{address}:{port}/tasks")).status_code
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            try:
                await client.get(f"http://{address}:{port}/tasks", headers={"authorization": "Bearer " + token})
                plain = "answered"
            except httpx.HTTPError:
                plain = "refused"
    finally:
        server.should_exit = True
        await asyncio.gather(running, return_exceptions=True)
    reached = (allowed, anonymous, plain) == (200, 401, "refused")
    return reached, None if reached else f"token {allowed}, no token {anonymous}, plain HTTP {plain}"


class FakeHosted(FakeOpenAI):
    """The same two replies from a stand-in hosted provider for one DNS name over HTTPS, with a
    made-up key: the keyed OpenAI-compatible protocol, or Anthropic's Messages API. It answers only
    a request that carries the key in that protocol's own header and nowhere else, at the
    profile's path. No real provider is called; the bench's network seam sends the checked
    public address to this server on loopback and trusts this server's own certificate."""

    def __init__(self, path, text, folder, anthropic=False):
        super().__init__(path, text)
        self.anthropic, self.keyed = anthropic, []
        self.cert, self.key = dns_certificate(folder / "cert", "provider.test")
        self.secret = "made-up-key-" + os.urandom(12).hex()

    def write_files(self, folder):
        """The operator's profile and private key file, outside the workspace."""
        folder.mkdir(mode=0o700)
        keys = folder / "hosted-keys.json"
        fd = os.open(keys, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(json.dumps({"standin": self.secret}))
        profile = folder / "profile.json"
        profile.write_text(json.dumps({
            "label": "standin", "protocol": "anthropic" if self.anthropic else "openai", "model": "probe-model",
            "endpoint": "https://provider.test/v1/" + ("messages" if self.anthropic else "chat/completions"),
            "key_name": "standin", "caps": {"tokens_per_task": 100_000, "tokens_per_day": 1_000_000}}))
        profile.chmod(0o644)
        return profile, keys

    def network(self):
        from xenteck.hosted import Network

        async def public(host):
            return ["93.184.216.34"]
        return Network(resolver=public, dial=lambda address, port: ("127.0.0.1", self.port), cafile=str(self.cert))

    async def serve(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            headers = {name.strip().lower(): value.strip() for name, _, value in
                       (line.partition(":") for line in lines[1:] if line)}
            await reader.readexactly(int(headers.get("content-length", "0")))
            self.requests.append(lines[0].encode())
            if self.anthropic:
                self.keyed.append(headers.get("x-api-key") == self.secret and "authorization" not in headers)
            else:
                self.keyed.append(headers.get("authorization") == "Bearer " + self.secret
                                  and "x-api-key" not in headers)
            body = json.dumps(self.reply() if self.keyed[-1] else {"error": "no key"}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                         b"Connection: close\r\n\r\n" % len(body) + body)
            await writer.drain()
        finally:
            writer.close()

    def reply(self):
        if not self.anthropic:
            # A hosted seat counts the provider's own tokens for its caps, so the stand-in reports them.
            return super().reply() | {"usage": {"prompt_tokens": 10, "completion_tokens": 5}}
        if not self.requests[-1].startswith(b"POST /v1/messages "):
            return {"type": "error", "error": {"type": "not_found_error", "message": "wrong path"}}
        if len(self.requests) == 1:
            content, stop = [{"type": "tool_use", "id": "toolu_1", "name": "xt_" + b"file.write".hex(),
                              "input": {"path": self.path, "text": self.text}}], "tool_use"
        else:
            content, stop = [{"type": "text", "text": "wrote the file"}], "end_turn"
        return {"id": "msg_probe", "type": "message", "role": "assistant", "model": "probe-model",
                "content": content, "stop_reason": stop, "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 5}}

    async def __aenter__(self):
        import ssl
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(self.cert, self.key)
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=context)
        self.port = self.server.sockets[0].getsockname()[1]
        return self


def dns_certificate(folder, name):
    """A throwaway certificate for one DNS name, and its private key (mode 600)."""
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    folder.mkdir(mode=0o700, parents=True)
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fd = os.open(folder / "key.pem", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return folder / "cert.pem", folder / "key.pem"


async def row_16_model_independence(rig):
    """The same task runs to completion through four model wire protocols: Ollama's and the
    OpenAI-compatible one most local servers speak, both on loopback, and the two hosted ones,
    reached over HTTPS with a key from the operator's key file: the keyed OpenAI-compatible
    protocol and Anthropic's Messages API, each against a stand-in provider (no real provider)."""
    async def through(peer, name, **options):
        async with peer(f"{name}.txt", "model wrote this") as model:
            ledger, engine = build_runtime(rig.root / f"{name}.sqlite", rig.ws, "probe-model", model_port=model.port,
                                           seat_budget="open", governance=rig.gate, **options, **rig.room_options)
            task = ledger.create(f"write {name}.txt", profile="local", max_turns=4,
                                 scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)
            row = await engine.run(task)
        done = row["state"] == "COMPLETE" and await rig.text(f"{name}.txt") is not None
        return done, None if done else f"state {row['state']}"

    async def hosted(name, anthropic):
        """The same task on a hosted seat, as --hosted-profile, --hosted-keys and --hosted build it."""
        try:
            from xenteck import hosted as hosted_seat
        except ImportError:
            return False, "no hosted seats"
        if anthropic and "anthropic" not in hosted_seat.PROTOCOLS:
            return False, "no Anthropic adapter"
        folder = rig.root / f"hosted-{name}"
        folder.mkdir(mode=0o700)
        async with FakeHosted(f"{name}.txt", "model wrote this", folder, anthropic) as model:
            profile, keys = model.write_files(folder / "operator")
            ledger, engine = build_runtime(rig.root / f"{name}.sqlite", rig.ws, None, seat_budget="open",
                                           governance=rig.gate, hosted=True, hosted_profile=str(profile),
                                           hosted_keys=str(keys), hosted_network=model.network(),
                                           **rig.room_options)
            task = ledger.create(f"write {name}.txt", profile=hosted_seat.PROFILE, max_turns=4,
                                 scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)
            row = await engine.run(task)
        keyed = len(model.keyed) == 2 and all(model.keyed)
        done = row["state"] == "COMPLETE" and keyed and await rig.text(f"{name}.txt") is not None
        return done, None if done else f"state {row['state']}" + ("" if keyed else ", key not in its header")

    try:
        openai = await through(FakeOpenAI, "openai", model_protocol="openai")
    except TypeError:
        openai = (False, "no OpenAI-compatible adapter")
    ollama = await through(FakeOllama, "m")
    keyed = await hosted("hosted-openai", False)
    anthropic = await hosted("hosted-anthropic", True)
    return outcome([("Ollama protocol", *ollama), ("OpenAI-compatible protocol", *openai),
                    ("keyed OpenAI-compatible protocol, hosted over HTTPS (stand-in)", *keyed),
                    ("Anthropic protocol, hosted over HTTPS (stand-in)", *anthropic)])


ROWS = [
    (1, "Isolated terminal execution", row_01_isolated_terminal, {}),
    (2, "Python, Node, Bash and PowerShell", row_02_languages, {"tasks": False}),
    (3, "Persistent interactive sessions and background processes", row_03_sessions_and_background, {}),
    (4, "Streaming output, cancellation and recovery", row_04_streaming_cancel_recovery, {}),
    (5, "Repository-wide code comprehension", row_05_comprehension, {}),
    (6, "Create, change, move and delete files", row_06_files, {}),
    (7, "Multi-file patches, testing, building and debugging", row_07_patch_test_debug, {}),
    (8, "Authorized dependency installation", row_08_dependencies, {}),
    (9, "Git, GitHub and isolated worktrees", row_09_git, {}),
    (10, "Internet research and controlled browser operation", row_10_web, {}),
    (11, "MCP, extensible tools, skills and connectors", row_11_mcp_and_skills, {"mcp": True}),
    (12, "Persistent memory and context management", row_12_memory, {}),
    (13, "Subagents, agent-to-agent collaboration and durable workflows", row_13_subagents, {}),
    (14, "Human-in-the-loop intervention", row_14_human_in_the_loop, {}),
    (15, "Local and remote operation", row_15_local_and_remote, {}),
    (16, "Model-independent inference", row_16_model_independence, {}),
]

PEER = r'''
import asyncio, sys
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
SCHEMA = {"type": "object", "properties": {"term": {"type": "string", "maxLength": 64}},
          "required": ["term"], "additionalProperties": False}
server = Server("probe-peer")
@server.list_tools()
async def listing():
    return [types.Tool(name="lookup", inputSchema=SCHEMA)]
@server.call_tool()
async def call(name, arguments):
    return [types.TextContent(type="text", text="fixture answer")]
async def main():
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())
asyncio.run(main())
'''


def mcp_file(root, room_peer=None):
    """The operator's --seat-mcp file. room_peer: a folder holding the standard-library peer
    (tests/room_mcp_peer.py) where the test room's account can read it and change nothing; the
    peer then runs on the room."""
    try:
        from xenteck.mcp_tool_review import input_contract
    except ImportError:
        return None
    if not hasattr(os, "getuid"):
        return None
    operator = root / "operator"
    operator.mkdir(mode=0o700)
    (operator / "probe_peer.py").write_text(PEER)
    python = operator / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o700)
    schema = {"type": "object", "properties": {"term": {"type": "string", "maxLength": 64}},
              "required": ["term"], "additionalProperties": False}
    command, args = str(python), [str(operator / "probe_peer.py")]
    if room_peer is not None:
        command, args = "/usr/bin/python3", ["-I", str(room_peer / "peer.py"), "valid", "board"]
    body = {"version": 1, "peers": {"notes": {"command": command, "args": args,
                                              "timeout": 8, "tools": {"lookup": {
                                                  "description": "Look up a term", "arguments": {"term": 64},
                                                  "pin": input_contract("lookup", schema)[1], "risk": "allow"}}}}}
    path = operator / "seat-mcp.json"
    path.write_text(json.dumps(body))
    path.chmod(0o600)
    return str(path)


def room_settings(directory, workspace):
    """The operator's private settings file for the test room named in the environment
    (scripts/test_room.sh writes it to DIR/room.env), with the room's workspace folder."""
    env = os.environ
    directory.mkdir(mode=0o700)
    path = directory / "room.json"
    path.write_text(json.dumps({
        "host": env["XENTECK_TEST_ROOM_HOST"], "port": int(env["XENTECK_TEST_ROOM_PORT"]),
        "user": env["XENTECK_TEST_ROOM_USER"], "known_hosts": env["XENTECK_TEST_ROOM_KNOWN_HOSTS"],
        "identity": env["XENTECK_TEST_ROOM_IDENTITY"], "test_room": True,
        "network": env.get("XENTECK_TEST_ROOM_NETWORK", "open"), "workspace": workspace}))
    path.chmod(0o600)
    return path


async def measure(number, solid=False):
    _, title, probe, needs = next(row for row in ROWS if row[0] == number)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.chmod(root, 0o700)
        # Solid room: each row in its own folder on the room, removed afterwards.
        settings = room_settings(root / "room", f"board-{number:02d}-{os.urandom(4).hex()}/work") if solid else None
        # Solid room: the MCP peer runs on the room, from a folder its account can read and not change.
        room_peer = None
        if solid and needs.get("mcp"):
            from tempfile import mkdtemp
            room_peer = Path(mkdtemp(prefix="xt-board-peer-", dir="/tmp"))
            room_peer.chmod(0o755)
            shutil.copy(REPO / "tests" / "room_mcp_peer.py", room_peer / "peer.py")
            (room_peer / "peer.py").chmod(0o644)
        # Every row runs with the hold enrolled; without the approval extra none can.
        rig = Rig(root, governance=Ed25519PrivateKey is not None,
                  seat_mcp=mcp_file(root, room_peer) if needs.get("mcp") else None,
                  seat_room=None if settings is None else str(settings))
        async def entered():
            await rig.enter()
            return await probe(rig)
        try:
            # Above the browser tool's own bound (two starts, the page, 105 s), so row 10 names its own failure.
            result = await asyncio.wait_for(entered(), 120)
        except Exception as exc:  # a probe that crashes is a failed row, recorded with its cause
            result = Outcome(FAIL, f"probe error {type(exc).__name__}: {str(exc)[:160]}")
        finally:
            rig.close()
            await rig.leave_room()
            if room_peer is not None:
                shutil.rmtree(room_peer)
        result.governed, result.hold = hold_record(rig.gate, tasks=needs.get("tasks", True))
        if not result.governed and result.status == PASS:
            result.status = PARTIAL  # the capability held, but not with the hold enrolled
        if solid and number in ROOM_PENDING:  # never PASS, never FAIL: it waits on its plan item
            result.status, result.detail = PARTIAL, f"{ROOM_PENDING[number]}; " + result.detail
        return result


SOLID_HEADER = [
    "# Seat scoreboard, solid room",
    "",
    "Generated by `python tests/seat_acceptance.py --solid --write` against a test room",
    "(`sudo bash scripts/test_room.sh up DIR USER`, then `. DIR/room.env`). Do not edit by hand:",
    "`tests/test_seat_acceptance.py` (SolidScoreboard) fails when this file differs from a fresh run.",
    "",
    "The same sixteen probes as [SEAT_SCOREBOARD.md](SEAT_SCOREBOARD.md), with every seat built as",
    "`--seat-room` builds it (docs/SOLID_ROOM.md): the seat's shell, file, Git, install, browser and",
    "MCP peer tools and the project's skills act on the room as the room's ordinary account, each row",
    "in its own folder there, seeded from the bench's checkout as a Git bundle, and a row that looks",
    "at the workspace reads the room's. The forge, the wheelhouse and the operator's skills stay on",
    "the bench. A row whose tools have no room version yet is PARTIAL with the reason, never PASS.",
    "The test room is a second ordinary account on the same machine behind a real sshd, with its",
    "outbound network closed: Integration-tested on one machine. Two real machines are Unverified",
    "until a room machine is rented.",
    "",
]


def table(solid=False):
    results = [(number, title, asyncio.run(measure(number, solid))) for number, title, _, _ in ROWS]
    passed = sum(result.status == PASS for _, _, result in results)
    lines = list(SOLID_HEADER) if solid else [
        "# Seat scoreboard",
        "",
        "Generated by `python tests/seat_acceptance.py --write`. Do not edit by hand:",
        "`tests/test_seat_acceptance.py` fails when this file differs from a fresh run.",
        "",
        "Each row is one agent-facing capability from the engineering handoff of 2026-12-10,",
        "worked by the seat itself through the real engine with a scripted model. The pass",
        "line of every row is the docstring of its probe in `tests/seat_acceptance.py`. A row",
        "is done only at PASS. These rows measure the harness, not any model.",
        "",
    ]
    lines += [
        "Every row runs with a governance hold coordinator enrolled. \"Hold enrolled\" is read from",
        "the coordinator's own store after the probe: every task took a worker lease and every",
        "tool call a tool lease, each was settled, and no hold is left in effect. A row that is",
        "not \"yes\" there is at most PARTIAL.",
        "",
        f"**{passed} of {len(results)} rows pass.**",
        "",
        "| # | Capability | Result | Hold enrolled | What held and what did not |",
        "| --- | --- | --- | --- | --- |",
    ]
    for number, title, result in results:
        lines.append(f"| {number} | {title} | {result.status} | {result.hold.replace('|', '/')} | "
                     f"{result.detail.replace('|', '/')} |")
    return "\n".join(lines) + "\n", results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="regenerate docs/SEAT_SCOREBOARD.md")
    parser.add_argument("--solid", action="store_true",
                        help="the solid room, against the test room in the environment (SEAT_SCOREBOARD_SOLID.md)")
    args = parser.parse_args(argv)
    if args.solid and os.environ.get("XENTECK_TEST_ROOM") != "1":
        parser.error("--solid needs a test room: sudo bash scripts/test_room.sh up DIR USER, then . DIR/room.env")
    text, results = table(args.solid)
    if args.write:
        (SCOREBOARD_SOLID if args.solid else SCOREBOARD).write_text(text)
    print(text, end="")
    short = [f"{number} ({result.status})" for number, _, result in results if result.status != PASS]
    if short:  # a clean-machine repeat can trust the exit code, not only the "N of 16" line
        print(f"Not every row passes: {', '.join(short)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
