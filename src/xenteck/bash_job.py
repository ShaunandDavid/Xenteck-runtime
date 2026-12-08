"""Operator-run, reviewed Bash batches on an exact local disposable backend."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re
import sys

from . import governed_surface
from .governance import GovernanceHeld
from . import bash_recipe
from .document_capture import StaleCapture
from .docker_batch import execute
from .project_tests import _write_event
from .sandbox import SandboxUnavailable
from .workspace import Workspace

_BASE = "sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"
_AMD64 = "sha256:f4a31709c79ea38eafccf1234211e87d36625b5f9752d3df28319b43b48c0f23"
_MANIFEST = "sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d"
_LAYERS = (
    "sha256:606229031e76a82c486df00d2565c45a89bb848a4df0fb315d9c4c47b3682530",
    "sha256:72848163ac6321aa287995de02fb1e92c4e0ebe0e614914a12032aee5cd7788c",
    "sha256:1883e6af60b2a609c53a242bb4a3f8e9ebe1712093e5f204824b6b7b2c506fba",
    "sha256:084d83421e337facb6bb8c3089fbf43b92b89646a7ce31a2ee98f3193c89b739",
)
_DOCKER_IMAGE_IDS = (_BASE, _MANIFEST, _AMD64)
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
        "schema": 2, "purpose": "operator_bash_batch", "image": IMAGE, "image_config_sha256": _AMD64,
        "platform_manifest_sha256": _MANIFEST, "rootfs_layer_sha256": list(_LAYERS),
        "workspace_sha256": sha256(identity.encode()).hexdigest(), "script": script,
        "files": [{"path": p, "bytes": len(b), "sha256": sha256(b).hexdigest()} for p, b in files.items()],
        "argv": ["--noprofile", "--norc", "-e", "-u", "-o", "pipefail", "--", "/reviewed/" + script],
        "docker_policy": list(_POLICY), "mount_template": _MOUNT, "timeout": timeout,
        "max_output_bytes": _OUTPUT,
    }
    digest = sha256(json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"run_sha256": digest, "run_contract": contract, "execution_enabled": False}, files


def _image_identity(doc):
    ident = doc.get("Id")
    if (type(ident) is not str or ident not in _DOCKER_IMAGE_IDS
            or doc.get("Architecture") != "amd64" or doc.get("Os") != "linux"):
        raise ValueError("preloaded Bash image has an unexpected immutable ID or platform")
    digests = doc.get("RepoDigests")
    if type(digests) is not list or not any(
            repo + tag + "@" + digest in digests
            for repo in ("python", "docker.io/library/python") for tag in ("", ":3.12-slim-bookworm")
            for digest in (_BASE, _MANIFEST)):
        raise ValueError("preloaded Bash image lacks the exact published repository digest")
    if doc.get("RootFS") != {"Type": "layers", "Layers": list(_LAYERS)}:
        raise ValueError("preloaded Bash image differs from the exact ordered Linux amd64 layers")
    return ident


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


async def run(workspace, script, inputs, timeout, approved, *, on_output=None, fence=None):
    if not _SHA.fullmatch(approved):
        raise ValueError("supply the exact lowercase Bash run SHA-256")
    report, files = await _review(workspace, script, inputs, timeout)
    if not compare_digest(approved, report["run_sha256"]):
        raise BashReviewMismatch("Bash run review differs; preview again before execution")
    return await _execute_reviewed(workspace, report, files, on_output=on_output, fence=fence)


async def _execute_reviewed(workspace, report, files, *, on_output=None, fence=None):
    result = await execute(files, workspace.root, reference=IMAGE, image_identity=_image_identity,
                           policy=_POLICY, mount=_MOUNT, argv=report["run_contract"]["argv"],
                           verify=_verify, prefix="bash-job", timeout=report["run_contract"]["timeout"], output_limit=_OUTPUT,
                           allowed_exits=range(256), on_output=on_output, **({"fence": fence} if fence else {}))
    return {"status": "bash_process_completed", "run_sha256": report["run_sha256"], "container_removed": True, **result}


def _status(result):
    return 2 if result.get("receipt_status") == "unconfirmed_after_exit" else int(result["exit_code"] != 0)


def _stream(invoke_run):
    fd = sys.stdout.fileno()
    blocking = os.get_blocking(fd)
    os.set_blocking(fd, False)

    async def on_output(text):
        for offset in range(0, len(text), 240):
            await _write_event(fd, {"type": "output", "text": text[offset:offset + 240]})

    async def invoke():
        result = await invoke_run(on_output)
        del result["output"]
        async with asyncio.timeout(3):
            await _write_event(fd, {"type": "result", **result})
        return _status(result)

    try:
        return asyncio.run(invoke())
    finally:
        os.set_blocking(fd, blocking)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck bash-job", description=__doc__)
    parser.add_argument("--workspace", required=True)
    governed_surface.add_options(parser, epoch=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "run", "recipe-create"):
        sub = commands.add_parser(command)
        if command == "recipe-create":
            sub.add_argument("recipe")
        sub.add_argument("--script", required=True)
        sub.add_argument("--input", action="append", default=[])
        sub.add_argument("--timeout", type=int, default=15)
        if command == "run":
            sub.add_argument("--approve", required=True)
            sub.add_argument("--stream", action="store_true")
    commands.add_parser("recipe-preview").add_argument("recipe")
    saved = commands.add_parser("recipe-run")
    saved.add_argument("recipe")
    saved.add_argument("--approve", required=True)
    saved.add_argument("--stream", action="store_true")
    saved.add_argument("--receipt")
    show = commands.add_parser("receipt-show")
    show.add_argument("receipt")
    show.add_argument("--expect", required=True)
    for name in ("transcript-check", "transcript-page"):
        transcript = commands.add_parser(name, help="Review an exact private stream against its completed receipt")
        transcript.add_argument("receipt")
        transcript.add_argument("transcript")
        transcript.add_argument("--expect-receipt", required=True)
        if name == "transcript-page":
            transcript.add_argument("--expect-transcript", required=True)
            transcript.add_argument("--offset", type=int, default=0)
            transcript.add_argument("--limit", type=int, default=512)
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        if args.command == "preview":
            report, _ = asyncio.run(_review(workspace, args.script, args.input, args.timeout))
            print(json.dumps(report, sort_keys=True))
            return 0
        if args.command == "recipe-create":
            report = asyncio.run(bash_recipe.create(workspace, args.recipe, args.script, args.input,
                                                    args.timeout, _review))
        elif args.command == "recipe-preview":
            report = asyncio.run(bash_recipe.preview(workspace, args.recipe, _review))
        elif args.command == "receipt-show":
            report = bash_recipe.read_receipt(workspace, args.receipt, args.expect, _DOCKER_IMAGE_IDS, _OUTPUT)
        elif args.command in {"transcript-check", "transcript-page"}:
            from .bash_transcript import inspect
            report = inspect(workspace, args.receipt, args.transcript, args.expect_receipt, _DOCKER_IMAGE_IDS, _OUTPUT,
                             transcript_pin=getattr(args, "expect_transcript", None),
                             offset=getattr(args, "offset", 0), limit=getattr(args, "limit", 512))
        else:
            gate = governed_surface.selected_gate(args.governance_config, outside=workspace.root)

            async def invoke(on_output=None):
                async def execute(fence):
                    if args.command == "recipe-run":
                        async def batch(root, report, files, **extra):
                            return await _execute_reviewed(root, report, files, fence=fence, **extra)

                        return await bash_recipe.run(workspace, args.recipe, args.approve, _review, batch,
                                                     receipt=args.receipt, on_output=on_output)
                    return await run(workspace, args.script, args.input, args.timeout, args.approve,
                                     on_output=on_output, fence=fence)

                return await governed_surface.run(gate, "terminal", execute, generation=args.governance_generation)

            if args.stream:
                return _stream(invoke)
            result = asyncio.run(invoke())
            print(json.dumps(result, sort_keys=True))
            return _status(result)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (BashReviewMismatch, bash_recipe.RecipeMismatch) as exc:
        parser.exit(3, str(exc) + "\n")
    except StaleCapture:
        parser.exit(3, "Bash recipe or receipt changed during review\n")
    except (OSError, TimeoutError, SandboxUnavailable):
        parser.exit(2, "Bash backend was unavailable, exceeded a limit or did not confirm its outcome\n")
    except (ValueError, GovernanceHeld) as exc:
        parser.exit(2, str(exc) + "\n")
    except KeyboardInterrupt:
        parser.exit(130, "Bash operator interrupted the command\n")


if __name__ == "__main__":
    raise SystemExit(main())
