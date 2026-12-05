"""Bounded, operator-only project and private global Markdown skill references."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import re
import stat
import sys

_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_PIN = re.compile(r"[a-f0-9]{64}")
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_MAX_BYTES = 16_384
_MAX_SKILLS = 64
_MAX_ENTRIES = 128


def _name(value):
    return 1 <= len(value) <= 48 and _ID.fullmatch(value) is not None


def _path(value):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise ValueError("select an absolute real directory path")
    return path


def _stamp(value):
    return value.st_dev, value.st_ino


def _file_stamp(value):
    return (*_stamp(value), value.st_mode, value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


@contextmanager
def _root(path):
    with _folder_at(None, "/") as first:
        fd = os.dup(first)
        try:
            for name in path.parts[1:]:
                opened = os.open(name, _DIR, dir_fd=fd)
                os.close(fd)
                fd = opened
            yield fd
        finally:
            os.close(fd)


@contextmanager
def _folder_at(parent, name):
    handle = os.open(name, _DIR, dir_fd=parent)
    try:
        yield handle
    finally:
        os.close(handle)


def _parse(raw, name):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("skill document must be UTF-8") from None
    if any(not (c.isprintable() or c in "\r\n\t") for c in text):
        raise ValueError("skill document contains unsupported control characters")
    lines = text.splitlines(keepends=True)
    if len(lines) < 5 or lines[0].rstrip("\r\n") != "---":
        raise ValueError("skill needs a simple name and description header")
    metadata = {}
    for offset, line in enumerate(lines[1:5], 1):
        if line.rstrip("\r\n") == "---":
            body = "".join(lines[offset + 1:])
            break
        match = re.fullmatch(r"(name|description): ([^\r\n]+)\r?\n", line)
        if not match or match[1] in metadata:
            raise ValueError("skill header only accepts unique plain name and description fields")
        metadata[match[1]] = match[2].strip()
    else:
        raise ValueError("skill header is incomplete")
    description = metadata.get("description", "")
    if (metadata.get("name") != name or not 1 <= len(description) <= 160
            or not description.isprintable() or not body.strip()):
        raise ValueError("skill name must match its directory, with description and Markdown body")
    return description, body


class LocalSkills:
    def __init__(self, workspace, global_root=None):
        self.workspace = _path(workspace)
        self.global_root = _path(global_root) if global_root is not None else None
        if self.global_root and (self.global_root.is_relative_to(self.workspace)
                                 or self.workspace.is_relative_to(self.global_root)):
            raise ValueError("global skills must be separate from the tool workspace")
        with _root(self.workspace) as fd:
            self.identity = _stamp(os.fstat(fd))
        if self.global_root is not None:
            with _root(self.global_root) as fd:
                self._private(fd)

    @staticmethod
    def _private(fd):
        meta = os.fstat(fd)
        if meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
            raise ValueError("global skills need an explicit owner-private directory")

    @contextmanager
    def _skills(self, scope):
        with _root(self.workspace) as work:
            if _stamp(os.fstat(work)) != self.identity:
                raise ValueError("workspace changed while selecting a skill")
            if scope == "project":
                with _folder_at(work, "skills") as target:
                    if os.fstat(target).st_dev != self.identity[0]:
                        raise ValueError("project skills may not cross filesystem boundaries")
                    yield target
            elif scope == "global" and self.global_root is not None:
                with _root(self.global_root) as target:
                    self._private(target)
                    yield target
            else:
                raise ValueError("skill scope is not configured")

    def _available(self, scope):
        # Missing project skills is empty; links and other invalid directories still fail closed.
        try:
            with self._skills(scope) as fd, os.scandir(fd) as entries:
                names = []
                for i, entry in enumerate(entries, 1):
                    if i > _MAX_ENTRIES:
                        raise ValueError("skill directory exceeds the listing limit")
                    if _name(entry.name):
                        names.append(entry.name)
                    if len(names) > _MAX_SKILLS:
                        raise ValueError("too many skills in one scope")
                return sorted(names)
        except FileNotFoundError:
            with _root(self.workspace) as fd:
                if scope != "project" or _stamp(os.fstat(fd)) != self.identity:
                    raise
                try:
                    os.stat("skills", dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    return []
                raise ValueError("skill directory changed while listing") from None

    def _observe(self, scope, name):
        with self._skills(scope) as parent, _folder_at(parent, name) as folder:
            parent_stamp = _stamp(os.fstat(parent))
            folder_stamp = _stamp(os.fstat(folder))
            if parent_stamp[0] != folder_stamp[0]:
                raise ValueError("skill may not cross filesystem boundaries")
            path = "SKILL.md"
            before = os.stat(path, dir_fd=folder, follow_symlinks=False)
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > _MAX_BYTES
                    or before.st_dev != folder_stamp[0]):
                raise ValueError("skill needs a bounded single-link regular Markdown file")
            with os.fdopen(os.open(path, _FILE, dir_fd=folder), "rb") as stream:
                observed = _file_stamp(before)
                if _file_stamp(os.fstat(stream.fileno())) != observed:
                    raise ValueError("skill file changed before read")
                raw = stream.read(_MAX_BYTES + 1)
                if (len(raw) != before.st_size or len(raw) > _MAX_BYTES
                        or _file_stamp(os.fstat(stream.fileno())) != observed):
                    raise ValueError("skill file changed during read")
            with self._skills(scope) as verify_parent, _folder_at(verify_parent, name) as verify_folder:
                if (_stamp(os.fstat(verify_parent)) != parent_stamp or _stamp(os.fstat(verify_folder)) != folder_stamp
                        or _file_stamp(os.stat(path,dir_fd=verify_folder,follow_symlinks=False)) != observed):
                    raise ValueError("skill path changed during read")
        description, body = _parse(raw, name)
        digest = sha256(raw).hexdigest()
        folder_path = self.workspace / "skills" if scope == "project" else self.global_root
        binding = ["local-skill-v1", scope, name, str(self.workspace), self.identity, str(folder_path),
                   parent_stamp, folder_stamp, digest]
        pin = sha256(json.dumps(binding, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
        return ({"id": f"{scope}:{name}", "name": name, "origin": scope, "description": description,
                 "bytes": len(raw), "content_sha256": digest, "review_sha256": pin,
                 "untrusted": True, "authority": "none"}, body)

    def list(self):
        scopes = ["project"] + (["global"] if self.global_root is not None else [])
        items = []
        for scope in scopes:
            for name in self._available(scope):
                try:
                    record, _ = self._observe(scope, name)
                except (OSError, ValueError):
                    record = {"id": f"{scope}:{name}", "name": name, "origin": scope,
                              "status": "unavailable"}
                items.append(record)
        names = [item["name"] for item in items]
        return {"skills": items, "collisions": sorted({name for name in names if names.count(name) > 1})}

    def show(self, selection, expect):
        scope, separator, name = selection.partition(":")
        if not separator or not _name(name) or scope not in {"project", "global"}:
            raise ValueError("select an exact project:NAME or global:NAME skill ID")
        if not _PIN.fullmatch(expect):
            raise ValueError("supply the exact lowercase skill review SHA-256")
        metadata, body = self._observe(scope, name)
        if not compare_digest(metadata["review_sha256"], expect):
            raise ValueError("skill content or origin changed; list and review again")
        return metadata | {"markdown": body}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck skills", description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--global-root")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    show = commands.add_parser("show")
    show.add_argument("skill_id")
    show.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        index = LocalSkills(args.workspace, args.global_root)
        result = index.list() if args.command == "list" else index.show(args.skill_id, args.expect)
    except OSError:
        parser.exit(2, "Skill root or document is missing, linked, or unavailable.\n")
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
