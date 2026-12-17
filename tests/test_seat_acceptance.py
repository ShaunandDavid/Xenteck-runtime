"""The seat scoreboard is generated, never edited: it must match a fresh run of every probe."""
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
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


SOLID_PASS = ("Solid seat scoreboard: every row ran against the test room with the hold enrolled; every row "
              "whose tools have no room version yet is PARTIAL with its reason; the committed "
              "SEAT_SCOREBOARD_SOLID.md matches this run")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1" and os.getuid() != 0,
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class SolidScoreboard(unittest.TestCase):
    """Run plan v7 A5: the sixteen probes in the solid room (docs/SOLID_ROOM.md)."""

    maxDiff = None

    def test_committed_solid_scoreboard_matches_a_fresh_run_in_the_test_room(self):
        text, results = seat_acceptance.table(solid=True)
        passed = [number for number, _, result in results if result.status == seat_acceptance.PASS]
        print(f"Solid seat scoreboard: {len(passed)} of {len(results)} rows pass ({', '.join(map(str, passed))})")
        for number, _, result in results:
            if number in seat_acceptance.ROOM_PENDING:
                with self.subTest(row=number):
                    self.assertEqual(result.status, seat_acceptance.PARTIAL)
                    self.assertTrue(result.detail.startswith(seat_acceptance.ROOM_PENDING[number]), result.detail)
        ungoverned = [(number, result.hold) for number, _, result in results if not result.governed]
        self.assertEqual(ungoverned, [], "every solid scoreboard row must run with the governance hold enrolled")
        self.assertEqual(seat_acceptance.SCOREBOARD_SOLID.read_text(), text,
                         "docs/SEAT_SCOREBOARD_SOLID.md is out of date: run 'python tests/seat_acceptance.py --solid "
                         "--write' against a test room and commit the result with the change.")
        print(SOLID_PASS)


ROW2_PASS = ("Solid row 2: the room account itself answered for python, node, bash and PowerShell; with one of "
             "them taken off its PATH the row is PARTIAL and names it.")


def without_pwsh(original):
    """Rig.sh, but every command the test sends the room first takes pwsh off the room account's PATH:
    the PATH becomes a folder in the row's own room workspace holding links to python3, node and bash
    as the room's own PATH finds them, and nothing else."""
    prefix = ('d="$PWD/.path-without-pwsh"; mkdir -p "$d"; for n in python3 node bash; do '
              'p="$(command -v "$n")" && ln -sf "$p" "$d/$n"; done; export PATH="$d"; ')

    async def sh(rig, command):
        return await original(rig, prefix + command)
    return sh


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM") == "1" and os.getuid() != 0,
                     "requires a test room: sudo bash scripts/test_room.sh up DIR USER, then source DIR/room.env")
class SolidRowTwo(unittest.TestCase):
    """Run plan v8 item 17 (C1). Found by the attended chat's check on 2026-12-17: the solid board's
    row 2 passed on a room whose account had no pwsh at all, because it read the host guide's recipe
    and never asked the room.

    Pass line: the room account itself answered for python, node, bash and PowerShell; with one of
    them taken off its PATH the row is PARTIAL and names it."""

    def test_the_room_account_answers_for_each_language(self):
        asked = []
        original = seat_acceptance.Rig.sh

        async def sh(rig, command):
            asked.append(command)
            return await original(rig, command)
        with mock.patch.object(seat_acceptance.Rig, "sh", sh):
            result = asyncio.run(seat_acceptance.measure(2, solid=True))
        print(f"Solid row 2, the room as it is: {result.status}: {result.detail}")
        self.assertEqual(result.status, seat_acceptance.PASS, result.detail)
        self.assertEqual(result.detail, "docs/SEAT_HOST.md, Layout C; asked of the room account over the room "
                         "channel; python: yes; node: yes; bash: yes; powershell: yes")
        # Each language was asked of the room, by the program's own name.
        self.assertEqual([program for _, program, _ in seat_acceptance.ROOM_LANGUAGES],
                         ["python3", "node", "bash", "pwsh"])
        for (_, program, command), sent in zip(seat_acceptance.ROOM_LANGUAGES, asked, strict=True):
            self.assertIn(command, sent)
            self.assertIn(f"command -v {program} ", sent)
        self.assertEqual(result.hold, "yes (no task runs in this row)")

        with mock.patch.object(seat_acceptance.Rig, "sh", without_pwsh(original)):
            short = asyncio.run(seat_acceptance.measure(2, solid=True))
        print(f"Solid row 2, pwsh taken off the room's PATH: {short.status}: {short.detail}")
        self.assertEqual(short.status, seat_acceptance.PARTIAL, short.detail)
        self.assertEqual(short.detail, "docs/SEAT_HOST.md, Layout C; asked of the room account over the room "
                         "channel; python: yes; node: yes; bash: yes; powershell: no (pwsh is not on the room "
                         "account's PATH)")
        print(ROW2_PASS)


class RoomLanguages(unittest.TestCase):
    """The solid row 2's reading of the room's answers (no room needed: the room is a stand-in that
    answers as a room would). A language is yes only when the room printed the answer that language
    computed; anything else is no, named with what the room said."""

    def ask(self, answers):
        sent = []

        async def sh(command):
            sent.append(command)
            program = next(p for _, p, _ in seat_acceptance.ROOM_LANGUAGES if f"command -v {p} " in command)
            return answers.get(program, "")
        return asyncio.run(seat_acceptance.room_languages(sh)), sent

    def test_every_language_that_answered_is_yes(self):
        parts, sent = self.ask({"python3": "python 42\n", "node": "node 42\n", "bash": "bash 42\n",
                                "pwsh": "powershell 42\n"})
        self.assertEqual(parts, [("python", True, None), ("node", True, None), ("bash", True, None),
                                 ("powershell", True, None)])
        self.assertEqual(len(sent), 4)
        for command in sent:  # the room computes the answer: the command never holds it
            self.assertNotIn("42", command)

    def test_a_program_not_on_the_room_path_is_named(self):
        parts, _ = self.ask({"python3": "python 42\n", "node": seat_acceptance.NOT_ON_PATH + "\n",
                             "bash": "bash 42\n", "pwsh": seat_acceptance.NOT_ON_PATH + "\n"})
        self.assertEqual(parts, [("python", True, None), ("node", False, "node is not on the room account's PATH"),
                                 ("bash", True, None),
                                 ("powershell", False, "pwsh is not on the room account's PATH")])
        self.assertEqual(seat_acceptance.outcome(parts).status, seat_acceptance.PARTIAL)

    def test_a_program_that_ran_without_its_answer_is_no(self):
        parts, _ = self.ask({"python3": "Traceback (most recent call last):\n  boom\n", "node": "node 41\n",
                             "bash": "", "pwsh": "python 42\n"})
        self.assertEqual(parts, [
            ("python", False, "python3 ran on the room without its answer: Traceback (most recent call last):"),
            ("node", False, "node ran on the room without its answer: node 41"),
            ("bash", False, "bash ran on the room without its answer: no output"),
            ("powershell", False, "pwsh ran on the room without its answer: python 42")])
        self.assertEqual(seat_acceptance.outcome(parts).status, seat_acceptance.FAIL)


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
        self.assertIn("controlled browser: no (BrowserError: the browser exited with status 1 while starting)",
                      result.detail)
        self.assertIn("web search by the seat: yes", result.detail)


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0 and seat_acceptance.installed_browser()
                     and shutil.which("sleep"), "needs Linux, a non-root user, a Chrome or Chromium and sleep(1)")
class SilentFirstStartOfRowTen(unittest.TestCase):
    """Row 10 failed a ninth time in hosted CI (2026-12-16, pull_request run 49834004164) with
    "the browser did not answer within 30 seconds of starting"; in that job the next start took
    about 23 s and later ones about 1 s. Pass line: when the browser's first start stays silent,
    row 10 still passes, its text is unchanged, and stderr says the browser was started again.

    The class name sorts after Scoreboard on purpose: unittest runs this module's classes in name
    order, so the scoreboard's row 10 stays the first real browser start of a CI test job and
    meets a cold runner with both of its starts, as an operator's first page would."""

    def test_row_10_passes_when_the_first_start_stays_silent(self):
        import xenteck.seat_browser as seat_browser
        with TemporaryDirectory() as root:
            wrapper = Path(root) / "silent-once"
            wrapper.write_text(f'#!/bin/sh\nif [ ! -e {root}/first ]; then : > {root}/first; '
                               f'exec {shutil.which("sleep")} 60; fi\nexec {seat_acceptance.installed_browser()} "$@"\n')
            wrapper.chmod(0o755)
            err = io.StringIO()
            with mock.patch.dict(os.environ, {"XENTECK_SEAT_BROWSER": str(wrapper)}), \
                    mock.patch.object(seat_browser, "STARTS", (1, seat_browser.STARTS[1])), redirect_stderr(err):
                result = asyncio.run(seat_acceptance.measure(10))
            self.assertTrue((Path(root) / "first").exists())
        self.assertEqual(result.status, seat_acceptance.PASS, result.detail)
        self.assertIn("controlled browser: yes (headless Chromium ran the page's script", result.detail)
        self.assertIn("Row 10: the browser's first start stayed silent for 1 seconds; it was stopped and the "
                      "browser started once more; the second start read the page\n", err.getvalue())
        print("Row 10 passed with a browser whose first start stayed silent: it was started once more")


class CleanMachineRepeat(unittest.TestCase):
    """Found by repeating the seat guide on a clean machine (2026-12-15): with no browser
    installed, row 10's note blamed policy ("not granted by policy") instead of the missing
    browser, and the script exited 0 although a row was short of PASS.

    Pass lines: with no Chrome or Chromium, row 10 is not PASS and its note names the missing
    browser and how to supply one, while the web search part still reads yes; the script
    exits 1 unless every row passes, names the rows short of PASS on stderr, and still prints
    the table (and writes it with --write) either way."""

    def test_no_browser_on_path_or_in_the_variable_is_found_as_none(self):
        with TemporaryDirectory() as empty, mock.patch.dict(os.environ, {"PATH": empty}):
            os.environ.pop("XENTECK_SEAT_BROWSER", None)
            self.assertIsNone(seat_acceptance.installed_browser())

    @unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0,
                         "the seat runs only on Linux and refuses to run as root")
    def test_row_10_with_no_browser_names_the_missing_browser(self):
        with mock.patch.object(seat_acceptance, "installed_browser", return_value=None):
            result = asyncio.run(seat_acceptance.measure(10))
        self.assertEqual(result.status, seat_acceptance.PARTIAL)
        self.assertIn("controlled browser: no (no Chrome or Chromium on PATH or in XENTECK_SEAT_BROWSER, "
                      "so the seat has no browser.open tool)", result.detail)
        self.assertIn("web search by the seat: yes", result.detail)
        self.assertNotIn("not granted by policy", result.detail)

    @staticmethod
    def fake_table(*statuses):
        results = [(number, f"row {number}", seat_acceptance.Outcome(status, "detail"))
                   for number, status in enumerate(statuses, 1)]
        return "the table\n", results

    def run_main(self, argv, *statuses):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(seat_acceptance, "table", return_value=self.fake_table(*statuses)), \
                redirect_stdout(out), redirect_stderr(err):
            code = seat_acceptance.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_exit_code_is_0_only_when_every_row_passes(self):
        P, PART, F = seat_acceptance.PASS, seat_acceptance.PARTIAL, seat_acceptance.FAIL
        self.assertEqual(self.run_main([], P, P, P), (0, "the table\n", ""))
        self.assertEqual(self.run_main([], P, PART, P),
                         (1, "the table\n", "Not every row passes: 2 (PARTIAL)\n"))
        self.assertEqual(self.run_main([], F, P, PART),
                         (1, "the table\n", "Not every row passes: 1 (FAIL), 3 (PARTIAL)\n"))

    def test_write_still_writes_the_table_when_a_row_is_short_of_pass(self):
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "SEAT_SCOREBOARD.md"
            with mock.patch.object(seat_acceptance, "SCOREBOARD", target):
                code, out, _ = self.run_main(["--write"], seat_acceptance.PASS, seat_acceptance.PARTIAL)
            self.assertEqual((code, out, target.read_text()), (1, "the table\n", "the table\n"))


if __name__ == "__main__":
    unittest.main()
