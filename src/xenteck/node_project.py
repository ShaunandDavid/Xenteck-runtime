"""Run exact, operator-reviewed Node test inputs in one disposable container."""
import asyncio
import json
from hmac import compare_digest
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from .execution_receipt import socket_identity
from .js_parser_image import BASE, SOCKET
from .node_tests import _capture, _fingerprint, _SHA
from .project_tests import ProjectTests

IMAGE = "node:24.22.3-bookworm-slim@" + BASE
_DOCKER = "/usr/bin/docker"
_ENTRY = "/usr/local/bin/node"
_LABEL = "org.xenteck.node-project"
_NODE = ("--permission", "--allow-fs-read=/reviewed", "--max-old-space-size=96",
         "--test", "--test-isolation=none", "--test-reporter=tap", "--")
_POLICY = ("--pull=never", "--network=none", "--read-only", "--ipc=none",
           "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--pids-limit=64", "--memory=256m", "--memory-swap=256m", "--cpus=1",
           "--ulimit=core=0:0", "--log-driver=none", "--workdir=/reviewed",
           "--label=" + _LABEL + "=v1", "--entrypoint=" + _ENTRY)
_ENV = {"PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "NODE_VERSION=24.22.3", "YARN_VERSION=1.22.22"}
_ID = re.compile(r"[0-9a-f]{64}")
_MOUNT = "type=bind,src={},dst=/reviewed,readonly,bind-propagation=rprivate"
_OUTPUT = 32_768


class NodeProjectMismatch(ValueError):
    """An exact project run pin no longer matches the reviewed inputs."""


async def _review(workspace, sources, tests, timeout, dependency=None):
    if type(timeout) is not int or not 2 <= timeout <= 60:
        raise ValueError("choose a timeout between 2 and 60 whole seconds")
    snapshot, files = await _capture(workspace, sources, tests)
    inputs = snapshot["manifest"]
    command = [*_NODE, *("./" + f["path"] for f in inputs["files"] if f["role"] == "test")]
    contract = {"version": 1, "snapshot_sha256": snapshot["snapshot_sha256"], "image": IMAGE,
                "timeout": timeout, "node_args": command, "docker_policy": list(_POLICY),
                "mount_template": _MOUNT, "max_output_bytes": _OUTPUT}
    if dependency is not None:
        if any(part.casefold() == "node_modules" for name in files for part in name.split("/")):
            raise ValueError("selected project files must not use node_modules with an offline archive")
        from .node_archive import capture
        package, members = capture(*dependency, workspace.root)
        contract["offline_dependency"] = package
        files.update(members)
    return {**snapshot, "run_contract": contract, "run_sha256": _fingerprint(contract)}, files


async def preview(workspace, sources, tests, timeout, *, dependency=None):
    report, _ = await _review(workspace, sources, tests, timeout, dependency)
    return report


def _one(raw):
    try:
        value = json.loads(raw)
        if type(value) is list and len(value) == 1 and type(value[0]) is dict:
            return value[0]
    except (ValueError, RecursionError):
        pass
    raise ValueError("local Docker returned an unexpected inspection record")


def _image_identity(doc):
    try:
        ident = doc["Id"]
        repos = doc["RepoDigests"]
        good = (type(ident) is str and ident.startswith("sha256:") and _ID.fullmatch(ident[7:])
                and doc["Os"] == "linux" and type(repos) is list
                and any(repo + "@" + BASE in repos for repo in ("node", "docker.io/library/node")))
    except (KeyError, TypeError):
        good = False
    if not good:
        raise ValueError("exact published Node image is not loaded in the local Docker backend")
    return ident


def _verify_container(doc, identity, name, image, stage, argv):
    try:
        h, c = doc["HostConfig"], doc["Config"]
        [mount] = doc["Mounts"]
        good = (doc["Id"] == identity and doc["Name"] == "/" + name and doc["Image"] == image
                and mount["Type"] == "bind" and mount["Source"] == str(stage)
                and mount["Destination"] == "/reviewed" and mount["RW"] is False
                and mount["Propagation"] == "rprivate" and h["NetworkMode"] == "none"
                and h["IpcMode"] == "none" and h["ReadonlyRootfs"] is True
                and h["Privileged"] is False and h["CapDrop"] == ["ALL"]
                and h["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
                and h["PidsLimit"] == 64 and h["NanoCpus"] == 1_000_000_000
                and h["Memory"] == h["MemorySwap"] == 256 * 1024 * 1024
                and h["LogConfig"]["Type"] == "none"
                and not any(h.get(key) for key in ("CapAdd", "Binds", "PortBindings", "Devices",
                                                     "DeviceRequests", "Tmpfs", "PidMode", "UTSMode"))
                and c["Entrypoint"] == [_ENTRY] and c["Cmd"] == argv
                and c["WorkingDir"] == "/reviewed" and c["User"] == "65534:65534"
                and c["OpenStdin"] is False and c["Tty"] is False
                and c["Labels"] == {_LABEL: "v1"}
                and sorted(c["Env"]) == sorted(_ENV)
                and not any(c.get(key) for key in ("Volumes", "Healthcheck", "OnBuild")))
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise ValueError("Node container differs from the reviewed isolation policy")


async def _execute(files, contract, workspace_root):
    endpoint = socket_identity(SOCKET)
    name = "xenteck-node-project-" + uuid4().hex
    with tempfile.TemporaryDirectory(prefix="xt-node-project-", dir="/tmp") as scratch:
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
            dest = stage / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            for parent in dest.parents:
                if parent == stage:
                    break
                parent.chmod(0o755)
            dest.write_bytes(data)
            dest.chmod(0o444)

        async def docker(*args, limit=16_384):
            if socket_identity(SOCKET) != endpoint:
                raise ValueError("local Docker endpoint changed")
            return await ProjectTests.docker([_DOCKER, "--config", str(config),
                                              "--host=unix://" + SOCKET, *args], limit)

        async def inspect(kind, target):
            code, raw = await docker(kind, "inspect", target)
            if code:
                raise ValueError("required local Docker inspection did not succeed")
            return _one(raw)

        async with asyncio.timeout(8):
            image = _image_identity(await inspect("image", IMAGE))
        argv = contract["node_args"]
        identity = None
        try:
            async with asyncio.timeout(contract["timeout"]):
                code, raw = await docker("create", "--name", name, *_POLICY,
                                         "--mount", _MOUNT.format(stage), image, *argv)
                created = raw.decode("ascii").strip()
                if code or not _ID.fullmatch(created):
                    raise ValueError("could not create an exact Node project container")
                identity = created
                before = await inspect("container", identity)
                _verify_container(before, identity, name, image, stage, argv)
                if before.get("State", {}).get("Status") != "created":
                    raise ValueError("expected a fresh Node project container")
                attached, output = await docker("start", "--attach", identity, limit=_OUTPUT)
                after = await inspect("container", identity)
                _verify_container(after, identity, name, image, stage, argv)
                state = after.get("State", {})
                exit_code = state.get("ExitCode")
                if (state.get("Status") != "exited" or state.get("OOMKilled") is not False
                        or state.get("Error") or type(exit_code) is not int or exit_code not in (0, 1)
                        or attached not in (0, exit_code)):
                    raise ValueError("Node container did not complete with a recognized test exit")
                return {"image_id": image, "exit_code": exit_code,
                        "output": output.decode("utf-8", errors="replace")}
        finally:
            async with asyncio.timeout(8):
                await docker("rm", "--force", identity or name)
                code, remaining = await docker("ps", "--all", "--quiet", "--no-trunc",
                                               "--filter", "name=^/" + name + "$")
                if code or remaining.strip():
                    raise ValueError("could not confirm removal of the Node project container")


async def run(workspace, sources, tests, timeout, approved, *, dependency=None):
    if not _SHA.fullmatch(approved):
        raise ValueError("supply the exact lowercase Node run SHA-256")
    report, files = await _review(workspace, sources, tests, timeout, dependency)
    if not compare_digest(approved, report["run_sha256"]):
        raise NodeProjectMismatch("Node run review differs; preview again before execution")
    result = await _execute(files, report["run_contract"], workspace.root)
    return {"status": "node_test_process_completed", "run_sha256": approved,
            "snapshot_sha256": report["snapshot_sha256"], "container_removed": True, **result}
