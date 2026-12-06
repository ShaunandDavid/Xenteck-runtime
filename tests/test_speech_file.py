"""Exact-file speech selection, private output, and a real offline WAV."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

from test_speech import Adapter, pcm
from xenteck.speech_file import synthesize_file


class FileSpeech(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.src = self.root / "notes"
        self.dst = self.root / "audio"
        self.src.mkdir(mode=0o700)
        self.dst.mkdir(mode=0o700)
        self.phrase = self.src / "status.txt"
        self.data = b" This is a synthetic private note.\r\n Please check the exact selection. "
        self.phrase.write_bytes(self.data)
        self.phrase.chmod(0o600)
        self.pin = sha256(self.data).hexdigest()
        self.out = self.dst / "status.wav"

    def test_exact_review_reports_both_digests_without_paths_or_phrase(self):
        adapter = Adapter(pcm())
        saved = synthesize_file(adapter, self.phrase, self.out, self.pin)
        self.assertEqual(adapter.calls, ["This is a synthetic private note. Please check the exact selection."])
        self.assertEqual(self.phrase.read_bytes(), self.data)
        self.assertEqual(saved["source_sha256"], self.pin)
        self.assertEqual(saved["sha256"], sha256(self.out.read_bytes()).hexdigest())
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o600)
        self.assertEqual(list(self.dst.iterdir()), [self.out])
        self.assertNotIn(str(self.root), json.dumps(saved))
        self.assertNotIn("private note", json.dumps(saved))

    def test_refuses_unpinned_insecure_linked_and_special_sources_without_render(self):
        adapter = Adapter(pcm())
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            synthesize_file(adapter, self.phrase, self.out, "0" * 64)
        alias = self.src / "alias.txt"
        alias.symlink_to(self.phrase)
        with self.assertRaisesRegex(ValueError, "regular"):
            synthesize_file(adapter, alias, self.out, self.pin)
        alias.unlink()
        os.link(self.phrase, alias)
        with self.assertRaisesRegex(ValueError, "regular"):
            synthesize_file(adapter, self.phrase, self.out, self.pin)
        alias.unlink()
        os.mkfifo(alias, 0o600)
        with self.assertRaisesRegex(ValueError, "regular"):
            synthesize_file(adapter, alias, self.out, self.pin)
        self.phrase.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "regular"):
            synthesize_file(adapter, self.phrase, self.out, self.pin)
        self.assertEqual(adapter.calls, [])
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_refuses_public_or_linked_destinations_before_any_render(self):
        adapter = Adapter(pcm())
        self.dst.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "0700"):
            synthesize_file(adapter, self.phrase, self.out, self.pin)
        self.dst.chmod(0o700)
        self.out.symlink_to(self.dst / "nonexistent.wav")
        with self.assertRaisesRegex(ValueError, "already exists"):
            synthesize_file(adapter, self.phrase, self.out, self.pin)
        self.assertEqual(adapter.calls, [])
        self.assertTrue(self.out.is_symlink())
        self.assertFalse((self.dst / "nonexistent.wav").exists())

    def test_refuses_late_same_byte_source_replacement_and_cleans_private_temp(self):
        owner = self

        class Mutate(Adapter):
            def render(self, phrase):
                stale = owner.phrase.with_name("replacement.txt")
                stale.write_bytes(owner.data)
                stale.chmod(0o600)
                stale.replace(owner.phrase)
                return super().render(phrase)

        with self.assertRaisesRegex(ValueError, "changed during synthesis"):
            synthesize_file(Mutate(pcm()), self.phrase, self.out, self.pin)
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_refuses_output_races_without_overwriting_or_following_a_new_directory(self):
        owner = self

        class Occupy(Adapter):
            def render(self, phrase):
                owner.out.write_bytes(b"do not overwrite")
                return super().render(phrase)

        with self.assertRaisesRegex(ValueError, "already exists"):
            synthesize_file(Occupy(pcm()), self.phrase, self.out, self.pin)
        self.assertEqual(self.out.read_bytes(), b"do not overwrite")
        self.out.unlink()
        old = self.root / "previous"

        class Swap(Adapter):
            def render(self, phrase):
                owner.dst.rename(old)
                owner.dst.mkdir(mode=0o700)
                return super().render(phrase)

        with self.assertRaisesRegex(ValueError, "directory changed"):
            synthesize_file(Swap(pcm()), self.phrase, self.out, self.pin)
        self.assertEqual(list(self.dst.iterdir()), [])
        self.assertEqual(list(old.iterdir()), [])

    @unittest.skipUnless(os.environ.get("XENTECK_FLITE_EXECUTABLE"),
                         "requires explicitly selected installed FFmpeg with libflite")
    def test_real_cli_renders_exact_private_file_and_refuses_changed_input(self):
        chosen = os.environ["XENTECK_FLITE_EXECUTABLE"]
        command = [sys.executable, "-B", "-m", "xenteck.cli", "media", "speak-file",
                   "--ffmpeg", chosen, "--source-sha256", self.pin, str(self.phrase)]

        def run(output):
            return subprocess.run(command + [str(output)], stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

        result = run(self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        spoken = self.out.read_bytes()
        self.assertNotIn(b"private note", result.stdout + result.stderr)
        self.assertNotIn(os.fsencode(self.root), result.stdout + result.stderr)
        self.assertEqual(report["source_sha256"], self.pin)
        self.assertEqual(report["sha256"], sha256(spoken).hexdigest())
        with wave.open(io.BytesIO(spoken), "rb") as wav:
            self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()), (1, 2, 16000))
            self.assertGreater(wav.getnframes(), 16000)
            self.assertTrue(any(wav.readframes(wav.getnframes())))
        self.assertEqual(run(self.out).returncode, 2)
        self.assertEqual(self.out.read_bytes(), spoken)
        self.phrase.write_bytes(b"A different input.")
        elsewhere = self.dst / "other.wav"
        bad = run(elsewhere)
        self.assertEqual((bad.returncode, bad.stdout), (2, b""))
        self.assertFalse(elsewhere.exists())
        print("Real FFmpeg synthesized an exact private file and refused stale or occupied output paths")
