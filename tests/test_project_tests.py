import asyncio
import contextlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

from scripts import fixture_session
from xenteck.engine import Engine
from xenteck.execution_receipt import read_receipt
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.project_tests import LABEL, MAX_OUTPUT, ProjectTests, _write_event
from xenteck.repository import Repository
from test_repository import GIT, initialize
from xenteck.sandbox import SandboxUnavailable
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "e" * 64
FILES = ["src/calc.py", "tests/test_calc.py"]
TEST_CODE = '''
import os
import socket
import unittest
from pathlib import Path
from calc import add

class TestProject(unittest.TestCase):
    def test_edited_file(self):
        self.assertEqual(add(2, 4), 6)

    def test_only_selected_files_and_no_egress(self):
        self.assertEqual(set(os.listdir('/fixture')), {'tests', 'src'})
        self.assertFalse(Path('/var/run/docker.sock').exists())
        self.assertFalse(Path('/fixture/.env').exists())
        self.assertIsNone(os.getenv('XT_TEST_LOCAL_SECRET'))
        with self.assertRaises(OSError):
            socket.create_connection(('192.0.2.1', 9), timeout=1)
        with self.assertRaises(OSError):
            Path('/fixture/src/calc.py').write_text('unwanted mutation')
'''


def fixture(root):
    (root / "src").mkdir()
    (root / "src/calc.py").write_text("def add(a, b): return a + b\n")
    (root / "tests").mkdir()
    (root / "tests/test_calc.py").write_text(TEST_CODE)
    (root / ".env").write_text("dummy fixture value")
    (root / "unselected.py").write_text("unselected fixture source")
    return Workspace(root)


class ProjectBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_changes_when_input_changes_and_rejects_stale_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            runner = ProjectTests("/usr/bin/docker", temp + "/not-a-socket", IMAGE)
            manifest, approved, _ = await runner.snapshot(workspace, FILES)
            self.assertEqual(set(manifest["files"]), set(FILES))
            self.assertEqual(approved, (await runner.snapshot(workspace, FILES[::-1]))[1])
            (root / "src/calc.py").write_text("def add(a, b): return a * b\n")
            with self.assertRaisesRegex(ValueError, "approval does not match"):
                await runner.run_tests(workspace, FILES, approved)
            with self.assertRaisesRegex(SandboxUnavailable, "socket"):
                await runner.run_tests(workspace, FILES, (await runner.snapshot(workspace, FILES))[1])

    async def test_manifest_denies_symlinks_private_paths_and_non_python(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "link.py").symlink_to("unselected.py")
            runner = ProjectTests("/usr/bin/docker", "/var/run/docker.sock", IMAGE)
            for path in (".env", ".git/test.py", "../private.py", "tests/./test_calc.py", "--other.py"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    await runner.snapshot(workspace, FILES + [path])
            with self.assertRaises(OSError):
                await runner.snapshot(workspace, FILES + ["link.py"])
            with self.assertRaises(ValueError):
                await runner.snapshot(workspace, FILES + [FILES[0]])


class ProjectStreamUnitTests(unittest.IsolatedAsyncioTestCase):
    async def test_chunks_arrive_before_exit_and_preserve_unicode(self):
        runner = ProjectTests("/usr/bin/docker", "/var/run/docker.sock", IMAGE)
        started = asyncio.Event()
        log = []

        async def received(chunk):
            log.append(chunk)
            started.set()

        code = ("import os,time; os.write(1, bytes.fromhex('6c697665203ac3')); time.sleep(.3); "
                "os.write(1, bytes.fromhex('a91b5b324a'))")
        task = asyncio.create_task(runner.docker([sys.executable, "-I", "-c", code], 128, on_output=received))
        try:
            await asyncio.wait_for(started.wait(), 5)
            self.assertFalse(task.done())
            self.assertEqual("".join(log), "live :")
            status, output = await task
            self.assertEqual(status, 0)
            self.assertEqual("".join(log), output.decode("utf-8"))
            self.assertEqual("".join(log), "live :é\x1b[2J")
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async def test_full_consumer_pipe_can_be_cancelled_without_waiting_for_read(self):
        reader, writer = os.pipe()
        try:
            os.set_blocking(writer, False)
            while True:
                try:
                    os.write(writer, b"x" * 4096)
                except BlockingIOError:
                    break
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(.1):
                    await _write_event(writer, {"type": "output", "text": "blocked"})
        finally:
            os.close(reader)
            os.close(writer)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires a preloaded fixture image")
class ProjectContainerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.runner = ProjectTests(shutil.which("docker"), "/var/run/docker.sock",
                                   os.environ["XENTECK_TEST_SANDBOX_IMAGE"], timeout=25)

    def containers(self, *args):
        return subprocess.check_output(self.runner.base() + [
            "ps", "--quiet", "--filter", f"label={LABEL}", *args], timeout=5).splitlines()

    async def test_approved_cli_runs_real_tests_and_detects_regression(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "project"
            root.mkdir()
            receipts = Path(temp) / "receipts"
            receipts.mkdir(mode=0o700)
            fixture(root)
            cli = [sys.executable, "-m", "xenteck.cli", "project-tests"]
            cmd = [*cli, "--workspace", str(root), "--image", self.runner.image]
            env = os.environ | {"XT_TEST_LOCAL_SECRET": "local dummy not mounted"}
            for expected in (0, 1):
                with self.subTest(exit_code=expected):
                    approved = json.loads(subprocess.check_output(cmd + FILES, env=env, timeout=8))["snapshot"]
                    call = subprocess.run(cmd + ["--approve", approved, "--receipt-dir", str(receipts / str(expected)),
                                                 *FILES], env=env, capture_output=True, timeout=35)
                    self.assertEqual(call.returncode, expected, call.stdout + call.stderr)
                    self.assertIn("Ran 2 tests", json.loads(call.stdout)["output"])
                    self.assertEqual(self.containers("--all"), [])
                    (root / "src/calc.py").write_text("def add(a, b): return a * b\n")
            compared = json.loads(subprocess.check_output(
                [*cli, "compare-receipts", str(receipts), "0", "1"], env=env, timeout=8))
            self.assertEqual(compared["snapshot_relation"], "different_snapshot")
            self.assertEqual(compared["outcome_comparison"], "passed_to_failed")

    async def test_streamed_cli_reports_result_and_ctrl_c_after_live_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "project"
            project.mkdir()
            fixture(project)
            target = project / "tests/test_calc.py"
            receipt_store = root / "receipts"
            receipt_store.mkdir(mode=0o700)
            cmd = [sys.executable, "-m", "xenteck.cli", "project-tests", "--workspace", str(project),
                   "--image", self.runner.image]
            for cancel, delay in ((False, 0), (True, 60)):
                with self.subTest(cancel=cancel):
                    target.write_text(
                        "import time, unittest\nclass StreamTest(unittest.TestCase):\n"
                        "    def test_live(self):\n"
                        "        print('XT-live é ' + chr(27) + '[2J', flush=True)\n"
                        f"        time.sleep({delay})\n")
                    approved = json.loads(await asyncio.to_thread(
                        subprocess.check_output, cmd + FILES, timeout=8))["snapshot"]
                    receipt = receipt_store / f"receipt-{cancel}"
                    proc = await asyncio.create_subprocess_exec(
                        *cmd, "--stream", "--approve", approved, "--receipt-dir", str(receipt), *FILES,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    parts = []
                    try:
                        async with asyncio.timeout(20):
                            while "XT-live é" not in "".join(parts):
                                raw = await proc.stdout.readline()
                                self.assertTrue(raw, "stream ended before fixture output")
                                self.assertNotIn(b"\x1b", raw)
                                record = json.loads(raw)
                                self.assertEqual(record["type"], "output", record)
                                parts.append(record["text"])
                        if cancel:
                            self.assertEqual(read_receipt(receipt)["state"], "incomplete")
                            inventory = json.loads(await asyncio.to_thread(subprocess.check_output,
                                [*cmd[:4], "receipts", str(receipt_store)], timeout=6))
                            self.assertEqual(inventory["counts"]["incomplete"], 1)
                            status = json.loads(await asyncio.to_thread(subprocess.check_output,
                                [sys.executable, "-m", "xenteck.cli", "project-tests", "status",
                                 str(receipt), "--observe-docker"], timeout=6))
                            self.assertEqual(status["backend_observation"],
                                             {"state": "observed", "container_state": "running"})
                            self.assertIsNone(proc.returncode)
                            proc.send_signal(signal.SIGINT)
                        remaining, errors = await asyncio.wait_for(proc.communicate(), 12)
                        terminal = json.loads(remaining.splitlines()[-1])
                        expected = ({"type": "cancelled", "exit_code": 130} if cancel else
                                    {"type": "result", "exit_code": 0, "snapshot": approved})
                        self.assertEqual(terminal, expected, errors)
                        self.assertEqual(proc.returncode, expected["exit_code"], errors)
                        saved = read_receipt(receipt)
                        self.assertEqual(saved["state"], "cancelled" if cancel else "passed")
                        self.assertEqual(saved["exit_code"], expected["exit_code"])
                        self.assertGreater(saved["observed_utf8_bytes"], 0)
                        inventory = json.loads(await asyncio.to_thread(subprocess.check_output,
                            [*cmd[:4], "receipts", str(receipt_store)], timeout=6))
                        indexed = next(r for r in inventory["receipts"] if r["receipt"] == receipt.name)
                        self.assertEqual((indexed["state"], indexed["run_id"]), (saved["state"], saved["run_id"]))
                        self.assertEqual(self.containers("--all"), [])
                    finally:
                        if proc.returncode is None:
                            proc.send_signal(signal.SIGINT)
                            await asyncio.wait_for(proc.wait(), 12)

    async def test_reconciles_actual_streamed_pass_and_regression_with_durable_receipts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, private = root / "project", root / "private"
            project.mkdir()
            private.mkdir(mode=0o700)
            fixture(project)
            cli = [sys.executable, "-m", "xenteck.cli", "project-tests"]
            run = [*cli, "--workspace", str(project), "--image", self.runner.image]
            approvals = []
            for scenario, expected in (("baseline", 0), ("regression", 1)):
                if expected:
                    (project / FILES[0]).write_text("def add(a, b): return a * b\n")
                    refused = await asyncio.to_thread(subprocess.run,
                        [*run, "--stream", "--approve", approvals[0],
                         "--receipt-dir", str(private / "stale"), *FILES], capture_output=True, timeout=10)
                    self.assertEqual(refused.returncode, 2, refused.stderr)
                    self.assertEqual(json.loads(refused.stdout)["type"], "error")
                    self.assertIn("approval does not match", json.loads(refused.stdout)["message"])
                    self.assertFalse((private / "stale").exists())
                    self.assertEqual(self.containers("--all"), [])
                preview = await asyncio.to_thread(subprocess.check_output, [*run, *FILES], timeout=8)
                pin = json.loads(preview)["snapshot"]
                approvals.append(pin)
                receipt, transcript = private / scenario, private / f"{scenario}.jsonl"
                transcript.touch(mode=0o600)
                with transcript.open("wb") as capture:
                    result = await asyncio.to_thread(subprocess.run,
                        [*run, "--stream", "--approve", pin, "--receipt-dir", str(receipt), *FILES],
                        stdout=capture, stderr=subprocess.PIPE, timeout=35)
                self.assertEqual(result.returncode, expected, result.stderr)
                events = [json.loads(line) for line in transcript.read_bytes().splitlines()]
                self.assertEqual(events[-1], {"type": "result", "snapshot": pin, "exit_code": expected})
                output = "".join(event["text"] for event in events[:-1])
                self.assertIn("Ran 2 tests", output)
                if expected:
                    self.assertIn("FAIL: test_edited_file", output)
                self.assertEqual("FAILED (failures=1)" in output, bool(expected))
                reopened = json.loads(await asyncio.to_thread(subprocess.check_output,
                    [*cli, "verify-stream", str(receipt), str(transcript)], timeout=8))
                self.assertEqual(reopened, {"status": "stream_matches_receipt",
                    "receipt_state": "failed" if expected else "passed", "exit_code": expected,
                    "observed_utf8_bytes": len(output.encode()), "independent_run_identity_verified": False})
                self.assertEqual(self.containers("--all"), [])
            compared = json.loads(await asyncio.to_thread(subprocess.check_output,
                [*cli, "compare-receipts", str(private), "baseline", "regression"], timeout=8))
            self.assertEqual((compared["run_relation"], compared["snapshot_relation"], compared["outcome_comparison"]),
                             ("different_run_ids", "different_snapshot", "passed_to_failed"))
            mismatch = await asyncio.to_thread(subprocess.run,
                [*cli, "verify-stream", str(private / "baseline"), str(private / "regression.jsonl")],
                capture_output=True, timeout=8)
            self.assertEqual((mismatch.returncode, mismatch.stdout), (2, b""))
            print("Real Python streams matched durable passed/failed receipts; stale approval and crossed stream refused")

    async def test_later_client_cancels_its_exact_active_fixture_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            project, private = root / "project", root / "private"
            project.mkdir()
            private.mkdir(mode=0o700)
            workspace = fixture(project)
            (project / FILES[1]).write_text(
                "import time, unittest\nclass SlowFixture(unittest.TestCase):\n"
                "    def test_wait(self):\n"
                "        print('fixed cancellation fixture is live', flush=True)\n"
                "        time.sleep(60)\n")
            _, pin, _ = await self.runner.snapshot(workspace, FILES)
            receipt = private / "session"
            ready = asyncio.Event()
            output = []

            async def collect(text):
                output.append(text)
                if "fixed cancellation fixture is live" in "".join(output):
                    ready.set()

            task = asyncio.create_task(self.runner.run_tests(workspace, FILES, pin,
                                                             on_output=collect, receipt_dir=receipt))
            watcher = asyncio.create_task(fixture_session.supervise(task, receipt, pin))
            status_cli = [sys.executable, "-m", "xenteck.cli", "project-tests", "status", str(receipt)]
            client = [sys.executable, "-c",
                      "import sys; from scripts.fixture_session import request; print(request(*sys.argv[1:]))",
                      str(receipt)]
            try:
                await asyncio.wait_for(ready.wait(), 15)
                self.assertFalse(task.done())
                live = json.loads(await asyncio.to_thread(subprocess.check_output,
                    [*status_cli, "--observe-docker"], timeout=6))
                self.assertEqual(live["state"], "incomplete")
                self.assertEqual(live["backend_observation"], {"state": "observed", "container_state": "running"})
                wrong = await asyncio.to_thread(subprocess.run, [*client, live["run_id"], "0" * 64],
                                                capture_output=True, timeout=6)
                self.assertNotEqual(wrong.returncode, 0)
                self.assertIn(b"cancellation identity does not match", wrong.stderr)
                self.assertFalse((receipt / fixture_session._NAME).exists())
                self.assertFalse(task.done())
                requested = await asyncio.to_thread(subprocess.check_output,
                    [*client, live["run_id"], pin], timeout=6)
                self.assertEqual(requested.strip(), b"requested")
                self.assertTrue(await asyncio.wait_for(watcher, 6))
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 10)
                saved = json.loads(await asyncio.to_thread(subprocess.check_output, status_cli, timeout=6))
                self.assertEqual((saved["run_id"], saved["snapshot"], saved["state"], saved["exit_code"]),
                                 (live["run_id"], pin, "cancelled", 130))
                self.assertGreater(saved["observed_utf8_bytes"], 0)
                marker = receipt / fixture_session._NAME
                before = marker.read_bytes()
                replay = await asyncio.to_thread(subprocess.check_output, [*client, live["run_id"], pin], timeout=6)
                self.assertEqual(replay.strip(), b"finished")
                self.assertEqual(marker.read_bytes(), before)
                self.assertEqual(self.containers("--all"), [])
                print("Independent client observed and cancelled one exact Docker session; replay refused and cleanup verified")
            finally:
                if not watcher.done():
                    watcher.cancel()
                if not task.done():
                    task.cancel()
                await asyncio.gather(watcher, task, return_exceptions=True)

    async def test_saved_recipe_runs_only_the_approved_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "work"
            project.mkdir()
            fixture(project)
            recipe = root / "tests.json"
            cmd = [sys.executable, "-m", "xenteck.cli", "project-tests", "recipe"]

            async def cli(*args):
                return await asyncio.to_thread(subprocess.run, cmd + list(map(str, args)),
                                               capture_output=True, text=True, timeout=35)

            saved = await cli("create", recipe, "--workspace", project, "--image", self.runner.image, *FILES)
            self.assertEqual(saved.returncode, 0, saved.stderr)
            preview = await cli("preview", recipe)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            digest = json.loads(preview.stdout)["snapshot"]
            initial = await cli("run", recipe, "--approve", digest)
            self.assertEqual(initial.returncode, 0, initial.stderr)
            self.assertIn("Ran 2 tests", json.loads(initial.stdout)["output"])
            (project / "src/calc.py").write_text("def add(a, b): return a * b\n")
            stale = await cli("run", recipe, "--approve", digest)
            self.assertEqual(stale.returncode, 2)
            self.assertIn("approval does not match", stale.stderr)
            preview = await cli("preview", recipe)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            fresh = await cli("run", recipe, "--approve", json.loads(preview.stdout)["snapshot"])
            self.assertEqual(fresh.returncode, 1, fresh.stderr)
            self.assertIn("Ran 2 tests", json.loads(fresh.stdout)["output"])
            self.assertEqual(self.containers("--all"), [])

    async def test_cancellation_removes_running_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import time, unittest\nclass TestSlow(unittest.TestCase):\n"
                "    def test_slow(self): time.sleep(60)\n")
            approved = (await self.runner.snapshot(workspace, FILES))[1]
            job = asyncio.create_task(self.runner.run_tests(workspace, FILES, approved))
            try:
                async with asyncio.timeout(10):
                    while not await asyncio.to_thread(self.containers):
                        if job.done():
                            await job
                            self.fail("test was not running")
                        await asyncio.sleep(0.1)
            finally:
                job.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await job
            self.assertTrue(job.cancelled())
            self.assertEqual(self.containers("--all"), [])

    async def test_excess_output_removes_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import unittest\nclass TestLoud(unittest.TestCase):\n"
                "    def test_loud(self): print('a' * 20_000)\n")
            approved = (await self.runner.snapshot(workspace, FILES))[1]
            chunks = []

            async def receive(text):
                chunks.append(text)

            with self.assertRaisesRegex(SandboxUnavailable, "output exceeded"):
                await self.runner.run_tests(workspace, FILES, approved, on_output=receive)
            self.assertGreater(len("".join(chunks)), 0)
            self.assertLessEqual(len("".join(chunks).encode()), MAX_OUTPUT)
            self.assertEqual(self.containers("--all"), [])

    @unittest.skipUnless(GIT, "requires trusted local Git")
    async def test_approved_runtime_patch_changes_real_test_outcome_and_can_be_undone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "repo"
            project.mkdir()
            workspace = fixture(project)
            ledger = Ledger(root / "events.sqlite")
            relative = "src/calc.py"
            original = "def add(a, b): return a - b\n"
            corrected = "def add(a, b): return a + b\n"
            await workspace.write(relative, original)
            initialize(project)
            repo = Repository(workspace, GIT)
            clean = await repo.inspect(relative)
            self.assertFalse(clean["working_content_changed"])

            async def run_expected(code):
                _, digest, _ = await self.runner.snapshot(workspace, FILES)
                result = await self.runner.run_tests(workspace, FILES, digest)
                self.assertEqual(result["exit_code"], code, result["output"])
                self.assertIn("Ran 2 tests", result["output"])

            async def edit(before, after):
                preview = await workspace.diff(relative, after)
                call = ToolCall("file.patch", {"path": relative, "old": before,
                                              "new": after, "expected_sha256": preview["sha256"]})
                provider = ScriptedProvider({0: (ModelEvent("tool", call=call), ModelEvent("done")),
                                             1: (ModelEvent("text", "Made the approved patch."), ModelEvent("done"))})
                identity = workspace.identity()
                task = ledger.create("Apply the fixture patch", scopes=("files:write",), workspace=identity)
                providers = ProviderRegistry({"fixture": provider})
                engine = Engine(ledger, providers, Broker(workspace.specs()), workspace=identity)
                self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
                self.assertEqual(await workspace.read(relative), before)
                operation = next(event["payload"]["operation"] for event in ledger.events(task)
                                 if event["kind"] == "tool_pending")
                reopened = Ledger(ledger.path)
                reopened.approve(task, operation, "allow", "operator")
                resumed = Engine(reopened, providers, Broker(workspace.specs()), workspace=identity)
                self.assertEqual((await resumed.run(task))["state"], "COMPLETE")
                self.assertEqual(await workspace.read(relative), after)

            await run_expected(1)
            await edit(original, corrected)
            await run_expected(0)
            self.assertTrue((await repo.inspect(relative))["working_content_changed"])
            await edit(corrected, original)
            await run_expected(1)
            self.assertEqual(await repo.inspect(relative), clean)
            self.assertEqual(self.containers("--all"), [])

    async def test_deadline_removes_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import time, unittest\nclass TestSlow(unittest.TestCase):\n"
                "    def test_slow(self): time.sleep(60)\n")
            runner = ProjectTests(self.runner.executable, self.runner.socket, self.runner.image, timeout=3)
            approved = (await runner.snapshot(workspace, FILES))[1]
            with self.assertRaisesRegex(SandboxUnavailable, "time limit"):
                await runner.run_tests(workspace, FILES, approved)
            self.assertEqual(self.containers("--all"), [])
