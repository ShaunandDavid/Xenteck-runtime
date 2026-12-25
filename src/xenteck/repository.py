"""Operator-only, bounded Git views for an explicitly trusted local checkout."""
import argparse
import asyncio
from contextlib import ExitStack
from difflib import unified_diff
from hashlib import new as new_hash, sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat

from .local_paths import _file_stamp, _folder_at, _root, _stamp
from .policy import ToolSpec
from .workspace import MAX_FILE, PRIVATE, Workspace

_OID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}")
_CONFLICT_MODES = {b"100644", b"100755", b"120000", b"160000"}
_CONFLICT_PATH_LIMIT = 64
_BRANCH_LIMIT = 64
_COMPARE_LIMIT = 512
_CHANGED_PATH_LIMIT = 128
_PATH_HISTORY_LIMIT = 16
_BRANCH_TEXT_BYTES = 32_768
_BRANCH_TEXT_LINES = 800
_BRANCH_DIFF_BYTES = 12_288
_PATH_STATUS = {b"A": "added", b"D": "deleted", b"M": "modified", b"T": "type_changed"}
_LOCAL_HEADS = b"refs/heads/"
_REF_NAME_BYTES = 240
_HEAD_BYTES = len(b"ref: ") + len(_LOCAL_HEADS) + _REF_NAME_BYTES + 1
_SAFE_CONFIG = {
    b"core.repositoryformatversion", b"core.filemode", b"core.bare",
    b"core.logallrefupdates", b"core.ignorecase", b"user.name", b"user.email",
    b"extensions.objectformat",
}
_REMOTE = re.compile(rb"remote\.[a-zA-Z0-9_-]+\.(?:url|fetch)|branch\.[a-zA-Z0-9_./-]+\.(?:remote|merge)")
_GIT_ENV = {
    "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_ATTR_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0",
    "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_OPTIONAL_LOCKS": "0",
}


def _setting(key):
    """Which Git setting it is, by its section and name only: the part between may be an address that
    holds a password."""
    section, _, name = key.partition(b".")
    name = name.rpartition(b".")[2]
    plain = re.compile(rb"[a-zA-Z0-9-]{1,40}")
    return f" (setting {section.decode()}.{name.decode()})" if plain.fullmatch(section) and plain.fullmatch(name) else ""


def _valid_path(path):
    return (0 < len(path) <= 512 and not any(ord(c) < 32 or ord(c) == 127 for c in path)
            and "\\" not in path
            and all(p not in {"", ".", ".."} and p.casefold() not in PRIVATE
                    and not p.casefold().startswith(".env.") for p in path.split("/")))


class RepositoryError(RuntimeError):
    pass


class Repository:
    def __init__(self, workspace: Workspace, executable: str):
        self.workspace = workspace
        self.root = workspace.root
        self.gitdir = self.root / ".git"
        if not Path(executable).is_absolute():
            raise ValueError("configure an absolute path to trusted Git")
        if self.root.resolve() != self.root:
            raise ValueError("checkout root must be a real path without symlinks")
        self.executable = executable
        self.identity = workspace.identity()

    async def _capture(self, args, limit=MAX_FILE, *, include_diagnostics=False, reject_diagnostics=False):
        stderr = (asyncio.subprocess.PIPE if reject_diagnostics else
                  asyncio.subprocess.STDOUT if include_diagnostics else asyncio.subprocess.DEVNULL)
        try:
            proc = await asyncio.create_subprocess_exec(
                self.executable, "--no-pager", "--no-optional-locks", *args, cwd="/",
                env=_GIT_ENV, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=stderr)
        except OSError:
            raise RepositoryError("could not start trusted Git") from None
        try:
            async with asyncio.timeout(3):
                data = bytearray()
                while chunk := await proc.stdout.read(4096):
                    data.extend(chunk)
                    if len(data) > limit:
                        raise RepositoryError("Git result exceeded its byte limit")
                # Keep diagnostics separate when path fields can contain any
                # non-NUL bytes. A blocked diagnostic stream also hits the deadline.
                if reject_diagnostics and await proc.stderr.read(1):
                    raise RepositoryError("Git reported a diagnostic while reading repository data")
                if await proc.wait():
                    raise RepositoryError("Git could not read the requested repository data")
                return bytes(data)
        except TimeoutError:
            raise RepositoryError("Git read timed out") from None
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.communicate()

    async def _verify_checkout(self):
        if (self.root.resolve() != self.root or self.workspace.identity() != self.identity
                or not stat.S_ISDIR(self.gitdir.lstat().st_mode)):
            raise RepositoryError("expected an unchanged root with a real, local .git directory")
        agenda = [self.gitdir]
        entries = 0
        while agenda:
            with os.scandir(agenda.pop()) as directory:
                for entry in directory:
                    entries += 1
                    if entries > 20_000:
                        raise RepositoryError("Git metadata exceeds its entry limit")
                    if (entry.name in {"alternates", "http-alternates", "commondir", "config.worktree", "grafts"}
                            or entry.name.endswith(".promisor")):
                        raise RepositoryError("Git metadata may depend on external objects or history")
                    kind = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(kind.st_mode):
                        agenda.append(entry.path)
                    elif not stat.S_ISREG(kind.st_mode) or kind.st_nlink != 1:
                        raise RepositoryError("Git metadata must be ordinary local files")
        config = self.gitdir / "config"
        if config.stat().st_size > MAX_FILE:
            raise RepositoryError("Git configuration exceeds its byte limit")
        # Separate command: inspect only the verified local file; do not read includes.
        raw = await self._capture(["config", "--file", str(config), "--no-includes",
                                   "--null", "--list"])
        oid_length = 40
        for pair in raw.split(b"\0"):
            if not pair:
                continue
            key, _, value = pair.partition(b"\n")
            if key not in _SAFE_CONFIG and not _REMOTE.fullmatch(key):
                raise RepositoryError("Git configuration is outside the read-only allowlist" + _setting(key))
            if ((key == b"core.bare" and value != b"false")
                    or (key == b"extensions.objectformat" and value not in {b"sha1", b"sha256"})
                    or (key == b"core.repositoryformatversion" and value not in {b"0", b"1"})):
                raise RepositoryError("unsupported Git repository format")
            if key == b"extensions.objectformat":
                oid_length = 64 if value == b"sha256" else 40
        return oid_length

    async def _git(self, *args, limit=MAX_FILE, include_diagnostics=False, reject_diagnostics=False):
        return await self._capture([
            "--literal-pathspecs", "--git-dir", str(self.gitdir), "--work-tree", str(self.root),
            "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
            "-c", "credential.helper=", "-c", "protocol.allow=never", *args,
        ], limit=limit, include_diagnostics=include_diagnostics, reject_diagnostics=reject_diagnostics)

    async def tracked(self):
        await self._verify_checkout()
        raw = await self._git("ls-files", "--cached", "-z")
        paths = sorted({name for item in raw.split(b"\0") if item
                        and _valid_path(name := item.decode("utf-8"))})
        return {"paths": paths[:64], "truncated": len(paths) > 64}

    async def history(self):
        await self._verify_checkout()
        raw = await self._git("log", "-8", "--no-notes", "--no-decorate", "--no-show-signature",
                              "--format=%H %ct", "HEAD", "--", limit=1024)
        commits = []
        for line in raw.splitlines():
            oid, sep, timestamp = line.partition(b" ")
            if not sep or not _OID.fullmatch(oid) or not timestamp.isdigit():
                raise RepositoryError("unexpected Git history format")
            commits.append({"commit": oid.decode("ascii"), "committed_at_unix": int(timestamp)})
        return {"commits": commits}

    @staticmethod
    def _branch_name(ref):
        if not ref.startswith(_LOCAL_HEADS):
            raise RepositoryError("expected a local branch ref")
        suffix = ref[len(_LOCAL_HEADS):]
        try:
            name = suffix.decode("utf-8", "strict")
        except UnicodeDecodeError:
            raise RepositoryError("local branch name is not supported") from None
        if (not 0 < len(suffix) <= _REF_NAME_BYTES or not name.isprintable()
                or name.startswith("-") or name.endswith(".") or ".." in name or "@{" in name
                or any(c in name for c in " ~^:?*[\\")
                or any(not part or part.startswith(".") or part.endswith(".lock")
                       for part in name.split("/"))):
            raise RepositoryError("local branch name is not supported")
        return name

    @staticmethod
    def _required_oid(raw, oid_length):
        if len(raw) != oid_length or not _OID.fullmatch(raw) or not raw.strip(b"0"):
            raise RepositoryError("unexpected Git object ID")
        return raw.decode("ascii")

    @classmethod
    def _branch_rows(cls, raw, oid_length):
        rows = {}
        if raw and not raw.endswith(b"\n"):
            raise RepositoryError("unexpected Git local branch listing")
        for line in raw.split(b"\n")[:-1]:
            parts = line.split(b"\0")
            if len(parts) != 4 or parts[2] != b"commit" or parts[3]:
                # Warnings (including skipped corrupt refs) are not partial results.
                raise RepositoryError("unexpected Git local branch listing")
            name = cls._branch_name(parts[0])
            if name in rows:
                raise RepositoryError("duplicate Git local branch")
            rows[name] = cls._required_oid(parts[1], oid_length)
            if len(rows) > _BRANCH_LIMIT:
                raise RepositoryError("Git local branch count limit exceeded")
        return rows

    async def _local_branch_tips(self, oid_length):
        raw = await self._git("for-each-ref", f"--count={_BRANCH_LIMIT + 1}", "--sort=refname",
                              "--format=%(refname)%00%(objectname)%00%(objecttype)%00%(symref)",
                              _LOCAL_HEADS.decode("ascii"), include_diagnostics=True)
        return self._branch_rows(raw, oid_length)

    def _read_head(self):
        gitdir = os.open(self.gitdir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open("HEAD", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=gitdir)
        finally:
            os.close(gitdir)
        with os.fdopen(fd, "rb") as head:
            info = os.fstat(head.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RepositoryError("expected an ordinary local HEAD file")
            raw = head.read(_HEAD_BYTES + 1)
        if len(raw) > _HEAD_BYTES or not raw.endswith(b"\n") or raw.count(b"\n") != 1:
            raise RepositoryError("unexpected Git HEAD format")
        return raw[:-1]

    async def head_pin(self):
        """Observe one exact current HEAD without listing branches or reading source."""
        marker = self._gitdir_identity()
        oid_length = await self._verify_checkout()
        head = self._read_head()
        if head.startswith(b"ref: "):
            self._branch_name(head[5:])
        else:
            self._required_oid(head, oid_length)

        async def resolve():
            raw = await self._git("rev-parse", "--verify", "HEAD^{commit}", limit=256, reject_diagnostics=True)
            if not raw.endswith(b"\n"):
                raise RepositoryError("unexpected local HEAD commit")
            return self._required_oid(raw[:-1], oid_length)

        commit = await resolve()
        if (await self._verify_checkout() != oid_length or await resolve() != commit
                or self._read_head() != head or self._gitdir_identity() != marker):
            raise RepositoryError("Git HEAD changed during observation")
        return commit

    async def branches(self):
        """Operator-only local branch tips; never switch HEAD or consult a remote."""
        oid_length = await self._verify_checkout()
        head = self._read_head()
        name = self._branch_name(head[5:]) if head.startswith(b"ref: ") else None
        if name is None:
            self._required_oid(head, oid_length)
        rows = await self._local_branch_tips(oid_length)
        resolved = await self._git("rev-parse", "--verify", "HEAD^{commit}", limit=256,
                                   include_diagnostics=True)
        if not resolved.endswith(b"\n"):
            raise RepositoryError("unexpected Git HEAD commit")
        commit = self._required_oid(resolved[:-1], oid_length)
        if (self.workspace.identity() != self.identity or self._read_head() != head
                or (rows.get(name) if name is not None else head.decode("ascii")) != commit):
            raise RepositoryError("Git HEAD disagrees with the local branch view")
        return {"head": {"state": "attached" if name is not None else "detached",
                         "branch": name, "commit": commit},
                "branches": [{"name": branch, "commit": oid} for branch, oid in sorted(rows.items())]}

    @classmethod
    def _comparison_rows(cls, raw, oid_length, left_tip, right_tip):
        if raw and not raw.endswith(b"\n"):
            raise RepositoryError("unexpected Git branch comparison format")
        seen = {}
        counts = {b"<": 0, b">": 0}
        for line in raw.split(b"\n")[:-1]:
            side = line[:1]
            if side not in counts:
                raise RepositoryError("unexpected Git branch comparison format")
            oid = cls._required_oid(line[1:], oid_length)
            if oid in seen:
                raise RepositoryError("duplicate Git comparison commit")
            seen[oid] = side
            counts[side] += 1
            if len(seen) > _COMPARE_LIMIT:
                raise RepositoryError("Git branch comparison commit limit exceeded")
        left_count, right_count = counts[b"<"], counts[b">"]
        if (bool(seen) != (left_tip != right_tip)
                or seen.get(left_tip) != (b"<" if left_count else None)
                or seen.get(right_tip) != (b">" if right_count else None)):
            raise RepositoryError("Git comparison disagrees with the selected tips")
        return left_count, right_count

    def _reject_shallow(self):
        if os.path.lexists(self.gitdir / "shallow"):
            raise RepositoryError("branch comparison requires a non-shallow local checkout")

    async def _check_pinned_pair(self, oid_length, left, right, left_tip, right_tip):
        self._reject_shallow()
        if self.workspace.identity() != self.identity:
            raise RepositoryError("checkout changed during branch comparison")
        rows = await self._local_branch_tips(oid_length)
        if rows.get(left) != left_tip or rows.get(right) != right_tip:
            raise RepositoryError("selected branch tip is stale or missing; list branches again")

    async def _pinned_pair(self, left, right, left_tip, right_tip):
        try:
            left_ref, right_ref = (name.encode("utf-8") for name in (left, right))
            left_oid, right_oid = (pin.encode("ascii") for pin in (left_tip, right_tip))
        except UnicodeEncodeError:
            raise RepositoryError("invalid branch comparison selection") from None
        left, right = (self._branch_name(_LOCAL_HEADS + ref) for ref in (left_ref, right_ref))
        oid_length = await self._verify_checkout()
        left_tip, right_tip = (self._required_oid(oid, oid_length) for oid in (left_oid, right_oid))
        pair = (oid_length, left, right, left_tip, right_tip)
        await self._check_pinned_pair(*pair)
        return pair

    async def compare_branches(self, left, right, left_tip, right_tip):
        """Operator-only exact symmetric commit counts for two pinned local tips."""
        pair = await self._pinned_pair(left, right, left_tip, right_tip)
        oid_length, left, right, left_tip, right_tip = pair
        raw = await self._git("rev-list", "--left-right", f"--max-count={_COMPARE_LIMIT + 1}",
                              f"{left_tip}...{right_tip}", "--", include_diagnostics=True)
        left_count, right_count = self._comparison_rows(raw, oid_length, left_tip, right_tip)
        await self._check_pinned_pair(*pair)
        if left_tip == right_tip:
            relation = "same_tip"
        elif not left_count:
            relation = "left_ancestor"
        elif not right_count:
            relation = "right_ancestor"
        else:
            relation = "neither_is_ancestor"
        return {"left": {"name": left, "commit": left_tip, "unique_commits": left_count},
                "right": {"name": right, "commit": right_tip, "unique_commits": right_count},
                "relation": relation}

    @staticmethod
    def _changed_path_rows(raw):
        if not raw:
            return [], 0
        if not raw.endswith(b"\0"):
            raise RepositoryError("unexpected Git changed-path framing")
        fields = raw.split(b"\0")[:-1]
        if len(fields) % 2:
            raise RepositoryError("unexpected Git changed-path framing")
        if len(fields) // 2 > _CHANGED_PATH_LIMIT:
            raise RepositoryError("Git changed-path count limit exceeded")
        seen = set()
        visible = []
        for status, name in zip(fields[::2], fields[1::2], strict=True):
            if status not in _PATH_STATUS or not name or name in seen:
                raise RepositoryError("unexpected Git changed-path entry")
            seen.add(name)
            try:
                path = name.decode("utf-8", "strict")
            except UnicodeDecodeError:
                continue
            if _valid_path(path) and path.isprintable():
                visible.append({"path": path, "status": _PATH_STATUS[status]})
        return sorted(visible, key=lambda entry: entry["path"]), len(seen) - len(visible)

    async def changed_paths(self, left, right, left_tip, right_tip):
        """Operator-only path metadata from an exact two-tip tree comparison."""
        pair = await self._pinned_pair(left, right, left_tip, right_tip)
        _, left, right, left_tip, right_tip = pair
        raw = await self._git("diff-tree", "-r", "--no-commit-id", "--name-status", "-z",
                              "--no-renames", "--no-ext-diff", "--no-textconv", "--no-relative",
                              "--ignore-submodules=none", left_tip, right_tip, "--",
                              reject_diagnostics=True)
        paths, omitted = self._changed_path_rows(raw)
        await self._check_pinned_pair(*pair)
        return {"left": {"name": left, "commit": left_tip},
                "right": {"name": right, "commit": right_tip},
                "paths": paths, "omitted_path_count": omitted}

    @classmethod
    def _path_history_rows(cls, raw, oid_length, path, limit):
        if raw and not raw.endswith(b"\0"):
            raise RepositoryError("unexpected Git path history framing")
        fields = raw.split(b"\0")[:-1]
        if len(fields) % 3 or len(fields) // 3 > limit + 1:
            raise RepositoryError("unexpected Git path history framing")
        name = path.encode("utf-8")
        rows, seen = [], set()
        for header, status, file in zip(fields[::3], fields[1::3], fields[2::3], strict=True):
            oid, sep, timestamp = header.partition(b" ")
            if (not sep or not re.fullmatch(rb"[0-9]{1,12}", timestamp)
                    or int(timestamp) >= 253402300800 or file != name
                    or status[:1] != b"\n" or status[1:] not in _PATH_STATUS):
                raise RepositoryError("unexpected Git path history entry")
            commit = cls._required_oid(oid, oid_length)
            if commit in seen:
                raise RepositoryError("duplicate Git path history commit")
            seen.add(commit)
            rows.append({"commit": commit, "committed_at_unix": int(timestamp),
                         "status": _PATH_STATUS[status[1:]]})
        return rows[:limit], len(rows) > limit

    async def path_history(self, branch, tip, path, limit=_PATH_HISTORY_LIMIT):
        """Operator-only first-parent history of one literal path on a pinned local branch."""
        if not _valid_path(path) or not path.isprintable():
            raise RepositoryError("provide one confined printable repository-relative file path")
        if type(limit) is not int or not 1 <= limit <= _PATH_HISTORY_LIMIT:
            raise RepositoryError("choose a history limit from 1 to 16")
        try:
            branch = self._branch_name(_LOCAL_HEADS + branch.encode("utf-8"))
            tip_bytes = tip.encode("ascii")
        except UnicodeEncodeError:
            raise RepositoryError("invalid path history selection") from None
        gitdir = self._gitdir_identity()
        oid_length = await self._verify_checkout()
        tip = self._required_oid(tip_bytes, oid_length)

        async def check_selection():
            if self._gitdir_identity() != gitdir or self.workspace.identity() != self.identity:
                raise RepositoryError("checkout changed during path history review")
            if os.path.lexists(self.gitdir / "shallow"):
                raise RepositoryError("path history requires a non-shallow local checkout")
            if (await self._local_branch_tips(oid_length)).get(branch) != tip:
                raise RepositoryError("selected branch tip is stale or missing; list branches again")
            if (self._gitdir_identity() != gitdir or self.workspace.identity() != self.identity
                    or os.path.lexists(self.gitdir / "shallow")):
                raise RepositoryError("checkout changed during path history review")

        await check_selection()
        at_tip = self._blob_id(await self._git("ls-tree", "-z", tip, "--", path,
                                               reject_diagnostics=True), path, True)
        if at_tip is not None:
            self._required_oid(at_tip[1], oid_length)
        raw = await self._git("log", "--first-parent", "--diff-merges=first-parent", "--root",
                              "--no-notes", "--no-decorate", "--no-show-signature", "--no-renames",
                              "--no-ext-diff", "--no-textconv", "--no-relative", "--name-status", "-z",
                              "--format=%H %ct", f"--max-count={limit + 1}", tip, "--", path,
                              limit=16_384, reject_diagnostics=True)
        rows, truncated = self._path_history_rows(raw, oid_length, path, limit)
        if await self._verify_checkout() != oid_length:
            raise RepositoryError("checkout changed during path history review")
        await check_selection()
        return {"branch": branch, "tip": tip, "path": path, "basis": "first_parent_literal_path",
                "present_at_tip": at_tip is not None, "commits": rows, "truncated": truncated}

    @staticmethod
    def _conflict_index(raw, oid_length):
        if raw and not raw.endswith(b"\0"):
            raise RepositoryError("unexpected Git conflict index format")
        paths = {}
        for record in raw.split(b"\0")[:-1]:
            fields, tab, name = record.partition(b"\t")
            parts = fields.split(b" ")
            if not tab or not name or len(parts) != 3:
                raise RepositoryError("unexpected Git conflict index format")
            mode, oid, stage = parts
            if (mode not in _CONFLICT_MODES or len(oid) != oid_length
                    or not _OID.fullmatch(oid) or not oid.strip(b"0")
                    or stage not in {b"1", b"2", b"3"}):
                raise RepositoryError("unexpected Git conflict index entry")
            stages = paths.setdefault(name, {})
            if stage in stages:
                raise RepositoryError("duplicate Git conflict stage")
            if len(paths) > _CONFLICT_PATH_LIMIT:
                raise RepositoryError("Git conflict path count limit exceeded")
            stages[stage] = {"stage": int(stage), "mode": mode.decode("ascii"),
                             "object_id": oid.decode("ascii")}
        visible = []
        for name, stages in paths.items():
            try:
                path = name.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if _valid_path(path):
                visible.append({"path": path, "stages": [stages[key] for key in sorted(stages)]})
        return {"index_state": "unmerged_entries" if paths else "no_unmerged_entries",
                "paths": visible, "omitted_path_count": len(paths) - len(visible)}

    async def conflicts(self):
        """Operator-only unmerged index inventory; no blobs or worktree bytes."""
        oid_length = await self._verify_checkout()
        raw = await self._git("ls-files", "--unmerged", "-z", "--")
        return self._conflict_index(raw, oid_length)

    @staticmethod
    def _blob_id(raw, path, head):
        entries = raw.split(b"\0")[:-1]
        if not raw:
            return None
        if len(entries) != 1 or not raw.endswith(b"\0"):
            raise RepositoryError("selected path is unmerged or is not a single file")
        fields, tab, filename = entries[0].partition(b"\t")
        parts = fields.split()
        if not tab or filename != path.encode("utf-8") or len(parts) != 3:
            raise RepositoryError("unexpected Git file entry")
        if head:
            mode, kind, oid = parts
            valid = kind == b"blob"
        else:
            mode, oid, stage = parts
            valid = stage == b"0"
        if mode not in {b"100644", b"100755"} or not valid or not _OID.fullmatch(oid):
            raise RepositoryError("selected path is not a regular tracked file")
        return mode, oid

    def _gitdir_identity(self):
        info = self.gitdir.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise RepositoryError("expected a real local Git directory")
        return info.st_dev, info.st_ino

    async def _branch_text(self, oid, oid_length, *, allow_crlf=False):
        algorithm = "sha1" if oid_length == 40 else "sha256"
        data = await self._git("cat-file", "blob", oid, limit=_BRANCH_TEXT_BYTES, reject_diagnostics=True)
        blob = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
        if new_hash(algorithm, blob).hexdigest() != oid:
            raise RepositoryError("Git blob did not match its recorded identity")
        return self._preview_lines(data, allow_crlf=allow_crlf)

    @staticmethod
    def _preview_lines(data, *, allow_crlf=False):
        try:
            text = data.decode("utf-8", "strict")
        except UnicodeDecodeError:
            raise RepositoryError("selected file is not supported UTF-8 text") from None
        visible = text.replace("\r\n", "\n") if allow_crlf else text
        if any(ch not in "\t\n" and not ch.isprintable() for ch in visible):
            raise RepositoryError("selected file is not supported UTF-8 text")
        lines = text.splitlines(keepends=True)
        if len(lines) > _BRANCH_TEXT_LINES:
            raise RepositoryError("selected file exceeds the line limit")
        return lines

    @staticmethod
    def _branch_preview(before, after, *, left="left", right="right"):
        # Native unified_diff omits the final LF for an unterminated source
        # line; keep that distinction explicit and never slice through a row.
        window, size = [], 0
        for row in unified_diff(before, after, fromfile=left, tofile=right, n=2):
            if not row.endswith("\n"):
                row += "\n\\ No newline at end of file\n"
            size += len(row.encode("utf-8"))
            if size > _BRANCH_DIFF_BYTES:
                return "".join(window), True
            window.append(row)
        return "".join(window), False

    async def branch_file(self, left, right, left_tip, right_tip, path):
        """Operator-only preview of one ordinary text path at two pinned local tips."""
        if not _valid_path(path) or not path.isprintable():
            raise RepositoryError("provide one confined printable repository-relative file path")
        gitdir = self._gitdir_identity()
        pair = await self._pinned_pair(left, right, left_tip, right_tip)
        oid_length, _, _, left_tip, right_tip = pair
        if self._gitdir_identity() != gitdir:
            raise RepositoryError("Git directory changed during file review")
        entries = []
        for tip in (left_tip, right_tip):
            raw = await self._git("ls-tree", "-z", tip, "--", path, reject_diagnostics=True)
            entry = self._blob_id(raw, path, True)
            entries.append(None if entry is None else (entry[0].decode("ascii"),
                                                         self._required_oid(entry[1], oid_length)))
        if not any(entries):
            raise RepositoryError("selected file is absent at both branch tips")
        old, new = entries
        texts = {}
        for entry in entries:
            if entry is not None and entry[1] not in texts:
                texts[entry[1]] = await self._branch_text(entry[1], oid_length)
        before = texts[old[1]] if old else []
        after = texts[new[1]] if new else []
        preview, truncated = self._branch_preview(before, after)
        if self._gitdir_identity() != gitdir or await self._verify_checkout() != oid_length:
            raise RepositoryError("Git directory changed during file review")
        await self._check_pinned_pair(*pair)
        if self._gitdir_identity() != gitdir:
            raise RepositoryError("Git directory changed during file review")
        status = ("added" if old is None else "deleted" if new is None else "unchanged" if old == new else
                  "mode_changed" if old[1] == new[1] else "modified")
        return {"path": path, "status": status, "left_mode": old[0] if old else None,
                "right_mode": new[0] if new else None, "preview": preview, "truncated": truncated}

    def _worktree_text_snapshot(self, path):
        # Walk only the selected path, preserving identities even when absent.
        # An absent member is distinct from a symlink, directory or unsafe file.
        with ExitStack() as stack:
            directory = stack.enter_context(_root(self.root))
            meta = os.fstat(directory)
            if self.workspace.identity_for_stat(meta) != self.identity:
                raise RepositoryError("checkout root changed during worktree review")
            chain = [_stamp(meta)]
            parts = path.split("/")
            try:
                for component in parts[:-1]:
                    directory = stack.enter_context(_folder_at(directory, component))
                    chain.append(_stamp(os.fstat(directory)))
                named = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return None, tuple(chain)
            if not stat.S_ISREG(named.st_mode) or named.st_nlink != 1:
                raise RepositoryError("worktree path is not one regular file")
            descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(descriptor, "rb") as stream:
                before = _file_stamp(named)
                if _file_stamp(os.fstat(stream.fileno())) != before:
                    raise RepositoryError("worktree file changed before reading")
                data = stream.read(_BRANCH_TEXT_BYTES + 1)
                if len(data) > _BRANCH_TEXT_BYTES:
                    raise RepositoryError("worktree file exceeds the preview byte limit")
                after = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
                if _file_stamp(os.fstat(stream.fileno())) != before or _file_stamp(after) != before:
                    raise RepositoryError("worktree file changed during reading")
            mode = "100755" if named.st_mode & stat.S_IXUSR else "100644"
            return (data, mode), (*chain, before)

    async def worktree_file(self, head_tip, path):
        """Read committed, staged and on-disk text for one exact tracked path."""
        if not _valid_path(path) or not path.isprintable():
            raise RepositoryError("provide one confined printable repository-relative file path")
        gitdir = self._gitdir_identity()
        oid_length = await self._verify_checkout()
        try:
            head_pin = self._required_oid(head_tip.encode("ascii"), oid_length)
        except UnicodeEncodeError:
            raise RepositoryError("provide one full lowercase Git object ID") from None
        head = self._read_head()
        if head.startswith(b"ref: "):
            self._branch_name(head[5:])
        else:
            self._required_oid(head, oid_length)

        async def check_head():
            raw = await self._git("rev-parse", "--verify", "HEAD^{commit}", limit=256, reject_diagnostics=True)
            if raw != head_pin.encode("ascii") + b"\n" or self._read_head() != head or self._gitdir_identity() != gitdir:
                raise RepositoryError("Git HEAD changed or does not match the selected commit")

        async def read_index():
            return await self._git("ls-files", "--stage", "-z", "--", path, limit=4096, reject_diagnostics=True)

        await check_head()
        old = self._blob_id(await self._git("ls-tree", "-z", head_pin, "--", path, reject_diagnostics=True), path, True)
        raw_index = await read_index()
        index = self._blob_id(raw_index, path, False)
        if old is None and index is None:
            raise RepositoryError("selected file is not tracked in HEAD or the index")

        async def intent_to_add():
            if old is not None or index is None:
                return False
            algorithm = "sha1" if oid_length == 40 else "sha256"
            if index[1] != new_hash(algorithm, b"blob 0\0").hexdigest().encode("ascii"):
                return False
            # Git's index uses the empty blob for both an intentionally staged
            # empty file and an intent-to-add placeholder. Ask Git's cached
            # comparison for just this exact empty entry and no diff drivers.
            raw = await self._git("diff-index", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff",
                                  "--no-textconv", "--ita-invisible-in-index", "--abbrev=" + str(oid_length),
                                  head_pin, "--", path, limit=4096, reject_diagnostics=True)
            expected = b":" + b" ".join((b"000000", index[0], b"0" * oid_length, index[1], b"A"))
            if raw and raw != expected + b"\0" + path.encode("utf-8") + b"\0":
                raise RepositoryError("unexpected Git index metadata")
            return not raw

        intent = await intent_to_add()
        effective = None if intent else index
        initial = self._worktree_text_snapshot(path)
        current = initial[0]
        texts = {}
        for entry in (old, effective):
            if entry is not None and entry[1] not in texts:
                oid = self._required_oid(entry[1], oid_length)
                texts[entry[1]] = await self._branch_text(oid, oid_length, allow_crlf=True)
        before = texts[old[1]] if old else []
        staged = texts[effective[1]] if effective else []
        working = self._preview_lines(current[0], allow_crlf=True) if current else []
        mode_old = old[0].decode("ascii") if old else None
        mode_index = effective[0].decode("ascii") if effective else None
        mode_work = current[1] if current else None

        def layer(left, right, modes, labels):
            if modes[0] is None:
                status = "added" if modes[1] is not None else "unchanged"
            elif modes[1] is None:
                status = "deleted"
            else:
                status = ("modified" if left != right else "mode_changed" if modes[0] != modes[1] else "unchanged")
            diff, truncated = self._branch_preview(left, right, left=labels[0], right=labels[1])
            return {"status": status, "preview": diff, "truncated": truncated}

        result = {
            "path": path, "head_commit": head_pin, "index_intent_to_add": intent,
            "index_oid": effective[1].decode("ascii") if effective else None,
            "working_sha256": sha256(current[0]).hexdigest() if current else None,
            "head_mode": mode_old, "index_mode": mode_index, "working_mode": mode_work,
            "staged": layer(before, staged, (mode_old, mode_index), ("HEAD", "index")),
            "unstaged": layer(staged, working, (mode_index, mode_work), ("index", "worktree")),
            "authorizes_mutation": False,
        }
        if (await self._verify_checkout() != oid_length or await read_index() != raw_index
                or await intent_to_add() != intent):
            raise RepositoryError("Git index changed during worktree review")
        await check_head()
        if self._worktree_text_snapshot(path) != initial:
            raise RepositoryError("worktree file changed during worktree review")
        return result

    async def inspect(self, path):
        if not _valid_path(path):
            raise ValueError("provide one confined repository-relative file path")
        await self._verify_checkout()
        head = self._blob_id(await self._git("ls-tree", "-z", "HEAD", "--", path), path, True)
        index = self._blob_id(await self._git("ls-files", "--stage", "-z", "--", path), path, False)
        if not (head or index):
            raise RepositoryError("selected file is not tracked")
        try:
            working = await self.workspace.read(path)
        except FileNotFoundError:
            working = None

        async def blob(oid):
            return (await self._git("cat-file", "blob", oid[1].decode())).decode("utf-8") if oid else None

        before = await blob(head)
        staged = before if head == index else await blob(index)
        def delta(old, new):
            patch = "".join(unified_diff((old or "").splitlines(keepends=True),
                                         (new or "").splitlines(keepends=True),
                                         fromfile="before", tofile="after", n=2))
            return {"text": patch[:1600], "truncated": len(patch) > 1600}

        return {
            "path": path, "staged": head != index, "working_content_changed": staged != working,
            "working_sha256": None if working is None else sha256(working.encode("utf-8")).hexdigest(),
            "staged_diff": delta(before, staged), "working_diff": delta(staged, working),
        }


    def specs(self):
        return [
            ToolSpec("git.tracked", "List bounded indexed paths from the approved local repository",
                     {}, "git:read", "allow", self.tracked, timeout=15),
            ToolSpec("git.history", "Read recent commit IDs and timestamps from the approved local repository",
                     {}, "git:read", "allow", self.history, timeout=15),
            ToolSpec("git.inspect", "Preview staged and unstaged content changes for one tracked file",
                     {"path": 512}, "git:read", "allow", self.inspect, timeout=25),
        ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, help="Explicitly trusted checkout root")
    parser.add_argument("--git", default=shutil.which("git"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tracked")
    commands.add_parser("history")
    commands.add_parser("branches", help="List local branch tips and attached or detached HEAD")
    for command, summary in (
        ("compare-branches", "Compare the ancestry of two exact local branch tips"),
        ("changed-paths", "List changed path metadata between two exact local branch tips"),
        ("branch-file", "Preview one committed text file between two exact local branch tips"),
    ):
        compare = commands.add_parser(command, help=summary)
        compare.add_argument("left")
        compare.add_argument("right")
        compare.add_argument("--left-tip", required=True, metavar="OID")
        compare.add_argument("--right-tip", required=True, metavar="OID")
        if command == "branch-file":
            compare.add_argument("path")
    commands.add_parser("conflicts", help="List unmerged index paths and stages without reading file contents")
    path_history = commands.add_parser("path-history", help="List local first-parent changes for one exact path")
    path_history.add_argument("branch")
    path_history.add_argument("--tip", required=True, metavar="OID")
    path_history.add_argument("--limit", type=int, default=_PATH_HISTORY_LIMIT)
    path_history.add_argument("path")
    worktree = commands.add_parser("worktree-file", help="Separate staged and unstaged changes for one pinned path")
    worktree.add_argument("--head", required=True, metavar="OID")
    worktree.add_argument("path")
    snap = commands.add_parser("snapshot-files", help="Preview or stage exact committed text, ignoring local edits")
    snap.add_argument("--head", required=True, metavar="OID")
    snap.add_argument("--output", help="New private candidate directory outside the checkout")
    snap.add_argument("--expect", help="Exact earlier snapshot review SHA-256")
    git_mode = snap.add_mutually_exclusive_group()
    git_mode.add_argument("--with-git", action="store_true", help="Seed a standalone disposable Git workspace")
    git_mode.add_argument("--with-worktree", action="store_true",
                          help="Also create one relative linked worktree in the new disposable Git bundle")
    snap.add_argument("paths", nargs="+")
    commands.add_parser("inspect").add_argument("path")
    args = parser.parse_args(argv)
    if not args.git:
        parser.error("Git executable is unavailable")
    try:
        repo = Repository(Workspace(args.workspace), args.git)
        if args.command == "inspect":
            operation = repo.inspect(args.path)
        elif args.command == "branch-file":
            operation = repo.branch_file(args.left, args.right, args.left_tip, args.right_tip, args.path)
        elif args.command == "worktree-file":
            operation = repo.worktree_file(args.head, args.path)
        elif args.command == "snapshot-files":
            from .git_snapshot import snapshot_files
            operation = snapshot_files(repo, args.head, args.paths, output=args.output, expect=args.expect,
                                       with_git=args.with_git, with_worktree=args.with_worktree)
        elif args.command == "path-history":
            operation = repo.path_history(args.branch, args.tip, args.path, args.limit)
        elif args.command in {"compare-branches", "changed-paths"}:
            read_pair = repo.compare_branches if args.command == "compare-branches" else repo.changed_paths
            operation = read_pair(args.left, args.right, args.left_tip, args.right_tip)
        else:
            operation = getattr(repo, args.command)()
        result = asyncio.run(operation)
    except OSError:
        parser.exit(2, "Could not open a confined local checkout or file.\n")
    except (ValueError, RepositoryError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
