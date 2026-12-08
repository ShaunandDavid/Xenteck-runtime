"""Qualify exact Git review snapshots and the existing isolated test handoff."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from test_repository import GIT, git, initialize
from xenteck.checkout import (check_candidate, compose_reviews, export_bundle, materialize,
                              prepare, preview_candidate_tests)
from xenteck.project_tests import LABEL, ProjectTests
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "1" * 64
PATHS = ["src/value.py", "tests/test_value.py"]


@unittest.skipUnless(GIT, "requires trusted local Git")
class CandidateTestPreview(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for name in PATHS:
            path = self.source / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("raise RuntimeError('PRIVATE fixture must not execute')\n")
        (self.source / "README.md").write_text("Unexecuted fixture\n")
        initialize(self.source)
        self.head = git(self.source, "rev-parse", "HEAD").strip().decode()
        self.repo = Repository(Workspace(self.source), GIT)
        self.task = self.root / "task"
        self.bundle = self.root / "review.json"
        self.candidate = self.root / "candidate"
        await prepare(self.repo, self.task, self.head, PATHS + ["README.md"])
        (self.task / "workspace/src/value.py").write_text("raise RuntimeError('PRIVATE reviewed replacement')\n")
        exported = await export_bundle(self.repo, self.task, self.bundle)
        self.pin = exported["bundle_sha256"]
        await materialize(self.repo, self.bundle, self.candidate, self.pin)

    def cli(self, *paths, timeout=20):
        return subprocess.run([
            sys.executable, "-m", "xenteck.checkout", "--source", str(self.source),
            "--destination", str(self.candidate), "candidate-test-preview",
            "--expect", self.pin, "--image", IMAGE, "--timeout", str(timeout),
            str(self.bundle), *paths,
        ], capture_output=True, timeout=12)

    async def test_preview_matches_existing_cli_without_docker_execution_or_private_data(self):
        index = (self.source / ".git/index").read_bytes()
        witness = self.cli(*PATHS)
        self.assertEqual(witness.returncode, 0, witness.stderr)
        preview = json.loads(witness.stdout)
        old = subprocess.run([
            sys.executable, "-m", "xenteck.project_tests", "--workspace", str(self.candidate / "workspace"),
            "--docker", "/does/not/exist", "--image", IMAGE, "--timeout", "20", *PATHS,
        ], capture_output=True, timeout=12)
        self.assertEqual(old.returncode, 0, old.stderr)
        reference = json.loads(old.stdout)
        self.assertEqual(preview["snapshot"], reference["snapshot"])
        self.assertEqual(preview["files"], reference["manifest"]["files"])
        self.assertEqual(preview["runner"], reference["manifest"]["runner"])
        self.assertEqual(preview["bundle_sha256"], self.pin)
        self.assertEqual(preview["commit"], self.head)
        self.assertIs(preview["authorizes_execution"], False)
        self.assertNotIn(b"PRIVATE", witness.stdout)
        self.assertNotIn(str(self.root).encode(), witness.stdout)
        self.assertEqual(index, (self.source / ".git/index").read_bytes())
        self.assertEqual(self.cli(*PATHS[::-1]).stdout, witness.stdout)
        self.assertNotEqual(json.loads(self.cli(*PATHS, timeout=21).stdout)["snapshot"], preview["snapshot"])

    async def test_unselected_nonpython_duplicate_and_escaping_files_do_not_issue_preview(self):
        for paths in (["../source/src/value.py", PATHS[1]], PATHS + ["README.md"],
                      [PATHS[0]], [PATHS[1], PATHS[1]], PATHS + [str(self.bundle)]):
            with self.subTest(paths=paths):
                result = self.cli(*paths)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")

    async def test_bytes_replaced_during_handoff_do_not_reach_an_output_or_docker(self):
        snapshot = ProjectTests.snapshot

        async def changed(runner, workspace, paths):
            (workspace.root / PATHS[1]).write_text("# changed after candidate verification\n")
            return await snapshot(runner, workspace, paths)

        with (patch.object(ProjectTests, "snapshot", changed),
              patch.object(ProjectTests, "docker", new_callable=AsyncMock) as docker):
            with self.assertRaisesRegex(RepositoryError, "changed before test snapshot"):
                await preview_candidate_tests(self.repo, self.bundle, self.candidate, self.pin, PATHS, IMAGE)
            docker.assert_not_awaited()

    async def test_workspace_replacement_cannot_reuse_another_workspace_pin(self):
        snapshot = ProjectTests.snapshot

        async def crossed(runner, workspace, paths):
            before = workspace.root
            moved = self.root / "moved"
            before.rename(moved)
            before.mkdir(mode=0o700)
            for path in paths:
                target = before / path
                target.parent.mkdir(exist_ok=True)
                target.write_bytes((moved / path).read_bytes())
            return await snapshot(runner, workspace, paths)

        with patch.object(ProjectTests, "snapshot", crossed):
            with self.assertRaisesRegex(RepositoryError, "changed before test snapshot"):
                await preview_candidate_tests(self.repo, self.bundle, self.candidate, self.pin, PATHS, IMAGE)


@unittest.skipUnless(GIT and os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"),
                     "requires local Git and opt-in pinned Docker image")
class CandidateTestDocker(unittest.IsolatedAsyncioTestCase):
    async def test_exact_review_handoff_runs_and_stale_approval_fails_before_backend(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, task, candidate, bundle = (root / p for p in ("source", "task", "candidate", "review.json"))
            source.mkdir()
            source_bytes = {
                PATHS[0]: b"VALUE = 1\n",
                PATHS[1]: (
                    b"import unittest\nfrom src.value import VALUE\n\n"
                    b"class ValueTest(unittest.TestCase):\n"
                    b"    def test_reviewed_value(self):\n"
                    b"        self.assertEqual(VALUE, 2)\n"
                ),
            }
            for name, body in source_bytes.items():
                path = source / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(body)
            initialize(source)
            head = git(source, "rev-parse", "HEAD")
            index = (source / ".git/index").read_bytes()
            repo = Repository(Workspace(source), GIT)
            await prepare(repo, task, head.strip().decode(), PATHS)
            (task / "workspace" / PATHS[0]).write_bytes(b"VALUE = 2\n")
            pin = (await export_bundle(repo, task, bundle))["bundle_sha256"]
            await materialize(repo, bundle, candidate, pin)
            bundle_bytes = bundle.read_bytes()
            image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]

            def cli(module, *args):
                return subprocess.run([sys.executable, "-m", module, *args],
                                      capture_output=True, timeout=55)

            preview = cli("xenteck.checkout", "--source", str(source), "--destination", str(candidate),
                          "candidate-test-preview", "--expect", pin, "--image", image, "--timeout", "20",
                          str(bundle), *PATHS)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            reviewed = json.loads(preview.stdout)
            self.assertIs(reviewed["authorizes_execution"], False)
            workspace = candidate / "workspace"
            runner = ("--workspace", str(workspace), "--image", image, "--timeout", "20",
                      "--approve", reviewed["snapshot"])
            actual = cli("xenteck.project_tests", *runner, *PATHS)
            self.assertEqual(actual.returncode, 0, (actual.stderr, actual.stdout))
            result = json.loads(actual.stdout)
            self.assertEqual(result["snapshot"], reviewed["snapshot"])
            self.assertEqual(result["exit_code"], 0)
            self.assertIn("test_reviewed_value", result["output"])
            self.assertRegex(result["output"], r"(?m)^Ran 1 test in ")
            self.assertRegex(result["output"], r"(?m)^OK$")

            # Both absent paths make backend contact impossible. Matching bytes
            # must reach the ordinary backend preflight; drift must fail earlier.
            missing = ("--docker", str(root / "no-docker"), "--socket", str(root / "no-socket"))
            unavailable = cli("xenteck.project_tests", *runner, *missing, *PATHS)
            self.assertEqual(unavailable.returncode, 2, unavailable.stderr)
            self.assertIn(b"configured Docker socket is not available", unavailable.stderr)
            (workspace / PATHS[0]).write_bytes(b"VALUE = 3\n")
            denied = cli("xenteck.project_tests", *runner, *missing, *PATHS)
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertEqual(denied.stdout, b"")
            self.assertIn(b"approval does not match this input snapshot; preview again", denied.stderr)
            self.assertNotIn(b"configured Docker socket", denied.stderr)
            self.assertEqual(bundle.read_bytes(), bundle_bytes)
            self.assertEqual((source / ".git/index").read_bytes(), index)
            self.assertEqual(git(source, "rev-parse", "HEAD"), head)
            for name, body in source_bytes.items():
                self.assertEqual((source / name).read_bytes(), body)

        print("Real Docker passed one exact reviewed Git candidate test; stale approval refused before backend")


_COMPOSE_PATHS = ["src/subtotal.py", "src/tax.py", "tests/test_composition.py"]
_COMPOSE_TEST = b"""import unittest
from src.subtotal import subtotal
from src.tax import tax

class ComposedReviewTest(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal(), 12)

    def test_tax(self):
        self.assertEqual(tax(), 3)
"""
_COMPOSE_BASE = dict(zip(_COMPOSE_PATHS, (
    b"def subtotal(): return 10\n", b"def tax(): return 0\n", _COMPOSE_TEST,
), strict=True))
_COMPOSE_FIXED = {
    _COMPOSE_PATHS[0]: b"def subtotal(): return 12\n",
    _COMPOSE_PATHS[1]: b"def tax(): return 3\n",
}


async def _prepared_composition(root):
    """Only fixed, generated fixture files; no operator project or external Git."""
    source = root / "source"
    source.mkdir()
    for name, body in _COMPOSE_BASE.items():
        (source / name).parent.mkdir(exist_ok=True)
        (source / name).write_bytes(body)
    initialize(source)
    head = git(source, "rev-parse", "HEAD").strip().decode()
    repo = Repository(Workspace(source), GIT)
    cases = {}
    snapshots = {}
    for label, (changed, replacement) in zip(("subtotal", "tax"), _COMPOSE_FIXED.items(), strict=True):
        source_copy, bundle, candidate = (root / f"{label}-{part}" for part in ("task", "review.json", "candidate"))
        await prepare(repo, source_copy, head, _COMPOSE_PATHS)
        (source_copy / "workspace" / changed).write_bytes(replacement)
        pin = (await export_bundle(repo, source_copy, bundle))["bundle_sha256"]
        await materialize(repo, bundle, candidate, pin)
        cases[label] = (bundle, candidate, pin)
        snapshots[label] = _COMPOSE_BASE | {changed: replacement}
    primary, first, first_pin = cases["subtotal"]
    additional, _, additional_pin = cases["tax"]
    anchor = (await check_candidate(repo, primary, first, first_pin))["candidate_anchor"]
    combined, result = root / "combined-review.json", root / "combined-candidate"
    composed = await compose_reviews(repo, first, primary, first_pin, additional, additional_pin,
                                     anchor, combined)
    combined_pin = composed["bundle_sha256"]
    await materialize(repo, combined, result, combined_pin)
    cases["combined"] = (combined, result, combined_pin)
    snapshots["combined"] = _COMPOSE_BASE | _COMPOSE_FIXED
    return repo, head, cases, snapshots


_COMPOSE_TIMEOUT = "20"


def _composed_preview_cli(repo, bundle, candidate, pin, image):
    return subprocess.run([
        sys.executable, "-m", "xenteck.checkout", "--source", str(repo.root),
        "--destination", str(candidate), "candidate-test-preview",
        "--expect", pin, "--image", image, "--timeout", _COMPOSE_TIMEOUT, str(bundle), *_COMPOSE_PATHS,
    ], capture_output=True, timeout=12)


def _composed_runner_cli(workspace, image, *flags):
    return subprocess.run([
        sys.executable, "-m", "xenteck.project_tests", "--workspace", str(workspace),
        "--image", image, "--timeout", _COMPOSE_TIMEOUT, *flags, *_COMPOSE_PATHS,
    ], capture_output=True, timeout=45)


@unittest.skipUnless(GIT, "requires trusted local Git")
class ComposedCandidateTests(unittest.IsolatedAsyncioTestCase):
    async def test_previews_bind_the_two_controls_and_combined_case_without_docker(self):
        with tempfile.TemporaryDirectory() as temp:
            repo, head, cases, snapshots = await _prepared_composition(Path(temp))
            pins = {}
            runner = ProjectTests("/not-a-docker", "/not-a-socket", IMAGE, timeout=float(_COMPOSE_TIMEOUT))
            with patch.object(ProjectTests, "_run_approved", new_callable=AsyncMock) as backend:
                for case, (bundle, candidate, pin) in cases.items():
                    result = _composed_preview_cli(repo, bundle, candidate, pin, IMAGE)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    preview = json.loads(result.stdout)
                    project = _composed_runner_cli(candidate / "workspace", IMAGE,
                                                   "--docker", "/not-a-docker", "--socket", "/not-a-socket")
                    self.assertEqual(project.returncode, 0, project.stderr)
                    self.assertEqual(json.loads(project.stdout)["snapshot"], preview["snapshot"])
                    self.assertFalse(preview["authorizes_execution"])
                    self.assertEqual(preview["commit"], head)
                    self.assertEqual(preview["bundle_sha256"], pin)
                    self.assertEqual(preview["files"], {path: sha256(data).hexdigest()
                                                       for path, data in snapshots[case].items()})
                    pins[case] = preview["snapshot"]
                self.assertEqual(len(set(pins.values())), 3)
                workspace = Workspace(cases["combined"][1] / "workspace")
                _, current_pin, _ = await runner.snapshot(workspace, _COMPOSE_PATHS)
                self.assertEqual(current_pin, pins["combined"])
                for old in ("subtotal", "tax"):
                    with self.assertRaisesRegex(ValueError, "approval does not match this input snapshot"):
                        await runner.run_tests(workspace, _COMPOSE_PATHS, pins[old])
                backend.assert_not_awaited()

    @unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires opt-in pinned Docker image")
    async def test_isolated_composition_passes_only_with_both_reviewed_replacements(self):
        with tempfile.TemporaryDirectory() as temp:
            repo, head, cases, snapshots = await _prepared_composition(Path(temp))
            source = repo.root
            index = (source / ".git/index").read_bytes()
            image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]
            runner = ProjectTests(shutil.which("docker"), "/var/run/docker.sock", image, timeout=20)

            def remaining():
                return subprocess.check_output(runner.base() + [
                    "ps", "--all", "--quiet", "--filter", f"label={LABEL}"], timeout=5).splitlines()

            self.assertEqual(remaining(), [])
            for label, expected in (("subtotal", (0, 1)), ("tax", (1, 0)), ("combined", (0, 0))):
                bundle, candidate, pin = cases[label]
                qualified = _composed_preview_cli(repo, bundle, candidate, pin, image)
                self.assertEqual(qualified.returncode, 0, (label, qualified.stderr))
                preview = json.loads(qualified.stdout)
                self.assertFalse(preview["authorizes_execution"])
                workspace = candidate / "workspace"
                # Separate, explicit synthetic operator selection of this exact test snapshot.
                call = _composed_runner_cli(workspace, image, "--approve", preview["snapshot"])
                self.assertEqual(call.returncode, int(any(expected)), (label, call.stdout, call.stderr))
                report = json.loads(call.stdout)
                self.assertEqual(report["snapshot"], preview["snapshot"])
                self.assertEqual(report["exit_code"], int(any(expected)))
                self.assertRegex(report["output"], r"(?m)^Ran 2 tests in ")
                for stage, failure in zip(("subtotal", "tax"), expected, strict=True):
                    status = "FAIL" if failure else "ok"
                    self.assertRegex(report["output"], rf"(?m)^test_{stage} \([^)]+\) \.\.\. {status}$")
                self.assertEqual(remaining(), [])
                self.assertEqual(sha256(bundle.read_bytes()).hexdigest(), pin)
                self.assertEqual({path: (workspace / path).read_bytes() for path in _COMPOSE_PATHS},
                                 snapshots[label])
            self.assertEqual(git(source, "rev-parse", "HEAD").strip().decode(), head)
            self.assertEqual((source / ".git/index").read_bytes(), index)
            self.assertEqual({path: (source / path).read_bytes() for path in _COMPOSE_PATHS}, _COMPOSE_BASE)
        print("Real Docker failed each single-review control and passed both tests on the composed review")
