"""Render one exact operator-owned private phrase file, without exporting its text."""
from hashlib import sha256
import hmac
import os
import re
import stat
from uuid import uuid4

from .local_paths import _file_stamp, _path, _root, _stamp
from .speech import MAX_INPUT_BYTES, describe_audio, render_phrase

_SHA = re.compile(r"[a-f0-9]{64}", re.ASCII)
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", re.ASCII)


def _private_parent(fd):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("select an operator-owned private directory (0700)")
    return _stamp(info)


def _private_file(info):
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o600)


def _leaf(fd, name):
    return os.stat(name, dir_fd=fd, follow_symlinks=False)


def _require_absent(fd, name):
    try:
        _leaf(fd, name)
    except FileNotFoundError:
        return
    raise ValueError("output already exists; no existing output may be replaced")


def _read(parent, name):
    # O_PATH lets Linux inspect even a malicious replacement without opening
    # its data stream. Only the proven regular descriptor is opened for I/O.
    handle = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=parent)
    try:
        initial = os.fstat(handle)
        if not _private_file(initial) or not 1 <= initial.st_size <= MAX_INPUT_BYTES:
            raise ValueError("select one bounded private regular text file (0600)")
        stamp = _file_stamp(initial)
        with open(f"/proc/self/fd/{handle}", "rb") as stream:
            if _file_stamp(os.fstat(stream.fileno())) != stamp:
                raise ValueError("phrase file changed during inspection")
            raw = stream.read(MAX_INPUT_BYTES + 1)
            if (len(raw) != initial.st_size or _file_stamp(os.fstat(stream.fileno())) != stamp
                    or _file_stamp(_leaf(parent, name)) != stamp):
                raise ValueError("phrase file changed during inspection")
        return raw, stamp
    finally:
        os.close(handle)


def _publish(parent, name, data, verify):
    temp = ".xenteck-speech-" + uuid4().hex
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                          0o600, dir_fd=parent), "wb") as writer:
        try:
            os.fchmod(writer.fileno(), 0o600)
            writer.write(data)
            writer.flush()
            os.fsync(writer.fileno())
            verify()
            os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            published = _stamp(os.fstat(writer.fileno()))
        finally:
            os.unlink(temp, dir_fd=parent)
    os.fsync(parent)
    return published


def synthesize_file(adapter, source, destination, expected):
    """Require an exact source pin and recheck both private paths before publication."""
    if not isinstance(expected, str) or not _SHA.fullmatch(expected):
        raise ValueError("provide the exact phrase file SHA-256")
    source, destination = _path(source), _path(destination)
    if (not _NAME.fullmatch(source.name) or not _NAME.fullmatch(destination.name)
            or destination.suffix != ".wav"):
        raise ValueError("choose a named private phrase file and new .wav path")
    with _root(source.parent) as src, _root(destination.parent) as dest:
        read_root, output_root = _private_parent(src), _private_parent(dest)
        _require_absent(dest, destination.name)
        raw, stamp = _read(src, source.name)
        actual = sha256(raw).hexdigest()
        if not hmac.compare_digest(expected, actual):
            raise ValueError("phrase file fingerprint changed")
        audio = render_phrase(adapter, raw)

        def verify():
            with _root(source.parent) as current:
                if _private_parent(current) != read_root or _file_stamp(_leaf(current, source.name)) != stamp:
                    raise ValueError("phrase file changed during synthesis")
            with _root(destination.parent) as current:
                if _private_parent(current) != output_root:
                    raise ValueError("speech output directory changed")

        try:
            published = _publish(dest, destination.name, audio.data, verify)
        except FileExistsError:
            raise ValueError("output already exists; no existing output was replaced") from None
        with _root(destination.parent) as current:
            info = _leaf(current, destination.name)
            if _private_parent(current) != output_root or not _private_file(info) or _stamp(info) != published:
                raise ValueError("could not verify the published WAV; inspect the selected output path before retrying")
    return describe_audio(adapter, audio) | {"source_sha256": actual}
