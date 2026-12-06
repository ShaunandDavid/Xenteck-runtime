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


class _Queries:
    def __init__(self, project, docker, socket):
        self.project, self.socket = project, socket
        self.base = [docker, "--host=unix://" + socket]
        self.endpoint = socket_identity(socket)

    def same_endpoint(self):
        try:
            current = socket_identity(self.socket)
        except OSError:
            raise _SocketChanged from None
        if current != self.endpoint:
            raise _SocketChanged

    async def request(self, arguments, limit):
        self.same_endpoint()
        code, raw = await ProjectTests.docker(self.base + arguments, limit)
        self.same_endpoint()
        if code:
            raise ValueError("Compose state query failed")
        return raw

    async def ids(self, service):
        raw = await self.request(["ps", "--all", "--no-trunc", "--format={{.ID}}",
                                  "--filter", f"label=com.docker.compose.project={self.project}",
                                  "--filter", f"label=com.docker.compose.service={service}",
                                  "--filter", f"label={_LABEL}={_DEPLOYMENT}"], _LIST_LIMIT)
        lines = raw.splitlines()
        if any(not _ID.fullmatch(line) for line in lines) or len(set(lines)) != len(lines):
            raise ValueError("invalid container records")
        return sorted(lines)

    async def inspect(self, identity, projection=_INSPECT, limit=_INSPECT_LIMIT):
        return await self.request(["inspect", "--type=container", "--format=" + projection,
                                   identity.decode("ascii")], limit)


async def observe(project, docker, socket):
    _configuration(project, docker, socket)
    rows = {service: "unknown" for service in _SERVICES}
    try:
        queries = _Queries(project, docker, socket)
    except OSError:
        return {"source": "local_compose_metadata", "project": project, "ready": False,
                "services": rows, "backend": "unavailable"}

    try:
        async with asyncio.timeout(8):
            for service in _SERVICES:
                try:
                    current = await queries.ids(service)
                    if len(current) == 1:
                        raw = await queries.inspect(current[0])
                        state = _projected_state(raw, project, service, current[0])
                    else:
                        state = "duplicate" if current else "missing"
                    if current == await queries.ids(service):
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


# Keep HTTP verification opt-in and separate from the legacy metadata contract.
_INSTANCE = _INSPECT + ' {{.State.StartedAt}} {{.RestartCount}}'
_GATEWAY_INSTANCE = _INSTANCE + ' {{json (index .NetworkSettings.Ports "8080/tcp")}}'
_INSTANCE_LIMIT = 768
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z", re.ASCII)
_COUNT = re.compile(r"(?:0|[1-9][0-9]{0,9})", re.ASCII)
_HEADER_NAME = re.compile(rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+")


class _Foreign(ValueError):
    pass


def _instance(raw, project, service, identity, port):
    gateway = service == "console-gateway"
    parts = raw.decode("ascii").strip().split(maxsplit=8)
    if len(parts) != (9 if gateway else 8):
        raise ValueError("invalid Compose instance projection")
    exact = [identity.decode("ascii"), json.dumps(project), json.dumps(service), json.dumps(_DEPLOYMENT)]
    if parts[:4] != exact:
        raise _Foreign
    state = _projected_state(" ".join(parts[:6]).encode("ascii"), project, service, identity)
    if not _STAMP.fullmatch(parts[6]) or not _COUNT.fullmatch(parts[7]):
        raise ValueError("invalid Compose lifetime")
    mapped = gateway and json.loads(parts[8]) == [{"HostIp": "127.0.0.1", "HostPort": str(port)}]
    # Internal identities are for drift detection only and never enter the result.
    return state, (identity, *parts[6:8]), mapped


async def _snapshot(queries, port):
    listed = {service: await queries.ids(service) for service in _SERVICES}
    rows, identities = {}, {}
    mapped = False
    for service, ids in listed.items():
        if len(ids) != 1:
            rows[service] = "duplicate" if ids else "missing"
            continue
        gateway = service == "console-gateway"
        try:
            raw = await queries.inspect(ids[0], _GATEWAY_INSTANCE if gateway else _INSTANCE, _INSTANCE_LIMIT)
            rows[service], identities[service], binding = _instance(raw, queries.project, service, ids[0], port)
            if gateway:
                mapped = binding
        except _Foreign:
            rows[service] = "foreign"
        except (ValueError, SandboxUnavailable):
            rows[service] = "unknown"
    # Re-list both after all inspections; a single verified gateway must never
    # stand in for a changed or incomplete pair.
    for service in _SERVICES:
        if listed[service] != await queries.ids(service):
            raise _SocketChanged
    return rows, identities, mapped


async def _gateway_response(port):
    writer = None
    try:
        async with asyncio.timeout(2):
            reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=2048)
            writer.write((f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                          "Connection: close\r\n\r\n").encode("ascii"))
            await writer.drain()
            raw = await reader.readuntil(b"\r\n\r\n")
        first, *lines = raw[:-4].split(b"\r\n")
        if not re.fullmatch(rb"HTTP/1\.[01] 401(?: [ -~]{0,120})?", first):
            return "unexpected_response"
        selected = {b"www-authenticate": [], b"cache-control": []}
        for line in lines:
            name, sep, value = line.partition(b":")
            if not sep or not _HEADER_NAME.fullmatch(name) or any(ch < 32 and ch != 9 or ch >= 127 for ch in value):
                return "unexpected_response"
            if name.lower() in selected:
                selected[name.lower()].append(value.strip(b" \t"))
        if (selected[b"www-authenticate"] == [b"Bearer"] and selected[b"cache-control"] == [b"no-store"]):
            return "auth_boundary_observed"
        return "unexpected_response"
    except asyncio.LimitOverrunError:
        return "unexpected_response"
    except (OSError, asyncio.IncompleteReadError, TimeoutError):
        return "unreachable"
    finally:
        if writer is not None:
            writer.close()


async def observe_gateway(project, docker, socket, port):
    _configuration(project, docker, socket)
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("choose an explicit high loopback port from 1024 to 65535")
    rows = dict.fromkeys(_SERVICES, "unknown")
    result = {"source": "local_compose_gateway", "project": project, "ready": False,
              "services": rows, "binding": "not_checked", "reachability": "not_checked", "backend": "incomplete"}
    try:
        queries = _Queries(project, docker, socket)
    except OSError:
        return result | {"backend": "unavailable"}
    stage = "metadata"
    try:
        async with asyncio.timeout(10):
            before = await _snapshot(queries, port)
            services, _, mapped = before
            result.update(services=services, backend="observed" if "unknown" not in services.values() else "incomplete")
            if services["runtime"] != "healthy" or services["console-gateway"] not in {"healthy", "running_no_probe"}:
                return result
            if not mapped:
                return result | {"binding": "mismatch"}
            queries.same_endpoint()
            stage = "probe"
            outcome = await _gateway_response(port)
            if await _snapshot(queries, port) != before:
                raise _SocketChanged
            return result | {"binding": "matched", "reachability": outcome, "ready": outcome == "auth_boundary_observed"}
    except (_SocketChanged, TimeoutError):
        return result | {"services": rows, "binding": "not_checked", "backend": "changed_or_timed_out"}
    except (OSError, ValueError, SandboxUnavailable):
        if stage == "probe":
            return result | {"services": rows, "backend": "changed_or_incomplete"}
        return result


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck compose-status", description=__doc__)
    cli.add_argument("--project", required=True)
    cli.add_argument("--docker", required=True, help="Absolute trusted local Docker executable")
    cli.add_argument("--socket", required=True, help="Absolute local Docker Unix socket")
    cli.add_argument("--probe-port", type=int, help="Observe the exact published loopback gateway without credentials")
    args = cli.parse_args(argv)
    try:
        if args.probe_port is None:
            result = asyncio.run(observe(args.project, args.docker, args.socket))
        else:
            result = asyncio.run(observe_gateway(args.project, args.docker, args.socket, args.probe_port))
    except ValueError as exc:
        cli.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
