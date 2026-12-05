"""The Compose observer reads a fixed metadata projection and has no mutation path."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import compose_status as status
from xenteck.sandbox import SandboxUnavailable

_PROJECT = "xenteck-smoke-fixture"
_DOCKER = "/trusted/bin/docker"
_SOCKET = "/local/docker.sock"
_RUNTIME, _GATEWAY, _OTHER = b"a" * 64, b"b" * 64, b"c" * 64


def projection(cid, service, process, health, *, project=_PROJECT, label="local-compose"):
    return b" ".join((cid, json.dumps(project).encode(), json.dumps(service).encode(),
                      json.dumps(label).encode(), process.encode(), health.encode())) + b"\n"


class ComposeStatus(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = []
        self.listed = {"runtime": [_RUNTIME], "console-gateway": [_GATEWAY]}
        self.projections = {_RUNTIME: projection(_RUNTIME, "runtime", "running", "healthy"),
                            _GATEWAY: projection(_GATEWAY, "console-gateway", "running", "no_probe")}

    async def query(self, arguments, limit):
        self.calls.append((arguments, limit))
        self.assertEqual(arguments[:2], [_DOCKER, "--host=unix://" + _SOCKET])
        if arguments[2] == "ps":
            self.assertEqual(limit, status._LIST_LIMIT)
            service = arguments[-3].split("=")[-1]
            self.assertEqual(arguments[3:], [
                "--all", "--no-trunc", "--format={{.ID}}",
                "--filter", f"label=com.docker.compose.project={_PROJECT}",
                "--filter", f"label=com.docker.compose.service={service}",
                "--filter", "label=org.xenteck.deployment=local-compose",
            ])
            return 0, b"".join(identity + b"\n" for identity in self.listed[service])
        self.assertEqual(arguments[2:5], ["inspect", "--type=container", "--format=" + status._INSPECT])
        self.assertEqual(limit, status._INSPECT_LIMIT)
        self.assertEqual(len(arguments), 6)
        self.assertFalse(any(term in status._INSPECT for term in ("Config.Env", "Health.Log", "Mounts")))
        return 0, self.projections[arguments[-1].encode()]

    async def observe(self):
        with (patch.object(status.ProjectTests, "docker", side_effect=self.query),
              patch.object(status, "socket_identity", return_value="pinned")):
            return await status.observe(_PROJECT, _DOCKER, _SOCKET)

    async def test_exact_healthy_runtime_and_running_gateway_without_probe(self):
        result = await self.observe()
        self.assertEqual(result, {"source": "local_compose_metadata", "project": _PROJECT, "ready": True,
                                  "services": {"runtime": "healthy", "console-gateway": "running_no_probe"},
                                  "backend": "observed"})
        self.assertEqual([command[2] for command, _ in self.calls], ["ps", "inspect", "ps"] * 2)
        self.assertNotIn(_RUNTIME.decode(), json.dumps(result))

    async def test_missing_duplicate_runtime_starting_and_unhealthy_states(self):
        self.listed["runtime"] = []
        self.listed["console-gateway"] = [_GATEWAY, _OTHER]
        result = await self.observe()
        self.assertEqual(result["services"], {"runtime": "missing", "console-gateway": "duplicate"})
        self.assertFalse(result["ready"])
        self.assertTrue(all(command[2] == "ps" for command, _ in self.calls))
        self.listed = {"runtime": [_RUNTIME], "console-gateway": [_GATEWAY]}
        for process, health, expected in (("running", "starting", "starting"),
                                          ("running", "unhealthy", "unhealthy"),
                                          ("exited", "healthy", "exited"),
                                          ("running", "no_probe", "running_no_probe")):
            self.projections[_RUNTIME] = projection(_RUNTIME, "runtime", process, health)
            result = await self.observe()
            self.assertEqual(result["services"]["runtime"], expected)
            self.assertFalse(result["ready"])

    async def test_crossed_identity_malformed_or_changed_list_never_reports_healthy(self):
        for crossed in (projection(_OTHER, "runtime", "running", "healthy"),
                        projection(_RUNTIME, "console-gateway", "running", "healthy"),
                        projection(_RUNTIME, "runtime", "running", "healthy", project="xenteck-smoke-other"),
                        projection(_RUNTIME, "runtime", "running", "healthy", label="other"),
                        b"unstructured backend output containing PRIVATE data"):
            with self.subTest(crossed=crossed):
                self.projections[_RUNTIME] = crossed
                result = await self.observe()
                self.assertEqual(result["services"]["runtime"], "unknown")
                self.assertNotIn("PRIVATE", json.dumps(result))
                self.assertFalse(result["ready"])

        self.projections[_RUNTIME] = projection(_RUNTIME, "runtime", "running", "healthy")

        async def shifted(arguments, limit):
            answer = await self.query(arguments, limit)
            if arguments[2] == "inspect" and arguments[-1] == _RUNTIME.decode():
                self.listed["runtime"] = [_OTHER]
            return answer

        with (patch.object(status.ProjectTests, "docker", side_effect=shifted),
              patch.object(status, "socket_identity", return_value="pinned")):
            result = await status.observe(_PROJECT, _DOCKER, _SOCKET)
        self.assertEqual(result["services"], {"runtime": "unknown", "console-gateway": "running_no_probe"})
        self.assertFalse(result["ready"])

    async def test_unavailable_or_changed_socket_and_failed_backend_are_not_absence(self):
        with (patch.object(status.ProjectTests, "docker", new_callable=AsyncMock) as query,
              patch.object(status, "socket_identity", side_effect=OSError("PRIVATE"))):
            result = await status.observe(_PROJECT, _DOCKER, _SOCKET)
            query.assert_not_awaited()
        self.assertEqual(result["backend"], "unavailable")
        self.assertNotIn("PRIVATE", json.dumps(result))
        with (patch.object(status.ProjectTests, "docker", return_value=(0, _RUNTIME + b"\n")) as query,
              patch.object(status, "socket_identity", side_effect=["before", "before", "changed"])):
            result = await status.observe(_PROJECT, _DOCKER, _SOCKET)
            query.assert_awaited_once()
        self.assertEqual(result["backend"], "changed_or_timed_out")
        self.assertEqual(set(result["services"].values()), {"unknown"})

        for error in (SandboxUnavailable("PRIVATE"), FileNotFoundError("PRIVATE")):
            with (patch.object(status.ProjectTests, "docker", side_effect=error),
                  patch.object(status, "socket_identity", return_value="pinned")):
                result = await status.observe(_PROJECT, _DOCKER, _SOCKET)
            self.assertEqual(result["backend"], "incomplete")
            self.assertEqual(set(result["services"].values()), {"unknown"})
            self.assertNotIn("PRIVATE", json.dumps(result))

    def test_cli_rejects_unscoped_projects_remote_sockets_and_masks_local_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp) / "not-a-socket")
            command = [sys.executable, "-m", "xenteck.cli", "compose-status", "--docker", _DOCKER]
            for project, socket, message in (("unrelated", missing, "choose an exact"),
                                              (_PROJECT, "tcp://example.invalid:2375", "absolute trusted")):
                run = subprocess.run(command + ["--project", project, "--socket", socket],
                                     capture_output=True, text=True, timeout=10)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, "")
                self.assertIn(message, run.stderr)
            run = subprocess.run(command + ["--project", _PROJECT, "--socket", missing],
                                 capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertEqual(json.loads(run.stdout)["backend"], "unavailable")
            self.assertNotIn(missing, run.stdout + run.stderr)
