"""Materialize and recheck the exact direct predecessor inputs for a DAG node."""
from hashlib import sha256
import os
import re
import stat
from uuid import uuid4

from .local_paths import _file_stamp, _stamp

LABEL = r"[a-z][a-z0-9_-]{0,31}"
MAX_ARTIFACT = 16_384


def expected_inputs(rows):
    records = {}
    for row in rows:
        label, body, digest = row["label"], row["artifact"], row["artifact_digest"]
        if (not isinstance(label, str) or not re.fullmatch(LABEL, label)
                or not isinstance(body, str) or len(body) > MAX_ARTIFACT):
            raise ValueError("invalid stored workflow artifact")
        name, data = f"{label}.txt", body.encode("utf-8")
        if name in records or len(data) > MAX_ARTIFACT or sha256(data).hexdigest() != digest:
            raise ValueError("invalid stored workflow artifact")
        records[name] = data
    return records


def _observe(directory, expected, *, require_complete):
    observed = set()
    with os.scandir(directory) as scan:
        for item in scan:
            name = item.name
            if name not in expected:
                raise ValueError("unexpected entry in workflow inputs")
            named = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(named.st_mode) or named.st_nlink != 1:
                raise ValueError("workflow input must be one regular file")
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                   dir_fd=directory), "rb") as stream:
                before = os.fstat(stream.fileno())
                if (_file_stamp(named) != _file_stamp(before)
                        or before.st_size != len(expected[name])
                        or stream.read(MAX_ARTIFACT + 1) != expected[name]
                        or _file_stamp(os.fstat(stream.fileno())) != _file_stamp(before)
                        or _file_stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _file_stamp(before)):
                    raise ValueError("workflow input does not match its saved predecessor artifact")
            observed.add(name)
    if require_complete and observed != expected.keys():
        raise ValueError("a recorded workflow input is missing")
    return observed


def _publish(node, inputs, name, data):
    temp = ".xenteck-input-" + uuid4().hex
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW
    with os.fdopen(os.open(temp, flags, 0o600, dir_fd=node), "wb") as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temp, name, src_dir_fd=node, dst_dir_fd=inputs, follow_symlinks=False)
        finally:
            os.unlink(temp, dir_fd=node)
    os.fsync(inputs)


def reconcile(workspace, workspace_id, expected, *, seeded):
    """Fill a verified partial initial stage, but never rewrite a changed input."""
    with workspace.entry(".stage-inputs") as (node, _):
        meta = os.fstat(node)
        device, inode = _stamp(meta)
        # Verify the descriptor, not a separate stat of the path a worker opened.
        if workspace_id != f"{workspace.root}:{device}:{inode}:readonly=inputs":
            raise ValueError("node directory no longer matches recorded workflow workspace")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        inp = os.open("inputs", flags, dir_fd=node)
        try:
            original = _stamp(os.fstat(inp))
            found = _observe(inp, expected, require_complete=seeded)
            for name in sorted(expected.keys() - found):
                _publish(node, inp, name, expected[name])
            _observe(inp, expected, require_complete=True)
            if original != _stamp(os.stat("inputs", dir_fd=node, follow_symlinks=False)):
                raise ValueError("workflow input directory was replaced")
        finally:
            os.close(inp)
