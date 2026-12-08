"""Native offline fixture and closed Docker-policy checks for npm ci."""
from copy import deepcopy
from hashlib import sha512
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import npm_rehearsal as npm


class NpmLockedFixture(unittest.IsolatedAsyncioTestCase):
    def test_archive_versions_lock_sri_and_lifecycle_negative_control(self):
        files = npm.preflight()
        self.assertEqual(files, npm.preflight())
        manifest = json.loads(files["project/package.json"])
        lock = json.loads(files["project/package-lock.json"])
        self.assertEqual(lock["lockfileVersion"], 3)
        self.assertEqual(set(manifest["dependencies"]), {npm.DIRECT})
        packages = lock["packages"]
        self.assertEqual(set(packages), {"", f"node_modules/{npm.DIRECT}", f"node_modules/{npm.LEAF}"})
        self.assertEqual(packages[""], manifest)
        for name in (npm.DIRECT, npm.LEAF):
            locked = packages[f"node_modules/{name}"]
            local = f"archives/{name}.tgz"
            self.assertEqual(locked["resolved"], "file:" + local)
            archive = files["project/" + local]
            self.assertEqual(locked["integrity"], "sha512-" + base64.b64encode(sha512(archive).digest()).decode())
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                self.assertEqual(tar.getnames(), ["package/package.json", "package/index.cjs"])
                meta = json.load(tar.extractfile("package/package.json"))
                self.assertEqual((meta["name"], meta["version"]), (name, npm.VERSION))
                self.assertEqual(meta.get("dependencies"), locked.get("dependencies"))
                self.assertEqual(meta["scripts"]["postinstall"], 'node -e "process.exit(81)"')
        self.assertNotEqual(files["alternate.tgz"], files[f"project/archives/{npm.LEAF}.tgz"])

    async def test_tampered_fixture_refused_before_any_backend(self):
        files = npm.preflight()
        for key in files:
            mutant = {**files, key: files[key] + b" "}
            with self.subTest(key=key), patch.object(npm, "_fixture", return_value=mutant), patch.object(npm, "execute") as backend:
                with self.assertRaisesRegex(ValueError, "reviewed pins"):
                    await npm.rehearse()
                backend.assert_not_called()

    def test_container_inspection_rejects_policy_changes(self):
        stage, name, image, ident = Path("/fixture"), "fixture", "image", "id"
        argv = ["/reviewed/driver.cjs", "complete"]
        doc = {"Id": ident, "Name": "/" + name, "Image": image,
               "Mounts": [{"Destination": "/reviewed", "Type": "bind", "Source": str(stage),
                           "RW": False, "Propagation": "rprivate"}],
               "HostConfig": {"Tmpfs": {"/scratch": npm.SCRATCH}, "NetworkMode": "none",
                              "IpcMode": "none", "ReadonlyRootfs": True, "Privileged": False,
                              "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"],
                              "PidsLimit": 64, "NanoCpus": 1_000_000_000,
                              "Memory": 256 * 1024 * 1024, "MemorySwap": 256 * 1024 * 1024,
                              "LogConfig": {"Type": "none"}},
               "Config": {"Entrypoint": [npm._ENTRY], "Cmd": argv, "WorkingDir": "/scratch",
                          "User": "65534:65534", "OpenStdin": False, "Tty": False,
                          "Labels": {npm.LABEL: "v1"}, "Env": list(npm._ENV)}}
        npm._verify(doc, ident, name, image, stage, argv)
        for section, key, value in (
            ("HostConfig", "NetworkMode", "host"), ("HostConfig", "Tmpfs", {}),
            ("HostConfig", "Privileged", True), ("Config", "User", "0:0"),
            ("Config", "Env", ["NPM_CONFIG_OFFLINE=false"]), ("Config", "Cmd", ["another-command"]),
        ):
            mutant = deepcopy(doc)
            mutant[section][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "isolation"):
                npm._verify(mutant, ident, name, image, stage, argv)
        nested = deepcopy(doc)
        nested["Mounts"].append({"Destination": "/home", "Type": "bind"})
        with self.assertRaisesRegex(ValueError, "isolation"):
            npm._verify(nested, ident, name, image, stage, argv)

    async def test_inconsistent_backend_results_fail_closed(self):
        with patch.object(npm, "execute", new_callable=AsyncMock) as run:
            run.return_value = {"exit_code": 20, "output": "wrong\n", "image_id": "fixed"}
            with self.assertRaisesRegex(ValueError, "expected independent outcome"):
                await npm.rehearse()
            self.assertEqual(run.await_count, 1)
        with patch.object(npm, "execute", new_callable=AsyncMock) as run:
            run.side_effect = [
                {"exit_code": code, "output": marker + "\n", "image_id": str(code)}
                for code, marker in npm.SCENARIOS.values()
            ]
            with self.assertRaisesRegex(ValueError, "image identity changed"):
                await npm.rehearse()
            self.assertEqual([call.kwargs["argv"][1] for call in run.await_args_list], list(npm.SCENARIOS))

    def test_real_cli_preflight_runs_without_docker_and_rejects_project_input(self):
        cmd = [sys.executable, "-m", "xenteck.cli", "npm-rehearsal", "--check-fixture"]
        report = subprocess.run(cmd, capture_output=True, timeout=10, check=True)
        proof = json.loads(report.stdout)
        self.assertIs(proof["executed"], False)
        self.assertEqual(proof["fixture_sha256"], npm.PINS)
        reject = subprocess.run([*cmd, "/unreviewed/project"], capture_output=True, timeout=10)
        self.assertEqual(reject.returncode, 2)

    @unittest.skipUnless(os.getenv("XENTECK_NPM_FIXTURE_DOCKER") == "1", "requires preloaded pinned Docker image")
    async def test_real_docker_npm_install_refusals_and_cleanup(self):
        proof = await npm.rehearse()
        self.assertEqual(proof["fixture_sha256"], npm.PINS)
        self.assertEqual(set(proof["outcomes"]), set(npm.SCENARIOS))
        for scenario, result in proof["outcomes"].items():
            self.assertIs(result["removed"], True)
            self.assertEqual(result["observed"], npm.SCENARIOS[scenario][1])
        print("Real Docker npm ci refused a missing transitive archive and wrong integrity, then resolved both pinned packages offline without lifecycle scripts")
