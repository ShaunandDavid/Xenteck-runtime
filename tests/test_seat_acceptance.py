"""The seat scoreboard is generated, never edited: it must match a fresh run of every probe."""
import os
from pathlib import Path
import sys
import unittest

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


if __name__ == "__main__":
    unittest.main()
