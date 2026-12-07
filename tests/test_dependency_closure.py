"""Qualification of a single exact two-wheel project closure and both failure modes."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

import test_dependency_rehearsal as fixture
from test_dependency_rehearsal import ID, IMAGE, IMAGE_ID, NAME
from xenteck import dependency_closure as closure, dependency_rehearsal as runner, wheel_fixture as leaf
from xenteck.sandbox import SandboxUnavailable

OUTCOMES = {"missing_transitive": {"exit_code": 1, "outcome": "dependency_missing"},
            "pass": {"exit_code": 0, "outcome": "passed"},
            "regression": {"exit_code": 1, "outcome": "assertion_failed"}}


def wheel_set():
    return closure.configured(leaf.checked_wheel())


class TransitiveFixture(unittest.IsolatedAsyncioTestCase):
    def test_exact_paired_lock_records_and_real_dependency_metadata(self):
        wheels = wheel_set()
        evidence = closure.preflight(wheels)
        self.assertEqual(evidence["wheel_sha256"], {k: sha256(v).hexdigest() for k, v in wheels.items()})
        self.assertEqual(evidence["wheel_sha256"][leaf.NAME], leaf.EXPECTED_SHA256)
        self.assertEqual(evidence["lock_sha256"], closure.PINS["lock"])
        self.assertNotIn(leaf.PROJECT, closure.MANIFEST)
        with ZipFile(BytesIO(wheels[closure.NAME])) as archive:
            meta = archive.read(f"{closure.MODULE}-{closure.VERSION}.dist-info/METADATA")
            self.assertIn(f"Requires-Dist: {closure.REQUIRES}\n".encode(), meta)
            self.assertEqual(len(archive.namelist()), 4)
        program = runner._command(runner._CLOSURE_CASE, wheels)[-1]
        compile(program, "<fixed transitive fixture>", "exec")
        for required in ("--no-index", "--find-links=.", "--only-binary=:all:", "--require-hashes"):
            self.assertIn(required, program)
        self.assertNotIn("--no-deps", program)

    async def test_missing_crossed_and_changed_bytes_fail_before_backend(self):
        good = wheel_set()
        for bad in ({closure.NAME: good[closure.NAME]},
                    {closure.NAME: good[leaf.NAME], leaf.NAME: good[closure.NAME]},
                    good | {leaf.NAME: b"changed"},
                    good | {"arbitrary-0.0.0-py3-none-any.whl": b"unreviewed"}):
            with patch.object(closure, "configured", return_value=bad), patch.object(runner, "socket_identity") as socket:
                with self.assertRaisesRegex(ValueError, "fixed transitive wheel"):
                    await runner.qualify(IMAGE, "/unused/docker", project_closure=True)
                socket.assert_not_called()
        for key, different in (("MANIFEST", closure.MANIFEST + "\n"), ("GOOD", closure.GOOD + b"\n")):
            with patch.object(closure, key, different), patch.object(runner, "socket_identity") as socket:
                with self.assertRaisesRegex(ValueError, "source or lock bytes changed"):
                    await runner.qualify(IMAGE, "/unused/docker", project_closure=True)
                socket.assert_not_called()

    async def test_exact_outcome_is_reconciled_after_exit_and_cleanup(self):
        wheels = wheel_set()
        args = runner._command(runner._CLOSURE_CASE, wheels)
        for drift in (None, "exit", "evidence", "cleanup"):
            with self.subTest(drift=drift):
                _, created = fixture.OfflineWheel().fixture()
                created["Config"]["Cmd"] = args
                closed = created | {"State": {"Status": "exited", "ExitCode": int(drift == "exit")}}
                events = []
                async def docker(base, *arguments, **kwargs):
                    op = arguments[0] if base else arguments[1]
                    events.append(op)
                    if op == "create":
                        self.assertIn("--network=none", arguments)
                        self.assertNotIn("--mount", arguments)
                        return 0, ID.encode()
                    if op == "inspect":
                        self.assertEqual(arguments[-1], ID)
                        document = created if "start" not in events else closed
                        return 0, json.dumps([document]).encode()
                    if op == "start":
                        report = closure.OUTCOMES if drift != "evidence" else {"unexpected": [0, "passed"]}
                        return 0, json.dumps(report, sort_keys=True).encode()
                    if op == "rm":
                        self.assertEqual(arguments, ("rm", "-f", ID))
                    if op == "ps" and arguments[-1] == f"id={ID}" and drift == "cleanup":
                        return 0, ID.encode()
                    return 0, b""

                with (patch.object(runner, "_docker", side_effect=docker),
                      patch.object(runner, "socket_identity", return_value="enrolled"),
                      patch.object(runner, "uuid4") as uuid):
                    uuid.return_value.hex = NAME.removeprefix("xenteck-wheel-")
                    call = runner._one(["docker"], "enrolled", runner._SOCKET, IMAGE,
                                       IMAGE_ID, runner._CLOSURE_CASE, wheels)
                    if drift is None:
                        self.assertEqual(await call, {"tests": OUTCOMES, "container_removed": True})
                    else:
                        with self.assertRaises(SandboxUnavailable):
                            await call
                self.assertEqual(events, ["create", "inspect", "start"] +
                                 ([] if drift == "evidence" else ["inspect"]) + ["rm", "ps", "ps"])

    def test_cli_refuses_external_inputs_and_conflicting_mode(self):
        for tail in (["--workspace", "/other"], ["--package", "another-package"], ["--fixture-project-test"]):
            run = subprocess.run([sys.executable, "-B", "-m", "xenteck.cli", "dependency-rehearsal",
                                  "--image", IMAGE, "--fixture-project-closure", *tail],
                                 capture_output=True, text=True, timeout=8)
            self.assertEqual((run.returncode, run.stdout), (2, ""))
            self.assertNotIn("Local Docker is required", run.stderr)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires the real Docker fixture")
class DockerClosure(unittest.TestCase):
    def test_docker_requires_the_leaf_then_runs_exact_test_and_regression(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            canary = root / "unmounted"
            canary.write_bytes(b"caller bytes")
            src = Path(__file__).resolve().parents[1] / "src"
            result = subprocess.run([sys.executable, "-B", "-m", "xenteck.cli", "dependency-rehearsal",
                                     "--image", os.environ["XENTECK_TEST_SANDBOX_IMAGE"],
                                     "--fixture-project-closure"], cwd=root, capture_output=True, text=True,
                                    env=os.environ | {"PYTHONPATH": str(src)}, timeout=55)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(json.loads(result.stdout), {
                "status": "offline_transitive_dependency_project_fixture",
                "tests": OUTCOMES, "container_removed": True, "project_install_enabled": False,
                "verified_fixture": closure.preflight(wheel_set()),
            })
            self.assertEqual(list(root.iterdir()), [canary])
            self.assertEqual(canary.read_bytes(), b"caller bytes")
        print("Real Docker pip refused the missing transitive wheel, then installed the exact closure and verified test outcomes and cleanup")
