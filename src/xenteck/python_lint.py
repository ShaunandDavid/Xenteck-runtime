"""Operator-only Python lint and format checks in a pinned local container."""
import asyncio
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from .execution_receipt import socket_identity
from .js_parser_image import SOCKET, local_docker
from .local_paths import _path, _root, _stamp
from .python_compile import _decode, _selection
from .python_dependencies import _Layout

MANIFEST_DIGEST = "sha256:490cc9769d2e70e18697032110766f8a2da4568efb307cc389dd3b0982f059c3"
IMAGE = "ghcr.io/astral-sh/ruff@" + MANIFEST_DIGEST
IMAGE_ID = "sha256:7a778088b150253e386ac594a4e1a106e7f1c77afc190161a6dd2d22e2ff0cb3"
_MANIFEST_BYTES = 669
_MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"
_ROOT_LAYERS = [
    "sha256:d712225f3a90920791090c48b5fae21a9af8a7b145b80bc3522d84552763b2f9",
    "sha256:81d58b6a9d1bc04002118effdd30669cb9d17efcbdb59f366c01a1735f13122f",
]
VERSION = "0.17.6"
_RULES = ("F401", "F821")
_SOURCE = 48 * 1024
_OUTPUT = 128 * 1024
_ERRORS = 8192
_ROWS = 32
_FILENAME = "/io/selected.py"
_ARGS = ["check", "--isolated", "--no-cache", "--no-fix", "--ignore-noqa", "--output-format", "json",
         "--target-version", "py312", "--select", ",".join(_RULES), "--stdin-filename", _FILENAME, "-"]
# A relative synthetic name keeps Ruff's parser label identical inside
# /io and in an independent fixture's working directory.
_FORMAT_FILENAME = "selected.py"
_FORMAT_ARGS = ["format", "--check", "--isolated", "--no-cache", "--output-format", "json",
                "--target-version", "py312", "--stdin-filename", _FORMAT_FILENAME, "-"]
_FIXED = {"lint": _ARGS, "format": _FORMAT_ARGS}
_SYNTAX = re.compile(rb"error: Failed to parse selected[.]py:([1-9][0-9]{0,4}):([1-9][0-9]{0,4}): [^\r\n]+\n")
_ID = re.compile("[0-9a-f]{64}")


def _inspect(*args):
    try:
        rows = json.loads(local_docker(*args, timeout=6))
        if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
            return rows[0]
    except (ValueError, RecursionError):
        pass
    raise ValueError("pinned local Ruff backend is not available")


def _exact_manifest(descriptor):
    return (isinstance(descriptor, dict) and descriptor.get("digest") == MANIFEST_DIGEST
            and descriptor.get("mediaType") == _MANIFEST_TYPE
            and type(descriptor.get("size")) is int and descriptor["size"] == _MANIFEST_BYTES)


def _local_image_id(row):
    if (row.get("Os"), row.get("Architecture")) != ("linux", "amd64"):
        raise ValueError("local Ruff image does not match its exact release: platform")
    if not isinstance(row.get("RepoDigests"), list) or IMAGE not in row["RepoDigests"]:
        raise ValueError("local Ruff image does not match its exact release: registry reference")
    identifier, descriptor = row.get("Id"), row.get("Descriptor")
    # The classic store reports the config; the containerd store can report its target manifest.
    if not ((identifier == IMAGE_ID and descriptor is None)
            or (identifier in (IMAGE_ID, MANIFEST_DIGEST) and _exact_manifest(descriptor))):
        raise ValueError("local Ruff image does not match its exact release: content identity")
    config, root = row.get("Config"), row.get("RootFS")
    if (not isinstance(config, dict) or config.get("Entrypoint") != ["/ruff"]
            or config.get("WorkingDir") != "/io" or config.get("Volumes") or config.get("Healthcheck")
            or config.get("OnBuild") or not isinstance(root, dict) or root.get("Type") != "layers"
            or root.get("Layers") != _ROOT_LAYERS):
        raise ValueError("local Ruff image does not match its exact release: image configuration")
    return identifier


def _image():
    return _local_image_id(_inspect("image", "inspect", IMAGE))


def _container_image(row, image_id):
    if row.get("Image") != image_id:
        return False
    descriptor = row.get("ImageManifestDescriptor")
    return ((image_id == IMAGE_ID and descriptor is None)
            or (image_id in (IMAGE_ID, MANIFEST_DIGEST) and _exact_manifest(descriptor)))


def _container(identity, name, image_id, *, mode="lint"):
    row = _inspect("container", "inspect", identity)
    try:
        p, c = row["HostConfig"], row["Config"]
        valid = (row["Id"] == identity and row["Name"] == "/" + name and _container_image(row, image_id)
                 and row["Mounts"] in (None, []) and not p["Binds"] and not p["PortBindings"]
                 and not p["Devices"] and not p["DeviceRequests"] and not p["CapAdd"]
                 and p["NetworkMode"] == "none" and p["ReadonlyRootfs"] is True and p["Privileged"] is False
                 and p["CapDrop"] == ["ALL"] and p["IpcMode"] == "none" and not p["PidMode"]
                 and p["PidsLimit"] == 32 and p["NanoCpus"] == 500_000_000
                 and p["Memory"] == p["MemorySwap"] == 128 * 1024 * 1024 and p["LogConfig"]["Type"] == "none"
                 and p["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
                 and c["Image"] == IMAGE and c["User"] == "65534:65534" and c["Entrypoint"] == ["/ruff"]
                 and c["Cmd"] == _FIXED[mode] and c["WorkingDir"] == "/io"
                 and c["OpenStdin"] is True and c["Tty"] is False)
    except (KeyError, TypeError):
        valid = False
    if not valid:
        raise ValueError("Ruff container did not match its fixed isolation policy")
    return row


def _endpoint(expected=None):
    try:
        observed = socket_identity(SOCKET)
    except OSError:
        raise ValueError("local Docker is unavailable for the pinned Ruff check") from None
    if expected is not None and expected != observed:
        raise ValueError("local Docker endpoint changed")
    return observed


async def _exchange(identity, source):
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "--host=unix://" + SOCKET, "start", "--attach", "--interactive", identity,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin"}, limit=8192)
    except OSError:
        raise ValueError("local Docker client is unavailable for Ruff") from None

    async def send():
        try:
            proc.stdin.write(source)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    async def receive(stream, maximum):
        data = bytearray()
        while chunk := await stream.read(4096):
            if len(data) + len(chunk) > maximum:
                raise ValueError("Ruff output exceeded its byte limit")
            data.extend(chunk)
        return bytes(data)

    work = [asyncio.create_task(send()), asyncio.create_task(receive(proc.stdout, _OUTPUT)),
            asyncio.create_task(receive(proc.stderr, _ERRORS))]
    try:
        async with asyncio.timeout(10):
            _, raw, errors = await asyncio.gather(*work)
            return await proc.wait(), raw, errors
    except TimeoutError:
        raise ValueError("isolated Ruff check timed out") from None
    finally:
        for task in work:
            task.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                async def drain(stream):
                    while await stream.read(4096):
                        pass
                async with asyncio.timeout(2):
                    await asyncio.gather(drain(proc.stdout), drain(proc.stderr), proc.wait())
            except TimeoutError:
                pass


async def _run(source, *, mode="lint", expected_endpoint=None):
    if mode not in _FIXED:
        raise ValueError("unknown fixed Ruff operation")
    allowed = (0, 1) if mode == "lint" else (0, 1, 2)
    endpoint = _endpoint(expected_endpoint)
    image_id = _image()
    name = "xenteck-" + mode + "-" + uuid4().hex
    completed_cleanly = False
    try:
        _endpoint(endpoint)
        try:
            identity = local_docker(
                "create", "--name", name, "--pull", "never", "--interactive", "--network", "none", "--read-only",
                "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--pids-limit", "32", "--cpus", "0.5", "--memory", "128m", "--memory-swap", "128m",
                "--ipc", "none", "--ulimit", "core=0:0", "--log-driver", "none", IMAGE, *_FIXED[mode],
                timeout=6).decode("ascii").strip()
        except (ValueError, UnicodeError):
            raise ValueError("could not create the fixed Ruff container") from None
        if not _ID.fullmatch(identity):
            raise ValueError("unexpected initial Ruff container identity")
        state = _container(identity, name, image_id, mode=mode).get("State")
        if not isinstance(state, dict) or state.get("Status") != "created" or state.get("Running") is not False:
            raise ValueError("unexpected initial Ruff container state")
        _endpoint(endpoint)
        client, raw, errors = await _exchange(identity, source)
        _endpoint(endpoint)
        completed = _container(identity, name, image_id, mode=mode).get("State")
        if (not isinstance(completed, dict) or completed.get("Status") != "exited" or completed.get("Error")
                or completed.get("OOMKilled") is not False or type(completed.get("ExitCode")) is not int
                or completed["ExitCode"] not in allowed or client not in (0, completed["ExitCode"])):
            raise ValueError("isolated Ruff did not complete its check")
        completed_cleanly = True
        return completed["ExitCode"], raw, errors
    finally:
        try:
            _endpoint(endpoint)
            local_docker("rm", "--force", name, timeout=4)
        except (OSError, ValueError):
            if completed_cleanly:
                raise ValueError("could not verify isolated Ruff container cleanup") from None


def _project(exit_code, raw):
    try:
        records = json.loads(raw) if len(raw) <= _OUTPUT else None
    except (ValueError, RecursionError):
        records = None
    if (not isinstance(records, list) or len(records) > 512 or type(exit_code) is not int
            or exit_code != int(bool(records))):
        raise ValueError("invalid isolated Ruff result")
    findings = []
    for record in records:
        location = record.get("location") if isinstance(record, dict) else None
        if (not isinstance(location, dict) or set(location) != {"row", "column"}
                or any(type(v) is not int or not 1 <= v <= _SOURCE + 1 for v in location.values())
                or record.get("filename") != _FILENAME or record.get("code") not in (*_RULES, "invalid-syntax")):
            raise ValueError("invalid isolated Ruff diagnostic")
        findings.append({"code": record["code"], "line": location["row"], "column": location["column"]})
    state = "syntax_error" if any(r["code"] == "invalid-syntax" for r in findings) else (
        "findings" if findings else "clean")
    return {"state": state, "diagnostics": findings[:_ROWS], "truncated": len(findings) > _ROWS}


def _project_format(code, output, errors):
    if type(code) is not int or output or len(errors) > _ERRORS:
        raise ValueError("invalid isolated Ruff format result")
    if code in (0, 1) and not errors:
        return {"state": "formatted" if code == 0 else "would_change"}
    syntax = _SYNTAX.fullmatch(errors) if code == 2 else None
    if syntax is not None:
        line, column = map(int, syntax.groups())
        if line <= _SOURCE + 1 and column <= _SOURCE + 1:
            return {"state": "syntax_error", "line": line, "column": column}
    raise ValueError("isolated Ruff format check failed without a recognized syntax result")


async def lint_source(workspace, path, digest):
    return await _checked_source(workspace, path, digest, "lint")


async def format_source(workspace, path, digest):
    return await _checked_source(workspace, path, digest, "format")


async def _checked_source(workspace, path, digest, mode):
    """Only the separately pinned bytes are passed to the no-network parser."""
    if not isinstance(digest, str) or not _ID.fullmatch(digest):
        raise ValueError("provide the exact lowercase source SHA-256")
    (_, parts), = _selection([path])
    root = _path(workspace.root)
    with _root(root) as fd:
        original = _stamp(os.fstat(fd))
        layout = _Layout(fd, (), byte_limit=_SOURCE)
        source = layout.read(parts)
        _decode(source)
        if b"\0" in source or sha256(source).hexdigest() != digest:
            raise ValueError("selected Python source changed or is not text")
        layout.unchanged()
        with _root(root) as current:
            if _stamp(os.fstat(current)) != original:
                raise ValueError("original workspace changed before the Ruff check")
        if mode == "lint":
            code, raw, _ = await _run(source)
            result = _project(code, raw)
        else:
            result = _project_format(*await _run(source, mode="format"))
        layout.unchanged()
        with _root(root) as current:
            if _stamp(os.fstat(current)) != original:
                raise ValueError("original workspace changed during the Ruff check")
    return {"basis": "isolated_ruff" if mode == "lint" else "isolated_ruff_format_check", "ruff": VERSION, "path": path, "sha256": digest, **result}
