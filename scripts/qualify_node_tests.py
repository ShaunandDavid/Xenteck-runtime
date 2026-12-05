"""Qualify fixed, committed node:test cases on the local networkless Docker backend."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from xenteck.execution_receipt import socket_identity
from xenteck.js_parser_image import BASE, SOCKET, local_docker

_ROOT = Path(__file__).resolve().parent / "node-test"
_INPUTS = {
    "Dockerfile": "17459c60268ae5e4e93106d5ac534fde482058e024bbfd68ba6ec2f685d13f7f",
    "runner.cjs": "fa86a4faa55a2d5c5d177611fbbaf1de2ddd9885935b5212ccc739ff6786c17d",
    "suite.cjs": "58e5659b5a5df694892f3ff6068437984df4e0deb5f473e698bf1ec8752e4f62",
}
_ENTRY = ["/usr/local/bin/node", "--permission", "--allow-fs-read=/opt/xenteck-node",
          "--allow-fs-read=/proc/self/status", "--max-old-space-size=96", "/opt/xenteck-node/runner.cjs"]
_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "NODE_VERSION": "24.22.3", "YARN_VERSION": "1.22.22"}
_EXIT = {"baseline": 0, "regression": 1}
_MEM = 256 * 1024 * 1024
_LIMIT = 8192


def _unchanged(endpoint):
    if socket_identity(SOCKET) != endpoint:
        raise ValueError("local Docker endpoint changed")


def _one(raw):
    doc = json.loads(raw)
    if not isinstance(doc, list) or len(doc) != 1 or not isinstance(doc[0], dict):
        raise ValueError("expected one local Docker record")
    return doc[0]


def _config_matches(c, env):
    raw = c.get("Env")
    expected = {f"{key}={value}" for key, value in env.items()}
    return (isinstance(raw, list) and all(isinstance(v, str) for v in raw)
            and len(raw) == len(expected) and set(raw) == expected
            and c.get("Entrypoint") == _ENTRY and c.get("Cmd") in (None, [])
            and c.get("User") == "65534:65534" and c.get("WorkingDir") == "/opt/xenteck-node"
            and not any(c.get(key) for key in ("Volumes", "Healthcheck", "OnBuild", "ExposedPorts")))


def _verify_container(doc, identity, name, image, scenario):
    try:
        h, c = doc["HostConfig"], doc["Config"]
        good = (doc["Id"] == identity and doc["Name"] == "/" + name and doc["Image"] == image
                and not doc["Mounts"] and h["NetworkMode"] == "none" and h["IpcMode"] == "none"
                and h["ReadonlyRootfs"] is True and h["Privileged"] is False
                and h["CapDrop"] == ["ALL"] and h["SecurityOpt"] in (
                    ["no-new-privileges"], ["no-new-privileges:true"])
                and h["PidsLimit"] == 64 and h["NanoCpus"] == 1_000_000_000
                and h["Memory"] == h["MemorySwap"] == _MEM and h["LogConfig"]["Type"] == "none"
                and not any(h.get(key) for key in (
                    "CapAdd", "Binds", "PortBindings", "Devices", "DeviceRequests", "Tmpfs"))
                and c["OpenStdin"] is False and c["Tty"] is False
                and _config_matches(c, _ENV | {"XENTECK_NODE_TEST_SCENARIO": scenario}))
    except (AttributeError, KeyError, TypeError):
        good = False
    if not good:
        raise ValueError("Node test container does not match the required isolation policy")


def _summarize(scenario, raw, exit_code):
    expected_exit = _EXIT[scenario]
    if type(exit_code) is not int or exit_code != expected_exit or len(raw) > _LIMIT:
        raise ValueError("unexpected Node test process exit or output length")
    lines = raw.decode("utf-8").splitlines()
    rows = [line for line in lines if line.startswith(("ok ", "not ok "))]
    expected = ["ok 1 - isolated worker", "ok 2 - empty order",
                f"{'not ok' if expected_exit else 'ok'} 3 - mixed order"]
    summaries = [line for line in lines if re.match(r"^# (tests|pass|fail|cancelled|skipped|todo)\b", line)]
    if (not lines or lines[0] != "TAP version 13" or rows != expected or lines.count("1..3") != 1
            or summaries != ["# tests 3", f"# pass {3 - expected_exit}", f"# fail {expected_exit}",
                             "# cancelled 0", "# skipped 0", "# todo 0"]
            or (expected_exit and "    fixture subtotal regression" not in lines)):
        raise ValueError("Node test TAP did not show the exact expected outcomes")
    return {"tests": 3, "passed": 3 - expected_exit, "failed": expected_exit, "exit_code": exit_code}


async def _attach(identity):
    proc = await asyncio.create_subprocess_exec(
        "docker", "--host=unix://" + SOCKET, "start", "--attach", identity,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin"}, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=8192)
    try:
        async with asyncio.timeout(12):
            output = bytearray()
            while chunk := await proc.stdout.read(1024):
                output.extend(chunk)
                if len(output) > _LIMIT:
                    raise ValueError("Node test output exceeded its byte limit")
            return bytes(output), await proc.wait()
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                async with asyncio.timeout(2):
                    await proc.communicate()
            except TimeoutError:
                pass


async def _run(image, endpoint, scenario):
    if scenario not in _EXIT:
        raise ValueError("unknown fixed Node test scenario")
    _unchanged(endpoint)
    name = "xenteck-node-test-" + uuid4().hex
    complete = False
    try:
        identity = local_docker(
            "create", "--name", name, "--pull", "never", "--network", "none", "--read-only",
            "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", "64", "--cpus", "1", "--memory", "256m", "--memory-swap", "256m",
            "--ipc", "none", "--ulimit", "core=0:0", "--log-driver", "none",
            "--env", "XENTECK_NODE_TEST_SCENARIO=" + scenario, image, timeout=8,
        ).decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError("unexpected local Node test container identity")
        def inspect():
            return _one(local_docker("container", "inspect", identity, timeout=6))

        before = inspect()
        _verify_container(before, identity, name, image, scenario)
        if before.get("State", {}).get("Status") != "created":
            raise ValueError("Node test container was not fresh")
        _unchanged(endpoint)
        raw, attached = await _attach(identity)
        _unchanged(endpoint)
        after = inspect()
        _verify_container(after, identity, name, image, scenario)
        state = after.get("State", {})
        if (state.get("Status") != "exited" or state.get("OOMKilled") is not False or state.get("Error")
                or attached not in (0, _EXIT[scenario])):
            raise ValueError("Node test container did not reach the expected completed state")
        report = _summarize(scenario, raw, state.get("ExitCode"))
        complete = True
        return report
    finally:
        try:
            _unchanged(endpoint)
            local_docker("rm", "--force", name, timeout=6)
        except (OSError, ValueError):
            if complete:
                raise ValueError("could not confirm removal of the completed Node test container") from None


def qualify():
    endpoint = socket_identity(SOCKET)
    with tempfile.TemporaryDirectory(prefix="xenteck-node-tests-") as temporary:
        root = Path(temporary)
        context = root / "build"
        context.mkdir()
        for name, expected in _INPUTS.items():
            data = (_ROOT / name).read_bytes()
            if sha256(data).hexdigest() != expected:
                raise ValueError("Node test fixture input differs from its reviewed bytes")
            (context / name).write_bytes(data)
        conf = root / "docker"
        conf.mkdir(mode=0o700)
        iid = root / "image-id"
        _unchanged(endpoint)
        local_docker("build", "--network=none", "--iidfile", str(iid), str(context), timeout=180, config=conf)
        image = iid.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise ValueError("expected an immutable Node test image ID")
        doc = _one(local_docker("image", "inspect", image))
        if doc.get("Id") != image or doc.get("Os") != "linux" or not _config_matches(doc.get("Config", {}), _ENV):
            raise ValueError("unexpected Node test image configuration")
        _unchanged(endpoint)
        scenarios = {scenario: asyncio.run(_run(image, endpoint, scenario)) for scenario in _EXIT}
        return {"schema_version": 1, "mode": "networkless_docker_node_test_fixture",
                "base_digest": BASE, "image_id": image, "input_sha256": _INPUTS, "scenarios": scenarios}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        print(json.dumps(qualify(), sort_keys=True))
    except OSError:
        parser.exit(2, "Fixed Node test qualification needs the trusted local Docker backend and fixture.\n")
    except TimeoutError:
        parser.exit(2, "Fixed Node test qualification timed out.\n")
    except ValueError as exc:
        parser.exit(2, f"Fixed Node test qualification did not verify: {exc}\n")


if __name__ == "__main__":
    main()
