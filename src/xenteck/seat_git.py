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
"""
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat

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
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}", re.ASCII)
_OID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}", re.ASCII)
_IDENTITY = ("-c", "user.name=XenTeck seat", "-c", "user.email=seat@xenteck.invalid")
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

    async def _run(self, args, *, cwd="/", files=False, seconds=60):
        """Trusted Git with a fixed environment; returns stdout. Raises with a fixed message."""
        env = dict(_GIT_ENV)
        transport = ["-c", "protocol.allow=never"]
        if files:
            env["GIT_ALLOW_PROTOCOL"] = "file"
            transport += ["-c", "protocol.file.allow=always"]
        proc = await asyncio.create_subprocess_exec(
            self.executable, "--no-pager", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "credential.helper=", "-c", "commit.gpgsign=false", "-c", "submodule.recurse=false",
            *transport, *args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(seconds):
                out, _ = await proc.communicate()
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
        return out[:65_536]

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

    async def _git(self, path, *args, files=False, seconds=60):
        return await self._run(["--git-dir", str(path / ".git"), "--work-tree", str(path), *args],
                               cwd=str(path), files=files, seconds=seconds)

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
        folder = self.root / FOLDER
        if not _real_dir(folder):
            folder.mkdir(mode=0o755)
        path = folder / name
        if path.exists() or path.is_symlink():
            raise ValueError(f"a worktree named {name} already exists")
        self._exclude()
        await self._run(["clone", "--quiet", "--no-hardlinks", "--single-branch",
                         "--", str(self.root), str(path)], files=True, seconds=120)
        try:
            await Repository(Workspace(path), self.executable)._verify_checkout()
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
            "-c", "credential.helper=", "-c", "commit.gpgsign=false", "-c", "protocol.allow=never", *_IDENTITY,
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

    async def pull_request(self, name, title, body=""):
        if self.forge is None:
            raise ValueError("no local forge is configured")
        if not isinstance(title, str) or not title.strip() or "\0" in title or len(title) > MAX_TITLE:
            raise ValueError(f"give a title of 1 to {MAX_TITLE} characters")
        if not isinstance(body, str) or "\0" in body or len(body) > MAX_BODY:
            raise ValueError(f"give a body of at most {MAX_BODY} characters")
        path = await self._clone(name)
        base = await self._base(path)
        if base is None:
            raise ValueError("the worktree's base branch is not known")
        oid = (await self._git(path, "rev-parse", "--verify", f"refs/heads/seat/{name}")).strip()
        bare = self.forge / "repo.git"
        if not _real_dir(bare):
            await self._run(["init", "--quiet", "--bare", "--", str(bare)])
        pulls = self.forge / "pulls"
        if not _real_dir(pulls):
            pulls.mkdir(mode=0o700)
        await self._git(path, "push", "--quiet", "--no-verify", "--", str(bare),
                        f"refs/remotes/origin/{base}:refs/heads/{base}", f"refs/heads/seat/{name}:refs/heads/seat/{name}",
                        files=True, seconds=120)
        numbers = [int(item.stem) for item in pulls.iterdir() if item.suffix == ".json" and item.stem.isdigit()]
        if len(numbers) >= MAX_PULLS:
            raise ValueError("the local forge already holds its limit of pull requests")
        number = max(numbers, default=0) + 1
        record = {"number": number, "head": f"seat/{name}", "base": base, "commit": oid.decode(),
                  "title": title, "body": body, "opened": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        fd = os.open(pulls / f"{number}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
        return {"number": number, "head": f"seat/{name}", "base": base, "commit": oid.decode(),
                "where": "the operator's local forge (not GitHub)"}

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
