"""Real fixed build mechanics, closed archive verification, and isolated evidence."""
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from xenteck import zipapp_rehearsal as build
from xenteck.sandbox import SandboxUnavailable

IMAGE = "python@sha256:" + "1" * 64


class ZipappRehearsal(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def portable_report():
        # Only the committed synthetic code runs here. The product CLI has no
        # such path; this unit test does not exercise Docker or claim isolation.
        with TemporaryDirectory() as folder:
            globals_ = {"ROOT": folder, "SOURCES": build.SOURCES, "ZIP_LIMIT": build.ZIP_LIMIT,
                        "EXPECTED_SMOKE": build.EXPECTED_SMOKE}
            program = "".join(f"{k} = {v!r}\n" for k, v in globals_.items()) + build._BUILD
            result = subprocess.run([sys.executable, "-I", "-B", "-c", program], cwd=folder, env={},
                                    capture_output=True, timeout=12, check=True)
            assert not (Path(folder) / "refused.pyz").exists() and not result.stderr, result.stderr
            return result.stdout

    def test_actual_local_zipapp_build_smoke_and_missing_entrypoint(self):
        raw = self.portable_report()
        report = build.verified_result(raw)
        self.assertEqual(report["smoke"], "Fixture stock total: 21")
        self.assertTrue(report["reproducible"])
        self.assertEqual(report["missing_entrypoint"], "refused_without_artifact")
        archive = b64decode(json.loads(raw)["artifact"])
        self.assertEqual(report["artifact_sha256"], sha256(archive).hexdigest())
        with ZipFile(BytesIO(archive)) as reader:
            self.assertEqual({n: reader.read(n) for n in reader.namelist() if not n.endswith("/")}, build.SOURCES)

    def test_rejects_forged_digest_extra_members_or_wrong_closed_contents(self):
        observed = json.loads(self.portable_report())
        for changed in [observed | {"sha256": "0" * 64}, observed | {"smoke": "wrong"},
                        observed | {"reproducible": 1}, observed | {"artifact": "%%"}]:
            with self.assertRaises(SandboxUnavailable):
                build.verified_result(json.dumps(changed))
        for change in ("extra", "replace"):
            buffer = BytesIO()
            with ZipFile(buffer, "w") as archive:
                files = build.SOURCES | {"xt_build_probe/": b""}
                if change == "extra":
                    files["extra.txt"] = b"unexpected"
                else:
                    files["__main__.py"] = b" " * len(files["__main__.py"])
                for name, body in files.items():
                    archive.writestr(name, body)
            data = buffer.getvalue()
            wrong = observed | {"artifact": b64encode(data).decode(), "sha256": sha256(data).hexdigest()}
            with self.assertRaises(SandboxUnavailable):
                build.verified_result(json.dumps(wrong))

    async def test_fixture_drift_or_unpinned_image_refused_before_socket(self):
        with patch.object(build, "socket_identity") as socket:
            with self.assertRaises(ValueError):
                await build.qualify("python:latest", "/unused/docker")
            with patch.dict(build.SOURCES, {"other.py": b""}):
                with self.assertRaisesRegex(ValueError, "closed zipapp source changed"):
                    await build.qualify(IMAGE, "/unused/docker")
            socket.assert_not_called()

    async def test_cleanup_observes_both_name_and_identity_and_blocks_start_on_bad_inspection(self):
        identity = "3" * 64
        docker = AsyncMock(side_effect=[(0, b"sha256:" + b"2" * 64), (0, identity.encode()),
                                        (0, b"[{}]"), (0, b""), (0, b""), (0, b"")])
        with patch.object(build, "socket_identity", return_value=(1, 2)), patch.object(build.sandbox, "_docker", docker):
            with self.assertRaisesRegex(SandboxUnavailable, "isolation policy"):
                await build.qualify(IMAGE, "/unused/docker")
        commands = [call.args[1:] for call in docker.call_args_list]
        self.assertNotIn("start", [parts[0] for parts in commands])
        self.assertEqual(commands[-3], ("rm", "-f", identity))
        self.assertTrue(commands[-2][-1].startswith("name=^/xenteck-zipapp-"))
        self.assertEqual(commands[-1], ("ps", "-aq", "--filter", f"id={identity}"))

    def test_cli_refuses_project_options(self):
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "zipapp-rehearsal",
                                 "--image", IMAGE, "--workspace", "/unapproved"], capture_output=True,
                                text=True, timeout=8)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("unrecognized arguments", result.stderr)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires the real Docker fixture")
class DockerZipappRehearsal(unittest.TestCase):
    def test_isolated_artifact_smoke_and_failure_then_cleanup(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / "__main__.py"
            marker.write_text("raise RuntimeError('caller code must not run')\n")
            src = Path(__file__).resolve().parents[1] / "src"
            run = subprocess.run([sys.executable, "-m", "xenteck.cli", "zipapp-rehearsal", "--image",
                                  os.environ["XENTECK_TEST_SANDBOX_IMAGE"]],
                                 cwd=root, env=os.environ | {"PYTHONPATH": str(src), "PYTHONDONTWRITEBYTECODE": "1"},
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stderr, "")
            report = json.loads(run.stdout)
            self.assertEqual(report["status"], "isolated_zipapp_fixture")
            self.assertEqual(report["source_sha256"], build.SOURCE_SHA)
            self.assertRegex(report["artifact_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(report["smoke"], "Fixture stock total: 21")
            self.assertEqual(report["missing_entrypoint"], "refused_without_artifact")
            self.assertIs(report["reproducible"], True)
            self.assertIs(report["container_removed"], True)
            self.assertIs(report["workspace_build_enabled"], False)
            self.assertEqual(set(root.iterdir()), {marker})
        print("Real Docker built and smoke-ran a reproducible Python zipapp, refused a missing entrypoint, and verified cleanup")
