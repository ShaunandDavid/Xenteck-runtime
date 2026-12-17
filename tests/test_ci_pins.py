"""Every action the CI workflow uses is pinned by commit (run plan v7 item 16).

Pass line: "Every action the CI workflows use is pinned to a full 40-character commit SHA, with the
tag it stands for named beside it; a tag or branch reference is reported."

Why: a tag such as actions/checkout@v4 can be moved by whoever controls that repository, and the
next run would execute whatever it points to then. A commit SHA cannot be moved. The SHAs were read
from this repository's own hosted CI logs ("Download action repository 'actions/checkout@v4'
(SHA:...)") on 2026-12-17, so each pin is exactly what the tags already ran.
"""
from pathlib import Path
import re
import unittest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$")
PINNED = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}")
TAG_NOTE = re.compile(r"\s+#\s+v[0-9]+\b")


def problems(text):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        match = USES.match(line)
        if not match:
            continue
        reference, rest = match.groups()
        if reference.startswith("./"):
            continue  # an action in this repository is pinned by the commit that runs it
        if not PINNED.fullmatch(reference):
            found.append(f"line {number}: {reference} is not pinned to a commit")
        elif not TAG_NOTE.match(rest):
            found.append(f"line {number}: {reference} does not name the tag it stands for")
    return found


class ActionPins(unittest.TestCase):
    def test_every_action_is_pinned_by_commit(self):
        files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
        self.assertTrue(files)
        uses = 0
        for path in files:
            text = path.read_text(encoding="utf-8")
            uses += sum(1 for line in text.splitlines() if USES.match(line))
            self.assertEqual(problems(text), [], path.name)
        self.assertGreater(uses, 0)
        print("Every action the CI workflows use is pinned to a full 40-character commit SHA, with the tag it "
              "stands for named beside it; a tag or branch reference is reported.")

    def test_a_tag_or_branch_reference_is_reported(self):
        sha = "11d5960a326750d5838078e36cf38b85af677262"
        self.assertEqual(problems(f"      - uses: actions/checkout@{sha} # v4\n"), [])
        self.assertEqual(problems("      - uses: ./local-action\n"), [])
        for line in ("      - uses: actions/checkout@v4\n", "      - uses: actions/checkout@main\n",
                     f"      - uses: actions/checkout@{sha[:7]} # v4\n", f"      - uses: actions/checkout@{sha}\n"):
            with self.subTest(line=line.strip()):
                self.assertEqual(len(problems(line)), 1)


if __name__ == "__main__":
    unittest.main()
