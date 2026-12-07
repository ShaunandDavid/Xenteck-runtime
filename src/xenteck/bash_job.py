"""Operator-run, reviewed Bash batches on an exact local disposable backend."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
import sys

from .docker_batch import execute
from .project_tests import _write_event
from .sandbox import SandboxUnavailable
from .workspace import Workspace

_BASE = "sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
_AMD64 = "sha256:f4a31709c79ea38eafccf1234211e87d36625b5f9752d3df28319b43b48c0f23"
IMAGE = "python:3.12-slim-bookworm@" + _BASE
_PATH = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_-]{0,39}/){0,5}[A-Za-z_][A-Za-z0-9_.-]{0,79}")
_SHA = re.compile(r"[a-f0-9]{64}")
_MOUNT = "type=bind,src={},dst=/reviewed,readonly,bind-propagation=rprivate"
_OUTPUT = 32_768
_LABEL = "org.xenteck.bash-job"
_ENTRY = "/bin/bash"
_TMP = "rw,noexec,nosuid,nodev,size=8388608,mode=1777"
_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/scratch", "TMPDIR": "/scratch",
        "BASH_ENV": "/dev/null", "ENV": "/dev/null", "LC_ALL": "C"}
_IMAGE_ENV = {"LANG": "C.UTF-8", "GPG_KEY": "7169605F62C751356D054A26A821E680E5FA6305",
              "PYTHON_VERSION": "3.12.16",
              "PYTHON_SHA256": "b5796915dc45ff745cfb4e990a7e7c93d6f546328a102ce31448d69ebc37575c"}
_POLICY = ("--pull=never", "--network=none", "--read-only", "--ipc=none",
           "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--pids-limit=32", "--memory=128m", "--memory-swap=128m", "--cpus=0.5",
           "--ulimit=core=0:0", "--ulimit=nofile=128:128", "--log-driver=none",
           "--workdir=/scratch", "--tmpfs=/scratch:" + _TMP, "--label=" + _LABEL + "=v1",
           "--entrypoint=" + _ENTRY, *("--env=" + k + "=" + v for k, v in _ENV.items()))


class BashReviewMismatch(ValueError):
    """A run pin no longer matches the explicitly reviewed inputs or policy."""


async def _review(workspace, script, inputs, timeout):
    if type(timeout) is not int or not 2 <= timeout <= 60:
        raise ValueError("use a timeout of 2 to 60 whole seconds")
    paths = [script, *inputs]
    if (len(paths) > 16 or not script.endswith(".sh")
            or any(not _PATH.fullmatch(path) for path in paths)
            or len({path.casefold() for path in paths}) != len(paths)):
        raise ValueError("select one explicit .sh script and up to fifteen distinct relative input files")
    root = workspace.root
    if root.resolve(strict=True) != root:
        raise ValueError("workspace root must not use aliases")
    identity = workspace.identity()
    files = {}
    total = 0
    for path in sorted(paths):
        data = (await workspace.read(path)).encode("utf-8")
        total += len(data)
        if total > 256 * 1024 or b"\0" in data or path == script and (not data or b"\r" in data):
            raise ValueError("use bounded UTF-8 inputs and a nonempty LF-only Bash script")
        files[path] = data
    if root.resolve(strict=True) != root or workspace.identity() != identity:
        raise ValueError("workspace changed during Bash review")
    contract = {
        "schema": 1, "purpose": "operator_bash_batch", "image": IMAGE, "image_id": _AMD64,
        "workspace_sha256": sha256(identity.encode()).hexdigest(), "script": script,
        "files": [{"path": p, "bytes": len(b), "sha256": sha256(b).hexdigest()} for p, b in files.items()],
        "argv": ["--noprofile", "--norc", "-e", "-u", "-o", "pipefail", "--", "/reviewed/" + script],
        "docker_policy": list(_POLICY), "mount_template": _MOUNT, "timeout": timeout,
        "max_output_bytes": _OUTPUT,
    }
    digest = sha256(json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"run_sha256": digest, "run_contract": contract, "execution_enabled": False}, files


def _image_identity(doc):
    if (doc.get("Id") != _AMD64 or doc.get("Architecture") != "amd64" or doc.get("Os") != "linux"
            or type(doc.get("RepoDigests")) is not list
            or not any(repo + "@" + _BASE in doc["RepoDigests"] for repo in ("python", "docker.io/library/python"))):
        raise ValueError("the exact preloaded Linux amd64 Bash image was not found")
    return _AMD64


def _verify(doc, identity, name, image, stage, argv):
    try:
        c, h = doc["Config"], doc["HostConfig"]
        env = dict(line.split("=", 1) for line in c["Env"])
        mounts = doc["Mounts"]
        [staged] = [m for m in mounts if m["Destination"] == "/reviewed"]
        extra = [m for m in mounts if m["Destination"] != "/reviewed"]
        good = (
            doc["Id"] == identity and doc["Name"] == "/" + name and doc["Image"] == image
            and staged["Type"] == "bind" and staged["Source"] == str(stage)
            and staged["RW"] is False and staged["Propagation"] == "rprivate"
            and (not extra or len(extra) == 1 and extra[0]["Type"] == "tmpfs"
                 and extra[0]["Destination"] == "/scratch" and extra[0]["RW"] is True)
            and h["Tmpfs"] == {"/scratch": _TMP}
            and h["NetworkMode"] == "none" and h["IpcMode"] == "none" and h["ReadonlyRootfs"] is True
            and h["Privileged"] is False and h["CapDrop"] == ["ALL"]
            and h["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
            and h["PidsLimit"] == 32 and h["NanoCpus"] == 500_000_000
            and h["Memory"] == h["MemorySwap"] == 128 * 1024 * 1024 and h["LogConfig"]["Type"] == "none"
            and not any(h.get(k) for k in ("CapAdd", "Binds", "Devices", "DeviceRequests", "PortBindings",
                                         "PidMode", "UTSMode", "Links", "VolumesFrom"))
            and c["Labels"] == {_LABEL: "v1"} and c["Entrypoint"] == [_ENTRY] and c["Cmd"] == argv
            and c["WorkingDir"] == "/scratch" and c["User"] == "65534:65534"
            and c["OpenStdin"] is False and c["Tty"] is False
            and len(env) == len(c["Env"]) and env == (_IMAGE_ENV | _ENV)
            and not any(c.get(k) for k in ("Volumes", "Healthcheck", "OnBuild"))
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise ValueError("Bash container differs from the reviewed isolation policy")


async def run(workspace, script, inputs, timeout, approved, *, on_output=None):
    if not _SHA.fullmatch(approved):
        raise ValueError("supply the exact lowercase Bash run SHA-256")
    report, files = await _review(workspace, script, inputs, timeout)
    if not compare_digest(approved, report["run_sha256"]):
        raise BashReviewMismatch("Bash run review differs; preview again before execution")
    result = await execute(files, workspace.root, reference=IMAGE, image_identity=_image_identity,
                           policy=_POLICY, mount=_MOUNT, argv=report["run_contract"]["argv"],
                           verify=_verify, prefix="bash-job", timeout=timeout, output_limit=_OUTPUT,
                           allowed_exits=range(256), on_output=on_output)
    return {"status": "bash_process_completed", "run_sha256": approved, "container_removed": True, **result}


def _stream(workspace, args):
    fd = sys.stdout.fileno()
    blocking = os.get_blocking(fd)
    os.set_blocking(fd, False)

    async def on_output(text):
        for offset in range(0, len(text), 240):
            await _write_event(fd, {"type": "output", "text": text[offset:offset + 240]})

    async def invoke():
        result = await run(workspace, args.script, args.input, args.timeout, args.approve, on_output=on_output)
        del result["output"]
        async with asyncio.timeout(3):
            await _write_event(fd, {"type": "result", **result})
        return int(result["exit_code"] != 0)

    try:
        return asyncio.run(invoke())
    finally:
        os.set_blocking(fd, blocking)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck bash-job", description=__doc__)
    parser.add_argument("--workspace", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "run"):
        sub = commands.add_parser(command)
        sub.add_argument("--script", required=True)
        sub.add_argument("--input", action="append", default=[])
        sub.add_argument("--timeout", type=int, default=15)
        if command == "run":
            sub.add_argument("--approve", required=True)
            sub.add_argument("--stream", action="store_true")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        if args.command == "preview":
            report, _ = asyncio.run(_review(workspace, args.script, args.input, args.timeout))
            print(json.dumps(report, sort_keys=True))
            return 0
        if args.stream:
            return _stream(workspace, args)
        result = asyncio.run(run(workspace, args.script, args.input, args.timeout, args.approve))
        print(json.dumps(result, sort_keys=True))
        return int(result["exit_code"] != 0)
    except BashReviewMismatch as exc:
        parser.exit(3, str(exc) + "\n")
    except (OSError, TimeoutError, SandboxUnavailable):
        parser.exit(2, "Bash backend was unavailable, exceeded a limit or did not confirm its outcome\n")
    except ValueError as exc:
        parser.exit(2, str(exc) + "\n")
    except KeyboardInterrupt:
        parser.exit(130, "Bash operator interrupted the command\n")


if __name__ == "__main__":
    raise SystemExit(main())
