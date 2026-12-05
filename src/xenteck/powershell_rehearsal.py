"""Qualify only committed PowerShell Core fixtures in a preloaded Linux image."""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

from .execution_receipt import socket_identity
from .project_tests import ProjectTests
from .sandbox import SandboxUnavailable

MANIFEST_DIGEST = "sha256:ff4cfb62e462e1799984ddf29592e9ace7594fe66e1608367d358827653a5c54"
IMAGE = "mcr.microsoft.com/dotnet/sdk@" + MANIFEST_DIGEST
_MANIFEST_TYPE = "application/vnd.docker.distribution.manifest.v2+json"
_MANIFEST_BYTES = 2636
CONFIG_DIGEST = "sha256:d46de3aecf3bdddb4075d95f99ab52b024fa354aef74b66a6f7577173603b439"
VERSION = "7.6.10"
_SOCKET = "/var/run/docker.sock"
_ENTRY = "/usr/bin/pwsh"
_NAME = re.compile(r"xenteck-pwsh-[a-f0-9]{32}")
_ID = re.compile(r"[a-f0-9]{64}")
_LABELS = {"org.opencontainers.image.version": "24.04", "org.xenteck.purpose": "fixed-pwsh-fixture"}
_TMPFS = "rw,nosuid,nodev,noexec,size=32m,mode=1777"
_MEM = 512 * 1024 * 1024
_LIMITS = {("cpu", 15, 16), ("nofile", 256, 256), ("core", 0, 0)}
_ENV = {
    "HOME": "/tmp", "XDG_CACHE_HOME": "/tmp/.cache", "XDG_CONFIG_HOME": "/tmp/.config",
    "XDG_DATA_HOME": "/tmp/.local/share", "DOTNET_CLI_HOME": "/tmp",
    "DOTNET_EnableDiagnostics": "0", "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "POWERSHELL_TELEMETRY_OPTOUT": "1", "POWERSHELL_UPDATECHECK": "Off", "TERM": "dumb",
}
_IMAGE_ENV = {
    "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    "APP_UID": "1654", "ASPNETCORE_HTTP_PORTS": "8080", "DOTNET_RUNNING_IN_CONTAINER": "true",
    "DOTNET_VERSION": "10.0.15", "ASPNET_VERSION": "10.0.15", "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
    "DOTNET_NOLOGO": "true", "DOTNET_SDK_VERSION": "10.0.404", "DOTNET_USE_POLLING_FILE_WATCHER": "true",
    "VSTEST_ARTIFACTS_BASE_DIRECTORY": "/tmp", "NUGET_XMLDOC_MODE": "skip",
    "POWERSHELL_DISTRIBUTION_CHANNEL": "PSDocker-DotnetSDK-Ubuntu-24.04",
}
_HEADER = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$PSStyle.OutputRendering = 'PlainText'
if (-not $IsLinux -or $PSVersionTable.PSEdition -ne 'Core' -or
    $PSVersionTable.PSVersion.ToString() -cne '7.6.10') { exit 71 }
$proc = [IO.File]::ReadAllText('/proc/self/status')
if ($proc -notmatch '(?m)^NoNewPrivs:[\t ]+1$' -or
    $proc -notmatch '(?m)^CapEff:[\t ]+0+$' -or
    $proc -notmatch '(?m)^Uid:[\t ]+65534[\t ]+65534[\t ]+65534[\t ]+65534$' -or
    $proc -notmatch '(?m)^Seccomp:[\t ]+2$') { exit 72 }
"""
_SCRIPTS = {
    "pipeline": _HEADER + r"""
$rows = '[{"name":"fern","amount":2},{"name":"ash","amount":4},{"name":"elm","amount":1}]' |
    ConvertFrom-Json
$kept = @($rows | Where-Object { $_.amount -ge 2 } | Sort-Object -Property name)
[ordered]@{
    outcome = 'pipeline_completed'
    version = $PSVersionTable.PSVersion.ToString()
    names = @($kept | ForEach-Object { $_.name })
    total = [int]($kept | Measure-Object -Property amount -Sum).Sum
} | ConvertTo-Json -Compress
exit 0
""",
    "failure": _HEADER + r"""
try {
    Write-Error -ErrorId 'XenteckFixtureExpected' -Message 'Fixed control' -ErrorAction Stop
    exit 73
} catch {
    if ($_.FullyQualifiedErrorId.Split(',')[0] -cne 'XenteckFixtureExpected') { exit 74 }
    [ordered]@{outcome = 'observed_stop_error'; version = $PSVersionTable.PSVersion.ToString()} |
        ConvertTo-Json -Compress
    exit 17
}
""",
}
_EXPECT = {
    "pipeline": (0, {"outcome": "pipeline_completed", "version": VERSION, "names": ["ash", "fern"], "total": 6}),
    "failure": (17, {"outcome": "observed_stop_error", "version": VERSION}),
}


def _command(case):
    if case not in _SCRIPTS:
        raise ValueError("unknown fixed PowerShell case")
    return ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SCRIPTS[case]]


def _create(base, name, case):
    if not _NAME.fullmatch(name):
        raise ValueError("invalid generated PowerShell container name")
    options = [part for key, value in _ENV.items() for part in ("--env", f"{key}={value}")]
    return [*base, "create", "--name", name, "--pull=never", "--platform=linux/amd64",
            "--label", "org.xenteck.purpose=" + _LABELS["org.xenteck.purpose"],
            "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--pids-limit=96", "--memory=512m", "--memory-swap=512m",
            "--cpus=1", "--user=65534:65534", "--log-driver=none", "--no-healthcheck",
            "--ulimit", "cpu=15:16", "--ulimit", "nofile=256:256", "--ulimit", "core=0:0",
            "--workdir=/tmp", "--entrypoint=" + _ENTRY, "--tmpfs", "/tmp:" + _TMPFS,
            *options, IMAGE, *_command(case)]


def _exact_manifest(desc):
    return (isinstance(desc, dict) and desc.get("digest") == MANIFEST_DIGEST
            and desc.get("mediaType") == _MANIFEST_TYPE and desc.get("size") == _MANIFEST_BYTES)


def _local_image_id(installed):
    if (installed.get("Os"), installed.get("Architecture")) != ("linux", "amd64"):
        raise SandboxUnavailable("pinned PowerShell image refused: platform")
    repos = installed.get("RepoDigests")
    if not isinstance(repos, list) or IMAGE not in repos:
        raise SandboxUnavailable("pinned PowerShell image refused: registry-reference")
    identifier = installed.get("Id")
    desc = installed.get("Descriptor")
    # Classic graphdriver identifies the config; containerd identifies its target manifest.
    # Both hashes were enrolled from the same exact registry manifest.
    if identifier == CONFIG_DIGEST and (desc is None or _exact_manifest(desc)):
        return CONFIG_DIGEST
    if identifier == MANIFEST_DIGEST and _exact_manifest(desc):
        return MANIFEST_DIGEST
    raise SandboxUnavailable("pinned PowerShell image refused: content-identity")


def _container_image(doc, image_id):
    if doc.get("Image") != image_id:
        return False
    desc = doc.get("ImageManifestDescriptor")
    return ((image_id == CONFIG_DIGEST and desc is None)
            or (image_id in (CONFIG_DIGEST, MANIFEST_DIGEST) and _exact_manifest(desc)))


def _verify(doc, identity, name, image_id, case):
    try:
        cfg, host, state = (doc[k] for k in ("Config", "HostConfig", "State"))
        env = dict(row.split("=", 1) for row in cfg["Env"])
        mounts = doc["Mounts"] or []
        limits = {(row["Name"], row["Soft"], row["Hard"]) for row in host["Ulimits"]}
        valid = (
            doc["Id"] == identity and doc["Name"] == "/" + name and _container_image(doc, image_id)
            and state["Status"] == "created" and state["Running"] is False
            and cfg["Image"] == IMAGE and cfg["User"] == "65534:65534" and cfg["WorkingDir"] == "/tmp"
            and cfg["Entrypoint"] == [_ENTRY] and cfg["Cmd"] == _command(case) and cfg["Labels"] == _LABELS
            and len(env) == len(cfg["Env"]) and env == (_IMAGE_ENV | _ENV)
            and not any(cfg.get(k) for k in ("Volumes", "ExposedPorts", "OpenStdin", "Tty"))
            and host["NetworkMode"] == "none" and host["IpcMode"] == "none" and host["ReadonlyRootfs"] is True
            and host["Privileged"] is False and host["CapDrop"] == ["ALL"]
            and host["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
            and host["PidsLimit"] == 96 and host["NanoCpus"] == 1_000_000_000
            and host["Memory"] == host["MemorySwap"] == _MEM and host["PidMode"] in ("", "private")
            and host["LogConfig"]["Type"] == "none" and host["Tmpfs"] == {"/tmp": _TMPFS} and limits == _LIMITS
            and (not mounts or len(mounts) == 1 and mounts[0]["Type"] == "tmpfs"
                 and mounts[0]["Destination"] == "/tmp" and not mounts[0].get("Source"))
            and not any(host.get(k) for k in (
                "Binds", "Mounts", "Devices", "DeviceRequests", "DeviceCgroupRules", "CapAdd",
                "PortBindings", "PublishAllPorts", "Links", "VolumesFrom", "GroupAdd", "ExtraHosts",
            ))
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise SandboxUnavailable("PowerShell fixture container isolation did not match")


async def _docker(base, *args, limit=4096, seconds=8):
    async with asyncio.timeout(seconds):
        return await ProjectTests.docker([*base, *args], limit)


# Account separately for materializing the image's filesystem, where a
# cold daemon can be slow. The PowerShell execution and resource bounds
# do not grow, and no stage is retried.
_DEADLINES = {
    "image-inspect": 8,
    "container-create": 20,
    "prestart-inspect": 8,
    "start-attach": 25,
    "exit-inspect": 8,
    "remove": 8,
    "verify-name-removal": 8,
    "verify-id-removal": 8,
}


async def _at(stage, base, *args, limit=4096):
    seconds = _DEADLINES[stage]
    try:
        return await _docker(base, *args, limit=limit, seconds=seconds)
    except TimeoutError:
        raise SandboxUnavailable(f"PowerShell Docker phase {stage} timed out ({seconds}s)") from None
    except OSError:
        raise SandboxUnavailable(f"PowerShell Docker phase {stage} could not use the local client") from None
    except SandboxUnavailable:
        raise SandboxUnavailable(f"PowerShell Docker phase {stage} refused the client output") from None


def _object(code, raw):
    try:
        value = json.loads(raw)
        if code or not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
            raise ValueError()
        return value[0]
    except (UnicodeError, ValueError):
        raise SandboxUnavailable("could not inspect the fixed PowerShell fixture") from None


def _check_socket(endpoint):
    try:
        observed = socket_identity(_SOCKET)
    except OSError:
        raise SandboxUnavailable("local Docker socket could not be rechecked") from None
    if observed != endpoint:
        raise SandboxUnavailable("local Docker socket changed")


async def _cleanup(base, endpoint, name, identity):
    _check_socket(endpoint)
    if identity:
        # Remove only the exact ID returned to this invocation.
        await _at("remove", base, "rm", "-f", identity)
    code, remaining = await _at("verify-name-removal", base, "ps", "-aq", "--filter", f"name=^/{name}$")
    if code or remaining.strip():
        raise SandboxUnavailable("could not verify fixed PowerShell container removal")
    if identity:
        code, remaining = await _at("verify-id-removal", base, "ps", "-aq", "--filter", f"id={identity}")
        if code or remaining.strip():
            raise SandboxUnavailable("could not verify exact PowerShell container removal")


async def _run(base, endpoint, image_id, case):
    name = "xenteck-pwsh-" + uuid4().hex
    _check_socket(endpoint)
    identity = ""
    problem = None
    try:
        code, raw = await _at("container-create", [], *_create(base, name, case))
        candidate = raw.decode("ascii", errors="replace").strip()
        if code or not _ID.fullmatch(candidate):
            raise SandboxUnavailable("could not create the fixed PowerShell fixture")
        identity = candidate
        doc = _object(*await _at("prestart-inspect", base, "inspect", "--type=container", identity, limit=32768))
        _verify(doc, identity, name, image_id, case)
        _check_socket(endpoint)
        attached, raw = await _at("start-attach", base, "start", "--attach", identity)
        _check_socket(endpoint)
        after = _object(*await _at("exit-inspect", base, "inspect", "--type=container", identity, limit=32768))
        state = after.get("State") or {}
        exit_code, wanted = _EXPECT[case]
        # Docker attach may return the process status; inspect is the separate exit witness.
        if (after.get("Id") != identity or not _container_image(after, image_id) or state.get("Status") != "exited"
                or state.get("Running") is not False or state.get("OOMKilled") is not False or state.get("Error")
                or type(state.get("ExitCode")) is not int or state["ExitCode"] != exit_code
                or attached not in (0, exit_code)):
            observed = state.get("ExitCode")
            reason = {71: "version", 72: "kernel-policy", 73: "stop-error", 74: "error-identity"}
            stage = reason.get(observed, "process-result") if type(observed) is int else "process-result"
            raise SandboxUnavailable(f"fixed PowerShell {case} failed: {stage}")
        expected = json.dumps(wanted, separators=(",", ":")).encode("ascii")
        if raw.removesuffix(b"\r\n").removesuffix(b"\n") != expected:
            raise SandboxUnavailable(f"fixed PowerShell {case} failed: output-shape")
        return {"exit_code": exit_code, "output": wanted,
                "program_sha256": sha256(_SCRIPTS[case].encode()).hexdigest(), "container_removed": True}
    except SandboxUnavailable as exc:
        problem = exc
        raise
    finally:
        try:
            await _cleanup(base, endpoint, name, identity)
        except SandboxUnavailable as cleanup:
            if problem is not None:
                raise SandboxUnavailable(f"{problem}; cleanup unconfirmed: {cleanup}") from None
            raise


async def qualify(image, executable):
    if image != IMAGE or not Path(executable).is_absolute():
        raise ValueError("select the exact enrolled PowerShell image and a local Docker client")
    endpoint = socket_identity(_SOCKET)
    with tempfile.TemporaryDirectory(prefix="xt-pwsh-docker-config-") as empty:
        base = [executable, "--config", empty, "--host=unix://" + _SOCKET]
        installed = _object(*await _at("image-inspect", base, "image", "inspect", image, limit=32768))
        image_id = _local_image_id(installed)
        cases = {case: await _run(base, endpoint, image_id, case) for case in _EXPECT}
    identity_model = "config_digest" if image_id == CONFIG_DIGEST else "manifest_digest"
    return {"status": "fixed_powershell_linux_fixture", "image": IMAGE, "cases": cases,
            "docker_identity": identity_model,
            "operator_script_execution_enabled": False, "native_windows_tested": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck powershell-rehearsal", description=__doc__, allow_abbrev=False)
    parser.add_argument("--image", required=True, choices=[IMAGE])
    args = parser.parse_args(argv)
    executable = shutil.which("docker")
    if not executable:
        parser.exit(2, "Local Docker required; no PowerShell host fallback.\n")
    try:
        result = asyncio.run(qualify(args.image, executable))
    except SandboxUnavailable as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, ValueError, TimeoutError):
        parser.exit(2, "PowerShell fixture unavailable; check the local Docker socket and preloaded image.\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
