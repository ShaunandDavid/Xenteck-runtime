"""The terminal reveals one explicitly requested verified page at a time."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import bash_job, bash_recipe, bash_transcript
from xenteck.cli import build_runtime
from xenteck.workspace import Workspace

try:
    from textual import events
    from textual.widgets import Static, TabbedContent
    from xenteck.tui import Cockpit, TranscriptSelection, main
except ImportError:
    Cockpit = None


@unittest.skipUnless(Cockpit is not None, "requires optional Textual")
class TerminalBashTranscript(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        private, work = root / "private", root / "workspace"
        private.mkdir(mode=0o700)
        work.mkdir()
        (work / "job.sh").write_text("printf fixture\n")
        self.workspace = Workspace(work)
        recipe, receipt, self.capture = (private / name for name in ("job.json", "receipt.json", "stream.jsonl"))
        await bash_recipe.create(self.workspace, recipe, "job.sh", [], 5, bash_job._review)
        preview = await bash_recipe.preview(self.workspace, recipe, bash_job._review)
        self.output = "first [bold] \x1b α🙂\u202e" + "X" * 250 + "SECOND\n"
        fake = AsyncMock(return_value={"status": "bash_process_completed", "run_sha256": preview["run_sha256"],
                                       "exit_code": 7, "image_id": bash_job._AMD64,
                                       "output": self.output, "container_removed": True})
        final = await bash_recipe.run(self.workspace, recipe, preview["recipe_run_sha256"], bash_job._review,
                                      fake, receipt=receipt)
        del final["output"]
        rows = [{"type": "output", "text": self.output[i:i + 120]} for i in range(0, len(self.output), 120)]
        raw = "".join(json.dumps(x, ensure_ascii=True) + "\n" for x in rows + [{"type": "result", **final}]).encode()
        self.capture.write_bytes(raw)
        self.capture.chmod(0o600)
        self.selection = TranscriptSelection(str(receipt), str(self.capture), final["receipt_sha256"],
                                             sha256(raw).hexdigest())
        self.ledger, self.engine = build_runtime(root / "state.sqlite", self.workspace)
        self.task = self.ledger.create("unchanged", workspace=self.engine.workspace)
        self.app = Cockpit(self.ledger, self.engine, self.workspace, bash_transcript=self.selection)

    def view(self, part="text"):
        return str(self.app.query_one(f"#transcript-{part}", Static).render())

    async def open(self, pilot):
        await pilot.press("f2", *"/bash-transcript", "enter")
        await pilot.pause()
        self.assertEqual(self.app.query_one(TabbedContent).active, "bash-transcript-tab")

    async def act(self, pilot, button, *, wait=True):
        control = self.app.query_one(f"#transcript-{button}")
        for _ in range(30):
            if not control.has_class("-active"):
                break
            await asyncio.sleep(0.04)
        control.focus()
        await pilot.press("enter")
        if wait:
            await self.app.workers.wait_for_complete()
            await pilot.pause()

    async def test_focus_and_paging_make_no_backend_calls_or_state_changes(self):
        before = self.ledger.get(self.task), self.ledger.events(self.task), self.capture.read_bytes()
        with (patch("xenteck.bash_transcript.inspect", wraps=bash_transcript.inspect) as inspect,
              patch("subprocess.Popen", side_effect=AssertionError("unexpected child")),
              patch("socket.create_connection", side_effect=AssertionError("unexpected connection"))):
            async with self.app.run_test(size=(82, 29)) as pilot:
                await self.open(pilot)
                self.app.refresh_views()
                inspect.assert_not_called()
                self.assertEqual(self.view(), "")
                await self.act(pilot, "first")
                self.assertIn("[bold]", self.view())
                self.assertIn(r"\u001b", self.view())
                self.assertIn(r"\u202e", self.view())
                self.assertNotIn("SECOND", self.view())
                self.assertIn("exit 7", self.view("status"))
                first = json.loads(self.view())
                await self.act(pilot, "next")
                self.assertEqual(first + json.loads(self.view()), self.output)
                await self.act(pilot, "prev")
                self.assertEqual(json.loads(self.view()), first)
                self.app.query_one("#prompt").focus()
                await pilot.pause()
                self.assertEqual(self.view(), "")
                self.assertEqual(inspect.call_count, 3)
        self.assertEqual((self.ledger.get(self.task), self.ledger.events(self.task), self.capture.read_bytes()), before)
        print("Real Textual paged one exact escaped Bash transcript without contacting a backend")

    async def test_stale_capture_clears_previously_rendered_page(self):
        async with self.app.run_test(size=(100, 30)) as pilot:
            await self.open(pilot)
            await self.act(pilot, "first")
            self.capture.write_bytes(self.capture.read_bytes() + b"\n")
            await self.act(pilot, "next")
            self.assertEqual(self.view(), "")
            self.assertIn("unavailable, invalid, or changed", self.view("status"))

    async def test_inflight_output_not_restored_after_reload_or_app_blur(self):
        entered, release = threading.Event(), threading.Event()

        verify = bash_transcript.inspect

        def slow(*args, **kwargs):
            view = verify(*args, **kwargs)
            entered.set()
            if not release.wait(8):
                raise RuntimeError("test timed out")
            return view

        async with self.app.run_test(size=(100, 30)) as pilot:
            await self.open(pilot)
            with patch("xenteck.bash_transcript.inspect", side_effect=slow):
                await self.act(pilot, "first", wait=False)
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 4))
                    await pilot.press("f5")
                    self.assertEqual(self.view(), "")
                finally:
                    release.set()
                await self.app.workers.wait_for_complete()
            self.assertEqual(self.view(), "")
            await self.act(pilot, "first")
            self.assertIn("[bold]", self.view())
            self.app.post_message(events.AppBlur())
            await pilot.pause()
            self.assertEqual(self.view(), "")

    async def test_default_absent_and_cli_rejects_unpinned_selection_before_state_open(self):
        app = Cockpit(self.ledger, self.engine, self.workspace)
        async with app.run_test():
            self.assertFalse(app.query("#bash-transcript-tab"))
        with (patch("xenteck.tui.build_runtime") as runtime, patch("sys.stderr"),
              patch("xenteck.tui.os.umask")):
            with self.assertRaises(SystemExit) as invalid:
                main(["--workspace", str(self.workspace.root), "--db", "unused", "--bash-transcript",
                      self.selection.receipt, self.selection.capture, "not-a-pin", self.selection.capture_pin])
            self.assertEqual(invalid.exception.code, 2)
            runtime.assert_not_called()
