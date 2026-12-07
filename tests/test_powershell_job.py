"""Reviewed PowerShell Core staging, refusal, and native container behavior."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import docker_batch, powershell_job as job, powershell_rehearsal as enrolled
from xenteck.sandbox import SandboxUnavailable
from xenteck.workspace import Workspace

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.ToString() -cne '7.6.10' -or -not $IsLinux) { exit 71 }
$proc = [IO.File]::ReadAllText('/proc/self/status')
if ($proc -notmatch '(?m)^NoNewPrivs:[\t ]+1$' -or
    $proc -notmatch '(?m)^CapEff:[\t ]+0+$' -or
    $proc -notmatch '(?m)^Uid:[\t ]+65534[\t ]+65534[\t ]+65534[\t ]+65534$' -or
    $proc -notmatch '(?m)^Seccomp:[\t ]+2$') { exit 72 }
if (Test-Path /reviewed/unselected.txt) { exit 73 }
try { [IO.File]::WriteAllText('/reviewed/new.txt', 'not allowed'); exit 74 }
catch [System.IO.IOException] {}
catch [System.UnauthorizedAccessException] {}
$rows = Get-Content -LiteralPath '/reviewed/input.csv' | ConvertFrom-Csv
$value = $rows | Where-Object Name -eq 'elm' | Select-Object -ExpandProperty Count
[IO.File]::WriteAllText('/tmp/private-result.txt', [string]$value)
[Console]::WriteLine('scratch: ' + [IO.File]::ReadAllText('/tmp/private-result.txt'))
exit 0
"""
_MARKER = "Real Docker ran one reviewed PowerShell selection and verified nonroot execution, stale refusal, deadline and cleanup"


class PowerShellBatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.ws = Workspace(self.project)
        self.write("job.ps1", _SCRIPT)
        self.write("input.csv", "Name,Count\nelm,7\n")
        self.write("unselected.txt", "PRIVATE_FIXTURE_SENTINEL\n")

    def write(self, name, text):
        (self.project / name).write_bytes(text.encode())

    def cli(self, command, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "powershell-job", "--workspace",
                               str(self.project), command, "--script", "job.ps1", "--input", "input.csv", *args],
                              capture_output=True, text=True, timeout=80)

    def plan(self, *args):
        p = self.cli("preview", *args)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return json.loads(p.stdout)

    def test_preview_is_offline_metadata_and_only_pins_explicit_bytes(self):
        with (patch.object(job, "execute", new_callable=AsyncMock) as backend,
              patch.object(docker_batch, "socket_identity", side_effect=AssertionError("unexpected daemon"))):
            report, files = asyncio.run(job.review(self.ws, "job.ps1", ["input.csv"], 25))
            backend.assert_not_called()
        self.assertEqual(set(files), {"job.ps1", "input.csv"})
        self.assertEqual(report, self.plan())
        self.assertFalse(report["execution_enabled"])
        self.assertFalse(report["native_windows_tested"])
        c = report["run_contract"]
        self.assertEqual(c["argv"], ["-NoLogo", "-NoProfile", "-NonInteractive", "-File", "/reviewed/job.ps1"])
        self.assertEqual(c["platform"], "linux/amd64")
        self.assertEqual(c["powershell_version"], enrolled.VERSION)
        self.assertEqual(c["image_config_sha256"], enrolled.CONFIG_DIGEST)
        self.assertIn("--pull=never", c["docker_policy"])
        for secret in (str(self.root), "PRIVATE_FIXTURE_SENTINEL", "elm,7", "$proc"):
            self.assertNotIn(secret, json.dumps(report))
        self.write("unselected.txt", "other")
        self.assertEqual(self.plan(), report)
        self.assertNotEqual(report["run_sha256"], self.plan("--timeout", "20")["run_sha256"])

    def test_exact_recheck_and_no_authority_from_stale_selection(self):
        args = (self.ws, "job.ps1", ["input.csv"], 25)
        pin = self.plan()["run_sha256"]
        with patch.object(job, "execute", new_callable=AsyncMock,
                          return_value={"output": "fixture", "image_id": enrolled.CONFIG_DIGEST, "exit_code": 17}) as backend:
            report = asyncio.run(job.run(*args, pin))
            self.assertEqual(report["exit_code"], 17)
            self.assertTrue(report["container_removed"])
            files, root = backend.await_args.args
            self.assertEqual((root, files["input.csv"], files["job.ps1"]),
                             (self.project, b"Name,Count\nelm,7\n", _SCRIPT.encode()))
            self.assertEqual(backend.await_args.kwargs["output_limit"], 32_768)
            backend.reset_mock()
            self.write("input.csv", "Name,Count\nelm,8\n")
            with self.assertRaises(job.ReviewMismatch):
                asyncio.run(job.run(*args, pin))
            with self.assertRaises(ValueError):
                asyncio.run(job.run(*args, "not-a-pin"))
            backend.assert_not_awaited()
        p = self.cli("run", "--approve", pin)
        self.assertEqual((p.returncode, p.stdout), (3, ""))

    def test_refuses_links_duplicates_other_code_and_invalid_text(self):
        for script, inputs in (("../job.ps1", ["input.csv"]), ("job.ps1", ["input.csv", "INPUT.csv"]),
                               ("job.ps1", ["helper.psm1"]), ("job.ps1", ["job.ps1"]), ("job.ps1", [".env.txt"]),
                               ("job.ps1", [f"list_{i}.txt" for i in range(9)])):
            with self.assertRaises(ValueError):
                asyncio.run(job.review(self.ws, script, inputs, 25))
        path = self.project / "input.csv"
        path.unlink()
        path.symlink_to("unselected.txt")
        self.assertEqual(self.cli("preview").returncode, 2)
        path.unlink()
        path.hardlink_to(self.project / "unselected.txt")
        self.assertEqual(self.cli("preview").returncode, 2)
        path.unlink()
        self.write("input.csv", "data\x00tail")
        self.assertEqual(self.cli("preview").returncode, 2)
        self.write("input.csv", "ordinary")
        self.write("job.ps1", "\r\n")
        self.assertEqual(self.cli("preview").returncode, 2)

    def test_container_envelope_refuses_policy_drift_both_before_and_after_exit(self):
        from copy import deepcopy

        ident, name, image = "a" * 64, "xenteck-powershell-job-test", enrolled.CONFIG_DIGEST
        root = self.root / "selected"
        argv = ["-NoLogo", "-NoProfile", "-NonInteractive", "-File", "/reviewed/job.ps1"]
        baseline = {
            "Id": ident, "Name": "/" + name, "Image": image, "State": {"Status": "created", "Running": False},
            "Mounts": [{"Type": "bind", "Destination": "/reviewed", "Source": str(root),
                        "RW": False, "Propagation": "rprivate"}],
            "HostConfig": {
                "Tmpfs": {"/tmp": enrolled._TMPFS}, "ReadonlyRootfs": True, "NetworkMode": "none",
                "IpcMode": "none", "PidMode": "", "Privileged": False, "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"], "PidsLimit": 96, "NanoCpus": 1_000_000_000,
                "Memory": enrolled._MEM, "MemorySwap": enrolled._MEM, "LogConfig": {"Type": "none"},
                "Ulimits": [{"Name": n, "Soft": soft, "Hard": hard} for n, soft, hard in enrolled._LIMITS],
            },
            "Config": {
                "Entrypoint": [enrolled._ENTRY], "Cmd": argv.copy(), "Labels": job._LABELS.copy(),
                "User": "65534:65534", "WorkingDir": "/tmp", "OpenStdin": False, "Tty": False,
                "Env": [f"{n}={v}" for n, v in (enrolled._IMAGE_ENV | job._ENV_OVERRIDES).items()],
                "Healthcheck": {"Test": ["NONE"]},
            },
        }
        for state in ("created", "exited"):
            baseline["State"]["Status"] = state
            job._verify(baseline, ident, name, image, root, argv)
            for area, key, value in (("Config", "Cmd", argv + ["extra"]), ("Config", "OpenStdin", True),
                                     ("Config", "Env", baseline["Config"]["Env"] + ["TOKEN=fixture"]),
                                     ("HostConfig", "NetworkMode", "bridge"),
                                     ("HostConfig", "Tmpfs", {"/tmp": "rw"}),
                                     ("HostConfig", "Memory", 0), ("State", "Running", True)):
                drift = deepcopy(baseline)
                drift[area][key] = value
                with self.assertRaisesRegex(SandboxUnavailable, "isolation"):
                    job._verify(drift, ident, name, image, root, argv)
            drift = deepcopy(baseline)
            drift["Mounts"][0]["RW"] = True
            with self.assertRaisesRegex(SandboxUnavailable, "isolation"):
                job._verify(drift, ident, name, image, root, argv)

    def test_bad_inspection_never_attaches_and_exact_container_is_removed(self):
        call = []
        ident = "a" * 64

        async def fake(args, limit):
            tail = args[4:]
            call.append(tail)
            if tail[0] == "image":
                return 0, json.dumps([{"Id": enrolled.CONFIG_DIGEST, "Os": "linux", "Architecture": "amd64",
                                       "RepoDigests": [enrolled.IMAGE]}]).encode()
            if tail[0] == "create":
                return 0, ident.encode()
            if tail[0] == "container":
                return 0, b'[{"Mounts":[]}]'
            if tail[0] in {"rm", "ps"}:
                return 0, b""
            self.fail("unexpected Docker start")

        with (patch.object(docker_batch, "socket_identity", return_value="socket"),
              patch.object(docker_batch.ProjectTests, "docker", side_effect=fake)):
            with self.assertRaisesRegex(SandboxUnavailable, "isolation"):
                asyncio.run(job.run(self.ws, "job.ps1", ["input.csv"], 25, self.plan()["run_sha256"]))
        self.assertEqual([args[0] for args in call], ["image", "create", "container", "rm", "ps"])
        self.assertEqual(call[-2], ["rm", "--force", ident])

    @unittest.skipUnless(os.getenv("XENTECK_RUN_POWERSHELL_DOCKER") == "1", "requires pinned PowerShell Docker")
    def test_native_approved_pipeline_nonzero_deadline_and_no_persistent_container(self):
        original = self.plan()["run_sha256"]
        p = self.cli("run", "--approve", original)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        ok = json.loads(p.stdout)
        self.assertEqual((ok["output"], ok["exit_code"]), ("scratch: 7\n", 0))
        self.assertTrue(ok["container_removed"])
        self.assertFalse(ok["native_windows_tested"])
        self.assertIn(ok["image_id"], {enrolled.CONFIG_DIGEST, enrolled.MANIFEST_DIGEST})
        self.write("job.ps1", "[Console]::WriteLine('expected failure')\nexit 17\n")
        stale = self.cli("run", "--approve", original)
        self.assertEqual((stale.returncode, stale.stdout), (3, ""))
        p = self.cli("run", "--approve", self.plan()["run_sha256"])
        self.assertEqual((p.returncode, p.stderr), (1, ""))
        self.assertEqual((json.loads(p.stdout)["exit_code"], json.loads(p.stdout)["output"]),
                         (17, "expected failure\n"))
        self.write("job.ps1", "Start-Sleep -Seconds 30\nexit 0\n")
        flags = ("--timeout", "6")
        pin = self.plan(*flags)["run_sha256"]
        start = time.monotonic()
        p = self.cli("run", "--approve", pin, *flags)
        self.assertEqual((p.returncode, p.stdout), (2, ""))
        self.assertIn("deadline", p.stderr)
        self.assertLess(time.monotonic() - start, 25)
        check = subprocess.run(["/usr/bin/docker", "ps", "-aq", "--filter", f"label={job._LABEL}=v1"],
                               capture_output=True, text=True, check=True, timeout=8)
        self.assertEqual(check.stdout, "")
        self.assertEqual({x.name for x in self.project.iterdir()}, {"job.ps1", "input.csv", "unselected.txt"})
        self.assertEqual((self.project / "input.csv").read_bytes(), b"Name,Count\nelm,7\n")
        print(_MARKER)
