import asyncio
import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import powershell_rehearsal as fixture

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = "a" * 64
NAME = "xenteck-pwsh-" + "b" * 32
DOCKER = ["/usr/bin/docker", "--config", "/empty", "--host=unix:///var/run/docker.sock"]
PINS = {
    "pipeline": "41407884ea01f54f4b34947984d348efba128371b23e6b476bdebad708647b14",
    "failure": "bd6c9257b2885b135afeda40ab9e8b7b490db3a57a4847352a1fc10d096fbcff",
}


def inspect(case, name=NAME):
    return {"Id": IDENTITY, "Image": fixture.IMAGE_ID, "Name": "/" + name,
            "State": {"Status": "created", "Running": False}, "Mounts": [],
            "Config": {"Image": fixture.IMAGE, "User": "65534:65534", "WorkingDir": "/tmp",
                       "Entrypoint": ["/usr/bin/pwsh"], "Cmd": fixture._command(case),
                       "Labels": fixture._LABELS, "Env": [f"{k}={v}" for k, v in
                                                         (fixture._IMAGE_ENV | fixture._ENV).items()]},
            "HostConfig": {"NetworkMode": "none", "IpcMode": "none", "ReadonlyRootfs": True,
                           "Privileged": False, "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
                           "PidsLimit": 96, "NanoCpus": 1_000_000_000,
                           "Memory": fixture._MEM, "MemorySwap": fixture._MEM, "PidMode": "",
                           "LogConfig": {"Type": "none"}, "Tmpfs": {"/tmp": fixture._TMPFS},
                           "Ulimits": [{"Name": k, "Soft": s, "Hard": h} for k, s, h in fixture._LIMITS]}}


class PowerShellFixture(unittest.TestCase):
    def test_fixed_programs_are_pinned_and_image_has_no_mutable_selector(self):
        self.assertEqual({k: sha256(v.encode()).hexdigest() for k, v in fixture._SCRIPTS.items()}, PINS)
        for case in PINS:
            command = fixture._create(DOCKER, NAME, case)
            self.assertIn("--pull=never", command)
            self.assertIn("--network=none", command)
            self.assertIn("--read-only", command)
            self.assertIn(fixture.IMAGE, command)
            self.assertEqual(command[-5:], fixture._command(case))
            self.assertIn("Seccomp", command[-1])
            self.assertIn("NoNewPrivs", command[-1])
            self.assertNotIn("--mount", command)
            self.assertNotIn("--privileged", command)
        with self.assertRaises(ValueError):
            fixture._create(DOCKER, "other-container", "pipeline")
        with self.assertRaises(ValueError):
            fixture._create(DOCKER, NAME, "arbitrary script")

    def test_exact_docker_observation_rejects_policy_and_program_drift(self):
        doc = inspect("pipeline")
        fixture._verify(doc, IDENTITY, NAME, fixture.IMAGE_ID, "pipeline")
        for section, key, replacement in [
            ("HostConfig", "ReadonlyRootfs", False), ("HostConfig", "NetworkMode", "host"),
            ("HostConfig", "Devices", [{"PathOnHost": "/dev/null"}]),
            ("HostConfig", "SecurityOpt", []), ("HostConfig", "Tmpfs", {}),
            ("HostConfig", "Binds", ["/some:/where"]), ("HostConfig", "CapDrop", []),
            ("Config", "Cmd", fixture._command("failure")), ("Config", "Env", ["LEAK=do-not-pass"]),
            ("Config", "User", "0:0"), ("Config", "Entrypoint", ["/bin/bash"]),
            ("State", "Running", True),
        ]:
            with self.subTest(section=section, key=key):
                changed = copy.deepcopy(doc)
                changed[section][key] = replacement
                with self.assertRaises(fixture.SandboxUnavailable):
                    fixture._verify(changed, IDENTITY, NAME, fixture.IMAGE_ID, "pipeline")

    def test_unenrolled_or_mismatched_image_never_creates(self):
        with patch.object(fixture, "_docker", new_callable=AsyncMock) as docker:
            with self.assertRaises(ValueError):
                asyncio.run(fixture.qualify("mcr.microsoft.com/dotnet/sdk:10.0", "/usr/bin/docker"))
            docker.assert_not_called()
            wrong = [{"Id": "sha256:" + "0" * 64, "Os": "linux", "Architecture": "amd64",
                      "RepoDigests": [fixture.IMAGE]}]
            docker.return_value = (0, json.dumps(wrong).encode())
            with patch.object(fixture, "socket_identity", return_value="bound"), self.assertRaises(fixture.SandboxUnavailable):
                asyncio.run(fixture.qualify(fixture.IMAGE, "/usr/bin/docker"))
            docker.assert_awaited_once()
            self.assertEqual(docker.await_args.args[1:4], ("image", "inspect", fixture.IMAGE))

    def run_mock(self, *, alter_before=False, spoof_exit=None, leftovers=False, spoof_output=False):
        case = "failure"
        calls = []
        name = None

        async def docker(base, *args, **kwargs):
            nonlocal name
            if not base and "create" in args:
                name = args[args.index("--name") + 1]
                calls.append("create")
                return 0, IDENTITY.encode()
            calls.append(" ".join(args[:2]))
            if args[0] == "inspect":
                self.assertEqual(args[-1], IDENTITY)
                doc = inspect(case, name)
                if alter_before:
                    doc["HostConfig"]["NetworkMode"] = "bridge"
                if "start --attach" in calls:
                    doc["State"] = {"ExitCode": 17 if spoof_exit is None else spoof_exit, "OOMKilled": False,
                                    "Status": "exited", "Running": False, "Error": ""}
                return 0, json.dumps([doc]).encode()
            if args[0] == "start":
                self.assertEqual(args[-1], IDENTITY)
                return 17, (b'{"outcome":"wrong"}' if spoof_output else
                            b'{"outcome":"observed_stop_error","version":"7.6.10"}\n')
            if args[0] == "rm":
                self.assertEqual(args[-1], IDENTITY)
                return 0, b""
            if args[0] == "ps":
                return 0, IDENTITY.encode() if leftovers else b""
            self.fail("unexpected fixture invocation")

        with patch.object(fixture, "_docker", side_effect=docker), patch.object(fixture, "socket_identity", return_value="bound"):
            try:
                return asyncio.run(fixture._run(DOCKER, "bound", case)), calls
            except fixture.SandboxUnavailable as exc:
                return str(exc), calls

    def test_separate_exit_observation_exact_output_and_cleanup_gate_evidence(self):
        report, calls = self.run_mock()
        self.assertEqual(report["exit_code"], 17)
        self.assertEqual(report["program_sha256"], PINS["failure"])
        self.assertEqual(calls, ["create", "inspect --type=container", "start --attach", "inspect --type=container",
                                 "rm -f", "ps -aq", "ps -aq"])
        for knobs, expected in [({"spoof_exit": 0}, "process-result"),
                                ({"spoof_output": True}, "output-shape"), ({"leftovers": True}, "removal")]:
            with self.subTest(knobs=knobs):
                error, calls = self.run_mock(**knobs)
                self.assertIn(expected, error)
                self.assertIn("rm -f", calls)

    def test_bad_isolation_never_starts_and_removes_only_selected_id(self):
        error, calls = self.run_mock(alter_before=True)
        self.assertIn("isolation", error)
        self.assertNotIn("start --attach", calls)
        self.assertIn("rm -f", calls)

    def test_cli_refuses_arbitrary_program_and_has_no_host_fallback(self):
        with patch("sys.stderr"), patch.object(fixture.shutil, "which", return_value=None):
            with self.assertRaises(SystemExit) as declined:
                fixture.main(["--image", fixture.IMAGE, "--script", "ignored"])
            self.assertEqual(declined.exception.code, 2)
            with self.assertRaises(SystemExit) as missing:
                fixture.main(["--image", fixture.IMAGE])
            self.assertEqual(missing.exception.code, 2)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POWERSHELL_DOCKER") == "1", "requires real pinned PowerShell Docker fixture")
class DockerPowerShellFixture(unittest.TestCase):
    def test_real_closed_powershell_core_success_error_and_cleanup(self):
        command = [sys.executable, "-B", "-m", "xenteck.cli", "powershell-rehearsal", "--image", fixture.IMAGE]
        run = subprocess.run(command, cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                             capture_output=True, text=True, timeout=95)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["image"], fixture.IMAGE)
        self.assertFalse(report["operator_script_execution_enabled"])
        self.assertFalse(report["native_windows_tested"])
        self.assertEqual(set(report["cases"]), set(PINS))
        for case, item in report["cases"].items():
            code, evidence = fixture._EXPECT[case]
            self.assertEqual(item, {"exit_code": code, "output": evidence, "program_sha256": PINS[case],
                                    "container_removed": True})
        print("Real Docker PowerShell Core verified pipeline output, stop error exit, nonroot kernel policy, and cleanup")
