"""Hash one deliberately selected local wheel against paired reviewed lock inputs."""
import argparse
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
import stat

from .dependency_inventory import _FULL_SHA, _NAME, _VERSION, _name, _project
from .lock_review import StaleLockReview, _capture, select_exact_wheel
from .workspace import Workspace

_WHEELHOUSE = "wheelhouse"
MAX_WHEEL_BYTES = 2 * 1024 * 1024
_TAGS = r"[a-z0-9_]+(?:\.[a-z0-9_]+)*"
_WHEEL = re.compile(rf"([a-z0-9]+(?:_[a-z0-9]+)*)-({_VERSION})-{_TAGS}-{_TAGS}-{_TAGS}\.whl")


def _stamp(meta):
    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or not 0 < meta.st_size <= MAX_WHEEL_BYTES:
        raise ValueError("select one bounded, unlinked regular wheel in wheelhouse")
    return (meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns)


def _digest(workspace, path):
    hasher = sha256()
    total = 0
    try:
        with workspace.entry(path) as (parent, name):
            selected = _stamp(os.stat(name, dir_fd=parent, follow_symlinks=False))
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
                if _stamp(os.fstat(stream.fileno())) != selected:
                    raise ValueError("local wheel changed during the check")
                while chunk := stream.read(64 * 1024):
                    total += len(chunk)
                    if total > MAX_WHEEL_BYTES or total > selected[2]:
                        raise ValueError("local wheel changed during the check")
                    hasher.update(chunk)
                if (total != selected[2] or _stamp(os.fstat(stream.fileno())) != selected
                        or _stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)) != selected):
                    raise ValueError("local wheel changed during the check")
    except OSError:
        raise ValueError("cannot read the selected regular wheel in wheelhouse") from None
    return hasher.hexdigest(), total, selected


def check(workspace, package, version, filename, expect_manifest, expect_lock):
    if (not isinstance(package, str) or not re.fullmatch(_NAME, package) or _name(package) != package
            or not isinstance(version, str) or not re.fullmatch(_VERSION, version)
            or not isinstance(filename, str) or len(filename) > 160):
        raise ValueError("provide an exact normalized package, literal version and simple wheel filename")
    wheel = _WHEEL.fullmatch(filename)
    if not wheel or _name(wheel[1]) != package or wheel[2] != version:
        raise ValueError("wheel filename must match the selected package and literal version")
    if not all(isinstance(pin, str) and _FULL_SHA.fullmatch(pin) for pin in (expect_manifest, expect_lock)):
        raise ValueError("provide both exact lowercase metadata SHA-256 values")

    try:
        identity = workspace.identity()
    except OSError:
        raise ValueError("cannot read the original workspace identity") from None
    manifest, lock = _capture(workspace)
    for text, pin in ((manifest, expect_manifest), (lock, expect_lock)):
        if not compare_digest(sha256(text.encode("utf-8")).hexdigest(), pin):
            raise StaleLockReview("manifest or lock bytes changed; review the new pair")
    _project(manifest, expect_manifest)
    expected, expected_size = select_exact_wheel(lock, package, version, filename)
    if expected_size is not None and not 0 < expected_size <= MAX_WHEEL_BYTES:
        raise ValueError("declared wheel size is outside the allowed bound")

    location = f"{_WHEELHOUSE}/{filename}"
    observed, length, stamp = _digest(workspace, location)
    if (manifest, lock) != _capture(workspace):
        raise StaleLockReview("manifest or lock bytes changed; review the new pair")
    try:
        if workspace.identity() != identity:
            raise ValueError("workspace changed during the check")
        with workspace.entry(location) as (parent, name):
            if _stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)) != stamp:
                raise ValueError("local wheel changed during the check")
    except OSError:
        raise ValueError("local wheel or workspace changed during the check") from None

    hash_matches = compare_digest(observed, expected)
    size_matches = expected_size is None or expected_size == length
    return {"mode": "offline_wheel_byte_check", "status": "match" if hash_matches and size_matches else "mismatch",
            "package": package, "version": version, "observed_bytes": length, "sha256_matches": hash_matches,
            "declared_size_matches": size_matches if expected_size is not None else None,
            "manifest_sha256": expect_manifest, "lock_sha256": expect_lock,
            "installable": False, "authenticity_verified": False, "compatibility_evaluated": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck dependency-wheel-check", description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--wheel", required=True, metavar="FILENAME")
    parser.add_argument("--expect-manifest", required=True, metavar="SHA256")
    parser.add_argument("--expect-lock", required=True, metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
    except (OSError, ValueError):
        parser.exit(2, "select an existing real workspace directory\n")
    try:
        result = check(workspace, args.package, args.version, args.wheel, args.expect_manifest, args.expect_lock)
    except StaleLockReview as exc:
        parser.exit(3, f"{exc}\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0 if result["status"] == "match" else 4


if __name__ == "__main__":
    raise SystemExit(main())
