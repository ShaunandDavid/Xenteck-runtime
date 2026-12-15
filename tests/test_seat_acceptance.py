"""The seat scoreboard is generated, never edited: it must match a fresh run of every probe."""
import asyncio
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0,
                     "the seat shell runs only on Linux and refuses to run as root")
class Scoreboard(unittest.TestCase):
    maxDiff = None

    def test_committed_scoreboard_matches_a_fresh_run(self):
        text, results = seat_acceptance.table()
        passed = [number for number, _, result in results if result.status == seat_acceptance.PASS]
        print(f"Seat scoreboard: {len(passed)} of {len(results)} rows pass ({', '.join(map(str, passed))})")
        committed = seat_acceptance.SCOREBOARD.read_text()
        self.assertEqual(committed, text, "docs/SEAT_SCOREBOARD.md is out of date: run "
                         "'python tests/seat_acceptance.py --write' and commit the result with the change. "
                         "Never turn a PASS row into anything else.")
        # The plan's done line: every row at PASS with the governance hold enrolled.
        ungoverned = [(number, result.hold) for number, _, result in results if not result.governed]
        self.assertEqual(ungoverned, [], "every scoreboard row must run with the governance hold enrolled")
        print("Every scoreboard row ran with the governance hold enrolled and left no lease open")


@unittest.skipUnless(seat_acceptance.Ed25519PrivateKey is not None, "needs the approval extra")
class HoldRecord(unittest.TestCase):
    """The scoreboard's hold column reads the coordinator's own store. These controls show it
    is not vacuous: it fails a row whose work never went through the coordinator, a row that
    left a lease open, a row that left a hold in effect, and a row with no coordinator."""

    def setUp(self):
        from xenteck.governance import HoldCoordinator
        self.tmp = TemporaryDirectory()
        private = Path(self.tmp.name) / "control"
        private.mkdir(mode=0o700)
        self.keys = [seat_acceptance.Ed25519PrivateKey.generate() for _ in range(2)]
        self.system = "c" * 32
        self.gate = HoldCoordinator.initialize(private / "hold.sqlite", self.system,
                                               *(k.public_key().public_bytes_raw() for k in self.keys))

    def tearDown(self):
        self.tmp.cleanup()

    def work(self, *lanes):
        for lane in lanes:
            self.gate.finish(self.gate.begin(lane))

    def test_settled_task_and_tool_leases_count_as_governed(self):
        self.work("worker", "tool", "tool")
        self.assertEqual(seat_acceptance.hold_record(self.gate), (True, "yes"))

    def test_work_that_never_took_a_lease_is_not_governed(self):
        governed, text = seat_acceptance.hold_record(self.gate)
        self.assertFalse(governed)
        self.assertEqual(text, "no: no task took a worker lease from the coordinator")
        self.work("worker")
        governed, text = seat_acceptance.hold_record(self.gate)
        self.assertFalse(governed)
        self.assertEqual(text, "no: no tool call took a lease from the coordinator")

    def test_a_lease_left_open_is_not_governed(self):
        self.work("worker", "tool")
        self.gate.begin("tool")
        self.assertEqual(seat_acceptance.hold_record(self.gate), (False, "no: 1 lease left active"))

    def test_a_hold_left_in_effect_is_not_governed(self):
        from uuid import uuid4
        import time
        from xenteck.governance import ControlCommand
        self.work("worker", "tool")
        command = ControlCommand(self.system, 0, "trigger", "threshold_reached", uuid4().hex, int(time.time()) + 45)
        self.gate.submit(command, self.keys[0].sign(command.signable()))
        self.assertEqual(seat_acceptance.hold_record(self.gate), (False, "no: a hold is still in effect"))

    def test_a_row_that_runs_no_task_says_so(self):
        self.assertEqual(seat_acceptance.hold_record(self.gate, tasks=False), (True, "yes (no task runs in this row)"))

    def test_no_coordinator_is_not_governed(self):
        self.assertEqual(seat_acceptance.hold_record(None),
                         (False, "no: the hold could not be enrolled (approval extra not installed)"))


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0 and shutil.which("false"),
                     "the seat runs only on Linux, refuses root, and this control needs false(1)")
class RowTenFailureNote(unittest.TestCase):
    """Row 10 failed twice in hosted CI with only "BrowserError" to show (the engine records
    the error's class, not its message). The probe now puts the browser's own fixed sentence
    in the row's note. Control: a "browser" that exits at once must read as that sentence."""

    def test_a_browser_that_stops_is_named_by_its_own_sentence(self):
        with mock.patch.dict(os.environ, {"XENTECK_SEAT_BROWSER": shutil.which("false")}):
            result = asyncio.run(seat_acceptance.measure(10))
        self.assertNotEqual(result.status, seat_acceptance.PASS)
        self.assertIn("controlled browser: no (BrowserError: the browser stopped while starting)", result.detail)
        self.assertIn("web search by the seat: yes", result.detail)


if __name__ == "__main__":
    unittest.main()
