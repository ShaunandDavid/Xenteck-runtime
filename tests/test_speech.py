"""Fixed local voice output, real CLI integration opt-in and no overwrite."""
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import wave

from xenteck.media import inspect_bytes
from xenteck.speech import FliteAdapter, SpeechUnavailable, synthesize, validate_phrase


def pcm(*, peak=512, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        writer.writeframes(peak.to_bytes(2, "little", signed=True) * 3200)
    return out.getvalue()


class Adapter:
    name = "fixture"

    def __init__(self, raw):
        self.raw = raw
        self.calls = []

    def render(self, phrase):
        self.calls.append(phrase)
        return inspect_bytes(self.raw)


class VoiceTests(unittest.TestCase):
    def test_input_normalization_and_bounds(self):
        self.assertEqual(validate_phrase(b"  Hello,\r\n world.\t"), "Hello, world.")
        for raw in (b"", b"  ", b"1234", b"hello\x00", b"\xc3\xa9", b"\t" * 479 + b"Hi", b"x" * 241):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                validate_phrase(raw)

    def test_private_non_overwriting_publish_and_report_without_text(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "private-name.wav"
            adapter = Adapter(pcm())
            out = synthesize(adapter, b" A private synthetic phrase. ", dest)
            self.assertEqual(adapter.calls, ["A private synthetic phrase."])
            self.assertEqual(out["details"]["duration_ms"], 200)
            self.assertEqual(out["sha256"], inspect_bytes(dest.read_bytes()).sha256)
            self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o600)
            self.assertNotIn("private", json.dumps(out))
            with self.assertRaises(ValueError):
                synthesize(adapter, b"Do not replace this.", dest)
            self.assertEqual(len(adapter.calls), 1)
            link = Path(temp) / "dangling.wav"
            link.symlink_to(Path(temp) / "absent.wav")
            with self.assertRaises(ValueError):
                synthesize(adapter, b"Do not follow this.", link)
            self.assertFalse((Path(temp) / "absent.wav").exists())

    def test_no_publication_for_silent_or_wrong_format_output(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "voice.wav"
            for raw in (pcm(peak=0), pcm(rate=8000)):
                with self.assertRaises(SpeechUnavailable):
                    synthesize(Adapter(raw), b"This should not be published.", dest)
                self.assertFalse(dest.exists())

    def test_fixed_command_receives_text_only_as_private_file(self):
        sample = "Treat [this]; as ordinary text."
        roots = []

        def subprocess_fixture(command, **options):
            root = options["cwd"]
            roots.append(root)
            self.assertEqual(0o700, stat.S_IMODE(root.stat().st_mode))
            phrase = root / "phrase.txt"
            self.assertEqual(0o600, stat.S_IMODE(phrase.stat().st_mode))
            self.assertEqual(phrase.read_text(), sample)
            self.assertNotIn(sample, " ".join(command))
            self.assertEqual(options["env"], {"LC_ALL": "C"})
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            self.assertEqual(options["stderr"], subprocess.DEVNULL)
            self.assertTrue(options["start_new_session"])
            self.assertIn("flite=textfile=phrase.txt:voice=kal", command)
            self.assertEqual(command[-1], "voice.wav")
            (root / "voice.wav").write_bytes(pcm())
            fake = MagicMock()
            fake.__enter__.return_value.wait.return_value = 0
            return fake

        adapter = FliteAdapter(sys.executable)
        with patch("xenteck.speech.subprocess.Popen", side_effect=subprocess_fixture):
            result = adapter.render(sample)
        self.assertEqual(result.details.peak, 512)
        self.assertFalse(roots[0].exists())

    def test_process_timeout_kills_group_and_publishes_no_file(self):
        adapter = FliteAdapter(sys.executable)
        fake = MagicMock()
        job = fake.__enter__.return_value
        job.pid = 222_222
        job.wait.side_effect = [subprocess.TimeoutExpired("fixture", 10), -9]
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "voice.wav"
            with patch("xenteck.speech.subprocess.Popen", return_value=fake), patch("xenteck.speech.os.killpg") as kill:
                with self.assertRaisesRegex(SpeechUnavailable, "time limit"):
                    synthesize(adapter, b"This is synthetic.", dest)
                kill.assert_called_once()
                self.assertEqual(kill.call_args.args[0], 222_222)
            self.assertFalse(dest.exists())


@unittest.skipUnless(os.environ.get("XENTECK_FLITE_EXECUTABLE"), "requires explicitly selected installed FFmpeg with libflite")
class InstalledVoiceTests(unittest.TestCase):
    def test_actual_cli_produces_distinct_offline_voice_wavs(self):
        executable = os.environ["XENTECK_FLITE_EXECUTABLE"]
        with tempfile.TemporaryDirectory() as temp:
            signatures = set()
            for index, phrase in enumerate((b"The local voice is ready.", b"One two three, check the workspace.")):
                out = Path(temp) / f"sample-{index}.wav"
                command = [sys.executable, "-m", "xenteck.cli", "media", "speak", "--ffmpeg", executable, str(out)]
                proc = subprocess.run(command, input=phrase, capture_output=True, timeout=15)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                report = json.loads(proc.stdout)
                self.assertNotIn(phrase, proc.stdout + proc.stderr)
                self.assertNotIn(str(out).encode(), proc.stdout + proc.stderr)
                raw = out.read_bytes()
                with wave.open(io.BytesIO(raw), "rb") as audio:
                    self.assertEqual((audio.getframerate(), audio.getnchannels(), audio.getsampwidth()), (16000, 1, 2))
                    self.assertGreater(audio.getnframes(), 8000)
                self.assertGreater(report["details"]["peak"], 100)
                signatures.add(report["sha256"])
            self.assertEqual(len(signatures), 2)
