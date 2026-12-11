"""file.find: workspace paths matching a glob pattern, newest first.

"*" matches within one path segment, "**" across segments, "?" one character and
"[abc]" one of a set. A pattern without "/" matches file names at any depth ("*.py");
one with "/" matches whole paths from the workspace root ("src/**/test_*.py"). The walk
never follows links, never lists the names the file tools hide, and skips dependency and
build folders (node_modules, vendor, __pycache__, dist, build, target) unless the pattern
names one. It is read-only and bounded: at most 50,000 entries scanned, 32 levels deep,
200 paths returned.
"""
import os
import re
import stat

from .policy import ToolSpec
from .workspace import workspace_path_parts

NAME = "file.find"
MAX_PATTERN = 256
MAX_SCANNED = 50_000
MAX_DEPTH = 32
MAX_RESULTS = 200
_SKIPPED = frozenset({"node_modules", "vendor", "__pycache__", "dist", "build", "target"})
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def compile_pattern(pattern):
    if (type(pattern) is not str or not pattern or len(pattern) > MAX_PATTERN or pattern.startswith("/")
            or "\\" in pattern or "\x00" in pattern or ".." in pattern.split("/")):
        raise ValueError("give a relative glob pattern such as '*.py' or 'src/**/test_*.py'")
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            end = pattern.find("]", i + 2)
            if end < 0:
                raise ValueError("unclosed '[' in the pattern")
            body = pattern[i + 1:end]
            negate = body.startswith("!")
            body = re.escape(body[1:] if negate else body).replace("\\-", "-")
            out.append(f"[{'^' if negate else ''}{body}]")
            i = end + 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z", re.DOTALL), "/" in pattern


def _visible(path):
    try:
        workspace_path_parts(path)
        return True
    except ValueError:
        return False


def find(root, pattern):
    regex, whole = compile_pattern(pattern)
    named = set(pattern.split("/")) & _SKIPPED
    found, scanned, truncated = [], 0, False

    def visit(fd, prefix, depth):
        nonlocal scanned, truncated
        with os.scandir(fd) as entries:
            rows = [(entry.name, entry.stat(follow_symlinks=False)) for entry in entries]
        for name, info in rows:
            scanned += 1
            if scanned > MAX_SCANNED:
                truncated = True
                return
            path = prefix + name
            if not _visible(path):
                continue
            if stat.S_ISDIR(info.st_mode):
                if name in _SKIPPED and name not in named:
                    continue
                if depth >= MAX_DEPTH:
                    truncated = True
                    continue
                child = os.open(name, _DIR, dir_fd=fd)
                try:
                    visit(child, path + "/", depth + 1)
                finally:
                    os.close(child)
                if truncated and scanned > MAX_SCANNED:
                    return
            elif regex.match(path if whole else name):
                found.append((info.st_mtime_ns, path))

    fd = os.open(root, _DIR)
    try:
        visit(fd, "", 0)
    finally:
        os.close(fd)
    found.sort(key=lambda row: (-row[0], row[1]))
    if len(found) > MAX_RESULTS:
        truncated = True
    return {"pattern": pattern, "matches": [path for _, path in found[:MAX_RESULTS]],
            "count": len(found), "truncated": truncated}


def spec(workspace):
    async def handler(pattern):
        return find(workspace.root, pattern)
    return ToolSpec(NAME, "Find workspace paths by glob pattern, newest first: '*.py' matches names at any depth, "
                    "'src/**/test_*.py' matches paths from the root ('**' spans folders)",
                    {"pattern": MAX_PATTERN}, "files:read", "allow", handler, timeout=20)
