"""Talking to the chat window (Grandpa, 2026-12-25): what he says becomes text in the message box, on his own
machine. The sound goes to no company, is not saved, and is in no record; the text is his to read and change
before he sends it.

The model is CohereLabs' cohere-transcribe-2.0-nano (Apache 2.0, December 2026) in the form transcribe.cpp
(MIT) runs on an ordinary processor. It was picked over Whisper and Parakeet on shop talk in noise
(docs/DECISIONS.md). One file, fetched once, on the operator's own press, and used only when its size and
SHA-256 are the ones written here.

The engine is a compiled library, so it runs in a program of its own (this file, run as a script): if it falls
over, the runtime and the jobs in it do not, and it holds no key and no part of the record. Between the two:
four bytes of length and the sound in (16-bit samples, 16,000 a second), one line of JSON out.
"""
import asyncio
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

RATE = 16_000
MAX_SECONDS = 600
MAX_SOUND = MAX_SECONDS * RATE * 2
IDLE = 900  # seconds without a word before its memory (about 700 MB) is given back
PATIENCE = 180
QUIET = 0.0004  # louder than a muted microphone, quieter than any room: at true silence the model makes things up
_UM = re.compile(r"(?i),?\s*\b(?:uh+|um+|uhm+|erm+)\b(?:,|(?=[.?!])|(?=\s|$))")
MODEL = {
    "name": "cohere-transcribe-2.0-nano-Q8_0.gguf",
    "url": "https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf/resolve/"
           "e964315c3683c5c767418452ccce0819f455ac11/cohere-transcribe-2.0-nano-Q8_0.gguf",
    "size": 527_797_280,
    "sha256": "2afb16bce03e75f2c25aefc3dbc0eaba8734a98a6ddb3bba50147d6b6fcbcd89",
}


def tidy(text):
    """What was said without the "uh" and "um", the sentence closed up around them."""
    text = re.sub(r"\s{2,}", " ", _UM.sub("", text)).strip(" ,")
    return text[:1].upper() + text[1:]


def heard(sound):
    """Whether these samples hold any sound at all: the loudest twentieth of a second against QUIET."""
    step = RATE // 20
    return any(sum(sample * sample for sample in sound[at:at + step]) > (QUIET * 32768) ** 2 * step
               for at in range(0, len(sound) - step + 1, step))


def _worker(model):
    """The engine's own program: read a clip, write its words, until the other side goes away."""
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # whatever the library prints is no answer
    from array import array
    import transcribe_cpp
    with transcribe_cpp.Model(model, backend="cpu") as loaded, loaded.session() as session:
        while len(head := sys.stdin.buffer.read(4)) == 4:
            sound = array("h")
            sound.frombytes(sys.stdin.buffer.read(int.from_bytes(head, "little")))
            if len(sound) < RATE // 4 or not heard(sound):
                out.write('{"text": ""}\n')
                out.flush()
                continue
            try:
                said = session.run(array("f", (sample / 32768 for sample in sound)), language="en")
                answer = {"text": tidy(said.text)}
            except transcribe_cpp.InputTooShort:
                answer = {"text": ""}
            except transcribe_cpp.TranscribeError as exc:
                answer = {"error": type(exc).__name__}
            out.write(json.dumps(answer) + "\n")
            out.flush()


class Hearing:
    def __init__(self, folder, model=MODEL, *, command=None, fetch=None):
        """command, fetch: a stand-in engine and a stand-in download, for tests."""
        self.folder, self.model, self.command, self._fetch = Path(folder), model, command, fetch or fetched
        self.path = self.folder / model["name"]
        self.offered = command is not None or importlib.util.find_spec("transcribe_cpp") is not None
        self.fetching, self.trouble, self.got = None, "", 0
        self._program, self._idle, self._turn = None, None, asyncio.Lock()

    def state(self):
        busy = self.fetching is not None and not self.fetching.done()
        return {"offered": self.offered, "ready": self.offered and self.ready(), "size": self.model["size"],
                "got": self.got if busy else 0, "fetching": busy, "trouble": self.trouble}

    def ready(self):
        # Its SHA-256 was checked before the file was given this name, in a folder only the operator writes to.
        try:
            return self.path.stat().st_size == self.model["size"]
        except OSError:
            return False

    def get(self):
        """Start the one download, on the operator's press."""
        if not self.ready() and (self.fetching is None or self.fetching.done()):
            self.trouble, self.got = "", 0
            self.fetching = asyncio.create_task(self._get())

    async def _get(self):
        part = self.folder / (self.model["name"] + ".part")

        def count(size):
            self.got = size
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            digest = await asyncio.to_thread(self._fetch, self.model["url"], part, self.model["size"], count)
            if part.stat().st_size != self.model["size"] or digest != self.model["sha256"]:
                raise ValueError("what came is not the file it should be, so it was thrown away")
            part.replace(self.path)
        except (OSError, ValueError) as exc:
            self.trouble = str(exc) if type(exc) is ValueError else "The download broke off. Try it again."
            part.unlink(missing_ok=True)

    async def _started(self):
        if self._program is None or self._program.returncode is not None:
            command = self.command or [sys.executable, "-I", os.path.abspath(__file__), str(self.path)]
            self._program = await asyncio.create_subprocess_exec(
                *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env={"PATH": os.defpath, "HOME": str(self.folder), "LANG": "C.UTF-8"}, start_new_session=True)
        return self._program

    async def words(self, sound):
        """The words in 16-bit samples; ValueError in plain words when there is no telling."""
        if not self.offered or not self.ready():
            raise ValueError("the voice model is not on this machine yet")
        if len(sound) % 2 or len(sound) > MAX_SOUND:
            raise ValueError(f"that could not be read as sound of up to {MAX_SECONDS // 60} minutes")
        async with self._turn:
            if self._idle is not None:
                self._idle.cancel()
            try:
                async with asyncio.timeout(PATIENCE):
                    program = await self._started()
                    program.stdin.write(len(sound).to_bytes(4, "little") + sound)
                    await program.stdin.drain()
                    answer = json.loads(await program.stdout.readline())
            except (OSError, TimeoutError, ValueError, asyncio.LimitOverrunError):
                await self.rest()
                raise ValueError("it could not make that out. Try it once more") from None
            except asyncio.CancelledError:
                await self.rest()  # half an answer must not be read as the next one's
                raise
            self._idle = asyncio.get_running_loop().call_later(IDLE, lambda: asyncio.ensure_future(self._tired()))
        if "error" in answer:
            raise ValueError("it could not make that out. Try it once more")
        return answer["text"]

    async def _tired(self):
        async with self._turn:
            await self.rest()

    async def rest(self):
        """End the engine's program; the next word starts it again."""
        program, self._program = self._program, None
        if program is not None and program.returncode is None:
            program.kill()
            await program.wait()

    async def close(self):
        if self._idle is not None:
            self._idle.cancel()
        if self.fetching is not None and not self.fetching.done():
            self.fetching.cancel()
        await self.rest()


def fetched(url, part, most, count):
    """Fetch one https file to `part` and return its SHA-256. A redirect away from https is refused."""
    from urllib.error import HTTPError
    from urllib.request import HTTPRedirectHandler, build_opener

    class OnlyHttps(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not newurl.startswith("https://"):
                raise HTTPError(newurl, code, "not https", headers, fp)
            return super().redirect_request(req, fp, code, msg, headers, newurl)
    digest, size = sha256(), 0
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file, build_opener(OnlyHttps).open(url, timeout=60) as answer:
        while piece := answer.read(1 << 20):
            size += len(piece)
            if size > most:
                raise ValueError("what came is not the file it should be, so it was thrown away")
            digest.update(piece)
            file.write(piece)
            count(size)
    return digest.hexdigest()


if __name__ == "__main__":
    _worker(sys.argv[1])
