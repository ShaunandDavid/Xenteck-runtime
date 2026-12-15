"""Allow-listed package installs for an open seat (deps.install).

The seat's shell has no network, so it cannot fetch packages itself. Instead the operator
keeps a private file outside the workspace that lists exactly which Python packages the
seat may install, each one a local pure-Python wheel pinned by its SHA-256:

    {"version": 1, "install": "/abs/private/dir",
     "python": {"six": {"wheel": "/abs/six-1.17.0-py3-none-any.whl", "sha256": "<64 hex>"}}}

deps.install(name) installs only a listed package: it rereads the wheel, checks its bytes
against the pin, refuses unsafe archive entries, links and platform code, and unpacks it
into <install>/python, outside the workspace. The seat shell mounts that folder read-only at
/opt/xenteck/python and puts it on PYTHONPATH, so the package imports in shell.run while
the seat cannot change what was installed. Anything not on the list is refused. Nothing
is downloaded and nothing runs while installing (no setup scripts, no pip).
"""
from hashlib import sha256
from hmac import compare_digest
from io import BytesIO
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
from zipfile import BadZipFile, ZipFile

from .policy import ToolSpec

NAME = "deps.install"
SCOPE = "seat:packages"
MOUNT = "/opt/xenteck/python"
MAX_FILE = 65_536
MAX_PACKAGES = 64
MAX_WHEEL = 32 * 1024 * 1024
MAX_UNPACKED = 128 * 1024 * 1024
MAX_MEMBERS = 10_000
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?")
_VERSION = r"[A-Za-z0-9][A-Za-z0-9.+!_]*"
# name-version(-build)?-python-abi-platform.whl, pure Python only: py3 or py2.py3, none, any.
_WHEEL = re.compile(rf"([A-Za-z0-9_.]+)-({_VERSION})(?:-[0-9][A-Za-z0-9_.]*)?-(py3|py2\.py3)-none-any\.whl")
_SHA = re.compile(r"[0-9a-f]{64}")


def normalized(name):
    """PEP 503 form: lowercase, runs of '-', '_' and '.' become one '-'."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _outside(path, workspace, what):
    resolved = Path(path).resolve()
    if workspace is not None:
        root = Path(workspace).resolve()
        if resolved.is_relative_to(root) or Path(os.path.abspath(path)).is_relative_to(root):
            raise ValueError(f"the seat packages {what} must sit outside the workspace")
    return resolved


def _private(path, what):
    """Owned by the operator or root and not writable by others (POSIX only)."""
    if os.name != "posix":
        return
    info = os.stat(path)
    if info.st_uid not in (os.getuid(), 0):
        raise ValueError(f"the seat packages {what} must be owned by you or root")
    if info.st_mode & 0o022:
        raise ValueError(f"the seat packages {what} must not be writable by other users")


def load(path, workspace=None):
    """Read and check the operator's allow list. Installs nothing."""
    path = _outside(path, workspace, "file")
    _private(path, "file")
    data = path.read_bytes()
    if len(data) > MAX_FILE:
        raise ValueError("the seat packages file is too large")
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError("the seat packages file is not valid JSON") from None
    if type(body) is not dict or set(body) != {"version", "install", "python"} or body["version"] != 1:
        raise ValueError("the seat packages file needs version, install and python (version 1)")
    install = body["install"]
    if type(install) is not str or not Path(install).is_absolute():
        raise ValueError("the seat packages install folder must be an absolute path")
    install = _outside(install, workspace, "install folder")
    packages = body["python"]
    if type(packages) is not dict or not 1 <= len(packages) <= MAX_PACKAGES:
        raise ValueError(f"list 1 to {MAX_PACKAGES} Python packages")
    checked = {}
    for name, entry in packages.items():
        if type(name) is not str or not _NAME.fullmatch(name) or normalized(name) != name:
            raise ValueError("list each package by its normalized name (lowercase, '-' between words)")
        if type(entry) is not dict or set(entry) != {"wheel", "sha256"}:
            raise ValueError(f"package {name}: give wheel and sha256")
        wheel, pin = entry["wheel"], entry["sha256"]
        if type(wheel) is not str or not Path(wheel).is_absolute():
            raise ValueError(f"package {name}: the wheel must be an absolute path")
        if type(pin) is not str or not _SHA.fullmatch(pin):
            raise ValueError(f"package {name}: give the wheel's SHA-256 as 64 lowercase hex digits")
        found = _WHEEL.fullmatch(Path(wheel).name)
        if found is None:
            raise ValueError(f"package {name}: only pure-Python wheels (py3-none-any) are supported")
        if normalized(found[1]) != name:
            raise ValueError(f"package {name}: the wheel's file name does not match the package")
        wheel = _outside(wheel, workspace, "wheel")
        checked[name] = {"wheel": wheel, "sha256": pin, "version": found[2]}
    return {"install": install, "python": checked}


def _private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("the seat packages install folder must be private to you (mode 700)")
    return path


class SeatPackages:
    def __init__(self, config, workspace=None):
        self.packages = config["python"]
        self.root = _private_dir(Path(config["install"]))
        self.site = self.root / "python"
        self.site.mkdir(mode=0o755, exist_ok=True)

    def spec(self):
        names = ", ".join(sorted(self.packages))
        return ToolSpec(NAME, "Install a Python package the operator has approved, so it imports in shell.run "
                              f"(from {MOUNT}, read-only). Only these can be installed: {names}. Anything else is "
                              "refused; the shell itself has no network.",
                        {"name": 128}, SCOPE, "allow", self.install, timeout=120)

    async def install(self, name):
        if type(name) is not str or not _NAME.fullmatch(name):
            raise ValueError("give a package name (letters, digits, '.', '_' or '-')")
        key = normalized(name)
        entry = self.packages.get(key)
        if entry is None:
            raise ValueError(f"{key} is not on the operator's allow list")
        present = _installed(self.site, key)
        if present == entry["version"]:
            return {"name": key, "version": entry["version"], "installed": True, "already": True, "path": MOUNT}
        if present is not None:
            raise ValueError(f"{key} {present} is already installed; the operator now lists {entry['version']}")
        data = _read(entry["wheel"])
        if not compare_digest(sha256(data).hexdigest(), entry["sha256"]):
            raise ValueError(f"the wheel for {key} does not match its pinned SHA-256; ask the operator")
        _unpack(data, key, entry["version"], self.root, self.site)
        return {"name": key, "version": entry["version"], "installed": True, "already": False, "path": MOUNT}


def _installed(site, key):
    """The version of key whose .dist-info is in site, or None."""
    for entry in os.listdir(site):
        if entry.endswith(".dist-info") and "-" in entry:
            name, version = entry[:-len(".dist-info")].rsplit("-", 1)
            if normalized(name) == key:
                return version
    return None


def _read(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_WHEEL:
                raise ValueError("the wheel must be a regular file of at most 32 MiB")
            data = stream.read(MAX_WHEEL + 1)
    except OSError:
        raise ValueError("cannot read the operator's wheel") from None
    if len(data) > MAX_WHEEL:
        raise ValueError("the wheel must be a regular file of at most 32 MiB")
    return data


def _members(archive):
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError("the wheel has too many entries")
    total, files = 0, []
    for info in infos:
        name = info.filename
        parts = PurePosixPath(name).parts
        if (not name or name.startswith("/") or "\\" in name or ":" in name or "\0" in name
                or any(part in {"", ".", ".."} for part in parts)):
            raise ValueError(f"the wheel has an unsafe path: {name[:80]!r}")
        kind = (info.external_attr >> 16) & 0o170000
        if kind == stat.S_IFLNK:
            raise ValueError(f"the wheel has a link: {name[:80]!r}")
        if info.is_dir():
            continue
        if kind not in (0, stat.S_IFREG):
            raise ValueError(f"the wheel has a special file: {name[:80]!r}")
        total += info.file_size
        if total > MAX_UNPACKED:
            raise ValueError("the wheel unpacks to more than 128 MiB")
        files.append(info)
    return files


def _unpack(data, key, version, root, site):
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile:
        raise ValueError("the wheel is not a zip archive") from None
    with archive:
        files = _members(archive)
        tops = {PurePosixPath(info.filename).parts[0] for info in files}
        dists = {top for top in tops if top.endswith(".dist-info")}
        if len(dists) != 1 or not {f"{next(iter(dists))}/WHEEL", f"{next(iter(dists))}/METADATA"} <= {
                info.filename for info in files}:
            raise ValueError("the wheel has no single .dist-info with WHEEL and METADATA")
        dist = next(iter(dists))
        if normalized(dist[:-len(".dist-info")].rsplit("-", 1)[0]) != key:
            raise ValueError("the wheel's .dist-info names another package")
        wheel = archive.read(f"{dist}/WHEEL").decode("utf-8", "replace")
        if "Root-Is-Purelib: true" not in wheel.splitlines() or any(top.endswith(".data") for top in tops):
            raise ValueError("only pure-Python wheels without a .data folder are supported")
        clash = sorted(top for top in tops if os.path.lexists(site / top))
        if clash:
            raise ValueError(f"already installed by another package: {', '.join(clash)[:120]}")
        stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
        try:
            for info in files:
                target = stage.joinpath(*PurePosixPath(info.filename).parts)
                target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
                with os.fdopen(fd, "wb") as out, archive.open(info) as source:
                    written = 0
                    while chunk := source.read(1024 * 1024):
                        written += len(chunk)
                        if written > info.file_size:
                            raise ValueError("the wheel's entry is larger than it declares")
                        out.write(chunk)
            # The .dist-info goes last: until it is in place the package does not count as installed.
            for top in [*sorted(tops - {dist}), dist]:
                os.chmod(stage / top, 0o755 if (stage / top).is_dir() else 0o644)
                os.rename(stage / top, site / top)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
