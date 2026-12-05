"""Read status metadata for an explicitly named disposable XenTeck Compose project."""
import argparse
import asyncio
import json
from pathlib import Path
import re

from .execution_receipt import socket_identity
from .project_tests import ProjectTests
from .sandbox import SandboxUnavailable

_PROJECT = re.compile(r"xenteck-(?:smoke|fixture)-[a-z0-9][a-z0-9-]{0,47}")
_ID = re.compile(rb"[a-f0-9]{64}")
_SERVICES = ("runtime", "console-gateway")
_LABEL = "org.xenteck.deployment"
_DEPLOYMENT = "local-compose"
_LIST_LIMIT = 1024
_INSPECT_LIMIT = 512
_INSPECT = (
    '{{.Id}} {{json (index .Config.Labels "com.docker.compose.project")}} '
    '{{json (index .Config.Labels "com.docker.compose.service")}} '
    '{{json (index .Config.Labels "org.xenteck.deployment")}} '
    # Docker's raw template fallback uses missingkey=error. Index the
    # optional key explicitly so a gateway without a health probe still renders.
    '{{.State.Status}} {{with (index .State "Health")}}{{.Status}}{{else}}no_probe{{end}}'
)
_CONTAINER_STATES = {"created", "restarting", "running", "removing", "paused", "exited", "dead"}
_HEALTH_STATES = {"no_probe", "starting", "healthy", "unhealthy"}


class _SocketChanged(OSError):
    pass


def _configuration(project, docker, socket):
    if not isinstance(project, str) or not _PROJECT.fullmatch(project):
        raise ValueError("choose an exact xenteck-smoke-* or xenteck-fixture-* project")
    if any(not isinstance(value, str) or not Path(value).is_absolute()
           or any(ord(ch) < 32 or ord(ch) == 127 for ch in value) for value in (docker, socket)):
        raise ValueError("configure an absolute trusted Docker executable and local socket")


def _projected_state(raw, project, service, identity):
    status = raw.decode("ascii").split()
    expected = [identity.decode("ascii"), json.dumps(project), json.dumps(service), json.dumps(_DEPLOYMENT)]
    if (len(status) != 6 or status[:4] != expected or status[4] not in _CONTAINER_STATES
            or status[5] not in _HEALTH_STATES):
        raise ValueError("unexpected container identity or state")
    process, health = status[4:]
    return process if process != "running" else ("running_no_probe" if health == "no_probe" else health)


async def observe(project, docker, socket):
    _configuration(project, docker, socket)
    base = [docker, "--host=unix://" + socket]
    rows = {service: "unknown" for service in _SERVICES}

    try:
        endpoint = socket_identity(socket)
    except OSError:
        return {"source": "local_compose_metadata", "project": project, "ready": False,
                "services": rows, "backend": "unavailable"}

    def same_endpoint():
        try:
            current = socket_identity(socket)
        except OSError:
            raise _SocketChanged from None
        if current != endpoint:
            raise _SocketChanged

    async def request(arguments, limit):
        same_endpoint()
        code, raw = await ProjectTests.docker(base + arguments, limit)
        same_endpoint()
        if code:
            raise ValueError("Compose state query failed")
        return raw

    async def ids(service):
        raw = await request(["ps", "--all", "--no-trunc", "--format={{.ID}}",
                             "--filter", f"label=com.docker.compose.project={project}",
                             "--filter", f"label=com.docker.compose.service={service}",
                             "--filter", f"label={_LABEL}={_DEPLOYMENT}"], _LIST_LIMIT)
        lines = raw.splitlines()
        if any(not _ID.fullmatch(line) for line in lines) or len(set(lines)) != len(lines):
            raise ValueError("invalid container records")
        return sorted(lines)

    try:
        async with asyncio.timeout(8):
            for service in _SERVICES:
                try:
                    current = await ids(service)
                    if len(current) == 1:
                        raw = await request(["inspect", "--type=container", "--format=" + _INSPECT,
                                             current[0].decode("ascii")], _INSPECT_LIMIT)
                        state = _projected_state(raw, project, service, current[0])
                    else:
                        state = "duplicate" if current else "missing"
                    if current == await ids(service):
                        rows[service] = state
                except _SocketChanged:
                    raise
                except (OSError, SandboxUnavailable, ValueError):
                    # An error cannot establish either presence or absence.
                    pass
    except (_SocketChanged, TimeoutError):
        rows = {service: "unknown" for service in _SERVICES}
        backend = "changed_or_timed_out"
    else:
        backend = "observed" if "unknown" not in rows.values() else "incomplete"
    return {"source": "local_compose_metadata", "project": project,
            "ready": rows["runtime"] == "healthy" and rows["console-gateway"] in {"healthy", "running_no_probe"},
            "services": rows, "backend": backend}


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck compose-status", description=__doc__)
    cli.add_argument("--project", required=True)
    cli.add_argument("--docker", required=True, help="Absolute trusted local Docker executable")
    cli.add_argument("--socket", required=True, help="Absolute local Docker Unix socket")
    args = cli.parse_args(argv)
    try:
        result = asyncio.run(observe(args.project, args.docker, args.socket))
    except ValueError as exc:
        cli.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
