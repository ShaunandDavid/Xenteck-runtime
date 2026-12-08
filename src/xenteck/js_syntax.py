"""Operator-only single-file JS/TS syntax analysis on an enrolled local backend."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from uuid import uuid4

from .execution_receipt import socket_identity
from .js_parser_image import ENTRYPOINT, SOCKET, enrollment_path, local_docker, verify_enrollment
from .typescript_image import TYPECHECK_ENTRYPOINT, verify_enrollment as verify_typecheck_enrollment
from .typescript_reference_image import REFERENCES_ENTRYPOINT, verify_enrollment as verify_references_enrollment
from .source_discovery import _visible

_SOURCE_LIMIT = 48 * 1024
_WIRE_LIMIT = 72 * 1024
_OUTPUT_LIMIT = 4096
_KINDS = {"js": "js", "jsx": "jsx", "mjs": "js", "cjs": "js",
          "ts": "ts", "tsx": "tsx", "mts": "ts", "cts": "ts"}
_ROW_KINDS = {
    "declarations": {"class", "function", "interface", "type", "enum", "variable"},
    "imports": {"import", "reexport", "import_equals"},
}


def _same_endpoint(selected):
    if socket_identity(SOCKET) != selected["socket_sha256"]:
        raise ValueError("local Docker endpoint changed; re-prepare the parser")


def _check_container(observed, image, entrypoint=ENTRYPOINT):
    try:
        p, c = observed["HostConfig"], observed["Config"]
        good = (p["NetworkMode"] == "none" and p["ReadonlyRootfs"] is True and p["Privileged"] is False
                and not observed["Mounts"] and not p["Binds"] and not p["PortBindings"]
                and p["CapDrop"] == ["ALL"] and any(
                    v in ("no-new-privileges", "no-new-privileges:true") for v in p["SecurityOpt"])
                and p["PidsLimit"] == 64 and p["NanoCpus"] == 1_000_000_000
                and p["Memory"] == p["MemorySwap"] == 256 * 1024 * 1024 and p["IpcMode"] == "none"
                and p["LogConfig"]["Type"] == "none"
                and c["User"] == "65534:65534" and c["Entrypoint"] == entrypoint
                and c["Cmd"] in (None, []) and observed["Image"] == image)
    except (AttributeError, KeyError, TypeError):
        good = False
    if not good:
        raise ValueError("local parser container did not match its isolation policy")


async def _exchange(identity, payload):
    """Hard-cap actual output and terminate the attached client on timeout/error."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "--host=unix://" + SOCKET, "start", "--attach", "--interactive", identity,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin"}, limit=8192)
    except OSError as exc:
        raise ValueError("local parser client is unavailable") from exc

    async def send():
        try:
            proc.stdin.write(payload)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    async def receive():
        result = bytearray()
        while part := await proc.stdout.read(1024):
            if len(result) + len(part) > _OUTPUT_LIMIT:
                raise ValueError("parser output exceeded its byte limit")
            result.extend(part)
        return bytes(result)

    tasks = (asyncio.create_task(send()), asyncio.create_task(receive()))
    try:
        async with asyncio.timeout(8):
            _, raw = await asyncio.gather(*tasks)
            if await proc.wait():
                raise ValueError("isolated syntax parser did not complete")
            return raw
    except TimeoutError as exc:
        raise ValueError("isolated syntax parser timed out") from exc
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                async with asyncio.timeout(2):
                    while await proc.stdout.read(1024):
                        pass
                    await proc.wait()
            except TimeoutError:
                pass  # Container removal below is still attempted.


async def isolated_request(enrollment, selected, payload, *, typecheck=False, references=False):
    if typecheck and references:
        raise ValueError("select one isolated parser purpose")
    # Allow the synthetic qualification to exercise the worker's 72 KiB rejection.
    if len(payload) > 80 * 1024:
        raise ValueError("parser transport input exceeds its size limit")
    verify = verify_references_enrollment if references else verify_typecheck_enrollment if typecheck else verify_enrollment
    enrolled = verify(enrollment)
    if enrolled != selected:
        raise ValueError("parser enrollment changed")
    image = selected["image_id"]
    removal = "TypeScript references" if references else "TypeScript checker"
    name = "xenteck-parse-" + uuid4().hex
    try:
        identity = local_docker(
            "create", "--name", name, "--pull", "never", "--interactive", "--network", "none", "--read-only",
            "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "64", "--cpus", "1", "--memory", "256m", "--memory-swap", "256m",
            "--ipc", "none", "--ulimit", "core=0:0", "--log-driver", "none", image, timeout=5,
        ).decode("ascii").strip()
        if re.fullmatch(r"[0-9a-f]{64}", identity) is None:
            raise ValueError("unexpected local syntax container identity")
        observed = json.loads(local_docker("container", "inspect", identity, timeout=5))
        if (not isinstance(observed, list) or len(observed) != 1 or not isinstance(observed[0], dict)
                or observed[0].get("Id") != identity or observed[0].get("Name") != "/" + name):
            raise ValueError("local syntax container no longer matches")
        if references:
            _check_container(observed[0], image, REFERENCES_ENTRYPOINT)
        elif typecheck:
            _check_container(observed[0], image, TYPECHECK_ENTRYPOINT)
        else:
            _check_container(observed[0], image)
        _same_endpoint(selected)
        raw = await _exchange(identity, payload)
        _same_endpoint(selected)
        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ValueError("isolated syntax parser returned invalid JSON") from exc
    finally:
        # No ID may be available if create was interrupted. This unique name is ours.
        try:
            _same_endpoint(selected)
            local_docker("rm", "--force", name, timeout=4)
        except (OSError, ValueError):
            if typecheck or references:
                # If create was inconclusive, an independently empty exact name is enough.
                _same_endpoint(selected)
                if local_docker("ps", "--all", "--quiet", "--filter", f"name=^/{name}$", timeout=4).strip():
                    raise ValueError(f"{removal} removal was not confirmed") from None
        else:
            if typecheck or references:
                _same_endpoint(selected)
                if local_docker("ps", "--all", "--quiet", "--filter", f"name=^/{name}$", timeout=4).strip():
                    raise ValueError(f"{removal} removal was not confirmed")


def _validate_result(value):
    if not isinstance(value, dict):
        raise ValueError("invalid syntax parser response")
    status = value.get("status")
    if status in ("syntax_error", "parse_limit") and set(value) == {"status"}:
        return value
    if (status != "ok" or set(value) != {"status", "declarations", "imports", "truncated"}
            or type(value["truncated"]) is not bool):
        raise ValueError("invalid syntax parser response")
    count = 0
    for group, kinds in _ROW_KINDS.items():
        rows = value[group]
        if not isinstance(rows, list):
            raise ValueError("invalid syntax parser rows")
        count += len(rows)
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {"kind", "text", "line", "column_utf16"}
                    or not isinstance(row["kind"], str) or row["kind"] not in kinds
                    or not isinstance(row["text"], str) or len(row["text"].encode()) > 160
                    or any(type(row[key]) is not int or not 1 <= row[key] <= _SOURCE_LIMIT + 1
                           for key in ("line", "column_utf16"))):
                raise ValueError("invalid syntax parser location")
    if count > 32:
        raise ValueError("too many syntax parser rows")
    return value


async def inspect_source(workspace, path, private_enrollment, expected_sha256=None, *, check_backend=None):
    if expected_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("provide the lowercase SHA-256 of the source snapshot")
    kind = _KINDS.get(PurePosixPath(path).suffix.lower().removeprefix("."))
    if not kind or not all(_visible(part) for part in path.split("/")):
        raise ValueError("select a visible relative JS, JSX, TS or TSX source file")
    target = enrollment_path(private_enrollment)
    work = workspace.root.resolve(strict=True)
    if target.is_relative_to(work) or work.is_relative_to(target.parent):
        raise ValueError("use a dedicated enrollment directory separate from the workspace")
    source = await workspace.read(path)
    data = source.encode()
    if b"\0" in data or len(data) > _SOURCE_LIMIT:
        raise ValueError("select a UTF-8 source file of at most 48 KiB, without binary content")
    digest = sha256(data).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("source changed since discovery; search again")
    payload = json.dumps({"kind": kind, "source": source}, ensure_ascii=False).encode()
    if len(payload) > _WIRE_LIMIT:
        raise ValueError("encoded source exceeds the parser request limit")
    selected = verify_enrollment(target)
    if check_backend is not None:
        check_backend(selected)
    result = _validate_result(await isolated_request(target, selected, payload))
    return {"path": path, "sha256": digest, "kind": kind, **result}
