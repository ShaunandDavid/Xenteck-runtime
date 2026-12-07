"""Materialize explicitly selected committed text for isolated testing."""
from contextlib import ExitStack
from hashlib import sha256
import hmac
import json
import os
import re
import shutil
import stat
import subprocess
from uuid import uuid4

from .local_paths import _folder_at, _path, _root, _stamp
from .move_transition import _rename_no_replace
from .repository import _valid_path

_FILE_LIMIT = 16
_MAX_BLOB_BYTES = 256 * 1024
_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)
_PART = re.compile(r"[A-Za-z0-9_.-]{1,95}", re.ASCII)
_WINDOWS = {"con", "prn", "aux", "nul"} | {f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(1, 10)}
_PROTECTED = {".gitattributes", ".gitignore", ".gitmodules", ".netrc", ".npmrc",
              ".pypirc", ".dockerconfigjson", "credentials", "secrets"}


def _selection(paths):
    if not 1 <= len(paths) <= _FILE_LIMIT or len(set(paths)) != len(paths):
        raise ValueError("choose between one and sixteen distinct exact files")
    folded = set()
    for path in paths:
        if (not _valid_path(path) or len(path.split("/")) > 12
                or any(not _PART.fullmatch(part) or part.endswith(".")
                       or part.casefold().split(".")[0] in _WINDOWS for part in path.split("/"))):
            raise ValueError("choose portable confined repository file paths")
        parts = path.casefold().split("/")
        if (any(part in _PROTECTED or part.startswith((".git", "id_rsa", "id_ed25519"))
                or part.endswith((".pem", ".key", ".p12", ".pfx")) for part in parts)
                or path.casefold() in folded):
            raise ValueError("protected or aliased repository path is not selectable")
        folded.add(path.casefold())
    # Distinct files must not share a platform-ambiguous directory spelling.
    prefixes = {}
    for path in paths:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            original = prefixes.setdefault(prefix.casefold(), prefix)
            if original != prefix:
                raise ValueError("protected or aliased repository path is not selectable")
    return sorted(paths)


def _private(fd):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("choose a private operator-owned destination parent (0700)")
    return _stamp(info)


def _new_directory(parent, name):
    os.mkdir(name, mode=0o700, dir_fd=parent)


def _write(parent, name, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=parent), "wb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _stage_file(root, path, data):
    parts = path.split("/")
    with ExitStack() as owned:
        fd = root
        for part in parts[:-1]:
            try:
                _new_directory(fd, part)
            except FileExistsError:
                pass  # Created only by us inside the private staging directory.
            os.fsync(fd)
            fd = owned.enter_context(_folder_at(fd, part))
        _write(fd, parts[-1], data)
        os.fsync(fd)


def _absent(fd, name):
    try:
        os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("snapshot destination already exists")


def _encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")) + "\n").encode()


def _local_git(executable, workspace, *args, stdin=b"", explicit=True):
    """Run only caller-fixed Git plumbing in a freshly built private repo."""
    env = {
        "PATH": os.defpath, "HOME": "/dev/null", "XDG_CONFIG_HOME": "/dev/null",
        "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_ATTR_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_AUTHOR_NAME": "XenTeck Snapshot", "GIT_COMMITTER_NAME": "XenTeck Snapshot",
        "GIT_AUTHOR_EMAIL": "snapshot@example.invalid", "GIT_COMMITTER_EMAIL": "snapshot@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }
    scope = ["--git-dir=.git", "--work-tree=."] if explicit else []
    try:
        run = subprocess.run(
            [executable, "--no-pager", *scope, "-c", "core.hooksPath=/dev/null",
             "-c", "core.autocrlf=false", "-c", "commit.gpgSign=false", "-c", "gc.auto=0",
             "-c", "maintenance.auto=false", "-c", "submodule.recurse=false", *args],
            cwd=f"/proc/self/fd/{workspace}", pass_fds=(workspace,), umask=0o077,
            input=stdin, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("could not prepare the private disposable Git workspace") from None
    if run.returncode:
        raise ValueError("could not prepare the private disposable Git workspace")
    return run.stdout


def _seed_git(executable, workspace, data, assets, object_format):
    """Only fixed plumbing on a new private repo, with reviewed bytes on stdin."""
    def git(*args, stdin=b""):
        return _local_git(executable, workspace, *args, stdin=stdin)

    def parse_oid(raw):
        oid = raw.rstrip(b"\n")
        length = 40 if object_format == "sha1" else 64
        if len(oid) != length or not re.fullmatch(rb"[0-9a-f]+", oid):
            raise ValueError("disposable Git returned an unexpected object ID")
        return oid.decode("ascii")

    git("init", "--quiet", "--template=", "--initial-branch=xenteck-review",
        "--object-format=" + object_format)
    index, expected_tree = [], []
    for asset in assets:
        path = asset["path"]
        oid = parse_oid(git("hash-object", "-w", "--stdin", "--no-filters", stdin=data[path]))
        if oid != asset["git_oid"]:
            raise ValueError("disposable Git blob disagrees with reviewed bytes")
        # Raw data stays non-executable even when the source marked it executable.
        index.append(f"100644 {oid}\t{path}\0".encode("ascii"))
        expected_tree.append(f"100644 blob {oid}\t{path}".encode("ascii"))
    git("update-index", "-z", "--index-info", stdin=b"".join(index))
    tree = parse_oid(git("write-tree"))
    commit = parse_oid(git("commit-tree", tree, "-m", "Reviewed XenTeck snapshot"))
    git("update-ref", "refs/heads/xenteck-review", commit, "0" * len(commit))
    descriptor = git("rev-list", "--parents", "--max-count=1", "HEAD")
    observed = git("ls-tree", "-r", "-z", "HEAD").split(b"\0")
    if (descriptor != (commit + "\n").encode("ascii") or not observed or observed[-1] != b""
            or sorted(observed[:-1]) != sorted(expected_tree) or git("remote")):
        raise ValueError("disposable Git baseline disagrees with reviewed selection")
    return {"branch": "xenteck-review", "commit": commit, "tree": tree}


def _exact_link(directory, name, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1
                or stream.read(len(expected) + 1) != expected):
            raise ValueError("disposable Git worktree links do not match the candidate")


def _verify_worktree_bytes(root, asset):
    *parents, name = asset["path"].split("/")
    with ExitStack() as owned:
        fd = root
        for parent in parents:
            fd = owned.enter_context(_folder_at(fd, parent))
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
            meta = os.fstat(stream.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_mode & 0o111
                    or meta.st_size != asset["bytes"]
                    or sha256(stream.read(asset["bytes"] + 1)).hexdigest() != asset["sha256"]):
                raise ValueError("disposable worktree files differ from the reviewed bytes")


def _verify_worktree(executable, bundle, baseline, assets):
    with ExitStack() as owned:
        primary = owned.enter_context(_folder_at(bundle, "workspace"))
        candidate = owned.enter_context(_folder_at(bundle, "candidate"))
        gitdir = owned.enter_context(_folder_at(primary, ".git"))
        worktrees = owned.enter_context(_folder_at(gitdir, "worktrees"))
        admin = owned.enter_context(_folder_at(worktrees, "candidate"))
        _exact_link(candidate, ".git", b"gitdir: ../workspace/.git/worktrees/candidate\n")
        _exact_link(admin, "gitdir", b"../../../../candidate/.git\n")
        _exact_link(admin, "commondir", b"../..\n")
        commit = baseline["commit"].encode("ascii") + b"\n"
        files = sorted(asset["path"].encode("ascii") for asset in assets)
        for directory, branch in ((primary, "xenteck-review"), (candidate, "xenteck-candidate")):
            def git(*args):
                return _local_git(executable, directory, *args, explicit=False)
            if (git("symbolic-ref", "HEAD") != f"refs/heads/{branch}\n".encode("ascii")
                    or git("rev-parse", "HEAD") != commit or git("remote")
                    or git("status", "--porcelain=v1", "--untracked-files=all")
                    or git("ls-files", "-z") != b"\0".join([*files, b""])):
                raise ValueError("disposable linked worktree does not match the reviewed baseline")
            for asset in assets:
                _verify_worktree_bytes(directory, asset)
        return {"path": "candidate", "branch": "xenteck-candidate", "commit": baseline["commit"],
                "tree": baseline["tree"], "common_scope": "new_snapshot_only"}


async def snapshot_files(repo, head, paths, *, output=None, expect=None, with_git=False, with_worktree=False):
    if with_git and with_worktree:
        raise ValueError("choose standalone Git or a linked worktree, not both flags")
    paths = _selection(paths)
    if (output is None) != (expect is None) or (expect is not None and (not isinstance(expect, str) or not _PIN.fullmatch(expect))):
        raise ValueError("staging requires both a fresh output path and an exact review SHA-256")
    identity = repo._gitdir_identity()
    base_tip = await repo.head_pin()
    if head != base_tip:
        raise ValueError("current Git HEAD does not match the selected commit")

    async def recheck():
        if await repo.head_pin() != base_tip or repo._gitdir_identity() != identity:
            raise ValueError("Git HEAD changed during snapshot preparation")

    assets, data, total = [], {}, 0
    for path in paths:
        record = repo._blob_id(await repo._git("ls-tree", "-z", base_tip, "--", path, limit=4096,
                                             reject_diagnostics=True), path, True)
        if record is None:
            raise ValueError("selected file does not exist in the pinned commit")
        mode, oid = record
        oid = repo._required_oid(oid, len(base_tip))
        contents = "".join(await repo._branch_text(oid, len(base_tip), allow_crlf=True)).encode("utf-8")
        total += len(contents)
        if total > _MAX_BLOB_BYTES:
            raise ValueError("selected committed files exceed the aggregate snapshot limit")
        data[path] = contents
        assets.append({"path": path, "git_mode": mode.decode("ascii"), "git_oid": oid,
                       "sha256": sha256(contents).hexdigest(), "bytes": len(contents)})
    manifest = {"version": 1, "head": base_tip, "files": assets}
    if with_git or with_worktree:
        manifest |= {"version": 3 if with_worktree else 2,
                     "destination_kind": "linked-git-worktree" if with_worktree else "standalone-git",
                     "object_format": "sha1" if len(base_tip) == 40 else "sha256"}
    digest = sha256(_encoded(manifest | {"checkout": repo.identity, "git_directory": identity})).hexdigest()
    review = manifest | {"review_sha256": digest}
    await recheck()
    if output is None:
        return review | {"status": "preview"}
    if not hmac.compare_digest(expect, digest):
        raise ValueError("committed file snapshot changed since review")
    output = _path(output)
    if (not _PART.fullmatch(output.name) or output.name.startswith(".")
            or output.is_relative_to(repo.root) or repo.root.is_relative_to(output)):
        raise ValueError("choose a new snapshot outside the source checkout")

    with _root(output.parent) as parent:
        anchor = _private(parent)
        _absent(parent, output.name)
        temp = ".xenteck-git-snapshot-" + uuid4().hex
        _new_directory(parent, temp)
        published = False
        try:
            with _folder_at(parent, temp) as stage:
                staged = _stamp(os.fstat(stage))
                _new_directory(stage, "workspace")
                with _folder_at(stage, "workspace") as workspace:
                    for path in paths:
                        _stage_file(workspace, path, data[path])
                    if with_git or with_worktree:
                        result = _seed_git(repo.executable, workspace, data, assets, manifest["object_format"])
                        review = review | {"local_git": result}
                    if with_worktree:
                        _local_git(repo.executable, workspace, "worktree", "add", "--quiet", "--relative-paths",
                                   "-b", "xenteck-candidate", "../candidate", result["commit"], explicit=False)
                        review["local_worktree"] = _verify_worktree(repo.executable, stage, result, assets)
                    os.fsync(workspace)
                _write(stage, "snapshot.json", _encoded(review))
                os.fsync(stage)
                await recheck()
                with _root(output.parent) as current:
                    if _private(current) != anchor:
                        raise ValueError("snapshot destination directory changed")
                _rename_no_replace(parent, temp, parent, output.name)
                published = True
            os.fsync(parent)
            with _root(output.parent) as current, _folder_at(current, output.name) as visible:
                if _private(current) != anchor or _private(visible) != staged:
                    raise ValueError("could not verify published snapshot; inspect the destination before retrying")
                if with_worktree:
                    try:
                        _verify_worktree(repo.executable, visible, result, assets)
                    except (OSError, ValueError) as exc:
                        raise ValueError("published worktree could not be reopened; inspect it before retrying") from exc
        finally:
            if not published:
                shutil.rmtree(temp, dir_fd=parent)
    return review | {"status": "staged"}
