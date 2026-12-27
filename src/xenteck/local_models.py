"""A model that runs on this computer, for the tryout window (connections.py; docs/TRYOUT.md).

Grandpa's words, 2026-12-27, 9:04 AM Eastern: "how could we add our own model, a small one ... say a very
small model to test on the other computer". The seat is the runtime's own Ollama adapter (ollama.py), the one
that did a job on his laptop on 2026-12-15, reached from the window's APIs screen instead of a command-line
flag.

What it puts on the machine, and only after the window has told the operator the name, the source and the
size and he has pressed Download: one pinned release of the Ollama program, checked against its SHA-256
before it is unpacked, and the model he named. Both go under the tryout's own folder. Nothing is installed as
root and nothing outside that folder is changed.

What it opens: nothing. The program listens on this machine's own loopback address, on a port picked at each
start (never Ollama's well-known 11434, which a web page could guess), with its cloud features off, and it is
stopped when the window stops.

A model file of the operator's own (his word, 2026-12-27, 4:29 PM Eastern: "why don't we just have a browse
button ... a couple of smaller models that I want to try, I'll delete one, put one in"): the window sends the
file he picked in pieces, it is kept under the tryout's own folder and handed to the program as a model, and
the program is asked to load it once, so he is told at once whether this computer can run it. A model can be
taken off again from the same screen. Nothing is downloaded for this but the program itself, if it is not
here yet, and that is said first, with its size.

What stays here and what does not: the model's own calls go to no provider and need no key. The tools are the
same as for any model, so a search, a page, the terminal's internet, a made picture or clip and a connected app
still send what they send; and a conversation moved to a hosted model takes what was said here with it. The window,
the guide and the model's own brief say exactly that (a second look by the hourly run, 2026-12-27, found they
had said "nothing leaves").
"""
import asyncio
from dataclasses import replace
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from . import hosted
from .models import ProviderRefused, fitted_limits
from .ollama import OllamaProvider, _wire_name

LABEL = "this-computer"
NAME = "On this computer"
ABOUT = "A small model that runs on this computer. No key, no cost"
FILE = "local-model.json"
# The one release this runtime installs: the file's size and SHA-256 as its own release lists them, read and
# checked on 2026-12-27 (docs/DECISIONS.md). A newer model can need a newer program: that is a change here.
PIN = {"version": "0.40.26", "file": "ollama-linux-amd64.tar.zst", "bytes": 1_757_318_934,
       "sha256": "af4d3fd9162092b20626fcf1c28903d45fffe4b32a58a10343121467122a802d",
       "url": "https://github.com/ollama/ollama/releases/download/v0.40.26/ollama-linux-amd64.tar.zst",
       "from": "github.com/ollama/ollama"}
GRAPHICS = ("lib/ollama/cuda_*",)  # 2.65 GB unpacked, of use only beside an NVIDIA card
UNPACKED = {True: 2_760_000_000, False: 110_000_000}  # with and without them
LIBRARY = "https://registry.ollama.ai"
LIBRARY_NAME = "ollama.com/library"
# The window's standing request (its brief and the tools it shows) is about 4,600 tokens by the runtime's own
# count; 16,384 leaves room for the reply and some history. Measured on 2026-12-27 with the settings in
# _environment: at this window qwen3:4b holds 4.4 GB of memory and qwen3:1.7b 2.5 GB.
WINDOW = 16_384
MODEL_SECONDS = 1_800
SUGGESTED = ((7.5, "qwen3:4b"), (4.5, "qwen3:1.7b"), (0, "qwen3:0.6b"))  # by this machine's memory in GiB
# A model file of the operator's own. It is named for its file, with this tag, so the list shows where it came from.
FILE_TAG = "file"
MAGIC = b"GGUF"
PIECE = 8 * 2**20        # the window sends a file in pieces no bigger than this
MAX_FILE = 256 * 2**30
ROOM = 3 * 2**29         # what a loaded model takes beside its own file, roughly: 1.5 GiB
_SPLIT = re.compile(r"-\d{5}-of-\d{5}$")
_MODEL = re.compile(r"(?:([a-z0-9][a-z0-9._-]{0,63})/)?([a-z0-9][a-z0-9._-]{0,63})(?::([A-Za-z0-9][A-Za-z0-9._-]{0,63}))?")
_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"
MAX_ANSWER = 4_194_304


def offered():
    """Whether this machine can run the pinned program at all: Linux on a 64-bit Intel or AMD processor."""
    return sys.platform == "linux" and platform.machine() in {"x86_64", "AMD64"}


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("the download was sent on to an address that is not https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, headers=None, timeout=60):
    """Open one https address and return the open reply; wherever it is sent on to must be https too."""
    if not url.startswith("https://"):
        raise ValueError("downloads are https only")
    return urllib.request.build_opener(_HttpsOnly).open(urllib.request.Request(url, headers=headers or {}), timeout=timeout)


def canonical(model):
    """A model's name as Ollama keeps it ("qwen3" is "qwen3:latest"); ValueError for anything else."""
    found = _MODEL.fullmatch(model.strip()) if type(model) is str else None
    if found is None:
        raise ValueError(f"give the model's name as {LIBRARY_NAME} writes it, such as qwen3:4b")
    owner, name, tag = found.groups()
    return (f"{owner}/" if owner else "") + name + ":" + (tag or "latest")


def named_for(name):
    """The model name one of the operator's own files gets: its file name in the letters a model's name can
    have, tagged ":file". ValueError, in plain words, for a file that is not one whole model."""
    stem = name.strip().replace("\\", "/").rsplit("/", 1)[-1] if type(name) is str else ""
    if not stem.lower().endswith(".gguf") or len(stem) < 6:
        raise ValueError("model files end in .gguf; pick one of those")
    stem = stem[:-5]
    if "mmproj" in stem.lower():
        raise ValueError("that file is the part of a model that reads pictures, not the model itself; pick the other .gguf beside it")
    if _SPLIT.search(stem):
        raise ValueError("that model is split over several files; this window takes a model that is one file")
    plain = re.sub(r"[^a-z0-9._-]+", "-", stem.lower()).strip("-._")
    if not plain:
        raise ValueError("give the file a name with letters or numbers in it first")
    if len(plain) > 64:
        # A long name keeps its start and its end, where a file says which version of a model it is (Q4_K_M), with a
        # few letters of its own between, so two versions of one model never become the same name.
        mark = hashlib.sha256(plain.encode("ascii")).hexdigest()[:5]
        plain = plain[:36].rstrip("-._") + "-" + mark + "-" + plain[-21:].lstrip("-._")
    return f"{plain}:{FILE_TAG}"


def why_not(said, model):
    """What the program's own refusal means, in plain words. Its own words are shown only for a refusal this
    runtime has no words for, cut short, so the operator is not left with nothing to go on."""
    own, said = " ".join("".join(c if c.isprintable() else " " for c in said).split())[:200], said.lower()
    if "memory" in said:
        return f"this computer does not have the free memory {model} needs; close other programs or pick a smaller model"
    if "not found" in said:
        return f"the model {model} is not on this computer any more; add it again with the APIs button"
    if "does not support tools" in said:
        return f"the model {model} cannot use tools"
    if "unknown model architecture" in said or "error loading model" in said:
        return f"the model program this runtime installs does not know the kind of model {model} is yet"
    return f"the model program on this computer refused the request for {model}" + (f" (it said: {own})" if own else "")


def _address(model):
    owner, name, tag = _MODEL.fullmatch(canonical(model)).groups()
    return f"{LIBRARY}/v2/{owner or 'library'}/{name}/manifests/{tag}"


def suggested(memory):
    return next(model for need, model in SUGGESTED if memory >= need * 2**30)


def _memory():
    try:
        with open("/proc/meminfo", encoding="ascii") as file:
            return int(next(line for line in file if line.startswith("MemTotal:")).split()[1]) * 1024
    except (OSError, StopIteration, ValueError):
        return 0


def _graphics():
    """Whether an NVIDIA card is in reach of this Linux (inside WSL its tools sit in /usr/lib/wsl/lib)."""
    return shutil.which("nvidia-smi") is not None or Path("/usr/lib/wsl/lib/nvidia-smi").exists()


def _dies_with_us():
    """Runs in the new process before the program: the kernel ends it when the thread that started it ends."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:  # noqa: BLE001 - a kernel without it still has stop() and the sweep at the next start
        pass


class LocalProgram:
    """The Ollama program under one folder of the operator's own: fetched, started, asked and stopped here."""

    def __init__(self, folder, *, pin=PIN, fetch=fetch, window=WINDOW, memory=None, graphics=None):
        self.folder, self.pin, self.fetch, self.window = Path(folder), dict(pin), fetch, window
        self.memory = _memory() if memory is None else memory
        self.graphics = _graphics() if graphics is None else graphics
        self.reserved = 20_480  # bytes of a request the tools take; cli.build_runtime says what they are
        self.port, self._process, self._lock = None, None, asyncio.Lock()
        self._job, self._task, self._stated, self._can, self._closing = None, None, None, {}, False
        self._file = None  # the file the operator picked, while its pieces come in (file_statement)
        self._pieces = threading.Lock()

    # Where things are

    @property
    def program(self):
        return self.folder / "program"

    @property
    def binary(self):
        return self.program / "bin" / "ollama"

    def installed(self):
        try:
            return self.binary.is_file() and (self.program / "VERSION").read_text(encoding="ascii").strip() == self.pin["version"]
        except (OSError, ValueError):
            return False

    def running(self):
        return self._process is not None and self._process.poll() is None

    def seat(self, model, **options):
        return LocalSeat(self, canonical(model), **options)

    def limits(self, limits):
        """The engine's budgets for a task in this seat: what fits the window, and time for a slow machine."""
        return replace(fitted_limits(limits, self.window, self.reserved),
                       provider_seconds=max(limits.provider_seconds, MODEL_SECONDS))

    # Starting and stopping

    def _environment(self, port):
        keep = ("PATH", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy", "SSL_CERT_FILE")
        return {name: os.environ[name] for name in keep if name in os.environ} | {
            "HOME": str(self.folder / "home"), "OLLAMA_HOST": f"127.0.0.1:{port}", "OLLAMA_MODELS": str(self.folder / "models"),
            "OLLAMA_NO_CLOUD": "1", "OLLAMA_KEEP_ALIVE": "30m", "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1",
            # A quarter less memory for the same window, at the same speed (measured, see WINDOW).
            "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}

    def _sweep(self):
        """End a program an earlier window of ours left running here: the one its own note names, and only if
        that process was started as this folder's program."""
        note = self.folder / "program.pid"
        try:
            pid = int(note.read_text(encoding="ascii"))
            if os.fsencode(self.binary) in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0"):
                os.kill(pid, signal.SIGTERM)
                for _ in range(50):
                    if Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z":
                        break  # ended, and only waiting for whoever started it to look
                    time.sleep(0.1)
        except (OSError, ValueError, IndexError):
            pass  # no note, no such process any more, or not ours to end
        note.unlink(missing_ok=True)

    async def ready(self):
        """The port the program answers on, starting it first if it is not running."""
        async with self._lock:
            if self.running() and self.port is not None:
                return self.port
            if not self.installed():
                raise ValueError("the model program is not on this computer yet; add it with the APIs button")
            await asyncio.to_thread(self._sweep)
            for path in (self.folder / "home", self.folder / "models"):
                path.mkdir(mode=0o700, parents=True, exist_ok=True)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            # Started from this thread, the one that lives as long as the window does (see _dies_with_us).
            with open(self.folder / "program.log", "ab") as log:
                process = subprocess.Popen([str(self.binary), "serve"], env=self._environment(port), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                           preexec_fn=_dies_with_us)
            (self.folder / "program.pid").write_text(str(process.pid), encoding="ascii")
            self._process, self.port = process, port
            for _ in range(300):
                if process.poll() is not None:
                    break
                try:
                    if (await asyncio.to_thread(self._ask, "GET", "/api/version", None, 2))[0] == 200:
                        return port
                except (OSError, ValueError):
                    pass
                await asyncio.sleep(0.1)
            self.stop()
            raise ValueError(f"the model program did not start; what it said is in {self.folder / 'program.log'}")

    def stop(self):
        """End the program this window started, and a download still on its way. Safe to call twice, and when
        nothing was started."""
        process, self._process, self.port = self._process, None, None
        self._closing = True  # the download's own thread looks at this between pieces
        if self._task is not None and not self._task.done():
            try:
                self._task.cancel()
            except RuntimeError:
                pass  # its loop is already closed
        self._drop_file()
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(5)
        (self.folder / "program.pid").unlink(missing_ok=True)

    # Asking the program

    def _ask(self, method, path, body=None, timeout=30):
        """(status, the reply's bytes) from the program on its loopback port."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(method, path, body=None if body is None else json.dumps(body).encode("utf-8"),
                         headers={"Content-Type": "application/json", "Connection": "close"})
            with conn.getresponse() as response:
                raw = response.read(MAX_ANSWER + 1)
                if len(raw) > MAX_ANSWER:
                    raise ValueError("the model program's answer was too long to read")
                return response.status, raw
        finally:
            conn.close()

    async def _json(self, method, path, body=None, missing=None):
        status, raw = await asyncio.to_thread(self._ask, method, path, body)
        try:
            found = json.loads(raw)
        except ValueError:
            found = None
        if status == 404 and missing:
            raise ValueError(missing)
        if status != 200 or type(found) is not dict:
            raise ValueError("the model program on this computer did not answer as expected")
        return found

    def _has(self, digest):
        """Whether the program holds a file under this SHA-256."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request("HEAD", f"/api/blobs/sha256:{digest}", headers={"Connection": "close"})
            with conn.getresponse() as response:
                response.read()
                return response.status == 200
        finally:
            conn.close()

    async def can(self, model, digest=None):
        """What the program says a model here can do, such as "tools" and "thinking"."""
        key = (model, digest)
        if digest is None or key not in self._can:
            said = (await self._json("POST", "/api/show", {"model": model}, f"the model {model} is not on this computer; "
                                     "download it with the APIs button or pick another model")).get("capabilities")
            found = frozenset(item for item in said if type(item) is str) if type(said) is list else frozenset()
            if digest is None:
                return found
            self._can[key] = found
        return self._can[key]

    async def models(self):
        """The models on this computer as the picker lists them; one that cannot use tools says so."""
        await self.ready()
        listed = (await self._json("GET", "/api/tags")).get("models")
        rows = []
        for entry in listed if type(listed) is list else []:
            name, size = (entry.get("name"), entry.get("size")) if type(entry) is dict else (None, None)
            if type(name) is not str or not hosted._MODEL.fullmatch(name):
                continue
            can = await self.can(name, entry.get("digest") if type(entry.get("digest")) is str else "")
            rows.append({"id": name, "name": name + (f" · {_size(size)}" if type(size) is int else ""), "context": self.window,
                         "prompt": 0.0, "completion": 0.0, "tools": "tools" in can, "sees": False})
        return rows

    async def remove(self, model):
        """Take one model off this computer: the program deletes what it keeps for it. A file of the operator's
        own that it was made from is somewhere else and is not touched."""
        model = canonical(model)
        await self.ready()
        status, _ = await asyncio.to_thread(self._ask, "DELETE", "/api/delete", {"model": model})
        if status == 404:
            raise ValueError(f"the model {model} is not on this computer")
        if status != 200:
            raise ValueError(f"the model program could not take {model} off this computer")
        self._can = {key: value for key, value in self._can.items() if key[0] != model}
        return model

    # What the window says before anything comes down, and the download itself

    def _manifest(self, model):
        try:
            with self.fetch(_address(model), {"Accept": _MANIFEST}, 30) as reply:
                found = json.loads(reply.read(MAX_ANSWER))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ValueError(f"{LIBRARY_NAME} has no model called {model}") from None
            raise ValueError(f"{LIBRARY_NAME} did not answer for {model}") from None
        except (OSError, ValueError):
            raise ValueError(f"{LIBRARY_NAME} did not answer for {model}") from None
        sizes = [layer.get("size") for layer in found.get("layers", []) if type(layer) is dict] if type(found) is dict else []
        if not sizes or any(type(size) is not int or size < 0 for size in sizes):
            raise ValueError(f"{LIBRARY_NAME} did not say how big {model} is")
        return sum(sizes)

    async def statement(self, model):
        """What adding this model would bring down, from where and how big. Nothing is downloaded here; the
        download (begin) is refused for a model this has not been said for."""
        model = canonical(model)
        here = await self.models() if self.installed() else []
        row = next((row for row in here if row["id"] == model), None)
        said = {"model": model, "present": row is not None, "tools": None if row is None else row["tools"],
                "have": [row["id"] for row in here if row["tools"]], "model_bytes": 0, "program_bytes": 0,
                "program": {key: self.pin[key] for key in ("file", "from", "version")}, "library": LIBRARY_NAME,
                "memory": self.memory, "graphics": self.graphics, "enough": True}
        if row is None:
            said["model_bytes"] = await asyncio.to_thread(self._manifest, model)
            unpacked = 0
            if not self.installed():
                said["program_bytes"], unpacked = self.pin["bytes"], UNPACKED[self.graphics]
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            said["enough"] = shutil.disk_usage(self.folder).free >= said["model_bytes"] + said["program_bytes"] + unpacked + 2**30
            self._stated = model if said["enough"] else None
        return said

    # A model file of the operator's own

    def _drop_file(self):
        file, self._file = self._file, None
        if file is not None:
            file["path"].unlink(missing_ok=True)

    async def file_statement(self, name, size):
        """What bringing in one of the operator's own model files would do: the name it gets, what it takes on
        the disk, whether the program has to come down first, and whether this computer's memory looks like
        enough. Nothing is copied or downloaded here; pieces are refused for a file this has not been said for."""
        model, name = named_for(name), name.strip().replace("\\", "/").rsplit("/", 1)[-1]
        if type(size) is not int or not 8 < size <= MAX_FILE:
            raise ValueError("that file is empty, or too big to be a model")
        if self._task is not None and not self._task.done():
            raise ValueError("a download is already running; let it finish first")
        self._drop_file()
        here = await self.models() if self.installed() else []
        row = next((row for row in here if row["id"] == model), None)
        said = {"model": model, "file": name, "file_bytes": size, "present": row is not None, "tools": None if row is None else row["tools"],
                "program_bytes": 0, "program": {key: self.pin[key] for key in ("file", "from", "version")},
                "memory": self.memory, "fits": not self.memory or size + ROOM <= self.memory, "enough": True, "piece": PIECE}
        if row is None:
            unpacked = 0
            if not self.installed():
                said["program_bytes"], unpacked = self.pin["bytes"], UNPACKED[self.graphics]
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            said["enough"] = shutil.disk_usage(self.folder).free >= size + said["program_bytes"] + unpacked + 2**30
            if said["enough"]:
                self._file = {"name": name, "model": model, "bytes": size, "got": 0, "seen": hashlib.sha256(),
                              "path": self.folder / "file.part"}
                self._file["path"].unlink(missing_ok=True)
        return said

    def file_piece(self, at, data):
        """One piece of that file, in order from its start. Returns how much of it is here now."""
        with self._pieces:
            file = self._file
            if file is None:
                raise ValueError("pick the file again; this window was not told about it first")
            if at != file["got"] or not data or len(data) > PIECE or at + len(data) > file["bytes"]:
                self._drop_file()
                raise ValueError("the file did not arrive whole and in order; pick it again")
            if at == 0 and data[:4] != MAGIC:
                self._drop_file()
                raise ValueError("that file is not a model this program can read: a model file ends in .gguf and starts with "
                                 "the letters GGUF. Nothing was kept")
            try:
                with open(file["path"], "ab") as out:
                    out.write(data)
            except OSError:
                self._drop_file()  # a full disk is not left full: what had arrived is taken away again
                raise
            file["seen"].update(data)
            file["got"] += len(data)
            return file["got"]

    def begin_file(self):
        """Once every piece is here, start what the operator read (file_statement): the program, if this
        computer has none yet, then the file handed to it as a model and loaded once. One job at a time."""
        if self._task is not None and not self._task.done():
            raise ValueError("a download is already running; let it finish first")
        file = self._file
        if file is None or file["got"] != file["bytes"]:
            self._drop_file()
            raise ValueError("the file is not all here; pick it again")
        self._file, self._closing = None, False
        self._job = {"model": file["model"], "step": "starting", "done": 0, "total": 0, "finished": False, "error": None,
                     "tools": None, "loads": None}
        self._task = asyncio.get_running_loop().create_task(self._adopt(file, self._job))

    async def _adopt(self, file, job):
        kept, model = None, file["model"]
        try:
            if not self.installed():
                job.update(step="program", done=0, total=self.pin["bytes"])
                await asyncio.to_thread(self._install, job)
            job.update(step="starting", done=0, total=0)
            await self.ready()
            job.update(step="adding")
            digest = file["seen"].hexdigest()
            kept = await asyncio.to_thread(self._hand_over, file["path"], digest, file["bytes"])
            status, raw = await asyncio.to_thread(self._ask, "POST", "/api/create", {
                "model": model, "files": {"model.gguf": "sha256:" + digest}, "stream": False}, MODEL_SECONDS)
            if status != 200 or _field(raw, "status") != "success":
                raise ValueError(f"the model program could not read {file['name']} as a model, so nothing was added")
            kept = None  # the model's own file now; remove() is what takes it away
            self._can = {key: value for key, value in self._can.items() if key[0] != model}
            job["tools"] = "tools" in await self.can(model)
            job.update(step="trying")
            job["loads"] = await asyncio.to_thread(self._try, model)
            job.update(step="done", finished=True)
        except (ValueError, OSError, TimeoutError, subprocess.SubprocessError, http.client.HTTPException) as exc:
            job.update(finished=True, error=str(exc) if type(exc) is ValueError else
                       "it stopped before it was finished; nothing half-made was kept. Try it again")
        except asyncio.CancelledError:
            job.update(finished=True, error="the window was closed before it was finished")
            raise
        finally:
            file["path"].unlink(missing_ok=True)
            if kept is not None:
                kept.unlink(missing_ok=True)

    def _hand_over(self, path, digest, size):
        """Give the program the file under its SHA-256, the way it keeps files itself: moved into its store,
        not copied a second time. A program that does not find it there is sent it through its own door.
        Returns the file to take away again if no model comes of it, or None when it was there before."""
        if self._has(digest):
            return None
        kept = self.folder / "models" / "blobs" / f"sha256-{digest}"
        kept.parent.mkdir(parents=True, exist_ok=True)
        os.replace(path, kept)
        if self._has(digest):
            return kept
        os.replace(kept, path)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=MODEL_SECONDS)
        try:
            with open(path, "rb") as body:
                conn.request("POST", f"/api/blobs/sha256:{digest}", body=body,
                             headers={"Content-Length": str(size), "Content-Type": "application/octet-stream", "Connection": "close"})
                with conn.getresponse() as response:
                    response.read(MAX_ANSWER)
                    if response.status not in {200, 201}:
                        raise ValueError("the model program did not take the file, so nothing was added")
        finally:
            conn.close()
        return None

    def _try(self, model):
        """Load the model once with the window a chat uses. None when it loads; else why not, in plain words."""
        try:
            status, raw = self._ask("POST", "/api/generate", {"model": model, "stream": False, "options": {"num_ctx": self.window}},
                                    MODEL_SECONDS)
        except (OSError, ValueError, http.client.HTTPException):
            return "the model program did not answer while loading it"
        if status == 200:
            return None
        return why_not(str(_field(raw, "error") or ""), model)

    def status(self):
        job = None if self._job is None else dict(self._job)
        return {"installed": self.installed(), "running": self.running(), "job": job, "suggested": suggested(self.memory),
                "memory": self.memory, "graphics": self.graphics, "window": self.window}

    def begin(self, model):
        """Start the download the operator just read the size of (statement). One at a time."""
        model = canonical(model)
        if self._task is not None and not self._task.done():
            raise ValueError("a download is already running")
        if self._stated != model:
            raise ValueError("ask how big it is first; nothing is downloaded before its size is shown")
        self._stated, self._closing = None, False
        self._job = {"model": model, "step": "starting", "done": 0, "total": 0, "finished": False, "error": None, "tools": None}
        self._task = asyncio.get_running_loop().create_task(self._setup(model, self._job))

    async def _setup(self, model, job):
        try:
            if not self.installed():
                job.update(step="program", done=0, total=self.pin["bytes"])
                await asyncio.to_thread(self._install, job)
            job.update(step="starting", done=0, total=0)
            await self.ready()
            job.update(step="model")
            await asyncio.to_thread(self._pull, model, job)
            job["tools"] = "tools" in await self.can(model)
            job.update(step="done", finished=True, done=job["total"])
        except (ValueError, OSError, TimeoutError, subprocess.SubprocessError, http.client.HTTPException) as exc:
            job.update(finished=True, error=str(exc) if type(exc) is ValueError else
                       "the download stopped before it was finished; nothing half-made was kept. Try it again")
        except asyncio.CancelledError:
            job.update(finished=True, error="the window was closed before the download finished")
            raise

    def _install(self, job):
        """Fetch the pinned program whole, check it, and only then unpack it and put it in place."""
        if shutil.which("zstd") is None or shutil.which("tar") is None:
            raise ValueError("this Linux has no zstd to unpack the program with; run the XenTeck installer again and it adds it")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        part, fresh, pin = self.folder / "download.part", self.folder / "program.new", self.pin
        seen = hashlib.sha256()
        try:
            with self.fetch(pin["url"], None, 120) as reply, open(part, "wb") as out:
                while chunk := reply.read(1_048_576):
                    job["done"] += len(chunk)
                    if job["done"] > pin["bytes"]:
                        break
                    if self._closing:
                        raise ValueError("the window was closed before the download finished")
                    seen.update(chunk)
                    out.write(chunk)
            if job["done"] != pin["bytes"] or seen.hexdigest() != pin["sha256"]:
                raise ValueError(f"what came down from {pin['from']} is not the file this runtime checks for, so it was "
                                 "thrown away. Nothing was installed")
            job.update(step="unpacking")
            shutil.rmtree(fresh, ignore_errors=True)
            fresh.mkdir(mode=0o700)
            skip = [] if self.graphics else [f"--exclude={pattern}" for pattern in GRAPHICS]
            subprocess.run(["tar", "--zstd", "-x", "-f", str(part), "-C", str(fresh), "--no-same-owner", *skip],
                           check=True, capture_output=True, timeout=1_800)
            if not (fresh / "bin" / "ollama").is_file():
                raise ValueError("the program's file did not hold the program. Nothing was installed")
            (fresh / "VERSION").write_text(pin["version"] + "\n", encoding="ascii")
            shutil.rmtree(self.program, ignore_errors=True)  # an older pinned release of ours
            os.replace(fresh, self.program)
        finally:
            part.unlink(missing_ok=True)
            shutil.rmtree(fresh, ignore_errors=True)

    def _pull(self, model, job):
        """Have the program fetch one model, keeping count. Its own words stay in its own log."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        try:
            conn.request("POST", "/api/pull", body=json.dumps({"model": model, "stream": True}).encode("utf-8"),
                         headers={"Content-Type": "application/json", "Connection": "close"})
            with conn.getresponse() as response:
                parts, ended = {}, False
                while line := response.readline(65_536):
                    try:
                        frame = json.loads(line)
                    except ValueError:
                        continue
                    if type(frame) is not dict:
                        continue
                    if "error" in frame:
                        said = str(frame["error"]).lower()
                        if "newer version" in said:
                            raise ValueError(f"the model {model} needs a newer model program than this runtime installs")
                        if "not exist" in said or "not found" in said:
                            raise ValueError(f"{LIBRARY_NAME} has no model called {model}")
                        raise ValueError(f"the model program could not download {model}")
                    if type(frame.get("digest")) is str and type(frame.get("total")) is int:
                        done = frame.get("completed")
                        parts[frame["digest"]] = (done if type(done) is int else 0, frame["total"])
                        job.update(done=sum(done for done, _ in parts.values()), total=sum(total for _, total in parts.values()))
                    ended = frame.get("status") == "success"
                if response.status != 200 or not ended:
                    raise ValueError(f"the model program could not download {model}")
        finally:
            conn.close()


def _field(raw, name):
    """One field of the program's JSON answer, or None when it did not answer as an object."""
    try:
        found = json.loads(raw)
    except ValueError:
        return None
    return found.get(name) if type(found) is dict else None


def _size(count):
    return f"{count / 1e9:.1f} GB" if count >= 1e9 else f"{max(1, round(count / 1e6))} MB"


WORDS_ONLY = ("You cannot use tools in this seat: this model has none. Answer in words only, and say so plainly when "
              "a job needs a tool you do not have.")


def _words_only(messages):
    """The same conversation for a model with no tools: its brief ends by saying it has none."""
    if messages and messages[0].get("role") == "system":
        return [messages[0] | {"content": messages[0]["content"] + "\n\n" + WORDS_ONLY}, *messages[1:]]
    return [{"role": "system", "content": WORDS_ONLY}, *messages]


class LocalSeat(OllamaProvider):
    """One model on this computer in the seat: the runtime's own Ollama adapter, with every tool under its
    plain name (a small model cannot keep a coded one) and the program asked where it listens before each call."""
    SERVER = "model program"
    where = "this computer"
    wire_name = staticmethod(hosted.plain_name)

    def __init__(self, program, model, *, timeout=MODEL_SECONDS):
        super().__init__(model, port=1, timeout=timeout, context_tokens=program.window)
        self.program, self.busy, self._thinks = program, None, False
        self.seat_mark = {"seat": "LOCAL", "provider": LABEL, "model": model, "protocol": "ollama", "host": self.where}

    def __repr__(self):
        return f"LocalSeat({self.model!r})"

    def sibling(self, model):
        return LocalSeat(self.program, canonical(model), timeout=self.timeout)

    def brief_line(self):
        return (f"Model: on this computer. You are {self.model}, run by a program on the operator's own machine. "
                "Your own answers go to no provider. A tool that reaches outside (a search, a page, the terminal's "
                "internet, a picture, a clip, a connected app) still sends what you put into it.")

    def names_of(self, tools):
        plain = hosted.one_name_each(tool["name"] for tool in tools)
        also = {self.wire_name(name): name for name in getattr(tools, "also", ())}
        return also | {_wire_name(tool["name"]): tool["name"] for tool in tools} | plain

    def wire_extras(self):
        # A model that thinks keeps its thinking apart from its answer only when asked to think.
        return {"think": True} if self._thinks else {}

    def refused(self, response):
        try:
            said = str(json.loads(response.read(4_096)).get("error", ""))
        except (ValueError, AttributeError):
            said = ""
        raise ProviderRefused(why_not(said, self.model), sent=True)

    async def models(self):
        return await self.program.models()

    async def generate(self, messages, tools, settings):
        try:
            self.port = await self.program.ready()
            can = await self.program.can(self.model, "")
        except ValueError as exc:
            raise ProviderRefused(str(exc), sent=False) from None
        self._thinks = "thinking" in can
        if "tools" not in can:
            # It can talk and nothing more: it is offered no tool, and told so, instead of being turned away.
            messages, tools = _words_only(messages), ()
        self.busy = f"{self.model} is working on this computer. A small computer can take a few minutes"
        try:
            async for event in super().generate(messages, tools, settings):
                yield event
        finally:
            self.busy = None
