"""Bounded UTF-8 pages for source files that exceed the whole-file reader."""
import codecs
from hashlib import sha256
import json
import os
import re
import stat

_MAX_SIZE = 16 * 1024 * 1024
_CHUNK = 1450
_TEXT_BUDGET = 1360
_CURSOR = re.compile(r"([0-9a-f]{64}):([1-9][0-9]{0,7})")


def _version(path, metadata):
    stamp = (path, metadata.st_dev, metadata.st_ino, metadata.st_size,
             metadata.st_mtime_ns, metadata.st_ctime_ns)
    return sha256(repr(stamp).encode("utf-8")).hexdigest()


async def text_page(workspace, path, cursor):
    """Cursor is a change detector, not authorization or a file content digest."""
    match = _CURSOR.fullmatch(cursor) if cursor else None
    if cursor and match is None:
        raise ValueError("invalid text page cursor")
    offset = int(match[2]) if match else 0
    with workspace.entry(path) as (parent, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError("not a regular workspace file")
            if meta.st_size > _MAX_SIZE:
                raise ValueError("file exceeds text paging size limit")
            version = _version(path, meta)
            if match and (match[1] != version or offset >= meta.st_size):
                raise ValueError("text page cursor is stale or not for this file; start again")
            raw = os.pread(fd, min(_CHUNK, meta.st_size - offset), offset)
            after = os.fstat(fd)
            if (after.st_nlink != 1 or _version(path, after) != version
                    or len(raw) != min(_CHUNK, meta.st_size - offset)):
                raise ValueError("source file changed while paging; start again")
        finally:
            os.close(fd)
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        text = decoder.decode(raw, final=offset + len(raw) == meta.st_size)
    except UnicodeDecodeError as exc:
        raise ValueError("page is not valid UTF-8 text") from exc
    if "\x00" in text:
        raise ValueError("page contains binary data")
    escaped = 0
    limit = 0
    for char in text:
        escaped += len(json.dumps(char)) - 2
        if escaped > _TEXT_BUDGET:
            break
        limit += 1
    text = text[:limit]
    end = offset + len(text.encode("utf-8"))
    return {"offset": offset, "end": end, "size": meta.st_size, "text": text,
            "next_cursor": f"{version}:{end}" if end < meta.st_size else None}
