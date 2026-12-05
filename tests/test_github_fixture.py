"""Operator-only offline GitHub metadata reader exercises real CLI controls."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.github_metadata_rehearsal import BRANCH, COMMIT, REPOSITORY, seed


class GitHubMetadataFixtures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bodies = seed(self.root)

    def cli(self, repo=REPOSITORY, branch=BRANCH, head=COMMIT, pr="1"):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "github-fixture", str(self.root),
                               "--repository", repo, "--pull", pr, "--branch", branch, "--head", head],
                              capture_output=True, text=True, timeout=10)

    def write(self, file):
        (self.root / f"{file}.json").write_text(json.dumps(self.bodies[file]))

    def test_projects_status_and_provenance_without_showing_titles_or_bodies(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        response = self.cli()
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["mode"], "offline_github_fixture")
        self.assertEqual(report["summary"], "pending_observed")
        self.assertEqual(report["pull"], {"number": 1, "state": "open", "draft": True})
        self.assertEqual(report["fixture_sha256"]["pull"], sha256(before["pull.json"]).hexdigest())
        self.assertNotIn("ignored narrative", response.stdout)
        self.assertNotIn("ignored workflow title", response.stdout)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})

    def test_denies_a_different_pull_head_and_wrong_repo_or_sha_in_run(self):
        for opts in ({"branch": "wrong/ref"}, {"repo": "other-lab/else"}, {"head": "b" * 40},
                     {"pr": "2"}, {"branch": "review/../bad"}, {"repo": "https://github.com/fixture"}):
            with self.subTest(opts=opts):
                response = self.cli(**opts)
                self.assertEqual((response.returncode, response.stdout), (2, ""))
        row = self.bodies["runs"]["workflow_runs"][0]
        for field, replacement in (("head_repository", {"full_name": "elsewhere/wrong"}),
                                   ("repository", {"full_name": "unrelated/wrong"}),
                                   ("head_sha", "b" * 40), ("head_branch", "other/branch")):
            original = row[field]
            row[field] = replacement
            self.write("runs")
            response = self.cli()
            self.assertEqual(response.returncode, 2)
            self.assertIn("workflow fixture does not match", response.stderr)
            row[field] = original

    def test_uncertain_pages_never_report_success_and_unknown_states_fail_closed(self):
        for rows, total, expected in (
            ((), 0, "no_runs_observed"),
            ((("completed", "success"),), 2, "incomplete_capture"),
            ((("completed", "neutral"),), 1, "completed_without_all_success"),
            ((("completed", "timed_out"),), 2, "non_success_observed"),
        ):
            seed(self.root, rows, total=total)
            self.assertEqual(json.loads(self.cli().stdout)["summary"], expected)
        for rows in ((("unrecognized", None),), (("queued", "success"),),
                     (("completed", None),), (("completed", "bogus"),),
                     (("completed", "success"),) * 21):
            seed(self.root, rows)
            response = self.cli()
            self.assertEqual((response.returncode, response.stdout), (2, ""))
        seed(self.root)
        data = self.root / "runs.json"
        obj = json.loads(data.read_text())
        obj["workflow_runs"][1]["id"] = obj["workflow_runs"][0]["id"]
        data.write_text(json.dumps(obj))
        self.assertEqual(self.cli().returncode, 2)

    def test_rejects_linked_oversized_invalid_or_nonprivate_fixture_bodies(self):
        path = self.root / "pull.json"
        original = path.read_bytes()
        path.write_bytes(b'{"number":1,"number":2}')
        self.assertEqual(self.cli().returncode, 2)
        path.write_bytes(b"x" * 65537)
        self.assertEqual(self.cli().returncode, 2)
        path.write_bytes(original)
        path.chmod(0o644)
        self.assertEqual(self.cli().returncode, 2)
        path.unlink()
        path.symlink_to(self.root / "runs.json")
        self.assertEqual(self.cli().returncode, 2)
        path.unlink()
        path.hardlink_to(self.root / "runs.json")
        self.assertEqual(self.cli().returncode, 2)
