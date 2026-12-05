"""Review and atomically move one pinned regular file inside a prepared private candidate."""
from contextlib import ExitStack, contextmanager
import ctypes
import errno
import fcntl
from hmac import compare_digest
import json
import os
import stat

from .local_paths import _folder_at, _path, _root, _stamp
from .move_preview import _PIN, _absent, _digest, _observe_source, _selection
from .workspace import MAX_FILE

_MANIFEST = "candidate.json"


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _private(meta, device=None):
    if (meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o700
            or (device is not None and meta.st_dev != device)):
        raise ValueError("move candidate directories must be owner-private and on one filesystem")


@contextmanager
def _parent(root, path, device):
    parts = path.split("/")
    with ExitStack() as stack:
        current = root
        for part in parts[:-1]:
            current = stack.enter_context(_folder_at(current, part))
            _private(os.fstat(current), device)
        yield current, parts[-1]


def _dir_stamp(fd):
    meta = os.fstat(fd)
    return (*_stamp(meta), meta.st_mode, meta.st_ctime_ns, meta.st_mtime_ns)


def _metadata(fd, tree, origin):
    info, digest, data = _observe_source(fd, _MANIFEST)
    if len(data) > 8192 or stat.S_IMODE(info[2]) != 0o600 or info[3] != os.geteuid():
        raise ValueError("candidate manifest must be a small private regular file")
    try:
        record = json.loads(data)
        info = record["transition"]
        expected = {"version", "candidate", "tree", "file", "file_mtime_ns", "origin_sha256"}
        if (set(info) != expected or type(info["version"]) is not int or info["version"] != 1
                or info["candidate"] != list(_stamp(os.fstat(fd)))
                or info["tree"] != list(_stamp(os.fstat(tree)))
                or info["origin_sha256"] != origin
                or record["status"] != "move_candidate_prepared"
                or not isinstance(record["source_sha256"], str) or not _PIN.fullmatch(record["source_sha256"])
                or type(record["source_bytes"]) is not int or not 0 <= record["source_bytes"] <= MAX_FILE
                or type(info["file_mtime_ns"]) is not int
                or not isinstance(info["file"], list) or len(info["file"]) != 2
                or any(type(v) is not int or v < 0 for v in info["file"])
                or not all(isinstance(record[k], str) for k in ("source", "destination"))):
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("not a prepared candidate for this original workspace and identity") from None
    return record, digest


def _observe(tree, origin_fd, old_fd, old_name, new_fd, new_name, record):
    _absent(new_fd, new_name)
    stamp, digest, data = _observe_source(old_fd, old_name)
    if (list(stamp[:2]) != record["transition"]["file"] or stamp[0] != os.fstat(tree).st_dev
            or stamp[7] != record["transition"]["file_mtime_ns"]
            or stat.S_IMODE(stamp[2]) != 0o600 or stamp[3] != os.geteuid()
            or digest != record["source_sha256"] or len(data) != record["source_bytes"]):
        raise ValueError("candidate file no longer matches the staged identity, bytes or mode")
    return {"file": stamp, "from_parent": _dir_stamp(old_fd), "to_parent": _dir_stamp(new_fd),
            "origin": _stamp(os.fstat(origin_fd))}


def _rename_no_replace(old_fd, old, new_fd, new):
    # Linux renameat2(RENAME_NOREPLACE). Never fall back to a multi-step or overwriting rename.
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError:
        raise ValueError("atomic no-overwrite rename is unavailable on this system") from None
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(old_fd, os.fsencode(old), new_fd, os.fsencode(new), 1) == 0:
        return
    problem = ctypes.get_errno()
    if problem in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP, errno.EXDEV):
        raise ValueError("this filesystem cannot perform the atomic no-overwrite rename")
    if problem == errno.EEXIST:
        raise ValueError("move destination appeared; overwrite is not allowed")
    raise OSError(problem, os.strerror(problem))


def transition(origin, candidate, direction, expected=None):
    """Preview without writing; enact only one reviewed rename in a prepared copy."""
    if direction not in {"forward", "reverse"} or (expected is not None and not _PIN.fullmatch(expected)):
        raise ValueError("select a direction and an exact lowercase candidate review SHA-256")
    path = _path(candidate)
    if path.is_relative_to(origin.root) or origin.root.is_relative_to(path):
        raise ValueError("candidate must be separate from the original workspace")
    with _root(origin.root) as origin_fd, _root(path.parent) as base, _folder_at(base, path.name) as root:
        root_meta = os.fstat(root)
        _private(os.fstat(base))
        _private(root_meta)
        if _stamp(root_meta) == _stamp(os.fstat(origin_fd)):
            raise ValueError("candidate must be separate from the original workspace")
        origin_pin = _digest(origin.identity().encode())
        try:
            fcntl.flock(root, (fcntl.LOCK_EX if expected is not None else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("candidate is busy; review again after the current operation") from None
        with _folder_at(root, "workspace") as tree:
            device = root_meta.st_dev
            _private(os.fstat(tree), device)
            record, manifest = _metadata(root, tree, origin_pin)
            source, destination = record["source"], record["destination"]
            for slot in (source, destination):
                _selection(origin, slot)
            if source.casefold() == destination.casefold():
                raise ValueError("candidate paths must be distinct")
            old, new = (source, destination) if direction == "forward" else (destination, source)

            def verify_binding(old_state, reverse=False):
                with (_root(path) as current, _root(origin.root) as current_origin,
                      _folder_at(current, "workspace") as current_tree):
                    _private(os.fstat(current))
                    _private(os.fstat(current_tree), device)
                    if (_stamp(os.fstat(current)) != _stamp(root_meta)
                            or _stamp(os.fstat(current_tree)) != _stamp(os.fstat(tree))
                            or _stamp(os.fstat(current_origin)) != _stamp(os.fstat(origin_fd))
                            or _metadata(current, current_tree, origin_pin)[1] != manifest):
                        raise ValueError("candidate path binding changed")
                    slots = (new, old) if reverse else (old, new)
                    with _parent(current_tree, slots[0], device) as left, _parent(current_tree, slots[1], device) as right:
                        visible = _observe(current_tree, current_origin, *left, *right, record)
                    if not reverse and visible != old_state:
                        raise ValueError("candidate path observations changed")

            with _parent(tree, old, device) as left, _parent(tree, new, device) as right:
                observed = _observe(tree, origin_fd, *left, *right, record)
                fields = {"direction": direction, "source": old, "destination": new,
                          "file_sha256": record["source_sha256"], "bytes": record["source_bytes"],
                          "mode": "0600", "destination_absent": True}
                pin = _digest(_json({"schema": 1, "candidate_path": str(path), "manifest": manifest,
                                     "observed": observed, "selection": fields}))
                if expected is not None and not compare_digest(pin, expected):
                    raise ValueError("candidate transition changed; review again")
                verify_binding(observed)
                if expected is None:
                    return fields | {"status": "candidate_transition_review", "review_sha256": pin,
                                     "candidate_mutated": False, "original_workspace_mutated": False}
                _rename_no_replace(*left, *right)
                try:
                    verify_binding(observed, reverse=True)
                    for fd in (left[0], right[0]):
                        os.fsync(fd)
                except (ValueError, OSError):
                    raise ValueError("rename occurred but verification or sync failed; inspect both candidate paths") from None
                return {k: v for k, v in fields.items() if k != "destination_absent"} | {
                    "status": "candidate_transition_complete", "review_sha256": pin,
                    "candidate_mutated": True, "original_workspace_mutated": False}
