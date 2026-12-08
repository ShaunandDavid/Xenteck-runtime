import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import ci_log

ROOT = Path(__file__).resolve().parents[1]
STAMP = b"2026-12-05T09:42:34.9609722Z "
MARKER = b"##[error]Process completed with exit code "
PRIVATE = b"https://example.invalid/private TOKEN=not-for-summary"


class CILog(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.log = self.root / "step.log"

    def save(self, content):
        self.log.write_bytes(content)
        self.log.chmod(0o600)
        return content

    def native(self, outcome):
        script = '''
import unittest
class Fixture(unittest.TestCase):
    @unittest.skip("private skip reason")
    def test_skipped(self): pass
    def test_result(self):
        self.assertTrue(%s, "TOKEN=not-for-summary https://example.invalid/private")
unittest.main()
'''
        if outcome == "no_tests":
            script = "import unittest; unittest.main()"
        elif outcome == "all_skipped":
            script = script % True
            script = script.replace("    def test_result", '    @unittest.skip("private")\n    def test_result')
        else:
            script %= outcome == "passed"
        run = subprocess.run([sys.executable, "-B", "-c", script, "-v"],
                             env=dict(os.environ, PYTHON_COLORS="0", NO_COLOR="1"),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        self.assertEqual(run.returncode, {"passed": 0, "failed": 1, "no_tests": 5, "all_skipped": 0}[outcome])
        return run.stdout

    def observe(self, format="unittest", **kwargs):
        return ci_log.diagnose(self.root, self.log.name, format, **kwargs)

    def actions(self, content):
        return b"".join(STAMP + line + b"\n" for line in content.splitlines())

    def test_real_native_success_failure_no_tests_and_all_skipped(self):
        for case in ("passed", "failed", "no_tests", "all_skipped"):
            with self.subTest(case=case):
                data = self.save(self.native(case))
                report = self.observe()
                counts = report["unittest"]["counts"]
                expected = "no_tests" if case == "all_skipped" else case
                self.assertEqual(report["category"], "unittest_" + expected)
                self.assertEqual(counts["ran"], 0 if case == "no_tests" else 2)
                self.assertEqual(counts["failures"], case == "failed")
                self.assertEqual(counts["skipped"], 0 if case == "no_tests" else 2 if case == "all_skipped" else 1)
                self.assertTrue(data.splitlines()[report["unittest"]["summary_line"] - 1].startswith(b"Ran "))
                self.assertNotIn("private", json.dumps(report))
                self.assertIsNone(report["nonzero_exit"])

    def test_actions_observes_nonzero_independently_of_unittest(self):
        for case in ("failed", "passed"):
            data = self.save(self.actions(self.native(case) + MARKER + b"1.\n"))
            report = self.observe("actions-step")
            self.assertEqual(report["category"], "nonzero_exit_with_unittest_" + case)
            self.assertEqual(report["nonzero_exit"], {"code": 1, "line": len(data.splitlines())})
            self.assertEqual(report["unittest"]["outcome"], case)
        self.save(self.actions(PRIVATE + b"\n" + MARKER + b"17.\n"))
        report = self.observe("actions-step")
        self.assertEqual(report["category"], "nonzero_exit_only")
        self.assertEqual(report["nonzero_exit"]["code"], 17)
        self.assertIsNone(report["unittest"])

    def test_ambiguous_partial_and_unsupported_captures_are_unknown(self):
        ok = self.native("passed")
        failed = self.native("failed")
        for data, dialect in [
            (ok + failed, "unittest"), (ok + ok, "unittest"), (ok[:-1], "unittest"),
            (ok + b"new trailing log line\n", "unittest"), (ok.replace(b"skipped=1", b"failures=1"), "unittest"),
            (ok.replace(b"Ran 2 tests", b"Ran 1 tests"), "unittest"),
            (ok.replace(b"Ran 2 tests", b"Ran 0 tests"), "unittest"),
            (ok.replace(b"skipped=1", b"skipped=1, skipped=1"), "unittest"),
            (ok + b"OK\n", "unittest"), (b"private\n", "unittest"),
            (b"\xff\n" + ok, "unittest"), (b"x" * (ci_log.MAX_LINE + 1) + b"\n" + ok, "unittest"),
            (self.actions(ok + (MARKER + b"1.\n") * 2), "actions-step"),
            (self.actions(ok + MARKER + b"0.\n"), "actions-step"),
            (self.actions(ok + MARKER + b"999.\n"), "actions-step"),
            (self.actions(ok) + MARKER + b"1.\n", "actions-step"),
            (self.actions(ok.rsplit(b"OK", 1)[0] + MARKER + b"1.\n"), "actions-step"),
            (self.actions(ok + MARKER + b"1." + PRIVATE + b"\n"), "actions-step"),
        ]:
            with self.subTest(dialect=dialect, case=data[-48:]):
                self.save(data)
                report = self.observe(dialect)
                self.assertEqual(report["category"], "unknown")
                self.assertIsNone(report["unittest"])
                self.assertIsNone(report["nonzero_exit"])

    def test_private_confined_file_and_exact_selection_pin(self):
        data = self.save(self.native("passed"))
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual(self.observe(expected_sha256=digest)["capture_sha256"], digest)
        with self.assertRaises(ci_log.StaleLog):
            self.observe(expected_sha256="0" * 64)
        for invalid in ("../step.log", str(self.log), "./step.log"):
            with self.assertRaises(ValueError):
                ci_log.diagnose(self.root, invalid, "unittest")
        hard = self.root / "hard.log"
        os.link(self.log, hard)
        with self.assertRaises(ValueError):
            self.observe()
        hard.unlink()
        link = self.root / "link.log"
        link.symlink_to(self.log)
        with self.assertRaises(ValueError):
            ci_log.diagnose(self.root, link.name, "unittest")
        fifo = self.root / "fifo.log"
        os.mkfifo(fifo, 0o600)
        with self.assertRaises(ValueError):
            ci_log.diagnose(self.root, fifo.name, "unittest")
        alias = self.root / "aliased"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            ci_log.diagnose(alias, self.log.name, "unittest")
        self.log.chmod(0o644)
        with self.assertRaises(ValueError):
            self.observe()
        self.save(b"x" * (ci_log.MAX_BYTES + 1))
        with self.assertRaises(ValueError):
            self.observe()
        self.save(data)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.observe()

    def test_replacement_during_read_refuses_even_with_equal_content(self):
        data = self.save(self.native("passed"))
        upcoming = self.root / "next.log"
        upcoming.write_bytes(data)
        upcoming.chmod(0o600)
        original = ci_log.os.fstat
        calls = 0

        def swap(fd):
            nonlocal calls
            calls += 1
            if calls == 3:
                os.replace(upcoming, self.log)
            return original(fd)

        with patch.object(ci_log.os, "fstat", side_effect=swap), self.assertRaises(ci_log.StaleLog):
            self.observe(expected_sha256=hashlib.sha256(data).hexdigest())

    def test_actual_cli_has_no_write_process_socket_or_untrusted_text_output(self):
        data = self.save(PRIVATE + b"\n/bin/sh should-not-run\n" + self.native("failed"))
        guard = '''
import os, sys
def guard(event, args):
    if (event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn"))
            or event in {"os.system", "os.remove", "os.mkdir", "os.rename", "os.link", "os.symlink", "os.chmod"}
            or (event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))):
        print("AUDIT REFUSED", file=sys.stderr)
        raise RuntimeError(event)
sys.addaudithook(guard)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
'''
        def invoke(*extra):
            return subprocess.run(
                [sys.executable, "-B", "-c", guard, "ci-log-diagnose", "--evidence-root", str(self.root),
                 "--log", self.log.name, "--format", "unittest", *extra],
                cwd=self.root, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                capture_output=True, timeout=10)

        r = invoke("--expect-sha256", hashlib.sha256(data).hexdigest())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, b"")
        self.assertEqual(json.loads(r.stdout)["category"], "unittest_failed")
        for private in (b"example.invalid", b"TOKEN", b"sh should-not-run", os.fsencode(self.root), b"Fixture"):
            self.assertNotIn(private, r.stdout)
        r = invoke("--expect-sha256", "0" * 64)
        self.assertEqual((r.returncode, r.stderr, json.loads(r.stdout)["category"]), (3, b"", "stale_capture"))
        r = invoke("--unknown-TOKEN")
        self.assertEqual((r.returncode, r.stdout, json.loads(r.stderr)["category"]), (2, b"", "capture_refused"))
        self.save(data[:-1])
        r = invoke()
        self.assertEqual((r.returncode, r.stderr, json.loads(r.stdout)["category"]), (4, b"", "unknown"))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["step.log"])
