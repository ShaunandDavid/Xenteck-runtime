"""Validate private exact cancellation and no replay with generated receipts."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from scripts import fixture_session
from xenteck.execution_receipt import ExecutionReceipt, read_receipt
from xenteck.workspace import Workspace

_PIN = "a" * 64


class FixtureSession(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.work = root / "workspace"
        self.work.mkdir()
        self.receipt = ExecutionReceipt(root / "run", Workspace(self.work), _PIN)

    async def test_matching_request_cancels_once_and_cannot_replay_after_result(self):
        started = asyncio.Event()
        observed = []

        async def owned():
            try:
                started.set()
                await asyncio.Event().wait()
            finally:
                observed.append("owner_unwound")
                self.receipt.finish("cancelled")

        task = asyncio.create_task(owned())
        await started.wait()
        try:
            for run, digest in (("0" * 32, _PIN), (self.receipt.run_id, "0" * 64)):
                with self.assertRaisesRegex(ValueError, "identity"):
                    fixture_session.request(self.receipt.directory, run, digest)
            self.assertFalse((self.receipt.directory / fixture_session._NAME).exists())
            issue = (self.receipt.directory, self.receipt.run_id, _PIN)
            self.assertEqual(fixture_session.request(*issue), "requested")
            self.assertEqual(fixture_session.request(*issue), "already_requested")
            watchers = [fixture_session.supervise(task, self.receipt.directory, _PIN) for _ in range(2)]
            self.assertEqual(sorted(await asyncio.gather(*watchers)), [False, True])
            self.assertEqual(task.cancelling(), 1)
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertFalse(await fixture_session.supervise(task, self.receipt.directory, _PIN))
            self.assertEqual(fixture_session.request(*issue), "finished")
            self.assertEqual(read_receipt(self.receipt.directory)["state"], "cancelled")
            self.assertEqual(observed, ["owner_unwound"])
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_malformed_marker_is_not_a_stop_request(self):
        path = self.receipt.directory / fixture_session._NAME
        path.touch(mode=0o600)
        path.write_text('{"purpose":"not the expected request"}')
        task = asyncio.create_task(asyncio.Event().wait())
        try:
            with self.assertRaisesRegex(ValueError, "invalid fixture"):
                await fixture_session.supervise(task, self.receipt.directory, _PIN)
            self.assertFalse(task.done())
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_symlink_marker_is_not_a_stop_request(self):
        path = self.receipt.directory / fixture_session._NAME
        path.symlink_to(self.receipt.directory / "start.json")
        task = asyncio.create_task(asyncio.Event().wait())
        try:
            with self.assertRaises(OSError):
                await fixture_session.supervise(task, self.receipt.directory, _PIN)
            self.assertFalse(task.done())
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
