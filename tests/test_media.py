"""Actual synthetic PNG and WAV bytes through the local adapter contract."""
from dataclasses import replace
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib

from xenteck.media import FixtureAdapter, MAX_BYTES, inspect_bytes, read_media

_MAGIC = bytes.fromhex("89504e470d0a1a0a")
_PRIVATE = b"synthetic-annotation-never-log"


def chunk(kind, data):
    return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")


def png(*, width=2, height=3, samples=b"\0\xff\x00\x14\x38\x49\x99", clean=False,
        filter_override=None, idat=None):
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + bytes([8, 2, 0, 0, 0])
    metadata = b"" if clean else chunk(b"tEXt", b"Comment\0" + _PRIVATE)
    streams = idat if idat is not None else zlib.compress(
        (samples if filter_override is None else bytes([filter_override]) + samples[1:]) * 3)
    return _MAGIC + chunk(b"IHDR", header) + metadata + chunk(b"IDAT", streams) + chunk(b"IEND", b"")


def wav(*, stereo=False, annotate=False, rate=8000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1 + int(stereo), 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(struct.pack("<hhhh", 0, 10, -32768, 512) * 200)
    raw = out.getvalue()
    if annotate:
        hint = b"INFO" + _PRIVATE
        padding = b"\0" if len(hint) % 2 else b""
        extra = b"LIST" + struct.pack("<I", len(hint)) + hint + padding
        raw = b"RIFF" + struct.pack("<I", len(raw) + len(extra) - 8) + raw[8:36] + extra + raw[36:]
    return raw


class MediaTests(unittest.TestCase):
    def test_png_structure_checked_and_metadata_removed(self):
        raw = png()
        sample = inspect_bytes(raw)
        self.assertEqual(sample.describe()["details"], {"width": 2, "height": 3, "channels": 3, "bit_depth": 8})
        self.assertIn(_PRIVATE, raw)
        self.assertNotIn(_PRIVATE, sample.data)
        self.assertEqual(sample.data, png(clean=True))
        receipt = FixtureAdapter().accept(sample)
        self.assertEqual(receipt.received_sha256, sha256(png(clean=True)).hexdigest())
        self.assertNotEqual(receipt.received_sha256, sample.source_sha256)
        self.assertTrue(receipt.fixture_only)
        with self.assertRaises(ValueError):
            FixtureAdapter().accept(replace(sample, details=replace(sample.details, width=1)))

    def test_png_dimension_crc_scanline_and_chunk_end_cases(self):
        clean = png()
        invalid = [png(width=5000), png(height=2), png(width=0), clean[:-1], clean + b"more",
                   png(filter_override=5), png(idat=b"garbage"),
                   png(idat=zlib.compress(b"\x00" * 100_000)),
                   png(idat=zlib.compress(b"\x00" * 21) + zlib.compress(b"extra")),
                   clean[:29] + bytes([clean[29] ^ 1]) + clean[30:]]
        for i, raw in enumerate(invalid):
            with self.subTest(case=i), self.assertRaises(ValueError):
                inspect_bytes(raw)

    def test_png_accepts_consecutive_data_and_refuses_animation(self):
        parts = zlib.compress(b"\x00" * 21)
        base = png(idat=parts)
        start = base.index(b"IDAT") - 4
        finish = base.index(b"IEND") - 4
        split = base[:start] + chunk(b"IDAT", parts[:3]) + chunk(b"IDAT", parts[3:]) + base[finish:]
        self.assertEqual(inspect_bytes(split).data, inspect_bytes(base).data)
        separated = (base[:start] + chunk(b"IDAT", parts[:3]) + chunk(b"tEXt", b"k\0v")
                     + chunk(b"IDAT", parts[3:]) + base[finish:])
        with self.assertRaises(ValueError):
            inspect_bytes(separated)
        with self.assertRaises(ValueError):
            inspect_bytes(base[:start] + chunk(b"acTL", b"\0" * 8) + base[start:])

    def test_wav_frame_duration_and_real_pcm_peak(self):
        original = wav(stereo=True, annotate=True)
        sample = inspect_bytes(original)
        self.assertEqual(sample.describe()["details"], {"channels": 2, "rate_hz": 8000, "frame_count": 400,
                                                       "duration_ms": 50, "peak": 32768, "bits_per_sample": 16})
        self.assertEqual(sample.data, wav(stereo=True))
        self.assertNotIn(_PRIVATE, sample.data)
        with wave.open(io.BytesIO(sample.data), "rb") as w:
            self.assertEqual(w.getnframes(), 400)
            self.assertEqual(w.readframes(1), struct.pack("<hh", 0, 10))
        self.assertEqual(FixtureAdapter().accept(sample).received_sha256, sample.sha256)

    def test_wav_rejects_inconsistent_format_and_bounds(self):
        good = wav()
        bad_alignment = good[:32] + b"\x04\x00" + good[34:]
        bad_bit_depth = good[:34] + b"\x18\x00" + good[36:]
        bad_codec = good[:20] + b"\x03\x00" + good[22:]
        too_long = io.BytesIO()
        with wave.open(too_long, "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(b"\0\0" * (30 * 8000 + 1))
        for i, raw in enumerate((bad_alignment, bad_bit_depth, bad_codec, good[:-1], good + b"extra",
                                 wav(rate=4000), too_long.getvalue())):
            with self.subTest(case=i), self.assertRaises(ValueError):
                inspect_bytes(raw)

    def test_actual_cli_by_bytes_not_suffix_and_no_local_data_exposure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for data, mime in ((png(), "image/png"), (wav(annotate=True), "audio/wav")):
                path = root / "operator-private-name.bin"
                path.write_bytes(data)
                cli = [sys.executable, "-m", "xenteck.cli", "media"]
                checked = subprocess.run(cli + ["inspect", str(path)], capture_output=True, timeout=10)
                self.assertEqual(checked.returncode, 0, checked.stderr)
                self.assertNotIn("receipt", json.loads(checked.stdout))
                fixture = subprocess.run(cli + ["fixture", str(path)], capture_output=True, timeout=10)
                self.assertEqual(fixture.returncode, 0, fixture.stderr)
                output = json.loads(fixture.stdout)
                self.assertEqual(output["type"], mime)
                self.assertEqual(output["receipt"]["received_sha256"], output["adapter_sha256"])
                self.assertNotIn(_PRIVATE, fixture.stdout)
                self.assertNotIn(b"operator-private-name", fixture.stdout + fixture.stderr)
                self.assertEqual(path.read_bytes(), data)
            os.mkfifo(root / "pipe")
            with self.assertRaises(ValueError):
                read_media(root / "pipe")
            (root / "link").symlink_to(path)
            with self.assertRaises(OSError):
                read_media(root / "link")
            with (root / "large").open("wb") as file:
                file.truncate(MAX_BYTES + 1)
            with self.assertRaises(ValueError):
                read_media(root / "large")
