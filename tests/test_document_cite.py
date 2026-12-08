from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import document_capture as document

ROOT = Path(__file__).resolve().parents[1]


def digest(raw):
    return sha256(raw).hexdigest()


class DocumentCite(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.source = self.root / "source.json"
        self.snapshot = self.root / "capture.json"

    def seed(self, text):
        content = text.encode()
        config = json.dumps({"version": 1, "origin": "http://127.0.0.1:13337",
                             "route": "/docs/private.txt", "body_sha256": digest(content)}).encode()
        self.source.write_bytes(config)
        self.source.chmod(0o600)
        saved = json.dumps({"version": 1, "source_sha256": digest(config),
                            "body_sha256": digest(content), "text": text}, ensure_ascii=False).encode()
        self.snapshot.write_bytes(saved)
        self.snapshot.chmod(0o600)
        return self.root, self.source.name, self.snapshot.name, digest(config), digest(saved)

    def test_complete_crlf_lf_blank_and_final_utf8_lines_have_independent_byte_hashes(self):
        parts = ["unselected secret\n", "β🌱\r\n", "\n", "inert https://example.invalid/leave\n", "naïve end"]
        args = self.seed("".join(parts))
        read = document.cite(*args, "2", "5")
        self.assertEqual(read["status"], "cited_private_document")
        self.assertFalse(read["authorizes"])
        self.assertEqual(read["body_sha256"], digest("".join(parts).encode()))
        self.assertEqual(read["source_sha256"], args[-2])
        self.assertEqual(read["snapshot_sha256"], args[-1])
        self.assertEqual(read["lines"], [
            {"line": 2, "text": "β🌱", "ending": "crlf", "line_sha256": digest(parts[1].encode())},
            {"line": 3, "text": "", "ending": "lf", "line_sha256": digest(parts[2].encode())},
            {"line": 4, "text": "inert https://example.invalid/leave", "ending": "lf",
             "line_sha256": digest(parts[3].encode())},
            {"line": 5, "text": "naïve end", "ending": "eof", "line_sha256": digest(parts[4].encode())},
        ])
        self.assertNotIn("unselected secret", repr(read))
        self.assertNotIn("/docs/private.txt", repr(read))
        self.assertNotIn(str(self.root), repr(read))

    def test_exact_ranges_refuse_partial_overlong_and_noncanonical_selections(self):
        args = self.seed("A\n\nC\n")
        for start, end in [("0", None), ("01", None), ("２", None), ("3", "1"), ("1", "7"),
                           ("3", "4"), ("4", None), ("1", "100000")]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                document.cite(*args, start, end)
        args = self.seed(("🌱" * 257) + "\nshort\n")
        with self.assertRaisesRegex(ValueError, "line is too large"):
            document.cite(*args, "1", "2")
        self.assertEqual(document.cite(*args, "2")["lines"][0]["text"], "short")
        args = self.seed(("🌱" * 240 + "\n") * 3)
        with self.assertRaisesRegex(ValueError, "range exceeds output limit"):
            document.cite(*args, "1", "3")
        args = self.seed("lone\rseparator\n")
        with self.assertRaisesRegex(ValueError, "standalone carriage return"):
            document.cite(*args, "1")
        args = self.seed("U+2028 is inert here: \u2028 rest\n")
        self.assertIn("\u2028 rest", document.cite(*args, "1")["lines"][0]["text"])

    def test_stale_linked_or_tampered_snapshot_never_exposes_selected_data(self):
        args = self.seed("private line")
        with self.assertRaises(document.StaleCapture):
            document.cite(*args[:-1], "0" * 64, "1")
        altered = json.loads(self.snapshot.read_bytes())
        altered["text"] = "replacement"
        new = json.dumps(altered).encode()
        self.snapshot.write_bytes(new)
        with self.assertRaises(document.StaleCapture):
            document.cite(*args[:-1], digest(new), "1")
        args = self.seed("private line")
        sibling = self.root / "sibling.json"
        os.link(self.snapshot, sibling)
        with self.assertRaises(ValueError):
            document.cite(*args, "1")
        sibling.unlink()
        self.snapshot.rename(sibling)
        self.snapshot.symlink_to(sibling)
        with self.assertRaises(ValueError):
            document.cite(*args, "1")

    def test_actual_cite_cli_shares_one_verifier_and_only_emits_explicit_lines(self):
        args = self.seed("hidden-before\nvisible: 東京\r\nhidden-after")
        with patch.object(document, "_read_at", wraps=document._read_at) as read_at:
            report = document.cite(*args, "2")
        self.assertEqual([entry.args[1] for entry in read_at.call_args_list], ["source.json", "capture.json"])
        self.assertEqual(report["lines"][0]["line_sha256"], digest("visible: 東京\r\n".encode()))
        guard = """
import os, sys
def offline(event,args):
    if (event.startswith(('socket.', 'subprocess.', 'os.exec'))
            or event in {'os.rename','os.link','os.unlink','os.remove','os.mkdir'}
            or event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
        print('AUDIT REFUSED', file=sys.stderr)
        raise RuntimeError(event)
sys.addaudithook(offline)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        base = [
            sys.executable, "-B", "-c", guard, "document-capture",
            "cite", "--evidence-root", str(args[0]), "--source", args[1], "--snapshot", args[2],
            "--expect-source-sha256", args[3], "--expect-snapshot-sha256", args[4],
        ]

        def run(*flags):
            return subprocess.run(base + list(flags), cwd=ROOT,
                                  env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                                  capture_output=True, text=True, timeout=8)
        result = run("--line", "2")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["lines"], report["lines"])
        for private in ("hidden-before", "hidden-after", "127.0.0.1", str(self.root)):
            self.assertNotIn(private, result.stdout)
        refused = run("--line", "2", "--end-line", "4")
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(json.loads(refused.stdout), {"status": "document_refused"})
        missing = run()
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stderr), {"status": "document_refused"})
        for mode in ("verify", "capture"):
            changed = list(base)
            changed[5] = mode
            if mode == "capture":
                changed = changed[:-2]
            outcome = subprocess.run(changed + ["--line", "2"], cwd=ROOT,
                                     env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
                                     capture_output=True, text=True, timeout=8)
            self.assertEqual(outcome.returncode, 2)
            self.assertNotIn("visible:", outcome.stdout + outcome.stderr)
        print("Real offline document cite CLI emitted only exact selected lines under the no-network write guard")
