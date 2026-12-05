from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck import cli, first_run


_GUARD = r"""
import os, runpy, sys
src, parent = sys.argv[1:]
sys.path.insert(0, src)
sys.dont_write_bytecode = True
sys.argv[:] = ["xenteck", "first-run", "--scratch-parent", parent]
prefix = parent + "/xenteck-first-run-"
raw_open = os.open
def open_at(path, flags, mode=0o777, *, dir_fd=None):
    if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC) and dir_fd is not None:
        if not os.readlink(f"/proc/self/fd/{dir_fd}").startswith(prefix):
            raise AssertionError("write through a non-fixture descriptor")
        if os.path.basename(path) != path or not path.startswith(".xenteck-"):
            raise AssertionError("unexpected descriptor-relative write")
    return raw_open(path, flags, mode, dir_fd=dir_fd)
os.open = open_at
def guard(event, args):
    if event in {"socket.bind", "socket.connect", "socket.getaddrinfo", "subprocess.Popen",
                 "os.exec", "os.posix_spawn", "os.system"}:
        raise AssertionError(event)
    if event == "socket.__new__" and args[1] != 1:  # asyncio's internal AF_UNIX wakeup pair only
        raise AssertionError(event)
    if event == "sqlite3.connect" and not os.fspath(args[0]).startswith(parent + "/xenteck-first-run-"):
        raise AssertionError("database outside selected scratch")
    if event == "open":
        path, _, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            if isinstance(path, int):
                path = os.readlink(f"/proc/self/fd/{path}")
            # Descriptor-relative open is checked by the wrapper above.
            if not (os.fspath(path).startswith(prefix) or os.fspath(path).startswith(".xenteck-")):
                raise AssertionError("write outside generated fixture")
sys.addaudithook(guard)
runpy.run_module("xenteck.cli", run_name="__main__")
"""


class FirstRun(unittest.TestCase):
    def setUp(self):
        owner = TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.base = Path(owner.name)
        self.parent = self.base / "scratch"
        self.parent.mkdir(mode=0o700)
        self.untouched = self.parent / "existing.txt"
        self.untouched.write_bytes(b"unrelated operator data")

    def launch(self, value):
        package_root = Path(first_run.__file__).resolve().parents[1]
        return subprocess.run([sys.executable, "-I", "-S", "-c", _GUARD,
                               str(package_root), str(value)],
                              cwd=self.base, env={"PATH": os.defpath, "HOME": str(self.base)},
                              text=True, capture_output=True, timeout=15, check=False)

    def assert_preserved(self):
        self.assertEqual(sorted(p.name for p in self.parent.iterdir()), ["existing.txt"])
        self.assertEqual(sha256(self.untouched.read_bytes()).digest(),
                         sha256(b"unrelated operator data").digest())

    def test_actual_cli_from_unrelated_directory_without_optional_dependencies_or_network(self):
        completed = self.launch(self.parent)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        self.assertEqual(json.loads(completed.stdout), {
            "version": 1, "outcome": "fixture_passed", "fixture_only": True,
            "approved_edits": 2, "denied_edits_applied": 0,
            "same_review_after_restore": True, "original_ledger_pending": True,
            "completed_resume_did_not_replay": True, "model_tested": False,
            "project_tests_ran": False, "release_authorized": False,
        })
        self.assert_preserved()
        print("Real offline first-run CLI restored pending reviews and verified approvals, denial and cleanup")

    def test_refuses_shared_linked_missing_and_relative_selection(self):
        linked = self.base / "alias"
        linked.symlink_to(self.parent)
        broad = self.base / "shared"
        broad.mkdir(mode=0o755)
        broad.chmod(0o755)
        for target in (linked, broad, self.base / "missing", "scratch"):
            with self.subTest(target=target):
                result = self.launch(target)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn(str(self.base), result.stderr)
        self.assertEqual(list(broad.iterdir()), [])
        self.assert_preserved()

    def test_wrong_fixture_bytes_fail_closed_and_remove_only_generated_child(self):
        # Change the simulated engineer's proposed edit, not the independent oracle.
        script = first_run._script
        from xenteck.models import ModelEvent, ToolCall

        def wrong(case, edits):
            sequence = script(case, edits)
            original = sequence[3][0].call
            sequence[3] = (ModelEvent("tool", call=ToolCall(original.name, original.arguments | {
                "new": "different synthetic edit",
            })), ModelEvent("done"))
            return sequence

        previous_umask = os.umask(0o077)
        try:
            with patch.object(first_run, "_script", side_effect=wrong):
                with self.assertRaises(SystemExit) as error:
                    with patch("sys.stdout") as out, patch("sys.stderr"):
                        cli.main(["first-run", "--scratch-parent", str(self.parent)])
                self.assertEqual(error.exception.code, 2)
                out.write.assert_not_called()
        finally:
            os.umask(previous_umask)
        self.assert_preserved()
