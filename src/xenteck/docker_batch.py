"""Shared execution lifecycle for fixed, separately reviewed Docker batch policies."""
import asyncio
import json
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from .execution_receipt import socket_identity
from .project_tests import ProjectTests

_DOCKER = "/usr/bin/docker"
_SOCKET = "/var/run/docker.sock"
_ID = re.compile(r"[0-9a-f]{64}")


def _one(raw):
    try:
        value = json.loads(raw)
        if type(value) is list and len(value) == 1 and type(value[0]) is dict:
            return value[0]
    except (ValueError, RecursionError):
        pass
    raise ValueError("local Docker returned an unexpected inspection record")


async def execute(files, workspace_root, *, reference, image_identity, policy, mount, argv,
                  verify, prefix, timeout, output_limit, allowed_exits, on_output=None, fence=None):
    endpoint = socket_identity(_SOCKET)
    name = "xenteck-" + prefix + "-" + uuid4().hex
    with tempfile.TemporaryDirectory(prefix="xt-" + prefix + "-", dir="/tmp") as scratch:
        root = Path(scratch)
        if root.is_relative_to(workspace_root):
            raise ValueError("temporary staging must be separate from the selected project")
        config, stage = root / "docker", root / "inputs"
        config.mkdir(mode=0o700)
        stage.mkdir(mode=0o755)
        stage.chmod(0o755)
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(stage)):
            raise ValueError("the temporary staging directory has an unsupported path")
        for path, data in files.items():
            if not isinstance(path, str) or any(part in ("", ".", "..") for part in path.split("/")):
                raise ValueError("invalid staged path")
            dest = stage / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            for parent in dest.parents:
                if parent == stage:
                    break
                parent.chmod(0o755)
            dest.write_bytes(data)
            dest.chmod(0o444)

        async def docker(*args, limit=16_384, output=None):
            if socket_identity(_SOCKET) != endpoint:
                raise ValueError("local Docker endpoint changed")
            sink = {"on_output": output} if output is not None else {}
            return await ProjectTests.docker([_DOCKER, "--config", str(config),
                                              "--host=unix://" + _SOCKET, *args], limit, **sink)

        async def inspect(kind, target):
            code, raw = await docker(kind, "inspect", target)
            if code:
                raise ValueError("required local Docker inspection did not succeed")
            return _one(raw)

        async with asyncio.timeout(8):
            image = image_identity(await inspect("image", reference))
        identity = None
        try:
            async with asyncio.timeout(timeout):
                if fence is not None:
                    fence.check()
                code, raw = await docker("create", "--name", name, *policy,
                                         "--mount", mount.format(stage), image, *argv)
                created = raw.decode("ascii").strip()
                if code or not _ID.fullmatch(created):
                    raise ValueError("could not create an exact reviewed batch container")
                identity = created
                before = await inspect("container", identity)
                verify(before, identity, name, image, stage, argv)
                if before.get("State", {}).get("Status") != "created":
                    raise ValueError("expected a fresh reviewed batch container")
                if fence is not None:
                    fence.check()
                attached, output = await docker("start", "--attach", identity, limit=output_limit,
                                                output=on_output)
                after = await inspect("container", identity)
                verify(after, identity, name, image, stage, argv)
                state = after.get("State", {})
                exit_code = state.get("ExitCode")
                if (state.get("Status") != "exited" or state.get("OOMKilled") is not False
                        or state.get("Error") or type(exit_code) is not int or exit_code not in allowed_exits
                        or attached not in (0, exit_code)):
                    raise ValueError("reviewed batch did not complete with a recognized exit")
                return {"image_id": image, "exit_code": exit_code,
                        "output": output.decode("utf-8", errors="replace")}
        finally:
            async with asyncio.timeout(8):
                await docker("rm", "--force", identity or name)
                code, remaining = await docker("ps", "--all", "--quiet", "--no-trunc",
                                               "--filter", "name=^/" + name + "$")
                if code or remaining.strip():
                    raise ValueError("could not confirm removal of the reviewed batch container")
                if fence is not None and identity is not None:
                    if socket_identity(_SOCKET) != endpoint:
                        raise ValueError("Docker endpoint changed before cleanup readback")
                    code, remaining = await docker("ps", "--all", "--quiet", "--no-trunc",
                                                   "--filter", "id=" + identity)
                    if code or remaining.strip() or socket_identity(_SOCKET) != endpoint:
                        raise ValueError("could not verify absence of the exact batch container ID")
                    fence.local_cleanup_confirmed()
