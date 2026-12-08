"""Qualify one baked-in Python wheel using pip only in disposable local Docker."""
import argparse
import asyncio
from base64 import b64encode
import json
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

from . import dependency_closure, dependency_project
from .execution_receipt import socket_identity
from .project_tests import ProjectTests
from .sandbox import SandboxUnavailable
from .wheel_fixture import EXPECTED_SHA256, MODULE, NAME, PROJECT, VALUE, VERSION, checked_wheel

_IMAGE = re.compile(r"(?:docker\.io/library/)?python@sha256:[0-9a-f]{64}")
_ID = re.compile(r"[0-9a-f]{64}")
_PURPOSES = {"offline-wheel-fixture": "xenteck-wheel-", "offline-zipapp-fixture": "xenteck-zipapp-"}
_SOCKET = "/var/run/docker.sock"
_ROOT = "/run/xt-wheel"
_TMPFS = "rw,noexec,nosuid,nodev,size=16m,mode=0700,uid=65534,gid=65534"
_MEMORY = 128 * 1024 * 1024
_ENTRY = "/usr/local/bin/python"
_CASES = {"good": "installed", "wrong_hash": "hash_refused", "missing": "missing_refused"}
_PROJECT_CASE = "dependency_project"
_CLOSURE_CASE = "dependency_closure"
_PROJECT_OUTCOMES = {"missing": (2, "missing_dependency"), "pass": (0, "passed"),
                     "regression": (1, "assertion_failed")}
_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
_KERNEL_CHECK = r"""
import errno, os, pathlib

stage = "isolation"

def require(result):
    if not result:
        print("failure:" + stage, flush=True)
        raise SystemExit(78)

root = pathlib.Path(ROOT)
require(os.getuid() == os.geteuid() == 65534 and os.getgid() == 65534)
require(set(os.listdir("/sys/class/net")) == {"lo"})
flags = os.statvfs(root).f_flag
for flag in (os.ST_NOEXEC, os.ST_NOSUID, os.ST_NODEV):
    require(flags & flag)
require(root.stat().st_uid == 65534 and root.stat().st_mode & 0o777 == 0o700)
for path in ("/tmp/xt-wheel-probe", "/run/xt-wheel-probe"):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        require(exc.errno == errno.EROFS)
    else:
        os.close(fd)
        raise SystemExit(78)
with open("/proc/self/status") as stream:
    fields = dict(line.split(":", 1) for line in stream if ":" in line)
require(not int(fields["CapEff"], 16) and fields["NoNewPrivs"].strip() == "1")
"""
_SCRIPT = _KERNEL_CHECK + r"""
import base64, hashlib, importlib, importlib.metadata, importlib.util
import re, subprocess, sys

stage = "clean-input"
require(importlib.util.find_spec(MODULE) is None and not list(root.iterdir()))
wheel = base64.b64decode(WHEEL, validate=True)
require(hashlib.sha256(wheel).hexdigest() == SHA)
target, temp = root / "installed", root / "temp"
target.mkdir()
temp.mkdir()
def run_project(mode):
    stage_name = "project-" + mode
    global stage
    stage = stage_name
    directory = root / stage_name
    directory.mkdir()
    code = SOURCES["regression" if mode == "regression" else "good"]
    (directory / "xenteck_project_fixture.py").write_bytes(code)
    (directory / "xenteck_project_test.py").write_bytes(SOURCES["test"])
    child = subprocess.run([sys.executable, "-I", "-B", "-c", SOURCES["driver"].decode("ascii"),
                            mode, str(directory), str(target), MODULE],
                           env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
                                "LC_ALL": "C.UTF-8"},
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=5)
    return child.returncode, child.stdout.strip().decode("ascii", errors="replace")

observed = {}
if CASE == "dependency_project":
    observed["missing"] = run_project("missing")
    require(observed["missing"] == PROJECT_OUTCOMES["missing"] and not list(target.iterdir()))
if CASE != "missing":
    (root / FILENAME).write_bytes(wheel)
pinned = ("0" * 64) if CASE == "wrong_hash" else SHA
lock = root / "requirements.txt"
lock.write_text(f"./{FILENAME} --hash=sha256:{pinned}\n", encoding="ascii")
# -B and explicit env keep input and scratch separate from ambient Python/pip configuration.
stage = "pip-outcome"
done = subprocess.run([
    sys.executable, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
    "--no-cache-dir", "--no-input", "install", "--no-index", "--no-deps", "--only-binary=:all:",
    "--require-hashes", "--no-compile", "--target", str(target), "-r", str(lock),
], cwd=root, env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
                  "PIP_CONFIG_FILE": "/dev/null", "TMPDIR": str(temp), "LC_ALL": "C.UTF-8"},
    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=12,
)
require(len(done.stdout) <= 8192)
if CASE in {"good", "dependency_project"}:
    require(done.returncode == 0)
    stage = "installed-evidence"
    sys.path.insert(0, str(target))
    module = importlib.import_module(MODULE)
    distributions = list(importlib.metadata.distributions(path=[str(target)]))
    require(pathlib.Path(module.__file__).resolve() == target / MODULE / "__init__.py")
    require(module.VALUE == VALUE and module.VERSION == VERSION and len(distributions) == 1)
    require(distributions[0].metadata["Name"] == PROJECT and distributions[0].version == VERSION)
    if CASE == "good":
        print("installed")
    else:
        import json
        for mode in ("pass", "regression"):
            observed[mode] = run_project(mode)
            require(observed[mode] == PROJECT_OUTCOMES[mode])
        print(json.dumps(observed, sort_keys=True))
else:
    stage = "refusal-evidence"
    require(done.returncode == 1 and not list(target.iterdir()) and not list(temp.iterdir()))
    require(importlib.util.find_spec(MODULE) is None)
    if CASE == "wrong_hash":
        require(re.search(rb"Expected sha256\s+" + pinned.encode() + rb"\s+Got\s+" + SHA.encode(),
                          done.stdout, re.IGNORECASE) is not None)
        print("hash_refused")
    else:
        require(b"No such file or directory" in done.stdout and FILENAME.encode() in done.stdout)
        print("missing_refused")
"""


def _command(case, wheel):
    if case == _CLOSURE_CASE:
        return dependency_closure.command(wheel, root=_ROOT, kernel=_KERNEL_CHECK)
    if case not in _CASES and case != _PROJECT_CASE:
        raise ValueError("unknown dependency fixture case")
    values = dict(ROOT=_ROOT, MODULE=MODULE, PROJECT=PROJECT, VERSION=VERSION, VALUE=VALUE,
                  FILENAME=NAME, WHEEL=b64encode(wheel).decode("ascii"), SHA=EXPECTED_SHA256, CASE=case)
    if case == _PROJECT_CASE:
        values.update(SOURCES=dependency_project.fixed_sources(), PROJECT_OUTCOMES=_PROJECT_OUTCOMES)
    return ["-I", "-B", "-u", "-c", "".join(f"{key} = {value!r}\n" for key, value in values.items()) + _SCRIPT]


def _create(base, name, image, args, *, purpose="offline-wheel-fixture"):
    if (purpose not in _PURPOSES or not re.fullmatch(_PURPOSES[purpose] + "[0-9a-f]{32}", name)
            or not _IMAGE.fullmatch(image)):
        raise ValueError("use only a generated fixture name and digest-pinned Python image")
    env = [piece for k, v in _ENV.items() for piece in ("--env", f"{k}={v}")]
    return [*base, "create", "--name", name, "--pull=never", "--label", f"org.xenteck.purpose={purpose}",
            "--network=none", "--ipc=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=32", "--memory=128m", "--memory-swap=128m", "--cpus=0.5", "--user=65534:65534",
            "--log-driver=none", "--no-healthcheck", "--ulimit", "cpu=9:10", "--ulimit", "nofile=128:128",
            "--ulimit", "core=0:0", "--workdir=/", f"--entrypoint={_ENTRY}", "--tmpfs", f"{_ROOT}:{_TMPFS}",
            *env, image, *args]


def _verify(doc, identity, name, image_id, args, *, purpose="offline-wheel-fixture", completed=False):
    try:
        host, cfg, state = (doc[k] for k in ("HostConfig", "Config", "State"))
        config_env = dict(item.split("=", 1) for item in cfg["Env"])
        admitted = _ENV.keys() | {"GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256", "PYTHON_PIP_VERSION",
                                 "PYTHON_SETUPTOOLS_VERSION", "PYTHON_GET_PIP_URL", "PYTHON_GET_PIP_SHA256"}
        mounts = doc["Mounts"] or []
        limits = {(v["Name"], v["Soft"], v["Hard"]) for v in host["Ulimits"]}
        valid = (doc["Id"] == identity and doc["Image"] == image_id and doc["Name"] == "/" + name
                 and state["Status"] == ("exited" if completed else "created")
                 and (not completed or state.get("ExitCode") == 0)
                 and cfg["User"] == "65534:65534" and cfg["WorkingDir"] == "/"
                 and cfg["Entrypoint"] == [_ENTRY] and cfg["Cmd"] == args and not cfg.get("OpenStdin")
                 and cfg["Labels"].get("org.xenteck.purpose") == purpose
                 and config_env.keys() <= admitted and len(config_env) == len(cfg["Env"])
                 and all(config_env.get(k) == v for k, v in _ENV.items())
                 and not any(cfg.get(k) for k in ("Volumes", "ExposedPorts", "Tty"))
                 and host["NetworkMode"] == "none" and host["IpcMode"] == "none" and host["ReadonlyRootfs"] is True
                 and host["Privileged"] is False and host["CapDrop"] == ["ALL"]
                 and host["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
                 and host["PidsLimit"] == 32 and host["NanoCpus"] == 500_000_000
                 and host["Memory"] == host["MemorySwap"] == _MEMORY and host["PidMode"] in ("", "private")
                 and host["LogConfig"]["Type"] == "none" and host["Tmpfs"] == {_ROOT: _TMPFS}
                 and limits == {("cpu", 9, 10), ("nofile", 128, 128), ("core", 0, 0)}
                 and (not mounts or len(mounts) == 1 and mounts[0]["Type"] == "tmpfs"
                      and mounts[0]["Destination"] == _ROOT and not mounts[0].get("Source"))
                 and not any(host.get(k) for k in ("Binds", "Mounts", "Devices", "DeviceRequests",
                                                       "CapAdd", "PortBindings", "Links", "VolumesFrom")))
    except (AttributeError, KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise SandboxUnavailable("created wheel container did not match its exact isolation policy")


async def _docker(base, *args, limit=4096, secs=5):
    async with asyncio.timeout(secs):
        return await ProjectTests.docker([*base, *args], limit)


async def _one(base, endpoint, socket, image, image_id, scenario, wheel):
    name = "xenteck-wheel-" + uuid4().hex
    args = _command(scenario, wheel)
    if socket_identity(socket) != endpoint:
        raise SandboxUnavailable("local Docker endpoint changed")
    verified_id = None

    async def inspect(identity):
        code, output = await _docker(base, "inspect", "--type=container", identity, limit=32768)
        try:
            document = json.loads(output)
            if code or not isinstance(document, list) or len(document) != 1:
                raise ValueError()
        except (UnicodeError, ValueError):
            raise SandboxUnavailable("could not inspect the fixed wheel container") from None
        return document[0]

    try:
        code, output = await _docker([], *_create(base, name, image, args))
        identity = output.decode("ascii", errors="replace").strip()
        if code or not _ID.fullmatch(identity):
            raise SandboxUnavailable("could not create the fixed wheel container")
        _verify(await inspect(identity), identity, name, image_id, args)
        verified_id = identity
        if socket_identity(socket) != endpoint:
            raise SandboxUnavailable("local Docker endpoint changed")
        code, result = await _docker(base, "start", "--attach", identity, secs=34 if scenario == _CLOSURE_CASE else 25)
        if scenario == _CLOSURE_CASE:
            expected = json.dumps(dependency_closure.OUTCOMES, sort_keys=True)
        elif scenario == _PROJECT_CASE:
            expected = json.dumps(_PROJECT_OUTCOMES, sort_keys=True)
        else:
            expected = _CASES[scenario]
        if code or result.strip() != expected.encode("ascii"):
            stages = {b"failure:isolation", b"failure:clean-input", b"failure:pip-outcome",
                      b"failure:installed-evidence", b"failure:refusal-evidence", b"failure:project-missing",
                      b"failure:project-pass", b"failure:project-regression",
                      b"failure:closure-input", b"failure:closure-missing", b"failure:closure-install",
                      b"failure:closure-tests"}
            observed = result.strip()
            stage = f" ({observed.decode('ascii')})" if observed in stages else ""
            raise SandboxUnavailable(f"fixed wheel case did not complete: {scenario}{stage}")
        if scenario == _CLOSURE_CASE:
            if socket_identity(socket) != endpoint:
                raise SandboxUnavailable("local Docker endpoint changed")
            _verify(await inspect(identity), identity, name, image_id, args, completed=True)
        if scenario in {_PROJECT_CASE, _CLOSURE_CASE}:
            return {"tests": {mode: {"exit_code": status, "outcome": outcome}
                              for mode, (status, outcome) in json.loads(result).items()},
                    "container_removed": True}
        return {"outcome": expected, "container_removed": True}
    finally:
        if socket_identity(socket) != endpoint:
            raise SandboxUnavailable("cannot verify cleanup after local Docker endpoint changed")
        if scenario != _CLOSURE_CASE or verified_id is not None:
            await _docker(base, "rm", "-f", verified_id if scenario == _CLOSURE_CASE else name)
        filters = [f"name=^/{name}$"]
        if scenario == _CLOSURE_CASE and verified_id is not None:
            filters.append(f"id={verified_id}")
        for query in filters:
            code, remaining = await _docker(base, "ps", "-aq", "--filter", query)
            if code or remaining.strip():
                raise SandboxUnavailable("fixed wheel container cleanup could not be verified")


async def qualify(image, executable, *, socket=_SOCKET, project_test=False, project_closure=False):
    if project_test and project_closure:
        raise ValueError("select only one fixed dependency project fixture")
    wheel = checked_wheel()  # Refuse drift before even looking at Docker.
    if not _IMAGE.fullmatch(image) or not Path(executable).is_absolute() or socket != _SOCKET:
        raise ValueError("use the local Docker socket and a preloaded digest-pinned Python image")
    evidence = dependency_project.preflight(wheel) if project_test else None
    if project_closure:
        wheel = dependency_closure.configured(wheel)
        evidence = dependency_closure.preflight(wheel)
    endpoint = socket_identity(socket)
    with tempfile.TemporaryDirectory(prefix="xt-offline-pip-config-") as empty:
        base = [executable, "--config", empty, "--host=unix://" + socket]
        code, result = await _docker(base, "image", "inspect", "--format={{.Id}}", image)
        image_id = result.decode("ascii", errors="replace").strip()
        if code or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise SandboxUnavailable("selected Python image is not preloaded locally")
        if project_closure:
            return {"status": "offline_transitive_dependency_project_fixture", "verified_fixture": evidence,
                    **await _one(base, endpoint, socket, image, image_id, _CLOSURE_CASE, wheel),
                    "project_install_enabled": False}
        if project_test:
            return {"status": "offline_dependency_project_fixture", "verified_fixture": evidence,
                    **await _one(base, endpoint, socket, image, image_id, _PROJECT_CASE, wheel),
                    "project_install_enabled": False}
        cases = {}
        for scenario in _CASES:
            cases[scenario] = await _one(base, endpoint, socket, image, image_id, scenario, wheel)
    return {"status": "offline_python_wheel_fixture", "wheel_sha256": EXPECTED_SHA256, "cases": cases,
            "project_install_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck dependency-rehearsal", description=__doc__)
    parser.add_argument("--image", required=True, help="Locally preloaded digest-pinned Python image")
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--fixture-project-test", action="store_true",
                       help="Run the fixed dependency-bound test and both controls")
    cases.add_argument("--fixture-project-closure", action="store_true",
                       help="Run the fixed two-wheel transitive closure with failure controls")
    args = parser.parse_args(argv)
    docker = shutil.which("docker")
    if not docker:
        parser.exit(2, "Local Docker is required. There is no host install fallback.\n")
    try:
        report = asyncio.run(qualify(args.image, docker, project_test=args.fixture_project_test,
                                     project_closure=args.fixture_project_closure))
    except SandboxUnavailable as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, ValueError, TimeoutError):
        parser.exit(2, "Offline wheel qualification failed. Check the local fixture backend and image.\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
