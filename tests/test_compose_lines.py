"""Exact positional composition against a real committed text baseline."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_repository import GIT, git, initialize
from xenteck.checkout import (check_candidate, compose_reviews, export_bundle, materialize, prepare,
                              _merge_line_replacements)
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import MAX_FILE, Workspace

BASE = b"start\r\nfirst=1\r\n" + b"unchanged in both reviews\n" * 10 + b"second=2\nlast"
FIRST = BASE.replace(b"first=1", b"first=3")
SECOND = BASE.replace(b"second=2", b"second=4").replace(b"last", b"last edited")
MERGED = FIRST.replace(b"second=2", b"second=4").replace(b"last", b"last edited")
ROOT = Path(__file__).resolve().parents[1]


class PositionalLines(unittest.TestCase):
    def test_keeps_original_crlf_final_lf_choice_and_unicode(self):
        self.assertEqual(_merge_line_replacements("first\r\nlast", "début\r\nlast", "first\r\nfin"),
                         "début\r\nfin")
        for input_ in ("first\nlast", "first\r\nlast\n", "first\r\nextra\nlast"):
            with self.subTest(input_=input_), self.assertRaisesRegex(RepositoryError, "unchanged line"):
                _merge_line_replacements("first\r\nlast", input_, "first\r\nfin")
        with self.assertRaisesRegex(RepositoryError, "per-file size"):
            _merge_line_replacements("a\nb\n", "A" * (MAX_FILE - 4) + "\nb\n",
                                     "a\n" + "B" * (MAX_FILE - 4) + "\n")


@unittest.skipUnless(GIT, "requires trusted local Git")
class RealGitComposition(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = self.root / "source"
        source.mkdir()
        (source / "common.txt").write_bytes(BASE)
        (source / "other.txt").write_bytes(b"safe separate path\n")
        initialize(source)
        self.source = source
        self.commit = git(source, "rev-parse", "HEAD").strip().decode()
        self.repo = Repository(Workspace(source), GIT)

    async def review(self, tag, common, other=None):
        candidate = self.root / (tag + "-task")
        await prepare(self.repo, candidate, self.commit, ("other.txt", "common.txt"))
        (candidate / "workspace/common.txt").write_bytes(common)
        if other is not None:
            (candidate / "workspace/other.txt").write_bytes(other)
        artifact = self.root / (tag + ".json")
        report = await export_bundle(self.repo, candidate, artifact)
        return artifact, report["bundle_sha256"]

    async def pair(self, right=SECOND):
        primary, first_pin = await self.review("primary", FIRST)
        additional, second_pin = await self.review("secondary", right, b"different separate path\n")
        candidate = self.root / "primary-materialized"
        await materialize(self.repo, primary, candidate, first_pin)
        anchor = (await check_candidate(self.repo, primary, candidate, first_pin))["candidate_anchor"]
        report = self.root / "combined.json"
        return candidate, primary, first_pin, additional, second_pin, anchor, report

    def cli(self, *args):
        process = subprocess.run([sys.executable, "-B", "-m", "xenteck.checkout",
                                  "--source", str(self.source), *map(str, args)],
                                 env=os.environ | {"PYTHONPATH": str(ROOT / "src")},
                                 capture_output=True, text=True, timeout=25)
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    async def test_real_cli_matches_independent_git_merge_and_keeps_inputs(self):
        first, primary, pin, additional, extra_pin, anchor, target = await self.pair()
        previous = primary.read_bytes(), additional.read_bytes(), (first / "workspace/common.txt").read_bytes()
        index = (self.source / ".git/index").read_bytes()
        result = self.cli("--destination", target, "compose-reviews", primary, "--expect", pin,
                          "--candidate", first, "--candidate-anchor", anchor, "--additional", additional,
                          "--additional-sha256", extra_pin, "--line-merge", "common.txt")
        self.assertEqual(result["line_composed_paths"], ["common.txt"])
        self.assertEqual(result["changed_paths"], ["common.txt", "other.txt"])
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse(result["source_modified"])
        combined = self.cli("verify-bundle", target, "--expect", result["bundle_sha256"])
        self.assertEqual(combined["review"]["changes"][0]["candidate"].encode(), MERGED)
        materialized = self.root / "combined-candidate"
        self.cli("--destination", materialized, "materialize", target, "--approve", result["bundle_sha256"])
        base, a, b = (self.root / name for name in ("git-base", "git-a", "git-b"))
        for path, data in ((base, BASE), (a, FIRST), (b, SECOND)):
            path.write_bytes(data)
        independent = git(self.source, "merge-file", "--stdout", "--", str(a), str(base), str(b))
        self.assertEqual(independent, MERGED)
        self.assertEqual((materialized / "workspace/common.txt").read_bytes(), independent)
        self.assertEqual((materialized / "workspace/other.txt").read_bytes(), b"different separate path\n")
        self.assertEqual(previous, (primary.read_bytes(), additional.read_bytes(),
                                    (first / "workspace/common.txt").read_bytes()))
        self.assertEqual((self.source / ".git/index").read_bytes(), index)
        self.assertEqual((self.source / "common.txt").read_bytes(), BASE)
        self.assertEqual(git(self.source, "rev-parse", "HEAD").strip().decode(), self.commit)
        print("Real Git independently agreed with an exact same-file composition; source and reviews stayed unchanged")

    async def test_requires_the_exact_shared_changed_paths(self):
        inputs = await self.pair()
        for selected, message in (((), "same path"), (("other.txt",), "all shared"),
                                  (("common.txt", "other.txt"), "all shared"),
                                  (("common.txt", "common.txt"), "distinct"),
                                  (("../common.txt",), "distinct")):
            with self.subTest(selected=selected), self.assertRaisesRegex((RepositoryError, ValueError), message):
                await compose_reviews(self.repo, *inputs, line_merge=selected)
            self.assertFalse(inputs[-1].exists())

    async def test_same_line_conflict_including_identical_change_refuses_whole_bundle(self):
        inputs = await self.pair(FIRST.replace(b"second=2", b"second=4"))
        with self.assertRaisesRegex(RepositoryError, "same baseline line"):
            await compose_reviews(self.repo, *inputs, line_merge=("common.txt",))
        self.assertFalse(inputs[-1].exists())

    async def test_stale_source_candidate_and_review_cannot_publish(self):
        inputs = await self.pair()
        selected = inputs[0] / "workspace/common.txt"
        original = selected.read_bytes()
        selected.write_bytes(b"stale candidate")
        with self.assertRaisesRegex(RepositoryError, "bytes differ"):
            await compose_reviews(self.repo, *inputs, line_merge=("common.txt",))
        selected.write_bytes(original)
        additional = inputs[3]
        raw = additional.read_bytes()
        additional.write_bytes(raw + b" ")
        with self.assertRaisesRegex(RepositoryError, "fingerprint"):
            await compose_reviews(self.repo, *inputs, line_merge=("common.txt",))
        additional.write_bytes(raw)
        (self.source / "other.txt").write_bytes(b"outside edit\n")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await compose_reviews(self.repo, *inputs, line_merge=("common.txt",))
        self.assertFalse(inputs[-1].exists())
