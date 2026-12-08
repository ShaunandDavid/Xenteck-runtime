"""Offline operator speech synthesis through a fixed, local FFmpeg Flite adapter."""
from dataclasses import asdict
import os
from pathlib import Path
import re
import signal
import subprocess
from tempfile import TemporaryDirectory
from typing import Protocol

from .media import Media, Pcm, inspect_bytes, read_media
from .private_artifact import publish

MAX_INPUT_BYTES = 480
MAX_TEXT = 240
_MAX_WAV = 1_200_000
_TIMEOUT = 10
_PHRASE = "phrase.txt"
_WAV = "voice.wav"


class SpeechUnavailable(RuntimeError):
    """Local synthesis failed without publishing an output."""


class SpeechAdapter(Protocol):
    name: str

    def render(self, phrase: str) -> Media: ...


def validate_phrase(raw):
    if (not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_INPUT_BYTES
            or not re.fullmatch(rb"[\x20-\x7e\n\r\t]+", raw)):
        raise ValueError("supply a short plain ASCII English phrase on standard input")
    phrase = b" ".join(raw.split())
    if len(phrase) > MAX_TEXT or not re.search(rb"[A-Za-z]", phrase):
        raise ValueError("phrase must contain letters and fit within 240 characters")
    return phrase.decode("ascii")


class FliteAdapter:
    name = "ffmpeg-flite-kal"

    def __init__(self, executable):
        path = Path(executable)
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("select the absolute path of a trusted installed FFmpeg executable")
        self.executable = path.resolve(strict=True)

    def render(self, phrase):
        # Callers of the adapter must meet the CLI's same input contract.
        if not isinstance(phrase, str) or not phrase.isascii() or validate_phrase(phrase.encode("ascii")) != phrase:
            raise ValueError("provide a normalized short ASCII English phrase")
        with TemporaryDirectory(prefix="xenteck-voice-") as folder:
            root = Path(folder)
            fd = os.open(root / _PHRASE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(phrase.encode("ascii"))
            command = [
                str(self.executable), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                "-protocol_whitelist", "file", "-f", "lavfi", "-i", "flite=textfile=phrase.txt:voice=kal",
                "-map", "0:a:0", "-map_metadata", "-1", "-t", "31", "-fs", str(_MAX_WAV),
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-f", "wav", _WAV,
            ]
            try:
                with subprocess.Popen(command, cwd=root, env={"LC_ALL": "C"},
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, start_new_session=True) as child:
                    try:
                        code = child.wait(timeout=_TIMEOUT)
                    except BaseException as problem:
                        try:
                            os.killpg(child.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        child.wait()
                        if isinstance(problem, subprocess.TimeoutExpired):
                            raise SpeechUnavailable("local voice synthesis exceeded the time limit") from None
                        raise
            except OSError:
                raise SpeechUnavailable("could not start the selected local FFmpeg") from None
            if code != 0:
                raise SpeechUnavailable("local synthesis failed; verify FFmpeg includes the libflite filter")
            try:
                output = root / _WAV
                if output.lstat().st_size >= _MAX_WAV:
                    raise ValueError("voice output size limit")
                return read_media(output)
            except (OSError, ValueError):
                raise SpeechUnavailable("local synthesizer did not produce a complete bounded WAV") from None


def render_phrase(adapter: SpeechAdapter, raw):
    phrase = validate_phrase(raw)
    audio = adapter.render(phrase)
    # Revalidate adapter-provided bytes before writing, not filenames or
    # metadata that the adapter claims. Reject silence or partial snippets.
    try:
        verified = inspect_bytes(audio.data)
    except ValueError:
        raise SpeechUnavailable("local synthesizer returned invalid WAV bytes") from None
    details = verified.details
    if (not isinstance(details, Pcm) or details.channels != 1 or details.rate_hz != 16000
            or details.duration_ms < 100 or details.peak == 0):
        raise SpeechUnavailable("local synthesizer did not produce usable 16 kHz mono speech audio")
    return verified


def describe_audio(adapter, verified):
    return {"adapter": adapter.name, "type": "audio/wav", "bytes": len(verified.data), "sha256": verified.sha256,
            "details": asdict(verified.details)}


def synthesize(adapter: SpeechAdapter, raw, destination):
    validate_phrase(raw)
    target = Path(destination)
    if not target.parent.is_dir() or os.path.lexists(target):
        raise ValueError("choose a new output WAV in an existing private operator directory")
    verified = render_phrase(adapter, raw)
    try:
        publish(target, verified.data)
    except FileExistsError:
        raise ValueError("output already exists; the existing file was left untouched") from None
    return describe_audio(adapter, verified)
