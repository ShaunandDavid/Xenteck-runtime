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
    return {"Id": IDENTITY, "Image": fixture.CONFIG_DIGEST, "Name": "/" + name,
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


def manifest():
    return {"digest": fixture.MANIFEST_DIGEST, "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
            "size": 2636}


class PowerShellFixture(unittest.TestCase):
    def test_documented_docker_stores_require_exact_pinned_identity(self):
        legacy = {"Id": fixture.CONFIG_DIGEST, "Os": "linux", "Architecture": "amd64",
                  "RepoDigests": [fixture.IMAGE]}
        containerd = dict(legacy, Id=fixture.MANIFEST_DIGEST, Descriptor=manifest())
        self.assertEqual(fixture._local_image_id(legacy), fixture.CONFIG_DIGEST)
        self.assertEqual(fixture._local_image_id(containerd), fixture.MANIFEST_DIGEST)
        for doc in [
            dict(containerd, Descriptor=None), dict(containerd, Id="sha256:" + "a" * 64),
            dict(containerd, Descriptor=manifest() | {"size": 2635}),
            dict(containerd, Descriptor=manifest() | {"mediaType": "application/vnd.oci.image.index.v1+json"}),
            dict(containerd, Descriptor=manifest() | {"digest": fixture.CONFIG_DIGEST}),
            dict(legacy, Architecture="arm64"), dict(legacy, RepoDigests=[]),
            dict(legacy, RepoDigests=fixture.IMAGE),
        ]:
            with self.subTest(doc=doc), self.assertRaises(fixture.SandboxUnavailable):
                fixture._local_image_id(doc)

    def test_containerd_manifest_must_stay_exact_before_and_after_start(self):
        doc = inspect("pipeline")
        doc["Image"] = fixture.MANIFEST_DIGEST
        with self.assertRaises(fixture.SandboxUnavailable):
            fixture._verify(doc, IDENTITY, NAME, fixture.MANIFEST_DIGEST, "pipeline")
        doc["ImageManifestDescriptor"] = manifest()
        fixture._verify(doc, IDENTITY, NAME, fixture.MANIFEST_DIGEST, "pipeline")
        result, calls = self.run_mock(image_id=fixture.MANIFEST_DIGEST)
        self.assertEqual(result["exit_code"], 17)
        result, calls = self.run_mock(image_id=fixture.MANIFEST_DIGEST, swap_manifest_after_start=True)
        self.assertIn("process-result", result)
        self.assertIn("rm -f", calls)

    def test_backend_timeouts_have_closed_phase_diagnostics_and_fixed_budgets(self):
        expected = {
            "image-inspect": 8, "container-create": 20, "prestart-inspect": 8, "start-attach": 25,
            "exit-inspect": 8, "remove": 8, "verify-name-removal": 8, "verify-id-removal": 8,
        }
        self.assertEqual(fixture._DEADLINES, expected)
        for stage, budget in expected.items():
            with self.subTest(stage=stage), patch.object(fixture, "_docker", new_callable=AsyncMock) as docker:
                docker.side_effect = TimeoutError("private client diagnostic")
                with self.assertRaises(fixture.SandboxUnavailable) as refused:
                    asyncio.run(fixture._at(stage, DOCKER, "fixed"))
                self.assertEqual(str(refused.exception), f"PowerShell Docker phase {stage} timed out ({budget}s)")
                docker.assert_awaited_once_with(DOCKER, "fixed", limit=4096, seconds=budget)
        for error, expected_text in [
            (PermissionError("SECRET"), "could not use the local client"),
            (fixture.SandboxUnavailable("RAW OUTPUT"), "refused the client output"),
        ]:
            with patch.object(fixture, "_docker", new_callable=AsyncMock) as docker:
                docker.side_effect = error
                with self.assertRaises(fixture.SandboxUnavailable) as refused:
                    asyncio.run(fixture._at("start-attach", DOCKER, "fixed"))
                self.assertEqual(str(refused.exception), f"PowerShell Docker phase start-attach {expected_text}")

    def test_create_timeout_never_starts_or_mutates_an_unverified_identity(self):
        ops = []

        async def docker(base, *args, **kwargs):
            if not base and "create" in args:
                ops.append(("create", kwargs["seconds"]))
                raise TimeoutError("private")
            self.assertEqual(args[:3], ("ps", "-aq", "--filter"))
            self.assertRegex(args[-1], r"^name=\^/xenteck-pwsh-[0-9a-f]{32}\$$")
            ops.append(("verify-name", kwargs["seconds"]))
            return 0, b""

        with patch.object(fixture, "_docker", side_effect=docker), patch.object(fixture, "socket_identity", return_value="bound"):
            with self.assertRaisesRegex(fixture.SandboxUnavailable, "container-create timed out"):
                asyncio.run(fixture._run(DOCKER, "bound", fixture.CONFIG_DIGEST, "pipeline"))
        self.assertEqual(ops, [("create", 20), ("verify-name", 8)])

    def test_failed_create_keeps_primary_phase_when_cleanup_cannot_be_proven(self):
        async def docker(base, *args, **kwargs):
            if not base and "create" in args:
                raise TimeoutError("do not report")
            self.assertEqual(args[:3], ("ps", "-aq", "--filter"))
            return 0, b"unverified-identity"
        with patch.object(fixture, "_docker", side_effect=docker), patch.object(fixture, "socket_identity", return_value="bound"):
            with self.assertRaisesRegex(fixture.SandboxUnavailable,
                                        r"container-create timed out \(20s\); cleanup unconfirmed"):
                asyncio.run(fixture._run(DOCKER, "bound", fixture.CONFIG_DIGEST, "pipeline"))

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
        fixture._verify(doc, IDENTITY, NAME, fixture.CONFIG_DIGEST, "pipeline")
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
                    fixture._verify(changed, IDENTITY, NAME, fixture.CONFIG_DIGEST, "pipeline")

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

    def run_mock(self, *, alter_before=False, spoof_exit=None, leftovers=False, spoof_output=False,
                 image_id=fixture.CONFIG_DIGEST, swap_manifest_after_start=False):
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
                if image_id == fixture.MANIFEST_DIGEST:
                    doc["Image"] = image_id
                    doc["ImageManifestDescriptor"] = manifest()
                if alter_before:
                    doc["HostConfig"]["NetworkMode"] = "bridge"
                if "start --attach" in calls:
                    if swap_manifest_after_start:
                        doc["ImageManifestDescriptor"]["digest"] = "sha256:" + "f" * 64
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
                return asyncio.run(fixture._run(DOCKER, "bound", image_id, case)), calls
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
    def test_real_backend_binding_reports_exact_identity_model(self):
        import shutil
        import tempfile
        executable = shutil.which("docker")
        self.assertIsNotNone(executable)
        with tempfile.TemporaryDirectory() as empty:
            inspected = subprocess.run([executable, "--config", empty, "--host=unix://" + fixture._SOCKET,
                                        "image", "inspect", fixture.IMAGE],
                                       env={}, capture_output=True, timeout=10)
        self.assertEqual(inspected.returncode, 0, "could not inspect pinned image")
        data = fixture._object(inspected.returncode, inspected.stdout)
        identity = fixture._local_image_id(data)
        model = "config_digest" if identity == fixture.CONFIG_DIGEST else "manifest_digest"
        print(f"Real Docker preloaded PowerShell identity verified: {model}")

    def test_real_closed_powershell_core_success_error_and_cleanup(self):
        command = [sys.executable, "-B", "-m", "xenteck.cli", "powershell-rehearsal", "--image", fixture.IMAGE]
        run = subprocess.run(command, cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                             capture_output=True, text=True, timeout=185)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["image"], fixture.IMAGE)
        self.assertIn(report["docker_identity"], ("config_digest", "manifest_digest"))
        print(f"PowerShell fixture observed Docker {report['docker_identity']} identity")
        self.assertFalse(report["operator_script_execution_enabled"])
        self.assertFalse(report["native_windows_tested"])
        self.assertEqual(set(report["cases"]), set(PINS))
        for case, item in report["cases"].items():
            code, evidence = fixture._EXPECT[case]
            self.assertEqual(item, {"exit_code": code, "output": evidence, "program_sha256": PINS[case],
                                    "container_removed": True})
        print("Real Docker PowerShell Core verified pipeline output, stop error exit, nonroot kernel policy, and cleanup")
