"""Independent wheel inventory controls and exact offline package acceptance."""
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from scripts import wheel_rehearsal as rehearsal

_PREFIX = "xenteck_runtime-0.0.1.dist-info/"
_PAYLOAD = {"xenteck/cli.py": b"# exact fixture bytes\n"}
_EXTRAS = {"tui": ["textual==8.2.8"]}


def archive(*, mutate=None, record_mutate=None):
    expected = dict(_PAYLOAD)
    expected.update({_PREFIX + key: body for key, body in {
        "METADATA": b"Metadata-Version: 2.4\nName: xenteck-runtime\nVersion: 0.0.1\n"
                    b"Provides-Extra: tui\nRequires-Dist: textual==8.2.8; extra == 'tui'\n",
        "WHEEL": b"Wheel-Version: 1.0\nTag: py3-none-any\nRoot-Is-Purelib: true\n",
        "entry_points.txt": b"[console_scripts]\nxenteck = xenteck.cli:main\n",
        "top_level.txt": b"xenteck\n",
    }.items()})
    if mutate:
        mutate(expected)
    record = _PREFIX + "RECORD"
    rows = [(name, "sha256=" + urlsafe_b64encode(sha256(data).digest()).decode().rstrip("="), str(len(data)))
            for name, data in expected.items()]
    rows.append((record, "", ""))
    if record_mutate:
        record_mutate(rows)
    text = io.StringIO()
    csv.writer(text).writerows(rows)
    expected[record] = text.getvalue().encode()
    buf = io.BytesIO()
    with ZipFile(buf, "w") as wheel:
        for name, data in expected.items():
            wheel.writestr(name, data)
    return buf.getvalue()


class WheelRehearsal(unittest.TestCase):
    def check(self, payload):
        rehearsal._audit(payload, "0.0.1", _PAYLOAD, _EXTRAS)

    def test_exact_contents_record_and_optional_dependency(self):
        self.check(archive())

    def test_repacked_source_and_unexpected_members_are_refused(self):
        for mutate, message in ((lambda data: data.update({"xenteck/cli.py": b"changed"}), "source byte"),
                                (lambda data: data.update({"private.sql": b"private"}), "inventory")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.check(archive(mutate=mutate))

    def test_wrong_or_missing_record_and_mandatory_dependency_are_refused(self):
        with self.assertRaisesRegex(ValueError, "RECORD mismatch"):
            self.check(archive(record_mutate=lambda rows: rows.__setitem__(0, (rows[0][0], "sha256=a", "1"))))
        with self.assertRaisesRegex(ValueError, "incomplete wheel RECORD"):
            self.check(archive(record_mutate=lambda rows: rows.pop(0)))
        with self.assertRaisesRegex(ValueError, "mandatory"):
            self.check(archive(mutate=lambda rows: rows.update({
                _PREFIX+"METADATA": rows[_PREFIX+"METADATA"] + b"Requires-Dist: unintended\n"
            })))

    def test_incorrect_build_wheel_is_rejected_without_build_backend(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            wrong = root / "inputs"
            wrong.mkdir()
            (wrong / next(iter(rehearsal._BUILD_WHEELS))).write_bytes(b"untrusted wheel bytes")
            with self.assertRaisesRegex(ValueError, "dependency fingerprint mismatch"):
                rehearsal._work(root, None, wrong, rehearsal._source(rehearsal._ROOT))

    @unittest.skipUnless(os.environ.get("XENTECK_BUILD_WHEELHOUSE") and shutil.which("uv"),
                         "requires prepared pinned build wheels and trusted uv")
    def test_actual_offline_build_and_clean_install_from_a_separate_working_directory(self):
        result = subprocess.run([sys.executable, "-B", "-m", "scripts.wheel_rehearsal", "--build-wheels",
                                 os.environ["XENTECK_BUILD_WHEELHOUSE"]], cwd=rehearsal._ROOT,
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertTrue(out["two_builds_identical"])
        self.assertTrue(out["record_verified"])
        self.assertTrue(out["wrong_hash_rejected"])
        self.assertTrue(out["installed_base_only"])
        self.assertTrue(out["first_run"]["original_ledger_pending"])
        self.assertEqual(out["first_run"]["approved_edits"], 2)
        self.assertEqual(out["first_run"]["denied_edits_applied"], 0)
        self.assertEqual(out["installed_recovery"], {
            "same_review_after_backup": True, "cross_workspace_refusals": 4,
            "mismatched_approval_refused": True, "approval_wrote_no_files": True,
            "reviewed_writes": 1, "duplicate_approval_refused": True,
            "terminal_resume_did_not_replay": True, "original_ledger_pending": True,
        })
        self.assertEqual(type(out["installed_recovery"]["reviewed_writes"]), int)
        self.assertFalse(out["published"])
        self.assertFalse(out["release_authorized"])
        self.assertRegex(out["wheel_sha256"], "^[a-f0-9]{64}$")
        self.assertNotIn(str(rehearsal._ROOT), result.stdout)
        print("Real offline wheel built identically twice, refused the wrong hash, and ran the installed CLI")
        print("Installed CLI restored an exact review across processes and refused cross-workspace access and replay")
