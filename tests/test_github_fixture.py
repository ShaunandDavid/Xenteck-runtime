"""Operator-only offline GitHub metadata reader exercises real CLI controls."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.github_metadata_rehearsal import BRANCH, COMMIT, REPOSITORY, seed, seed_job


class GitHubMetadataFixtures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bodies = seed(self.root)

    def cli(self, repo=REPOSITORY, branch=BRANCH, head=COMMIT, pr="1", *, job_flags=()):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "github-fixture", str(self.root),
                               "--repository", repo, "--pull", pr, "--branch", branch, "--head", head, *job_flags],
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

    def job_flags(self, *, run=100, attempt=1, job=200, pin=None):
        if pin is None:
            pin = sha256((self.root / "job.json").read_bytes()).hexdigest()
        return ("--run", str(run), "--attempt", str(attempt), "--job", str(job), "--job-sha256", pin)

    def setup_job(self):
        self.bodies = seed(self.root, (("completed", "failure"),))
        self.bodies["job"] = seed_job(self.root)
        return self.bodies["job"]

    def test_failed_job_stage_is_bound_to_exact_run_attempt_pr_head_and_digest(self):
        job = self.setup_job()
        job["log"] = "private log with credential-looking fixture material"
        job["name"] = "private job name"
        job["steps"][1]["command"] = "private raw command"
        self.write("job")
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        result = self.cli(job_flags=self.job_flags())
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["observations"], [{"number": 2, "stage": "test", "conclusion": "failure"}])
        self.assertEqual(report["summary"], "non_success_steps_observed")
        self.assertEqual((report["run_id"], report["run_attempt"], report["job_id"]), (100, 1, 200))
        self.assertEqual(report["fixture_sha256"]["job"], sha256(before["job.json"]).hexdigest())
        self.assertFalse(report["cause_established"])
        self.assertNotIn("private", result.stdout)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.iterdir()})
        print("Offline CI projected one pinned failed test stage without exposing logs or inferring cause")

    def test_wrong_attempt_or_fixture_provenance_never_returns_partial_output(self):
        job = self.setup_job()
        off = [self.job_flags(run=1), self.job_flags(job=2), self.job_flags(attempt=2),
               self.job_flags(pin="b" * 64), ("--job", "200")]
        for flags in off:
            result = self.cli(job_flags=flags)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
        for key, replacement in (("fixture", "live"), ("head_sha", "b" * 40), ("head_branch", "other"),
                                 ("repository", "other/repo"), ("pull_number", True), ("pull_number", 2),
                                 ("run_attempt", 2), ("run_id", 101), ("id", True),
                                 ("conclusion", "success"), ("status", "queued")):
            with self.subTest(key=key, replacement=replacement):
                saved = job[key]
                job[key] = replacement
                self.write("job")
                result = self.cli(job_flags=self.job_flags())
                self.assertEqual((result.returncode, result.stdout), (2, ""))
                job[key] = saved
        self.write("job")
        self.assertEqual(self.cli(head="e" * 40, job_flags=self.job_flags()).returncode, 2)
        # A successful run is not selected for diagnosis even with matching job bytes.
        seed(self.root, (("completed", "success"),))
        self.assertEqual(self.cli(job_flags=self.job_flags()).returncode, 2)

    def test_unknown_and_incomplete_are_distinct_and_malformed_steps_refuse(self):
        job = self.setup_job()
        job["steps"][1]["name"] = "arbitrary private step label"
        self.write("job")
        report = json.loads(self.cli(job_flags=self.job_flags()).stdout)
        self.assertEqual(report["summary"], "unknown_stage_observed")
        self.assertEqual(report["observations"], [{"number": 2, "stage": "unknown", "conclusion": "failure"}])
        self.assertNotIn("private step label", json.dumps(report))
        job["total_steps"] = 3
        self.write("job")
        report = json.loads(self.cli(job_flags=self.job_flags()).stdout)
        self.assertEqual(report["summary"], "incomplete_capture")
        self.assertFalse(report["step_capture_complete"])
        job["total_steps"] = 2
        for key, values in (("number", (1, 3, True)), ("status", ("in_progress", None)),
                            ("conclusion", ("not-a-status", {}, None)), ("name", ("x" * 257, []))):
            for value in values:
                with self.subTest(key=key, value=value):
                    old = job["steps"][1][key]
                    job["steps"][1][key] = value
                    self.write("job")
                    result = self.cli(job_flags=self.job_flags())
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    job["steps"][1][key] = old
        job["steps"] = []
        job["total_steps"] = 0
        self.write("job")
        report = json.loads(self.cli(job_flags=self.job_flags()).stdout)
        self.assertEqual(report["summary"], "no_non_success_step_observed")
        self.assertFalse(report["cause_established"])

    def test_private_job_file_bounds_and_explicit_selection(self):
        self.setup_job()
        file = self.root / "job.json"
        pin = sha256(file.read_bytes()).hexdigest()
        flags = self.job_flags(pin=pin)
        file.chmod(0o644)
        self.assertEqual((self.cli(job_flags=flags).returncode, self.cli().returncode), (2, 0))
        file.unlink()
        file.symlink_to(self.root / "runs.json")
        self.assertEqual(self.cli(job_flags=flags).returncode, 2)
        file.unlink()
        file.hardlink_to(self.root / "runs.json")
        self.assertEqual(self.cli(job_flags=flags).returncode, 2)
        file.unlink()
        file.write_bytes(b"x" * 65537)
        file.chmod(0o600)
        self.assertEqual(self.cli(job_flags=self.job_flags()).returncode, 2)
        file.write_bytes(b'{"id":200,"id":200}')
        self.assertEqual(self.cli(job_flags=self.job_flags()).returncode, 2)
