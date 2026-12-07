"""Exact Bash batch inputs, verified policy and opt-in native Docker execution."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import bash_job as job, docker_batch
from xenteck.workspace import Workspace

_SCRIPT = """[[ $EUID == 65534 && $PWD == /scratch ]]
[[ $(printf '%s\n' /sys/class/net/*) == /sys/class/net/lo ]]
[[ $TMPDIR == /scratch && ! -e /reviewed/unselected.txt ]]
if (printf 'bad' > /reviewed/forbidden.txt) 2>/dev/null; then exit 77; fi
IFS= read -r content < /reviewed/input.txt
printf '%s\n' "$content" > "$TMPDIR/result"
[[ $(cat "$TMPDIR/result") == "$content" ]]
printf 'scratch: %s\n' "$content"
"""


class BashJob(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name)
        self.workspace = Workspace(self.path)
        self.write("job.sh", _SCRIPT)
        self.write("input.txt", "fixture input\n")
        self.write("unselected.txt", "unselected\n")

    def write(self, name, text):
        (self.path / name).write_bytes(text.encode())

    def cli(self, command, *extra):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "bash-job", "--workspace", str(self.path),
                               command, "--script", "job.sh", "--input", "input.txt", *extra],
                              capture_output=True, text=True, timeout=45)

    def plan(self, *extra):
        observed = self.cli("preview", *extra)
        self.assertEqual(observed.returncode, 0, observed.stderr)
        return json.loads(observed.stdout)

    def test_preview_is_exact_private_and_no_backend_is_needed(self):
        report = self.plan()
        self.assertFalse(report["execution_enabled"])
        contract = report["run_contract"]
        self.assertEqual([f["path"] for f in contract["files"]], ["input.txt", "job.sh"])
        self.assertEqual(contract["argv"][-1], "/reviewed/job.sh")
        self.assertIn("--network=none", contract["docker_policy"])
        self.assertIn("--tmpfs=/scratch:" + job._TMP, contract["docker_policy"])
        self.assertNotIn("fixture input", json.dumps(report))
        self.assertNotIn(str(self.path), json.dumps(report))
        self.write("unselected.txt", "changed\n")
        self.assertEqual(self.plan(), report)

    def test_drift_and_invalid_pin_do_not_reach_backend(self):
        pin = self.plan()["run_sha256"]
        with patch.object(job, "execute", new_callable=AsyncMock) as backend:
            with self.assertRaises(job.BashReviewMismatch):
                asyncio.run(job.run(self.workspace, "job.sh", ["input.txt"], 16, pin))
            self.write("input.txt", "changed\n")
            with self.assertRaises(job.BashReviewMismatch):
                asyncio.run(job.run(self.workspace, "job.sh", ["input.txt"], 15, pin))
            with self.assertRaises(ValueError):
                asyncio.run(job.run(self.workspace, "job.sh", ["input.txt"], 15, "invalid"))
            backend.assert_not_awaited()
        for flags in ((), ("--stream",)):
            stale = self.cli("run", "--approve", pin, *flags)
            self.assertEqual(stale.returncode, 3, stale.stderr)
            self.assertEqual(stale.stdout, "")

    def test_refuses_links_path_aliases_and_invalid_script_encoding(self):
        stored = self.path / "input.txt"
        stored.unlink()
        stored.symlink_to("unselected.txt")
        self.assertEqual(self.cli("preview").returncode, 2)
        stored.unlink()
        self.write("input.txt", "fixture input\n")
        duplicate = self.cli("preview", "--input", "INPUT.txt")
        self.assertEqual(duplicate.returncode, 2)
        self.assertIn("distinct relative", duplicate.stderr)
        for script in ("echo x\r\n", "echo x\0\n"):
            self.write("job.sh", script)
            self.assertEqual(self.cli("preview").returncode, 2)

    def test_only_selected_bytes_reach_the_call_with_bounded_policy(self):
        pin = self.plan()["run_sha256"]
        with patch.object(job, "execute", new_callable=AsyncMock,
                          return_value={"exit_code": 7, "output": "expected"}) as backend:
            result = asyncio.run(job.run(self.workspace, "job.sh", ["input.txt"], 15, pin))
            files, root = backend.await_args.args
            self.assertEqual(files, {"input.txt": b"fixture input\n", "job.sh": _SCRIPT.encode()})
            self.assertEqual(root, self.path)
            self.assertEqual(backend.await_args.kwargs["output_limit"], 32_768)
            self.assertEqual(result["exit_code"], 7)

    def test_exact_amd64_metadata_only(self):
        img = {"Id": job._AMD64, "Os": "linux", "Architecture": "amd64",
               "RepoDigests": ["python@" + job._BASE],
               "RootFS": {"Type": "layers", "Layers": list(job._LAYERS)}}
        for observed in (job._AMD64, job._MANIFEST, job._BASE):
            self.assertEqual(job._image_identity(img | {"Id": observed}), observed)
        for ref in ("docker.io/library/python@" + job._MANIFEST,
                    "python:3.12-slim-bookworm@" + job._BASE):
            self.assertEqual(job._image_identity(img | {"RepoDigests": [ref]}), job._AMD64)
        for change in ({"Architecture": "arm64"}, {"RepoDigests": []},
                       {"RepoDigests": ["unrelated@" + job._BASE]},
                       {"RepoDigests": ["python:unrelated@" + job._BASE]}, {"Id": "sha256:" + "2" * 64},
                       {"RootFS": {"Type": "layers", "Layers": list(reversed(job._LAYERS))}}):
            with self.assertRaises(ValueError):
                job._image_identity(img | change)

    def test_batch_never_attaches_when_mount_inspection_fails_and_removes_by_id(self):
        plan = self.plan()
        ident = "a" * 64
        calls = []

        async def transport(args, limit):
            calls.append(args[4:])
            if args[4] == "image":
                return 0, json.dumps([{"Id": job._AMD64, "Architecture": "amd64", "Os": "linux",
                                       "RepoDigests": ["python@" + job._BASE],
                                       "RootFS": {"Type": "layers", "Layers": list(job._LAYERS)}}]).encode()
            if args[4] == "create":
                return 0, ident.encode()
            if args[4] == "container":
                return 0, b'[{"Mounts":[]}]'
            if args[4] in {"rm", "ps"}:
                return 0, b""
            self.fail("backend attempted to start a container after policy drift")

        with (patch.object(docker_batch, "socket_identity", return_value="test-socket"),
              patch.object(docker_batch.ProjectTests, "docker", side_effect=transport)):
            with self.assertRaisesRegex(ValueError, "isolation policy"):
                asyncio.run(job.run(self.workspace, "job.sh", ["input.txt"], 15, plan["run_sha256"]))
        self.assertEqual([args[0] for args in calls], ["image", "create", "container", "rm", "ps"])
        self.assertEqual(calls[-2], ["rm", "--force", ident])

    @unittest.skipUnless(os.environ.get("XENTECK_BASH_JOB_TEST") == "1", "requires native local Docker")
    def test_native_bash_streams_scratch_result_preserves_inputs_and_cleans_deadline(self):
        plan = self.plan()
        passed = self.cli("run", "--approve", plan["run_sha256"], "--stream")
        self.assertEqual(passed.returncode, 0, passed.stderr)
        events = [json.loads(line) for line in passed.stdout.splitlines()]
        self.assertEqual(events[-1]["type"], "result")
        self.assertTrue(events[-1]["container_removed"])
        self.assertEqual(events[-1]["exit_code"], 0)
        self.assertEqual("".join(x["text"] for x in events[:-1]), "scratch: fixture input\n")
        self.write("job.sh", "printf 'expected failure\\n'\nexit 7\n")
        stale = self.cli("run", "--approve", plan["run_sha256"])
        self.assertEqual(stale.returncode, 3, stale.stderr)
        self.assertEqual(stale.stdout, "")
        failed = self.cli("run", "--approve", self.plan()["run_sha256"])
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertEqual(json.loads(failed.stdout)["exit_code"], 7)
        self.write("job.sh", "printf 'waiting\\n'\nsleep 25\n")
        timeout = ("--timeout", "5")
        limited = self.cli("run", "--approve", self.plan(*timeout)["run_sha256"], "--stream", *timeout)
        self.assertEqual(limited.returncode, 2, limited.stderr)
        self.assertIn("waiting", limited.stdout)
        self.assertNotIn('"type": "result"', limited.stdout)
        check = subprocess.run(["/usr/bin/docker", "ps", "-aq", "--filter", "label=" + job._LABEL + "=v1"],
                               capture_output=True, text=True, timeout=8, check=True)
        self.assertEqual(check.stdout, "")
        self.assertEqual((self.path / "input.txt").read_text(), "fixture input\n")
        self.assertEqual({p.name for p in self.path.iterdir()}, {"input.txt", "job.sh", "unselected.txt"})
        print("Real Docker ran reviewed Bash with streamed scratch output, distinct failure, deadline and cleanup")
