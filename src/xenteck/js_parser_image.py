"""Private local enrollment for a prepared JS/TS syntax parser image."""
import json
import os
from pathlib import Path
import re
import subprocess

from .execution_receipt import _private_dir, _read, socket_identity
from .private_artifact import publish

SOCKET = "/var/run/docker.sock"
BASE = "sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530"
ENTRYPOINT = ["/usr/local/bin/node", "--permission", "--allow-fs-read=/opt/parser",
              "--max-old-space-size=96", "/opt/parser/analyze.cjs"]
INPUT_SHA256 = {
    "Dockerfile": "834ffd6ebff9061ea2d75de91a25641c8b85017ef61f12caa52b518b854bc064",
    "analyze.cjs": "cfdf4aefcbc45073d7cccf2e1611d688ef2b7dccb69de7389bfaa81fee06a5a2",
    "prepare.sh": "cf551d1afa5f9bc5db677c53c22ca112823f782036f108bb4de1ae1698cc5fac",
}
_ID = re.compile(r"sha256:[0-9a-f]{64}")


def local_docker(*args, timeout=15, config=None, input=None):
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
    if config is not None:
        env["DOCKER_CONFIG"] = str(config)
    try:
        return subprocess.run(["docker", "--host=unix://" + SOCKET, *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env=env, input=input).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("local Docker operation unavailable for the syntax parser") from exc


def verify_metadata(image_id, observed):
    if not isinstance(image_id, str) or not _ID.fullmatch(image_id):
        raise ValueError("expected an immutable local parser image ID")
    if not isinstance(observed, dict) or observed.get("Id") != image_id or observed.get("Os") != "linux":
        raise ValueError("parser image identity or OS does not match")
    config = observed.get("Config")
    if not isinstance(config, dict):
        raise ValueError("parser image has no configuration")
    if (config.get("Entrypoint") != ENTRYPOINT or config.get("Cmd") not in (None, [])
            or config.get("User") != "65534:65534" or config.get("WorkingDir") != "/opt/parser"
            or config.get("Volumes") or config.get("Healthcheck") or config.get("OnBuild")):
        raise ValueError("parser image has an unexpected entrypoint or execution configuration")
    env = config.get("Env")
    if not isinstance(env, list) or not all(isinstance(v, str) and "=" in v for v in env):
        raise ValueError("invalid parser image environment")
    pairs = dict(v.split("=", 1) for v in env)
    expected_env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                    "NODE_VERSION": "24.22.3", "YARN_VERSION": "1.22.22", "XENTECK_PARSE_ISOLATION": "1"}
    if len(pairs) != len(env) or pairs != expected_env:
        raise ValueError("unexpected parser image environment")


def inspect_local(image_id):
    if not isinstance(image_id, str) or not _ID.fullmatch(image_id):
        raise ValueError("expected an immutable local parser image ID")
    result = json.loads(local_docker("image", "inspect", image_id))
    if not isinstance(result, list) or len(result) != 1:
        raise ValueError("expected one local parser image")
    verify_metadata(image_id, result[0])


def enrollment_path(path):
    target = Path(path)
    if not target.is_absolute() or target.resolve() != target or not re.fullmatch(r"[A-Za-z0-9._-]+\.json", target.name):
        raise ValueError("use an absolute, real private parser enrollment path ending in .json")
    _private_dir(target.parent)
    return target


def _record(image_id, endpoint):
    return {"version": 1, "purpose": "js_ts_syntax_only", "image_id": image_id, "socket_sha256": endpoint,
            "base_digest": BASE, "input_sha256": INPUT_SHA256, "compiler": "typescript@5.9.3"}


def write_enrollment(path, image_id, expected_socket):
    """Used by the trusted local build path, never by models or REST."""
    target = enrollment_path(path)
    inspect_local(image_id)
    if socket_identity(SOCKET) != expected_socket:
        raise ValueError("local Docker endpoint changed during preparation")
    data = (json.dumps(_record(image_id, expected_socket), sort_keys=True) + "\n").encode()
    publish(target, data)
    fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_enrollment(path):
    """Verify private immutable identity before allowing a later isolated operation."""
    target = enrollment_path(path)
    data = _read(target.parent, target.name)
    image_id = data.get("image_id")
    endpoint = socket_identity(SOCKET)
    if type(data.get("version")) is not int or data != _record(image_id, endpoint):
        raise ValueError("parser enrollment is stale or does not match this Docker endpoint")
    inspect_local(image_id)
    if socket_identity(SOCKET) != endpoint:
        raise ValueError("local Docker endpoint changed during verification")
    return {"image_id": image_id, "socket_sha256": endpoint}
