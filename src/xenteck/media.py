"""Operator-only bounded local media intake with a model-neutral adapter contract."""
import argparse
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
import os
import re
import stat
import struct
import sys
from typing import Protocol
import zlib

MAX_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_EDGE = 4096
MAX_SECONDS = 30
MAX_CHUNKS = 256
PNG = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class Png:
    width: int
    height: int
    channels: int
    bit_depth: int = 8


@dataclass(frozen=True)
class Pcm:
    channels: int
    rate_hz: int
    frame_count: int
    duration_ms: int
    peak: int
    bits_per_sample: int = 16


@dataclass(frozen=True)
class Media:
    content_type: str
    original_size: int
    source_sha256: str
    details: Png | Pcm
    # Canonical bytes, without optional metadata; never included in reports.
    data: bytes = field(repr=False)

    @property
    def sha256(self):
        return sha256(self.data).hexdigest()

    def describe(self):
        return {"type": self.content_type, "original_bytes": self.original_size, "source_sha256": self.source_sha256,
                "adapter_bytes": len(self.data), "adapter_sha256": self.sha256, "details": asdict(self.details)}


@dataclass(frozen=True)
class MediaReceipt:
    adapter: str
    received_type: str
    received_bytes: int
    received_sha256: str
    fixture_only: bool


class MediaAdapter(Protocol):
    """A trusted, explicitly selected local adapter, not a task tool or permission."""
    def accept(self, sample: Media) -> MediaReceipt: ...


class FixtureAdapter:
    def accept(self, sample):
        # Reopen the exact sanitized bytes independently of the request's
        # declared type/shape and return observations, not a transcript.
        verified = inspect_bytes(sample.data)
        if (verified.content_type, verified.details, verified.data) != (sample.content_type, sample.details, sample.data):
            raise ValueError("adapter received inconsistent metadata or noncanonical media")
        return MediaReceipt("fixture", verified.content_type, len(verified.data), verified.source_sha256, True)


def _png_chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def _png(raw):
    pos = len(PNG)
    seen_data, post_data, seen_palette = False, False, False
    parts = []
    header = None
    for index in range(MAX_CHUNKS):
        if pos + 12 > len(raw):
            raise ValueError("truncated PNG chunk")
        size, kind = struct.unpack_from(">I4s", raw, pos)
        end = pos + 8 + size
        if end + 4 > len(raw) or not re.fullmatch(rb"[a-zA-Z]{2}[A-Z][a-zA-Z]", kind):
            raise ValueError("invalid PNG chunk")
        if zlib.crc32(raw[pos + 4:end]) != struct.unpack_from(">I", raw, end)[0]:
            raise ValueError("invalid PNG checksum")
        payload = raw[pos + 8:end]
        pos = end + 4
        if index == 0 and kind != b"IHDR":
            raise ValueError("PNG header must come first")
        if kind == b"IHDR":
            if index != 0 or size != 13:
                raise ValueError("invalid PNG image header")
            width, height, depth, color, compression, filters, interlace = struct.unpack(">IIBBBBB", payload)
            channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
            if not channels or depth != 8 or any((compression, filters, interlace)):
                raise ValueError("use an 8-bit noninterlaced grayscale, RGB, or RGBA PNG without a palette")
            if not 1 <= width <= MAX_EDGE or not 1 <= height <= MAX_EDGE or width * height > MAX_PIXELS:
                raise ValueError("PNG dimensions exceed local limits")
            header = payload
        elif kind == b"IDAT":
            if post_data:
                raise ValueError("PNG data chunks must be consecutive")
            seen_data = True
            parts.append(payload)
        elif kind == b"IEND":
            if size or pos != len(raw) or not seen_data or not any(parts):
                raise ValueError("invalid PNG ending")
            break
        else:
            if kind in {b"acTL", b"fcTL", b"fdAT", b"tRNS"}:
                raise ValueError("animated PNG and separate transparency chunks are unsupported")
            if kind[0] < ord("a") and kind != b"PLTE":
                raise ValueError("unsupported critical PNG chunk")
            if kind == b"PLTE":
                if seen_palette or seen_data or color not in {2, 6} or not 3 <= size <= 768 or size % 3:
                    raise ValueError("invalid optional PNG palette")
                seen_palette = True
            post_data = seen_data
    else:
        raise ValueError("PNG has too many chunks or is missing its ending")
    compressed = b"".join(parts)
    stride = 1 + width * channels
    expected = height * stride
    decoder = zlib.decompressobj()
    try:
        scanlines = decoder.decompress(compressed, expected + 1)
    except zlib.error:
        raise ValueError("invalid PNG compressed data") from None
    if (len(scanlines) != expected or not decoder.eof or decoder.unused_data
            or decoder.unconsumed_tail or any(scanlines[i] > 4 for i in range(0, expected, stride))):
        raise ValueError("PNG scanlines do not match the image header")
    canonical = PNG + _png_chunk(b"IHDR", header) + _png_chunk(b"IDAT", compressed) + _png_chunk(b"IEND", b"")
    return Png(width, height, channels), canonical


def _riff_chunk(kind, payload):
    return kind + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) % 2 else b"")


def _wav(raw):
    size = struct.unpack_from("<I", raw, 4)[0]
    if size + 8 != len(raw) or raw[8:12] != b"WAVE":
        raise ValueError("invalid RIFF WAVE extent")
    pos, chunks = 12, 0
    fmt = pcm = None
    while pos < len(raw):
        chunks += 1
        if chunks > MAX_CHUNKS or pos + 8 > len(raw):
            raise ValueError("too many or truncated WAVE chunks")
        kind, size = struct.unpack_from("<4sI", raw, pos)
        start = pos + 8
        end = start + size
        pos = end + size % 2
        if pos > len(raw):
            raise ValueError("WAVE chunk exceeds file length")
        if kind == b"fmt ":
            if fmt is not None or size not in {16, 18} or (size == 18 and raw[end - 2:end] != b"\0\0"):
                raise ValueError("unsupported WAVE format chunk")
            fmt = raw[start:start + 16]
            codec, chans, rate, byte_rate, align, bits = struct.unpack("<HHIIHH", fmt)
            if (codec != 1 or bits != 16 or chans not in {1, 2} or not 8000 <= rate <= 48000
                    or align != 2 * chans or byte_rate != rate * align):
                raise ValueError("use 16-bit PCM WAV, mono or stereo, 8–48 kHz")
        elif kind == b"data":
            if fmt is None or pcm is not None or not size or size % align or size > MAX_SECONDS * byte_rate:
                raise ValueError("invalid WAVE data or audio exceeds the duration limit")
            pcm = raw[start:end]
    if fmt is None or pcm is None:
        raise ValueError("missing WAVE format or data chunk")
    frames = len(pcm) // align
    peak = max(abs(sample) for (sample,) in struct.iter_unpack("<h", pcm))
    wave = b"WAVE" + _riff_chunk(b"fmt ", fmt) + _riff_chunk(b"data", pcm)
    return Pcm(chans, rate, frames, frames * 1000 // rate, peak), b"RIFF" + struct.pack("<I", len(wave)) + wave


def inspect_bytes(raw):
    if not isinstance(raw, bytes) or not 12 <= len(raw) <= MAX_BYTES:
        raise ValueError("media must contain 12 bytes to 4 MiB")
    if raw.startswith(PNG):
        details, data = _png(raw)
        content_type = "image/png"
    elif raw.startswith(b"RIFF"):
        details, data = _wav(raw)
        content_type = "audio/wav"
    else:
        raise ValueError("supported media: PNG and 16-bit PCM WAV")
    return Media(content_type, len(raw), sha256(raw).hexdigest(), details, data)


def read_media(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or not 12 <= info.st_size <= MAX_BYTES:
            raise ValueError("choose a local regular media file no larger than 4 MiB")
        data = file.read(MAX_BYTES + 1)
    return inspect_bytes(data)


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck media", description=__doc__)
    commands = cli.add_subparsers(dest="operation", required=True)
    commands.add_parser("inspect", help="Report media type, dimensions or duration, and fingerprints").add_argument("path")
    commands.add_parser("fixture", help="Pass sanitized bytes to a simulated adapter").add_argument("path")
    speak = commands.add_parser("speak", help="Synthesize stdin text to a new private WAV using a local FFmpeg")
    speak.add_argument("--ffmpeg", required=True, help="Absolute path to a trusted installed FFmpeg with libflite")
    speak.add_argument("destination")
    speak_file = commands.add_parser("speak-file", help="Synthesize one SHA-256-pinned private text file")
    speak_file.add_argument("--ffmpeg", required=True, help="Absolute path to a trusted installed FFmpeg with libflite")
    speak_file.add_argument("--source-sha256", required=True, help="Exact raw phrase file SHA-256")
    speak_file.add_argument("source")
    speak_file.add_argument("destination")
    args = cli.parse_args(argv)
    if args.operation == "speak-file":
        from .speech import FliteAdapter, SpeechUnavailable
        from .speech_file import synthesize_file
        try:
            result = synthesize_file(FliteAdapter(args.ffmpeg), args.source, args.destination, args.source_sha256)
        except OSError:
            cli.exit(2, "Could not verify the selected private phrase or WAV path. Inspect the destination before retrying.\n")
        except (ValueError, SpeechUnavailable) as exc:
            cli.exit(2, f"{exc}\n")
        print(json.dumps(result, ensure_ascii=True))
        return 0
    if args.operation == "speak":
        from .speech import FliteAdapter, MAX_INPUT_BYTES, SpeechUnavailable, synthesize
        try:
            text = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
            result = synthesize(FliteAdapter(args.ffmpeg), text, args.destination)
        except OSError:
            cli.exit(2, "Could not read the input or publish the selected WAV.\n")
        except (ValueError, SpeechUnavailable) as exc:
            cli.exit(2, f"{exc}\n")
        print(json.dumps(result, ensure_ascii=True))
        return 0
    try:
        sample = read_media(args.path)
        result = sample.describe()
        if args.operation == "fixture":
            result["receipt"] = asdict(FixtureAdapter().accept(sample))
    except OSError:
        cli.exit(2, "Could not read the selected local media file.\n")
    except ValueError as exc:
        cli.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
