"""Convert one closed, exact multi-file Git text patch into a private review."""
from hashlib import sha1, sha256
import os
import re

from .checkout import _bundle, _committed, _destination, _encoded, _MAX_BUNDLE, _MAX_TOTAL
from .document_capture import _absent, _private, _publish_at, _read_at, _stable_root, _unchanged
from .local_paths import _root
from .repository import RepositoryError, _valid_path
from .workspace import MAX_FILE

_MAX_PATCH = 256 * 1024
_MAX_LINES = 8192
_MAX_FILES = 16
_NAME = r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*"
_FILE = re.compile(rf"diff --git a/({_NAME}) b/({_NAME})")
_INDEX = re.compile(r"index ([0-9a-f]{7,64})\.\.([0-9a-f]{7,64}) 100644")
_HUNK = re.compile(r"@@ -(\d{1,6})(?:,(\d{1,6}))? \+(\d{1,6})(?:,(\d{1,6}))? @@(?: .*)?", re.ASCII)
_SHA = re.compile(r"[0-9a-f]{64}")
_NO_LF = r"\ No newline at end of file"


def _parts(text):
    *lines, tail = text.split("\n")
    result = [line + "\n" for line in lines]
    return result + ([tail] if tail else [])


def _parse(raw, allowed):
    """Strict Git headers and hunks. No interpolation, fuzz, or external program."""
    if not 0 < len(raw) <= _MAX_PATCH or not raw.endswith(b"\n") or raw.count(b"\n") > _MAX_LINES or b"\0" in raw:
        raise ValueError
    lines = raw.decode("utf-8").split("\n")[:-1]
    i, files = 0, {}
    while i < len(lines):
        header = _FILE.fullmatch(lines[i])
        if not header:
            raise ValueError
        path, target = header.groups()
        if path != target or path not in allowed or not _valid_path(path) or path in files:
            raise ValueError
        i += 1
        index = _INDEX.fullmatch(lines[i]) if i < len(lines) else None
        i += bool(index)
        if lines[i:i+2] != ["--- a/" + path, "+++ b/" + path]:
            raise ValueError
        i += 2
        hunks = []
        while i < len(lines) and (hunk := _HUNK.fullmatch(lines[i])):
            old, old_count, new, new_count = [int(x) if x is not None else 1 for x in hunk.groups()]
            if (not old and old_count) or (not new and new_count) or not (old_count or new_count):
                raise ValueError
            i += 1
            entries = []
            left = right = 0
            while left < old_count or right < new_count:
                if i >= len(lines) or not lines[i] or lines[i][0] not in " +-":
                    raise ValueError
                direction, line = lines[i][0], lines[i][1:] + "\n"
                i += 1
                if i < len(lines) and lines[i] == _NO_LF:
                    line = line[:-1]
                    if not line:
                        raise ValueError
                    i += 1
                left += direction != "+"
                right += direction != "-"
                if left > old_count or right > new_count:
                    raise ValueError
                entries.append((direction, line))
            if not any(direction != " " for direction, _ in entries):
                raise ValueError
            hunks.append((old - bool(old_count), new - bool(new_count), entries))
        if not hunks:
            raise ValueError
        files[path] = (index.groups() if index else None, hunks)
    if not files:
        raise ValueError
    return files


def _object_id(value, commit):
    data = value.encode("utf-8")
    algorithm = sha1 if len(commit) == 40 else sha256
    return algorithm(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def _replacement(text, commit, index, hunks):
    old, result = _parts(text), []
    cursor, prior = 0, -1
    for start, new_start, entries in hunks:
        if not cursor <= start <= len(old) or start <= prior:
            raise ValueError
        result.extend(old[cursor:start])
        if len(result) != new_start:
            raise ValueError
        prior, cursor = start, start
        for direction, line in entries:
            if direction != "+":
                if cursor == len(old) or old[cursor] != line:
                    raise ValueError
                cursor += 1
            if direction != "-":
                result.append(line)
    result.extend(old[cursor:])
    if any(not line.endswith("\n") for line in result[:-1]):
        raise ValueError
    updated = "".join(result)
    if updated == text or len(updated.encode("utf-8")) > MAX_FILE:
        raise ValueError
    if index and not (_object_id(text, commit).startswith(index[0]) and _object_id(updated, commit).startswith(index[1])):
        raise ValueError
    return updated


async def import_patch(repo, patch, destination, commit, expect, paths):
    """Publish an ordinary review artifact; never modify the trusted checkout."""
    if not _SHA.fullmatch(expect) or not 1 <= len(paths) <= _MAX_FILES or len(set(paths)) != len(paths):
        raise ValueError("select an exact patch SHA-256 and one to sixteen distinct baseline files")
    source, output = _destination(repo, patch), _destination(repo, destination)
    if source.suffix not in {".patch", ".diff"} or output.suffix != ".json" or source == output:
        raise ValueError("select a private .patch or .diff and a distinct new .json review")
    with _root(source.parent) as source_fd, _root(output.parent) as output_fd:
        if not all(_private(os.fstat(fd)) for fd in (source_fd, output_fd)):
            raise ValueError("select private operator directories for input and output")
        _absent(output_fd, output.name)
        raw, stamp = _read_at(source_fd, source.name, _MAX_PATCH)
        if sha256(raw).hexdigest() != expect:
            raise RepositoryError("patch fingerprint changed since review")
        try:
            files = _parse(raw, set(paths))
        except ValueError:
            raise RepositoryError("unsupported exact text patch or unselected path") from None
        before = await _committed(repo, commit, paths, check_clean=True)
        try:
            after = before | {path: _replacement(before[path], commit, index, hunks)
                              for path, (index, hunks) in files.items()}
        except ValueError:
            raise RepositoryError("patch did not match the exact baseline, offsets, or Git blob IDs") from None
        if sum(len(text.encode("utf-8")) for text in after.values()) > _MAX_TOTAL:
            raise RepositoryError("patched review exceeds its byte limit")
        review = _bundle(commit, before, after)
        data = _encoded(review).encode("ascii")
        if len(data) > _MAX_BUNDLE or await _committed(repo, commit, paths, check_clean=True) != before:
            raise RepositoryError("the source baseline changed before review publication")
        with _root(source.parent) as current_source, _root(output.parent) as current_output:
            _stable_root(source_fd, current_source)
            _stable_root(output_fd, current_output)
            _unchanged(current_source, source.name, stamp)
            _publish_at(current_output, output.name, data)
    return {"commit": commit, "patch_sha256": expect, "bundle_sha256": sha256(data).hexdigest(),
            "changed_paths": [item["path"] for item in review["changes"]], "source_modified": False,
            "authorizes_execution": False}
