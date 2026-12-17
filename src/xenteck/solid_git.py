"""The seat's Git tools in the solid room: the light room's own Git code, run on the room machine.

git.tracked, git.history, git.inspect, git.worktree, git.commit and forge.pull_request keep the
light room's names, fields, scopes and risks (P9 in docs/SOLID_ROOM.md). What changes is where
Git runs: the room's own Git (ROOM_GIT) in the room's workspace, as the room's ordinary account,
through room_channel.RoomChannel (key-pinned SSH), never on the operator's machine (P3, P4).

As with the file tools (solid_files.py), the rules are the light room's by construction: every
call sends the light room's own modules (the file modules plus repository.py, seat_git.py and
local_paths.py, standard library only), and the room helper builds the light room's Repository
and SeatGit on the room's workspace and runs the tool's own handler there. So the same checks
hold on the room: the checkout's metadata must be ordinary local files, its configuration must
pass the read tools' allowlist (a clone whose hooks, filters or external .git were tampered with
is refused), and Git runs with no system or global configuration, hooks off, no credential helper
and no transport but local files.

Seeding and fetching back go as data, never as code run on the bench (run plan v7 A6):
- seed(): an operator step, not a seat tool. The bench's trusted Git checks the operator's checkout
  with the light room's rules and writes its current branch as one Git bundle; the bundle is put in
  the room's empty workspace and the room's own Git checks it out there (seat_git.SeatGit.seed).
- forge.pull_request: the forge stays on the bench (it stands in for GitHub, whose keys would live
  there). The room sends the seat branch and its base as one bundle (SeatGit.export, read only on
  the room); the bench's trusted Git checks that it holds exactly those two refs at the commit the
  room named, checks every object (fetch.fsckObjects) and fetches it into the forge without
  forcing; then the request is recorded as in the light room (SeatGit.pull_request_bundle).

What the room answers is the room's word (SOLID_ROOM.md, "Not promised"): the bench parses it as
data. A tool's own refusal comes back as the light room's class (the built-in ones of
solid_files.RAISED, and RepositoryError); any other class name becomes RoomError. The hold is
checked just before each call is sent. git.worktree and git.commit change the room: when such a
call was sent but its answer never came it raises RoomUnconfirmed (outcome unknown), so the engine
keeps its lease for signed review. Each tool's time limit is the light one plus ROOM_SECONDS.
There is no fallback: when the room is not configured, not reachable or refused, nothing runs.
"""
from dataclasses import replace
from pathlib import Path
import tempfile

from .governed_surface import check_connector
from .repository import Repository, RepositoryError
from .room_channel import FILES_REPLY_BYTES, PUT_BYTES, RoomChannel, RoomRefused, RoomUnavailable, RoomUnconfirmed
from .seat_git import COMMIT, MAX_BUNDLE, PULL, SEED, WORKTREE, SeatGit
from . import solid_files

TOOLS = frozenset({"git.tracked", "git.history", "git.inspect", WORKTREE, COMMIT})
WRITES = frozenset({WORKTREE, COMMIT})
SERVED = TOOLS | {PULL}
# The light room's Git tools, standard library only, sent with the file modules on every call.
MODULES = solid_files.MODULES + ("local_paths", "repository", "seat_git")
ROOM_GIT = "/usr/bin/git"
ROOM_SECONDS = solid_files.ROOM_SECONDS
SEED_SECONDS = 180
EXPORT_REPLY_BYTES = (MAX_BUNDLE + 2) // 3 * 4 + 4_096


def bundle():
    """The light room's file and Git modules, as the bench has them, by module name."""
    from importlib.resources import files as package_files
    root = package_files("xenteck")
    return {name: root.joinpath(name + ".py").read_text(encoding="utf-8") for name in MODULES}


def raised(name, message):
    """The exception a room's refusal stands for: the light room's class, or RoomError."""
    if name == "RepositoryError":
        return RepositoryError(str(message)[:500])
    return solid_files.raised(name, message)


async def _call(channel, modules, tool, args, readonly, seconds, *, write=False, reply_bytes=FILES_REPLY_BYTES):
    try:
        reply = await channel.files(tool, args, modules, readonly, seconds=seconds, git=ROOM_GIT,
                                    reply_bytes=reply_bytes)
    except RoomRefused:
        raise
    except RoomUnavailable:
        if write:
            raise RoomUnconfirmed("could not confirm whether the Git change reached the room") from None
        raise
    if "result" in reply:
        return reply["result"]
    raise raised(reply["raised"], reply["message"])


class SolidGit:
    def __init__(self, channel, bench=None, readonly=()):
        """bench: the bench's own SeatGit with the operator's forge, which pull requests land in."""
        if not isinstance(channel, RoomChannel):
            raise ValueError("the solid room's Git tools need a room channel")
        if bench is not None and not isinstance(bench, SeatGit):
            raise ValueError("the forge side of the solid room's Git tools is the bench's SeatGit")
        self.channel, self.bench, self.readonly = channel, bench, tuple(sorted(readonly))
        self.modules = bundle()

    def serve(self, specs):
        """The same list with every light Git tool served by the room: same name, description,
        fields, types, scope and risk; a handler that runs Git only on the room."""
        served = []
        for spec in specs:
            if spec.name in TOOLS:
                spec = replace(spec, handler=self.handler(spec.name, spec.timeout + ROOM_SECONDS),
                               timeout=spec.timeout + ROOM_SECONDS)
            elif spec.name == PULL:
                spec = replace(spec, handler=self.pull_request, timeout=spec.timeout + ROOM_SECONDS)
            served.append(spec)
        return served

    def handler(self, name, seconds):
        async def call(**args):
            await self.channel.check()
            check_connector()
            return await _call(self.channel, self.modules, name, args, self.readonly, seconds, write=name in WRITES)
        return call

    async def pull_request(self, name, title, body=""):
        if self.bench is None or self.bench.forge is None:
            raise ValueError("no local forge is configured")
        self.bench._pull_fields(title, body)
        await self.channel.check()
        check_connector()
        sent = await _call(self.channel, self.modules, "git.export", {"name": name}, self.readonly,
                           SEED_SECONDS, reply_bytes=EXPORT_REPLY_BYTES)
        check_connector()  # the forge is changed on the bench only while no hold is in effect
        return await self.bench.pull_request_bundle(name, title, body, sent)


async def seed(channel, workspace, executable, readonly=()):
    """Operator step (run plan v7 A6; the operator command is A10's): make the room's empty
    workspace a checkout of the operator's current branch. Returns the room's {"branch", "commit"}.

    On the bench only the operator's trusted Git runs, on the operator's own checkout, after the
    light room's checkout rules passed; the branch travels as one Git bundle (data, at most the
    channel's PUT_BYTES), and the room's own Git checks it out."""
    if not isinstance(channel, RoomChannel):
        raise ValueError("seeding needs a room channel")
    repository = Repository(workspace, executable)
    await repository._verify_checkout()
    git = SeatGit(workspace, executable)
    head = (await git._run(["--git-dir", str(repository.gitdir), "symbolic-ref", "-q", "HEAD"])).strip()
    if not head.startswith(b"refs/heads/"):
        raise ValueError("the operator's checkout is not on a branch")
    with tempfile.TemporaryDirectory(prefix="xenteck-seed-") as private:
        target = Path(private) / "seed.bundle"
        await git._run(["--git-dir", str(repository.gitdir), "bundle", "create", "--quiet", str(target),
                        head.decode("ascii")], seconds=SEED_SECONDS)
        if target.stat().st_size > PUT_BYTES:
            raise ValueError(f"the operator's branch is larger than the room channel's {PUT_BYTES} bytes as a bundle")
        data = target.read_bytes()
    await channel.put(SEED, data, 0o600)
    return await _call(channel, bundle(), "git.seed", {"bundle": SEED}, readonly, SEED_SECONDS)
