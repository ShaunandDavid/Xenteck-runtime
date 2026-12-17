"""The operator's commands for a solid room: check, seed, fetch and reset (run plan v7 A10).

    xenteck room check --seat-room ROOM.json
    xenteck room seed  --seat-room ROOM.json --workspace DIR
    xenteck room fetch --seat-room ROOM.json --into NEW_DIR
    xenteck room reset --seat-room ROOM.json

ROOM.json is the operator's private room settings file (room_channel.RoomSettings), kept outside
any workspace; every command reaches the room over the same key-pinned SSH as the seat does.

- check: the room is reached with the pinned host key and the bench's key; its account is not root
  and not the bench's own; it is not the bench's own machine unless the settings mark a test room;
  a room whose settings say its network is closed proved it (RoomChannel.check). Then the room
  reports its Python (3.11 or newer is needed: the file tools run there), its Git at
  /usr/bin/git, bash, node and pwsh on its PATH, its free disk and its workspace folder. Exit 0
  only when everything the seat needs is there.
- seed: the room's EMPTY workspace becomes a checkout of the bench checkout's branch, sent as one
  Git bundle (solid_git.seed): data, checked out by the room's own Git.
- fetch: the room's workspace comes back as data: a gzip tar of its regular files and folders
  (no .git anywhere, no links, no special files: the room leaves them out and the bench refuses
  them), unpacked into a NEW private folder on the bench with the tar "data" filter. Nothing in it
  runs on the bench. Git work comes back through the forge's checked bundle (solid_git), not here.
- reset: the room's workspace is emptied between tasks; the room refuses while a job runs.

These are the operator's own commands, like the other standalone operator commands: they do not
check the hold (Grandpa did not approve a hold on operator commands; the hold document lists
them among the standalone entry points). Nothing here rents, buys or reaches anything but the
room named in ROOM.json.
"""
import argparse
import asyncio
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tarfile

from .room_channel import FETCH_BYTES, RoomChannel, RoomError, RoomSettings

FREE_BYTES = 1 << 30  # the least free disk on the room that "room check" accepts
UNPACKED_BYTES = 256 << 20  # the most a fetched archive may unpack to
MEMBERS = 20_000


def channel_for(path):
    settings = RoomSettings.load(Path(path).absolute())
    return RoomChannel(settings)


async def check(channel):
    """[(what, ok, detail)] for the room, in order. Raises the room's refusal (RoomRefused, a wrong
    key or account) before reporting anything else."""
    facts = await channel.check()
    survey = await channel.survey()
    tools = survey.get("tools", {})
    free = survey.get("free", 0)
    workspace = survey.get("workspace")
    lines = [
        ("reached with the pinned host key and the bench's key", True, channel.settings.host),
        ("an ordinary account, not root and not the bench's own", True, f"uid {facts['uid']}"),
        ("another machine than the bench" if not facts["same_machine"] else "the bench's own machine, marked a "
         "test room", True, "same machine" if facts["same_machine"] else "different boot"),
        ("its network as the settings say", True, facts["network"]),
        ("Python 3.11 or newer at /usr/bin/python3", survey.get("python_ok") is True, survey.get("python")),
        ("Git at /usr/bin/git", survey.get("git") is True, None),
        ("bash on the room's PATH", tools.get("bash") is True, None),
        (f"at least {FREE_BYTES >> 30} GiB free", type(free) is int and free >= FREE_BYTES,
         f"{free >> 20} MiB free" if type(free) is int else None),
        ("its workspace folder is usable", workspace in ("absent", "empty", "in use"), workspace),
    ]
    # Reported, not required: the seat's other languages (docs/SEAT_HOST.md, Layout C installs them).
    for name in ("node", "pwsh"):
        lines.append((f"{name} on the room's PATH (optional)", None if tools.get(name) is not True else True, None))
    return lines


async def seed(channel, workspace, git):
    """Seed the room's workspace, refusing before anything is sent when it is not empty."""
    from .solid_git import seed as seed_room
    from .workspace import Workspace
    await channel.check()
    state = (await channel.survey()).get("workspace")
    if state not in ("absent", "empty"):
        raise ValueError(f"the room's workspace is {state}; seeding needs an empty one (room reset)")
    return await seed_room(channel, Workspace(workspace), git)


def unpack(data, into):
    """Unpack a fetched archive into the new private folder into, as data: only regular files and
    folders with plain relative names, no .git, bounded in count and size; the tar "data" filter
    on top. Returns the number of files written."""
    into = Path(into).absolute()
    if into.exists() or into.is_symlink():
        raise ValueError("--into must name a new folder")
    if len(data) > FETCH_BYTES:
        raise ValueError("the archive is larger than a fetch carries")
    members, total = [], 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            parts = PurePosixPath(member.name).parts
            if (len(members) >= MEMBERS or not (member.isreg() or member.isdir()) or not parts
                    or member.name.startswith("/") or any(p in ("..", ".", "", ".git") for p in parts)):
                raise ValueError("the archive holds something other than plain files and folders")
            total += member.size
            if total > UNPACKED_BYTES:
                raise ValueError("the archive unpacks to more than a fetch may")
            members.append(member)
        into.parent.mkdir(parents=True, exist_ok=True)
        os.mkdir(into, 0o700)
        try:
            tar.extractall(into, members=members, filter="data")
        except BaseException:
            shutil.rmtree(into, ignore_errors=True)
            raise
    return sum(member.isreg() for member in members)


async def fetch(channel, into):
    await channel.check()
    data, files, skipped = await channel.fetch()
    written = unpack(data, into)
    if written != files:
        raise ValueError("the archive does not hold what the room said it sent")
    return {"files": written, "skipped": skipped, "into": str(Path(into).absolute())}


async def reset(channel):
    await channel.check()
    return await channel.reset()


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck room", description="Check, seed, fetch and reset a solid room")
    sub = cli.add_subparsers(dest="action", required=True)
    for action, text in (("check", "Check that the room is reachable, pinned and has what the seat needs"),
                         ("seed", "Make the room's empty workspace a checkout of the bench's branch"),
                         ("fetch", "Bring the room's workspace back as data into a new private folder"),
                         ("reset", "Empty the room's workspace between tasks")):
        command = sub.add_parser(action, help=text)
        command.add_argument("--seat-room", required=True, metavar="ROOM.json")
        if action == "seed":
            command.add_argument("--workspace", required=True, help="The bench's checkout to send")
            command.add_argument("--git", default="/usr/bin/git", help="The bench's trusted Git")
        if action == "fetch":
            command.add_argument("--into", required=True, help="A new folder on the bench")
    args = cli.parse_args(argv)
    try:
        channel = channel_for(args.seat_room)
        if args.action == "check":
            lines = asyncio.run(check(channel))
            for what, ok, detail in lines:
                mark = "ok" if ok else "--" if ok is None else "NO"
                print(f"{mark:2}  {what}" + (f" ({detail})" if detail else ""))
            return 0 if all(ok is not False for _, ok, _ in lines) else 1
        if args.action == "seed":
            result = asyncio.run(seed(channel, args.workspace, args.git))
        elif args.action == "fetch":
            result = asyncio.run(fetch(channel, args.into))
        else:
            result = asyncio.run(reset(channel))
    except (RoomError, ValueError, OSError) as exc:
        cli.exit(2, f"room {args.action}: {exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
