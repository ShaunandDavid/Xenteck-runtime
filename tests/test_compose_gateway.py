"""Reachability uses fixed Docker metadata and one independent loopback request."""
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import compose_status as status

_PROJECT = "xenteck-fixture-gateway"
_DOCKER = "/fixture/docker"
_SOCKET = "/fixture/docker.sock"
_RUNTIME, _GATEWAY, _OTHER = "a" * 64, "b" * 64, "c" * 64
_READY = b"HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Bearer\r\ncache-control: no-store\r\n\r\nPRIVATE"
_TIMESTAMP = "2026-12-01T00:00:00.123456789Z"


class ComposeGateway(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.calls = []
        self.response = _READY
        self.on_request = lambda: None
        self.current = {"runtime": [_RUNTIME], "console-gateway": [_GATEWAY]}
        self.runtime_health = "healthy"
        self.gateway_state = "running"
        self.gateway_stamp = _TIMESTAMP
        self.restart_count = 0
        self.project = _PROJECT
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.binding = [{"HostIp": "127.0.0.1", "HostPort": str(self.port)}]

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def serve(self, reader, writer):
        try:
            self.requests.append(await reader.readuntil(b"\r\n\r\n"))
            self.on_request()
            writer.write(self.response)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def query(self, argv, limit):
        self.calls.append(argv)
        self.assertEqual(argv[:2], [_DOCKER, "--host=unix://" + _SOCKET])
        if argv[2] == "ps":
            self.assertEqual(limit, status._LIST_LIMIT)
            name = argv[-3].split("=")[-1]
            self.assertEqual(argv[-5:], [
                "label=com.docker.compose.project="+_PROJECT, "--filter",
                "label=com.docker.compose.service="+name, "--filter", "label=org.xenteck.deployment=local-compose",
            ])
            return 0, "".join(identity + "\n" for identity in self.current[name]).encode()
        self.assertEqual(argv[2:4], ["inspect", "--type=container"])
        self.assertEqual(limit, status._INSTANCE_LIMIT)
        cid = argv[-1]
        gateway = cid in self.current["console-gateway"]
        expected = status._GATEWAY_INSTANCE if gateway else status._INSTANCE
        self.assertEqual(argv[4], "--format=" + expected)
        self.assertFalse(any(value in expected for value in ("Env", ".Log", "Mounts")))
        state = (self.gateway_state, "no_probe") if gateway else ("running", self.runtime_health)
        row = [
            cid, json.dumps(self.project), json.dumps("console-gateway" if gateway else "runtime"),
            '"local-compose"', *state, self.gateway_stamp if gateway else _TIMESTAMP,
            str(self.restart_count if gateway else 0),
        ]
        if gateway:
            row.append(json.dumps(self.binding))
        return 0, (" ".join(row) + "\n").encode()

    async def observe(self, port=None):
        with (patch.object(status.ProjectTests, "docker", side_effect=self.query),
              patch.object(status, "socket_identity", return_value="pinned")):
            return await status.observe_gateway(_PROJECT, _DOCKER, _SOCKET, self.port if port is None else port)

    async def test_one_real_anonymous_get_between_two_matching_snapshots(self):
        result = await self.observe()
        self.assertEqual(result, {"source":"local_compose_gateway", "project":_PROJECT,
                                 "ready":True, "services":{"runtime":"healthy","console-gateway":"running_no_probe"},
                                 "binding":"matched", "reachability":"auth_boundary_observed", "backend":"observed"})
        self.assertEqual(self.requests, [
            f"GET /health HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n".encode()
        ])
        self.assertEqual([command[2] for command in self.calls], ["ps","ps","inspect","inspect","ps","ps"]*2)
        self.assertNotIn(_GATEWAY, json.dumps(result))
        self.assertNotIn("PRIVATE", json.dumps(result))
        print("Real loopback gateway observer sent only one anonymous health request between matching Docker snapshots")

    async def test_missing_foreign_duplicate_unhealthy_and_nonexact_bindings_send_nothing(self):
        for candidates, want in (([], "missing"), ([_GATEWAY,_OTHER], "duplicate")):
            self.current["console-gateway"] = candidates
            result = await self.observe()
            self.assertEqual(result["services"]["console-gateway"], want)
            self.assertFalse(result["ready"])
        self.current["console-gateway"] = [_GATEWAY]
        self.project = "xenteck-fixture-foreign"
        self.assertEqual((await self.observe())["services"]["runtime"], "foreign")
        self.project = _PROJECT
        self.runtime_health = "unhealthy"
        self.assertEqual((await self.observe())["services"]["runtime"], "unhealthy")
        self.runtime_health = "healthy"
        self.gateway_state = "exited"
        self.assertEqual((await self.observe())["services"]["console-gateway"], "exited")
        self.gateway_state = "running"
        for binding in (None, [], [{"HostIp":"0.0.0.0","HostPort":str(self.port)}],
                        [{"HostIp":"127.0.0.1","HostPort":str(self.port)}]*2,
                        [{"HostIp":"127.0.0.1","HostPort":"8765"}]):
            self.binding = binding
            result = await self.observe()
            self.assertEqual(result["binding"], "mismatch")
            self.assertEqual(result["reachability"], "not_checked")
            self.assertFalse(result["ready"])
        self.assertEqual(self.requests, [])

    async def test_replacement_restart_and_binding_drift_discard_success_after_one_request(self):
        def replace():
            self.current["console-gateway"] = [_OTHER]
        def restart():
            self.gateway_stamp = "2026-12-01T01:00:00Z"
            self.restart_count += 1
        def rebound():
            self.binding = None
        for change in (replace, restart, rebound):
            self.current["console-gateway"] = [_GATEWAY]
            self.gateway_stamp, self.restart_count = _TIMESTAMP, 0
            self.binding = [{"HostIp":"127.0.0.1","HostPort":str(self.port)}]
            self.on_request = change
            result = await self.observe()
            self.assertEqual(result["backend"], "changed_or_timed_out")
            self.assertEqual(result["reachability"], "not_checked")
            self.assertFalse(result["ready"])
        self.assertEqual(len(self.requests), 3)

    async def test_wrong_http_response_and_unreachable_are_not_ready(self):
        for response in (
            b"HTTP/1.1 302 Found\r\nLocation: /never\r\n\r\n",
            b"HTTP/1.1 200 OK\r\n\r\n",
            b"HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic\r\ncache-control: no-store\r\n\r\n",
            _READY.replace(b"cache-control:", b"www-authenticate: Bearer\r\ncache-control:"),
            b"HTTP/1.1 401 Unauthorized\r\nHeader: " + b"x"*2048 + b"\r\n\r\n",
        ):
            self.response = response
            result = await self.observe()
            self.assertEqual(result["reachability"], "unexpected_response")
            self.assertEqual(result["binding"], "matched")
            self.assertFalse(result["ready"])
        self.assertEqual(len(self.requests), 5)
        self.server.close()
        await self.server.wait_closed()
        result = await self.observe()
        self.assertEqual(result["reachability"],"unreachable")
        self.assertEqual(result["services"]["runtime"],"healthy")
        self.assertFalse(result["ready"])

    async def test_replaced_socket_after_probe_invalidates_all_observations(self):
        endpoint = ["before"]
        self.on_request = lambda: endpoint.__setitem__(0, "different")
        with (patch.object(status.ProjectTests, "docker", side_effect=self.query),
              patch.object(status, "socket_identity", side_effect=lambda _: endpoint[0])):
            result = await status.observe_gateway(_PROJECT, _DOCKER, _SOCKET, self.port)
        self.assertFalse(result["ready"])
        self.assertEqual(result["reachability"],"not_checked")
        self.assertEqual(set(result["services"].values()), {"unknown"})
        self.assertEqual(len(self.requests),1)
        self.assertEqual(len(self.calls),6)

    async def test_invalid_port_refused_before_backend_or_network(self):
        for port in (9,65536,True,"18876"):
            with patch.object(status, "socket_identity", new_callable=AsyncMock) as endpoint:
                with self.assertRaises(ValueError):
                    await status.observe_gateway(_PROJECT, _DOCKER, _SOCKET, port)
                endpoint.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_cli_reports_unavailable_without_displaying_local_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            socket = str(Path(tmp) / "unavailable.sock")
            run = subprocess.run([sys.executable,"-m","xenteck.cli","compose-status",
                                  "--project",_PROJECT,"--docker",_DOCKER,"--socket",socket,"--probe-port","18876"],
                                 capture_output=True,text=True,timeout=8)
        self.assertEqual(run.returncode,2,run.stderr)
        payload = json.loads(run.stdout)
        self.assertEqual(payload["backend"],"unavailable")
        self.assertEqual(payload["reachability"],"not_checked")
        self.assertNotIn(socket,run.stdout+run.stderr)
