"""The seat's own Git branch in an isolated clone, and pull requests to a local stand-in.

git.worktree(name): a standalone clone of the workspace repository at .worktrees/<name>
  on a new branch seat/<name>. It is not a linked worktree: the operator's repository
  gains no worktree records, only one line in its .git/info/exclude so the clone stays out
  of `git status`. The operator's HEAD, index, branches and tracked files never change.
git.commit(name, message): commits everything changed in that clone on its seat branch,
  as the fixed identity "XenTeck seat".
forge.pull_request(name, title, body): only when the operator configured a local forge (a
  private folder outside the workspace): pushes the seat branch and its base into the
  forge's bare repository, never forcing, and records the request there. It never
  contacts GitHub or any other host.

Host Git runs with no system or global configuration, hooks off, no credential helper and
every transport refused except local files for the clone and the forge push. Before each
command the repository's own configuration must pass the read tools' allowlist, so a
clone the seat's shell tampered with (filters, hooks, an external .git) is refused.

The solid room (docs/SOLID_ROOM.md, run plan v7 A6) runs this same module on the room machine
(solid_git.py sends it there): the worktree and commit tools act on the room's workspace with
the room's own Git. Three methods exist for it alone: seed() and export() run on the room, and
pull_request_bundle() runs on the bench, where the forge stays. Code and data cross between the
two only as data: the operator's branch goes to the room as a Git bundle, and the seat branch
comes back as one, which the bench's trusted Git checks object by object and fetches into the
forge without forcing. Nothing in a bundle runs.

The seat's own GitHub (seat_github.py, run plan v11 item 42) uses this module's clones and commits:
_place() makes a clone from another source than the workspace, and _run(https=...) is the one way
Git may use the network, which only seat_github does, never inside the workspace.
"""
import asyncio
import base64
import binascii
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import signal
import stat

import tempfile

from .policy import ToolSpec
from .repository import _GIT_ENV, Repository, RepositoryError
from .workspace import Workspace

WORKTREE, COMMIT, PULL = "git.worktree", "git.commit", "forge.pull_request"
NAME = WORKTREE
SCOPE = "seat:git"
FORGE_SCOPE = "seat:forge"
FOLDER = ".worktrees"
MAX_MESSAGE = 2_000
MAX_TITLE = 200
MAX_BODY = 8_000
MAX_PULLS = 1_000
# Solid room: the seed bundle's fixed name in the room's empty workspace, and the largest seat
# branch (with its base) that travels back to the bench's forge as one bundle.
SEED = ".xenteck-seed.bundle"
MAX_BUNDLE = 8_388_608
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}", re.ASCII)
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,99}){0,7}", re.ASCII)
_OID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}", re.ASCII)
_IDENTITY = ("-c", "user.name=XenTeck seat", "-c", "user.email=seat@xenteck.invalid")
# No automatic housekeeping: newer Git starts `git maintenance` detached after a fetch, push or
# commit, a process that would outlive the tool call and change the repository behind it.
_QUIET = ("-c", "maintenance.auto=false", "-c", "gc.auto=0", "-c", "receive.autogc=false")
_EXCLUDE = f"/{FOLDER}/"


def _checked_name(name):
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("name the worktree with 1 to 40 lowercase letters, digits or dashes")
    return name


def _real_dir(path):
    try:
        meta = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(meta.st_mode) or path.resolve() != path:
        raise RepositoryError("expected a real directory, not a link or a file")
    return True


class SeatGit:
    def __init__(self, workspace: Workspace, executable: str, forge=None):
        self.repository = Repository(workspace, executable)
        self.root, self.executable = self.repository.root, executable
        self.forge = None
        if forge is not None:
            forge = Path(forge).absolute()
            if forge.resolve() != forge or forge.is_relative_to(self.root.resolve()):
                raise ValueError("the seat forge must be a real folder outside the workspace")
            meta = forge.stat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
                raise ValueError("the seat forge folder must be private and owned by the operator")
            self.forge = forge

    async def _run(self, args, *, cwd="/", files=False, seconds=60, limit=65_536, https=None):
        """Trusted Git with a fixed environment; returns stdout. Raises with a fixed message.

        https: let Git use HTTPS and nothing else, handing it these open files (seat_github's
        token); then the exit status is returned beside stdout and judged by the caller, and
        Git's own helper processes end with it."""
        env = dict(_GIT_ENV)
        transport = ["-c", "protocol.allow=never"]
        if https is not None:
            env["GIT_ALLOW_PROTOCOL"] = "https"
            transport += ["-c", "protocol.https.allow=always"]
        if files:
            env["GIT_ALLOW_PROTOCOL"] = "file"
            transport += ["-c", "protocol.file.allow=always"]
        proc = await asyncio.create_subprocess_exec(
            self.executable, "--no-pager", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "credential.helper=", "-c", "commit.gpgsign=false", "-c", "submodule.recurse=false", *_QUIET,
            *transport, *args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            pass_fds=https or (), start_new_session=https is not None)
        try:
            async with asyncio.timeout(seconds):
                out, _ = await proc.communicate()
        except TimeoutError:
            raise RepositoryError("Git took too long") from None
        finally:
            if proc.returncode is None:
                try:
                    if https is None:
                        proc.kill()
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.communicate()
                if https is not None:
                    await self._group_gone(proc.pid)
        if https is not None:
            return proc.returncode, out[:limit]
        if proc.returncode:
            raise RepositoryError("Git refused or failed")
        return out[:limit]

    @staticmethod
    async def _group_gone(group, seconds=5):
        """Wait until no process of a killed group is left, so nothing of it outlives the call."""
        for _ in range(seconds * 50):
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                return
            await asyncio.sleep(0.02)

    def _clone_path(self, name):
        folder = self.root / FOLDER
        _real_dir(folder)
        return folder / _checked_name(name)

    async def _clone(self, name):
        """The verified clone: a real folder with a real .git whose configuration passes."""
        path = self._clone_path(name)
        if not _real_dir(path):
            raise ValueError(f"there is no worktree named {name}; make it with {WORKTREE}")
        clone = Repository(Workspace(path), self.executable)
        await clone._verify_checkout()
        head = (await self._git(path, "symbolic-ref", "-q", "HEAD")).strip()
        if head != f"refs/heads/seat/{name}".encode():
            raise ValueError(f"the worktree is no longer on its branch seat/{name}")
        return path

    async def _git(self, path, *args, files=False, seconds=60, limit=65_536):
        return await self._run(["--git-dir", str(path / ".git"), "--work-tree", str(path), *args],
                               cwd=str(path), files=files, seconds=seconds, limit=limit)

    def _exclude(self):
        info = self.repository.gitdir / "info"
        if not _real_dir(info):
            info.mkdir(mode=0o755)
        target = info / "exclude"
        fd = os.open(target, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_APPEND, 0o644)
        with os.fdopen(fd, "r+", encoding="utf-8") as stream:
            meta = os.fstat(stream.fileno())
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > 65_536:
                raise RepositoryError("the repository's exclude file is not an ordinary file")
            stream.seek(0)
            text = stream.read()
            if _EXCLUDE not in text.splitlines():
                stream.write(("" if not text or text.endswith("\n") else "\n") + _EXCLUDE + "\n")

    async def worktree(self, name):
        name = _checked_name(name)
        await self.repository._verify_checkout()
        return await self._place(name, self.root)

    def _free(self, name):
        """Where the clone called name goes; refused when something is there already."""
        folder = self.root / FOLDER
        if not _real_dir(folder):
            folder.mkdir(mode=0o755)
        path = folder / name
        if path.exists() or path.is_symlink():
            raise ValueError(f"a worktree named {name} already exists")
        return path

    async def _place(self, name, source, origin=None):
        """A standalone clone of the local repository source on a new branch seat/<name>. origin: the
        address to record as where it came from instead of source."""
        path = self._free(name)
        if source == self.root or _real_dir(self.repository.gitdir):
            self._exclude()
        await self._run(["clone", "--quiet", "--no-hardlinks", "--single-branch",
                         "--", str(source), str(path)], files=True, seconds=120)
        try:
            await Repository(Workspace(path), self.executable)._verify_checkout()
            if origin is not None:
                await self._git(path, "remote", "set-url", "origin", origin)
            await self._git(path, "switch", "--quiet", "--create", f"seat/{name}")
        except BaseException:
            raise RepositoryError("the clone could not be prepared; inspect it before retrying") from None
        base = await self._base(path)
        return {"worktree": f"{FOLDER}/{name}", "branch": f"seat/{name}", "base": base,
                "note": f"edit files under {FOLDER}/{name}/, then call {COMMIT}"}

    async def _base(self, path):
        refs = [ref for ref in (await self._git(path, "for-each-ref", "--format=%(refname:lstrip=3)",
                                                 "refs/remotes/origin")).split() if ref != b"HEAD"]
        return refs[0].decode() if len(refs) == 1 else None

    async def commit(self, name, message):
        if not isinstance(message, str) or not message.strip() or "\0" in message or len(message) > MAX_MESSAGE:
            raise ValueError(f"give a commit message of 1 to {MAX_MESSAGE} characters")
        path = await self._clone(name)
        await self._git(path, "add", "--all")
        changed = [line for line in (await self._git(path, "diff", "--cached", "--name-only", "-z")).split(b"\0")
                   if line]
        if not changed:
            raise ValueError("nothing changed in this worktree since its last commit")
        await self._commit(path, message)
        oid = (await self._git(path, "rev-parse", "--verify", "HEAD")).strip()
        if not _OID.fullmatch(oid):
            raise RepositoryError("Git gave an unexpected commit id")
        return {"branch": f"seat/{name}", "commit": oid.decode(), "files": len(changed)}

    async def _commit(self, path, message):
        # The message travels on stdin, never on the command line.
        env = dict(_GIT_ENV)
        proc = await asyncio.create_subprocess_exec(
            self.executable, "--no-pager", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "credential.helper=", "-c", "commit.gpgsign=false", "-c", "protocol.allow=never", *_QUIET, *_IDENTITY,
            "--git-dir", str(path / ".git"), "--work-tree", str(path),
            "commit", "--quiet", "--no-verify", "--cleanup=verbatim", "--file", "-",
            cwd="/", env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(60):
                await proc.communicate(message.encode("utf-8"))
        except TimeoutError:
            raise RepositoryError("Git took too long") from None
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.communicate()
        if proc.returncode:
            raise RepositoryError("Git refused or failed")

    def _pull_fields(self, title, body):
        if self.forge is None:
            raise ValueError("no local forge is configured")
        if not isinstance(title, str) or not title.strip() or "\0" in title or len(title) > MAX_TITLE:
            raise ValueError(f"give a title of 1 to {MAX_TITLE} characters")
        if not isinstance(body, str) or "\0" in body or len(body) > MAX_BODY:
            raise ValueError(f"give a body of at most {MAX_BODY} characters")

    async def _forge_dirs(self):
        bare = self.forge / "repo.git"
        if not _real_dir(bare):
            await self._run(["init", "--quiet", "--bare", "--", str(bare)])
        pulls = self.forge / "pulls"
        if not _real_dir(pulls):
            pulls.mkdir(mode=0o700)
        return bare, pulls

    def _record(self, pulls, name, base, oid, title, body):
        numbers = [int(item.stem) for item in pulls.iterdir() if item.suffix == ".json" and item.stem.isdigit()]
        if len(numbers) >= MAX_PULLS:
            raise ValueError("the local forge already holds its limit of pull requests")
        number = max(numbers, default=0) + 1
        record = {"number": number, "head": f"seat/{name}", "base": base, "commit": oid,
                  "title": title, "body": body, "opened": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        fd = os.open(pulls / f"{number}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
        return {"number": number, "head": f"seat/{name}", "base": base, "commit": oid,
                "where": "the operator's local forge (not GitHub)"}

    async def pull_request(self, name, title, body=""):
        self._pull_fields(title, body)
        path = await self._clone(name)
        base = await self._base(path)
        if base is None:
            raise ValueError("the worktree's base branch is not known")
        oid = (await self._git(path, "rev-parse", "--verify", f"refs/heads/seat/{name}")).strip()
        bare, pulls = await self._forge_dirs()
        await self._git(path, "push", "--quiet", "--no-verify", "--", str(bare),
                        f"refs/remotes/origin/{base}:refs/heads/{base}", f"refs/heads/seat/{name}:refs/heads/seat/{name}",
                        files=True, seconds=120)
        return self._record(pulls, name, base, oid.decode(), title, body)

    # --- The solid room (run plan v7 A6). seed() and export() run on the room; ---------------
    # --- pull_request_bundle() runs on the bench. ---------------------------------------------

    async def seed(self, bundle):
        """On the room: make this empty workspace a checkout of the one branch in the Git bundle the
        bench put at SEED (solid_git.seed). The workspace must hold nothing else. The bundle is
        removed before the checkout, and the result must pass the light room's checkout rules."""
        if bundle != SEED:
            raise ValueError("the seed bundle has a fixed name")
        if sorted(os.listdir(self.root)) != [SEED]:
            # Refused: take back the bundle the bench just put here, so a refusal leaves nothing behind.
            leftover = self.root / SEED
            if leftover.is_file() and not leftover.is_symlink():
                leftover.unlink()
            raise ValueError("the room's workspace must hold nothing but the seed bundle; reset it first")
        source = self.root / SEED
        meta = source.lstat()
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise RepositoryError("the seed bundle is not an ordinary file")
        heads = [line.split(b" ") for line in (await self._run(["bundle", "list-heads", "--", str(source)])).splitlines()
                 if line]
        if (len(heads) != 1 or len(heads[0]) != 2 or not _OID.fullmatch(heads[0][0])
                or not heads[0][1].startswith(b"refs/heads/")
                or not _BRANCH.fullmatch(heads[0][1][len(b"refs/heads/"):].decode("ascii", "replace"))):
            raise ValueError("the seed bundle must hold exactly one branch")
        ref = heads[0][1].decode("ascii")
        try:
            await self._run(["init", "--quiet", "--template=", "--", str(self.root)])
            await self._git(self.root, "fetch", "--quiet", "--no-tags", "--update-head-ok", "--", str(source),
                            f"{ref}:{ref}", files=True, seconds=120)
        finally:
            source.unlink()
        await self._git(self.root, "symbolic-ref", "HEAD", ref)
        await self._git(self.root, "reset", "--quiet", "--hard", seconds=120)
        await self.repository._verify_checkout()
        oid = (await self._git(self.root, "rev-parse", "--verify", "HEAD")).strip()
        if oid != heads[0][0]:
            raise RepositoryError("the seeded checkout is not the bundle's branch")
        return {"branch": ref[len("refs/heads/"):], "commit": oid.decode()}

    async def export(self, name):
        """On the room: the worktree's seat branch and its base as one Git bundle (base64), for the
        bench's forge. Reads only."""
        path = await self._clone(name)
        base = await self._base(path)
        if base is None:
            raise ValueError("the worktree's base branch is not known")
        oid = (await self._git(path, "rev-parse", "--verify", f"refs/heads/seat/{name}")).strip()
        data = await self._git(path, "bundle", "create", "--quiet", "-", f"refs/remotes/origin/{base}",
                               f"refs/heads/seat/{name}", seconds=120, limit=MAX_BUNDLE + 1)
        if len(data) > MAX_BUNDLE:
            raise ValueError(f"the seat branch is larger than {MAX_BUNDLE} bytes as a bundle")
        return {"base": base, "commit": oid.decode(), "bundle": base64.b64encode(data).decode("ascii")}

    async def pull_request_bundle(self, name, title, body, sent):
        """On the bench: open a pull request on this bench's forge for a seat branch the room sent
        as data (export()'s answer). The bundle must hold exactly the seat branch at the commit
        the room named and its base; this machine's trusted Git checks every object (fsck) and
        fetches the two refs into the forge without forcing, as the light room's push does, and
        atomically: either both refs move or neither does."""
        self._pull_fields(title, body)
        name = _checked_name(name)
        if not isinstance(sent, dict) or set(sent) != {"base", "commit", "bundle"}:
            raise RepositoryError("the room's answer is not a seat branch export")
        base, oid, packed = sent["base"], sent["commit"], sent["bundle"]
        if (not isinstance(base, str) or not _BRANCH.fullmatch(base) or ".." in base or base.endswith(".lock")
                or not isinstance(oid, str) or not _OID.fullmatch(oid.encode()) or not isinstance(packed, str)
                or len(packed) > (MAX_BUNDLE + 2) // 3 * 4):
            raise RepositoryError("the room's answer is not a seat branch export")
        try:
            data = base64.b64decode(packed, validate=True)
        except (binascii.Error, ValueError):
            raise RepositoryError("the room's answer is not a seat branch export") from None
        if not data or len(data) > MAX_BUNDLE:
            raise RepositoryError("the room's answer is not a seat branch export")
        await self._run(["check-ref-format", f"refs/heads/{base}"])
        bare, pulls = await self._forge_dirs()
        with tempfile.TemporaryDirectory(prefix=".incoming-", dir=self.forge) as incoming:
            source = Path(incoming) / "seat.bundle"
            fd = os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            heads = sorted(tuple(line.split(b" ")) for line in
                           (await self._run(["bundle", "list-heads", "--", str(source)])).splitlines() if line)
            if (len(heads) != 2 or any(len(head) != 2 or not _OID.fullmatch(head[0]) for head in heads)
                    or (oid.encode(), f"refs/heads/seat/{name}".encode()) not in heads
                    or f"refs/remotes/origin/{base}".encode() not in [head[1] for head in heads]):
                raise RepositoryError("the bundle does not hold exactly the seat branch and its base")
            # Git before 2.46 does not check objects fetched from a bundle, so the bundle is opened
            # into a private staging repository first and every object in it is checked there
            # (fsck --strict); only then does the forge fetch it, checking each object again.
            staging = Path(incoming) / "staging.git"
            await self._run(["init", "--quiet", "--bare", "--template=", "--", str(staging)])
            await self._run(["--git-dir", str(staging), "fetch", "--quiet", "--no-tags", "--atomic", "--no-write-fetch-head",
                             "--", str(source), f"refs/remotes/origin/{base}:refs/heads/{base}",
                             f"refs/heads/seat/{name}:refs/heads/seat/{name}"], files=True, seconds=120)
            await self._run(["--git-dir", str(staging), "fsck", "--strict", "--no-dangling", "--no-reflogs",
                             "--no-progress"], seconds=120)
            await self._run(["--git-dir", str(bare), "-c", "fetch.fsckObjects=true", "fetch", "--quiet", "--no-tags",
                             "--atomic", "--no-write-fetch-head", "--", str(staging), f"refs/heads/{base}:refs/heads/{base}",
                             f"refs/heads/seat/{name}:refs/heads/seat/{name}"], files=True, seconds=120)
        landed = (await self._run(["--git-dir", str(bare), "rev-parse", "--verify",
                                   f"refs/heads/seat/{name}"])).strip()
        if landed != oid.encode():
            raise RepositoryError("the forge's seat branch is not the commit the room named")
        return self._record(pulls, name, base, oid, title, body)

    def specs(self):
        specs = [
            ToolSpec(WORKTREE, f"Make your own isolated copy of this repository at {FOLDER}/<name> on a new branch "
                               "seat/<name>. Edit files there; the operator's checkout and branches are not touched.",
                     {"name": 40}, SCOPE, "allow", self.worktree, timeout=150),
            ToolSpec(COMMIT, "Commit everything changed in your worktree on its seat branch.",
                     {"name": 40, "message": MAX_MESSAGE}, SCOPE, "allow", self.commit, timeout=150),
        ]
        if self.forge is not None:
            specs.append(ToolSpec(PULL, "Open a pull request for your worktree's seat branch against its base, on the "
                                        "operator's local forge (a stand-in; never GitHub).",
                                  {"name": 40, "title": MAX_TITLE, "body": MAX_BODY}, FORGE_SCOPE, "allow",
                                  self.pull_request, timeout=150, optional=frozenset({"body"})))
        return specs
