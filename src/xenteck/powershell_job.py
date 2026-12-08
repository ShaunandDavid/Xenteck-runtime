"""Run one operator-reviewed PowerShell Core batch in the pinned Linux container."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import re
from pathlib import PurePosixPath

from . import governed_surface
from .governance import GovernanceHeld
from .docker_batch import execute
from .powershell_rehearsal import (
    CONFIG_DIGEST, IMAGE, MANIFEST_DIGEST, VERSION, _ENTRY, _ENV, _IMAGE_ENV,
    _LIMITS, _MEM, _TMPFS, _container_image, _local_image_id,
)
from .sandbox import SandboxUnavailable
from .workspace import Workspace

_PATH = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_-]{0,39}/){0,5}[A-Za-z_][A-Za-z0-9_.-]{0,79}")
_PIN = re.compile(r"[0-9a-f]{64}")
_DATA_TYPES = {".txt", ".json", ".csv", ".xml"}
_LABEL = "org.xenteck.powershell-job"
_MOUNT = "type=bind,src={},dst=/reviewed,readonly,bind-propagation=rprivate"
_OUTPUT = 32_768
_PLATFORM = "linux/amd64"
_ENV_OVERRIDES = _ENV | {"NO_COLOR": "1"}
_LABELS = {"org.opencontainers.image.version": "24.04", _LABEL: "v1"}
_POLICY = ("--pull=never", "--platform=" + _PLATFORM, "--network=none", "--ipc=none",
           "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
           "--pids-limit=96", "--memory=512m", "--memory-swap=512m", "--cpus=1",
           "--log-driver=none", "--no-healthcheck", "--workdir=/tmp", "--entrypoint=" + _ENTRY,
           "--tmpfs=/tmp:" + _TMPFS, "--label=" + _LABEL + "=v1",
           *("--ulimit=" + f"{name}={soft}:{hard}" for name, soft, hard in sorted(_LIMITS)),
           *("--env=" + name + "=" + value for name, value in sorted(_ENV_OVERRIDES.items())))


class ReviewMismatch(ValueError):
    """The selected immutable run inputs no longer match the reviewed digest."""


async def review(workspace, script, inputs, timeout):
    paths = [script, *inputs]
    if (len(paths) > 9 or any(not isinstance(path, str) or not _PATH.fullmatch(path) for path in paths)
            or not script.endswith(".ps1") or any(PurePosixPath(p).suffix not in _DATA_TYPES for p in inputs)
            or len({p.casefold() for p in paths}) != len(paths)):
        raise ValueError("select one relative .ps1 and at most eight distinct .txt, .json, .csv or .xml inputs")
    if type(timeout) is not int or not 2 <= timeout <= 60:
        raise ValueError("select a deadline of 2 to 60 whole seconds")
    root, identity = workspace.root, workspace.identity()
    if root.resolve(strict=True) != root:
        raise ValueError("select a real disposable workspace without aliases")
    files, total = {}, 0
    for path in sorted(paths):
        data = (await workspace.read(path)).encode("utf-8")
        total += len(data)
        if total > 256 * 1024 or b"\0" in data or (path == script and not data.strip()):
            raise ValueError("select bounded UTF-8 text and a nonempty PowerShell script")
        files[path] = data
    if root.resolve(strict=True) != root or workspace.identity() != identity:
        raise ValueError("workspace changed during PowerShell review")
    contract = {
        "schema": 1, "purpose": "operator_powershell_linux_batch", "script": script,
        "workspace_sha256": sha256(identity.encode()).hexdigest(),
        "image": IMAGE, "platform": _PLATFORM, "image_config_sha256": CONFIG_DIGEST,
        "platform_manifest_sha256": MANIFEST_DIGEST, "powershell_version": VERSION,
        "files": [{"path": p, "bytes": len(blob), "sha256": sha256(blob).hexdigest()} for p, blob in files.items()],
        "argv": ["-NoLogo", "-NoProfile", "-NonInteractive", "-File", "/reviewed/" + script],
        "docker_policy": list(_POLICY), "mount_template": _MOUNT, "timeout": timeout, "max_output_bytes": _OUTPUT,
    }
    return {"run_sha256": sha256(json.dumps(contract, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
            "run_contract": contract, "execution_enabled": False, "native_windows_tested": False}, files


def _verify(doc, identity, name, image, stage, argv):
    try:
        c, h, state = (doc[key] for key in ("Config", "HostConfig", "State"))
        env = dict(row.split("=", 1) for row in c["Env"])
        limits = {(row["Name"], row["Soft"], row["Hard"]) for row in h["Ulimits"]}
        mounts = doc["Mounts"]
        [reviewed] = [m for m in mounts if m["Destination"] == "/reviewed"]
        other = [m for m in mounts if m["Destination"] != "/reviewed"]
        good = (
            doc["Id"] == identity and doc["Name"] == "/" + name and _container_image(doc, image)
            and state["Status"] in {"created", "exited"} and state["Running"] is False
            and reviewed["Type"] == "bind" and reviewed["Source"] == str(stage)
            and reviewed["RW"] is False and reviewed["Propagation"] == "rprivate"
            and (not other or len(other) == 1 and other[0]["Type"] == "tmpfs"
                 and other[0]["Destination"] == "/tmp" and other[0]["RW"] is True and not other[0].get("Source"))
            and h["Tmpfs"] == {"/tmp": _TMPFS} and h["ReadonlyRootfs"] is True
            and h["NetworkMode"] == "none" and h["IpcMode"] == "none" and h["PidMode"] in ("", "private")
            and h["Privileged"] is False and h["CapDrop"] == ["ALL"]
            and h["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
            and h["PidsLimit"] == 96 and h["NanoCpus"] == 1_000_000_000
            and h["Memory"] == h["MemorySwap"] == _MEM and limits == _LIMITS
            and h["LogConfig"]["Type"] == "none"
            and not any(h.get(key) for key in ("Binds", "Devices", "DeviceRequests", "DeviceCgroupRules", "CapAdd",
                                             "PortBindings", "PublishAllPorts", "Links", "VolumesFrom", "GroupAdd",
                                             "ExtraHosts", "UTSMode", "OomKillDisable"))
            and c["Entrypoint"] == [_ENTRY] and c["Cmd"] == argv and c["Labels"] == _LABELS
            and c["User"] == "65534:65534" and c["WorkingDir"] == "/tmp"
            and c["OpenStdin"] is False and c["Tty"] is False
            and not any(c.get(key) for key in ("Volumes", "ExposedPorts", "OnBuild"))
            and (not c.get("Healthcheck") or c["Healthcheck"].get("Test") == ["NONE"])
            and len(env) == len(c["Env"]) and env == (_IMAGE_ENV | _ENV_OVERRIDES)
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        good = False
    if not good:
        raise SandboxUnavailable("PowerShell batch container isolation did not match")


async def run(workspace, script, inputs, timeout, approved, *, fence=None):
    if not isinstance(approved, str) or not _PIN.fullmatch(approved):
        raise ValueError("supply the exact lowercase PowerShell run SHA-256")
    report, files = await review(workspace, script, inputs, timeout)
    if not compare_digest(approved, report["run_sha256"]):
        raise ReviewMismatch("PowerShell run review differs; preview again before execution")
    result = await execute(files, workspace.root, reference=IMAGE, image_identity=_local_image_id,
                           policy=_POLICY, mount=_MOUNT, argv=report["run_contract"]["argv"], verify=_verify,
                           prefix="powershell-job", timeout=timeout, output_limit=_OUTPUT, allowed_exits=range(256), **({"fence": fence} if fence else {}))
    return {"status": "powershell_linux_batch_completed", "run_sha256": approved,
            "container_removed": True, "native_windows_tested": False, **result}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck powershell-job", description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True)
    governed_surface.add_options(parser, epoch=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "run"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("--script", required=True)
        sub.add_argument("--input", action="append", default=[])
        sub.add_argument("--timeout", type=int, default=25)
        if command == "run":
            sub.add_argument("--approve", required=True)
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
        if args.command == "preview":
            report, _ = asyncio.run(review(workspace, args.script, args.input, args.timeout))
        else:
            gate = governed_surface.selected_gate(args.governance_config, outside=workspace.root)
            report = asyncio.run(governed_surface.run(
                gate, "terminal", lambda fence: run(workspace, args.script, args.input, args.timeout, args.approve,
                                                     fence=fence),
                generation=args.governance_generation))
    except ReviewMismatch as exc:
        parser.exit(3, f"{exc}\n")
    except (ValueError, SandboxUnavailable, GovernanceHeld) as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, TimeoutError):
        parser.exit(2, "PowerShell batch unavailable or deadline exceeded; no host fallback.\n")
    except KeyboardInterrupt:
        parser.exit(130, "PowerShell batch interrupted.\n")
    print(json.dumps(report, sort_keys=True, ensure_ascii=True))
    return int(report.get("exit_code", 0) != 0)
