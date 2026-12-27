"""A model that runs on this computer (local_models.py), from the window's APIs screen.

Everything runs against stand-ins: a made-up "program" that speaks Ollama's protocol on loopback, a made-up
archive that holds it, and a made-up library. Nothing is downloaded from the internet and no real model runs.
"""
import asyncio
import hashlib
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import types
import unittest
import unittest.mock
import urllib.error

try:
    import httpx
except ImportError:
    httpx = None

from test_chat_window import kinds, said
from test_connections import KEYS, ApisWindow, presets
from xenteck import local_models, tryout
from xenteck.connections import Connections
from xenteck.local_models import LABEL, LocalProgram, canonical, suggested
from xenteck.models import OPEN_SEAT_LIMITS, ProviderRefused

GIB = 2**30
SIZE_FIRST = ("A model on this computer: nothing came down before its size was shown, and the program was checked against "
              "its pinned SHA-256 before it was unpacked; a file that did not match was thrown away with nothing installed.")
OWN_PORT = ("A model on this computer: the program ran on a loopback port of its own with its cloud features off, listed "
            "what could use tools, and was gone when the window stopped; one a killed window left behind was ended at the next start.")
WHAT_GOES = ("A model on this computer: its own conversation reached no provider; moved to a hosted model, the "
             "conversation took what was said here with it, as the guide says.")
IN_WINDOW = ("A model on this computer: added in the window with no key, it did a tool job under plain tool names inside its "
             "own window and the record named it; one with no tools was seated to talk only and offered none; one with no "
             "memory or no download was refused in plain words; the wall on addresses stood.")
OWN_FILE = ("A model file of his own: what it would do was said before a byte was kept; it was handed to the program under "
            "its SHA-256 without a second copy and loaded once, and one that would not load said why; a file that was not a "
            "model was thrown away with nothing added.")
IN_AND_OUT = ("A model file of his own: sent through the window in pieces it became a model in the list; removing a model took "
              "it off this computer, moved new conversations to one that was left, and disconnected the seat with the last one.")


def model_file(kind, size=64):
    """A made-up model file: the four letters every real one starts with, a version, and the kind the made-up program reads."""
    return b"GGUF\x03\0\0\0" + kind.encode("ascii") + bytes(range(256)) * (size // 256 + 1)
SIZES = {"tiny:1b": 600, "thinker:1b": 700, "plain:1b": 500, "nomem:1b": 800}
# The made-up program: `ollama serve` on OLLAMA_HOST. What it was started with, what it holds and every chat
# request it got are files in its own models folder, where a test reads them.
PROGRAM = r'''#!%s
import hashlib, json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
if sys.argv[1:] != ["serve"]:
    sys.exit(2)
host, port = os.environ["OLLAMA_HOST"].split(":")
store = os.environ["OLLAMA_MODELS"]
os.makedirs(store, exist_ok=True)
with open(os.path.join(store, "started.json"), "w") as file:
    json.dump({key: value for key, value in os.environ.items() if key.startswith("OLLAMA_") or key == "HOME"}, file)
SIZES = %r


def kept(name, otherwise):
    try:
        with open(os.path.join(store, name)) as file:
            return json.load(file)
    except OSError:
        return otherwise


def keep(name, value):
    with open(os.path.join(store, name + ".new"), "w") as file:
        json.dump(value, file)
    os.replace(os.path.join(store, name + ".new"), os.path.join(store, name))


def have():
    return kept("have.json", [])


def made():
    """Models made from a file: name -> {"kind", "digest", "size"}. A made-up file says its kind after its first 8 bytes."""
    return kept("made.json", {})


def blob(digest):
    """Where a file is kept under its SHA-256. A store with the file "elsewhere" in it keeps them somewhere of its own,
    as a later release of the real program might."""
    odd = os.path.exists(os.path.join(store, "elsewhere"))
    return os.path.join(store, "own" if odd else "blobs", ("" if odd else "sha256-") + digest)


def talks_only(model):
    return model.startswith("plain") or made().get(model, {}).get("kind") == "plain"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, body, lines=False):
        raw = ("".join(json.dumps(row) + "\n" for row in body) if lines else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/api/version":
            return self.answer(200, {"version": "0.0.test"})
        if self.path == "/api/tags":
            return self.answer(200, {"models": [{"name": name, "size": SIZES.get(name) or made()[name]["size"], "digest": "d-" + name}
                                                for name in have()]})
        self.answer(404, {"error": "not found"})

    def do_HEAD(self):
        found = self.path.startswith("/api/blobs/sha256:") and os.path.exists(blob(self.path.rpartition(":")[2]))
        self.send_response(200 if found else 404)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_DELETE(self):
        model = json.loads(self.rfile.read(int(self.headers["Content-Length"]))).get("model")
        if self.path != "/api/delete" or model not in have():
            return self.answer(404, {"error": "model '%%s' not found" %% model})
        was = made()
        if model in was:
            if not any(other["digest"] == was[model]["digest"] for name, other in was.items() if name != model):
                os.remove(blob(was[model]["digest"]))
            keep("made.json", {name: other for name, other in was.items() if name != model})
        keep("have.json", [name for name in have() if name != model])
        self.answer(200, {})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/api/blobs/sha256:"):
            digest = self.path.rpartition(":")[2]
            if hashlib.sha256(raw).hexdigest() != digest:
                return self.answer(400, {"error": "digest mismatch"})
            os.makedirs(os.path.dirname(blob(digest)), exist_ok=True)
            with open(blob(digest), "wb") as file:
                file.write(raw)
            return self.answer(201, {})
        body = json.loads(raw)
        model = body.get("model")
        if self.path == "/api/show":
            if model not in have():
                return self.answer(404, {"error": "model '%%s' not found" %% model})
            return self.answer(200, {"capabilities": ["completion"] + ([] if talks_only(model) else ["tools"])
                                     + (["thinking"] if model.startswith("thinker") else [])})
        if self.path == "/api/create":
            digest = list(body["files"].values())[0].removeprefix("sha256:")
            try:
                with open(blob(digest), "rb") as file:
                    data = file.read()
            except OSError:
                return self.answer(400, {"error": "blob not found"})
            kind = data[8:13].decode("ascii", "replace")
            if data[:4] != b"GGUF" or kind not in {"tools", "plain", "alien", "heavy"}:
                return self.answer(500, {"error": "error reading GGUF item 0: string 7741253909425845610 exceeds maximum 16777216"})
            keep("made.json", made() | {model: {"kind": kind, "digest": digest, "size": len(data)}})
            keep("have.json", sorted(set(have()) | {model}))
            return self.answer(200, {"status": "success"})
        if self.path == "/api/generate":
            with open(os.path.join(store, "loads.jsonl"), "a") as file:
                file.write(json.dumps(body) + "\n")
            kind = made().get(model, {}).get("kind")
            if kind == "alien":
                return self.answer(500, {"error": "llama-server process has terminated: exit status 1: error loading model: "
                                                  "unknown model architecture: 'alien'"})
            if kind == "heavy":
                return self.answer(500, {"error": "model requires more system memory (9.9 GiB) than is available (1.0 GiB)"})
            return self.answer(200, {"model": model, "response": "", "done": True, "done_reason": "load"})
        if self.path == "/api/pull":
            if model.startswith("missing"):
                return self.answer(200, [{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}], lines=True)
            if model.startswith("newer"):
                return self.answer(200, [{"error": "pull model manifest: 412: this model requires a newer version of Ollama"}], lines=True)
            total = SIZES[model]
            keep("have.json", sorted(set(have()) | {model}))
            return self.answer(200, [{"status": "pulling manifest"},
                                     {"status": "pulling a", "digest": "sha256:a", "total": total, "completed": total // 2},
                                     {"status": "pulling a", "digest": "sha256:a", "total": total, "completed": total},
                                     {"status": "verifying sha256 digest"}, {"status": "success"}], lines=True)
        if self.path == "/api/chat":
            with open(os.path.join(store, "chats.jsonl"), "a") as file:
                file.write(json.dumps(body) + "\n")
            if model.startswith("nomem"):
                return self.answer(500, {"error": "model requires more system memory (9.9 GiB) than is available (1.0 GiB)"})
            if talks_only(model):
                if body.get("tools"):
                    return self.answer(400, {"error": "registry.ollama.ai/library/%%s does not support tools" %% model})
                return self.answer(200, {"model": model, "message": {"role": "assistant", "content": "I can only talk."}, "done": True,
                                         "done_reason": "stop", "prompt_eval_count": 30, "eval_count": 5})
            if body["messages"][-1]["role"] == "tool":
                message = {"role": "assistant", "content": "I wrote hello.txt."}
            else:
                message = {"role": "assistant", "content": "", "thinking": "The file tool will do it.", "tool_calls": [
                    {"id": "call_1", "function": {"index": 0, "name": "file_write", "arguments": {"path": "hello.txt", "text": "hello"}}}]}
            return self.answer(200, {"model": model, "message": message, "done": True, "done_reason": "stop",
                                     "prompt_eval_count": 40, "eval_count": 9})
        self.answer(404, {"error": "not found"})


ThreadingHTTPServer((host, int(port)), Handler).serve_forever()
''' % (sys.executable, SIZES)


def archive(folder):
    """A made-up release file: the made-up program, and a "graphics card" file a plain computer does not unpack."""
    tree = Path(folder) / "tree"
    (tree / "bin").mkdir(parents=True)
    (tree / "lib" / "ollama" / "cuda_v12").mkdir(parents=True)
    (tree / "bin" / "ollama").write_text(PROGRAM)
    (tree / "bin" / "ollama").chmod(0o755)
    (tree / "lib" / "ollama" / "cuda_v12" / "big.so").write_bytes(b"\0" * 4_096)
    (tree / "lib" / "ollama" / "libggml-base.so").write_bytes(b"\1" * 64)
    packed = Path(folder) / "ollama-linux-amd64.tar.zst"
    subprocess.run(["tar", "--zstd", "-c", "-f", str(packed), "-C", str(tree), "bin", "lib"], check=True)
    return packed.read_bytes()


class Library:
    """The made-up internet: the release file at its pinned address, and each model's size at the library's."""

    def __init__(self, packed):
        self.packed, self.asked = packed, []
        self.pin = {"version": "0.0.test", "file": "ollama-linux-amd64.tar.zst", "bytes": len(packed),
                    "sha256": hashlib.sha256(packed).hexdigest(), "url": "https://downloads.test/ollama-linux-amd64.tar.zst",
                    "from": "downloads.test"}

    def fetch(self, url, headers=None, timeout=60):
        self.asked.append(url)
        if url == self.pin["url"]:
            return io.BytesIO(self.packed)
        name = url.removeprefix(local_models.LIBRARY + "/v2/library/").replace("/manifests/", ":")
        if name not in SIZES:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b"{}"))
        return io.BytesIO(json.dumps({"layers": [{"size": SIZES[name] - 100}, {"size": 100}]}).encode())


def gone(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z"
    except OSError:
        return True


@unittest.skipIf(shutil.which("zstd") is None, "zstd is not installed")
class TheProgram(unittest.IsolatedAsyncioTestCase):
    passed = []

    @classmethod
    def tearDownClass(cls):
        for line in sorted(cls.passed, reverse=True):
            print(line)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = Library(archive(self.root))
        self.programs = []

    def tearDown(self):
        for program in self.programs:
            program.stop()

    def program(self, name="here", **more):
        program = LocalProgram(self.root / name, pin=more.pop("pin", self.library.pin), fetch=more.pop("fetch", self.library.fetch),
                               memory=8 * GIB, graphics=more.pop("graphics", False), **more)
        self.programs.append(program)
        return program

    async def finished(self, program):
        for _ in range(600):
            job = program.status()["job"]
            if job["finished"]:
                return job
            await asyncio.sleep(0.02)
        self.fail(job)

    async def added(self, program, model):
        await program.statement(model)
        program.begin(model)
        return await self.finished(program)

    async def test_nothing_comes_down_before_its_size_is_shown_and_a_wrong_file_is_thrown_away(self):
        program = self.program()
        self.assertEqual(program.status() | {"window": 0}, {
            "installed": False, "running": False, "job": None, "suggested": "qwen3:4b", "memory": 8 * GIB, "graphics": False, "window": 0})
        with self.assertRaisesRegex(ValueError, "ask how big it is first"):
            program.begin("tiny:1b")
        said = await program.statement("tiny:1b")
        self.assertEqual({key: said[key] for key in ("model", "present", "model_bytes", "program_bytes", "enough", "library", "program")}, {
            "model": "tiny:1b", "present": False, "model_bytes": 600, "program_bytes": len(self.library.packed), "enough": True,
            "library": "ollama.com/library", "program": {"file": "ollama-linux-amd64.tar.zst", "from": "downloads.test", "version": "0.0.test"}})
        # Saying the size asked the library one thing and fetched nothing else; another model is still refused.
        self.assertEqual(self.library.asked, [local_models.LIBRARY + "/v2/library/tiny/manifests/1b"])
        with self.assertRaisesRegex(ValueError, "ask how big it is first"):
            program.begin("thinker:1b")
        self.assertFalse(program.installed() or (self.root / "here" / "program").exists())
        with self.assertRaisesRegex(ValueError, "ollama.com/library has no model called nothere:1b"):
            await program.statement("nothere:1b")

        # A file that is not the pinned one, by one changed byte or by one byte more, is never unpacked.
        for name, packed in (("changed", self.library.packed[:-1] + bytes([self.library.packed[-1] ^ 1])),
                             ("longer", self.library.packed + b"\0")):
            wrong = Library(packed)
            program = self.program(name, pin=self.library.pin, fetch=wrong.fetch)
            job = await self.added(program, "tiny:1b")
            self.assertIn("is not the file this runtime checks for, so it was thrown away. Nothing was installed", job["error"])
            self.assertEqual((program.installed(), program.running(), sorted(p.name for p in (self.root / name).iterdir())), (False, False, []))
        # A window closed in the middle of the download stops it, and nothing half-made is left.
        class Slow(io.BytesIO):
            def read(self, size=-1):
                time.sleep(0.05)
                return super().read(100)

        def trickle(url, headers=None, timeout=60):
            return Slow(self.library.packed) if url == self.library.pin["url"] else self.library.fetch(url, headers, timeout)
        slow = self.program("slow", fetch=trickle)
        await slow.statement("tiny:1b")
        slow.begin("tiny:1b")
        while not slow.status()["job"]["done"]:
            await asyncio.sleep(0.01)
        slow.stop()
        self.assertEqual((await self.finished(slow))["error"], "the window was closed before the download finished")
        for _ in range(100):
            if not list((self.root / "slow").iterdir()):
                break
            await asyncio.sleep(0.02)
        self.assertEqual((slow.installed(), slow.running(), list((self.root / "slow").iterdir())), (False, False, []))
        self.passed.append(SIZE_FIRST)

    async def test_the_program_runs_on_a_port_of_its_own_and_is_gone_when_the_window_stops(self):
        program = self.program()
        job = await self.added(program, "tiny:1b")
        self.assertEqual((job["error"], job["step"], job["tools"], job["done"], job["total"]), (None, "done", True, 600, 600))
        folder = self.root / "here"
        started = json.loads((folder / "models" / "started.json").read_text())
        self.assertEqual((started["OLLAMA_HOST"], started["OLLAMA_NO_CLOUD"], started["HOME"], started["OLLAMA_MODELS"]),
                         (f"127.0.0.1:{program.port}", "1", str(folder / "home"), str(folder / "models")))
        self.assertNotEqual(program.port, 11434)
        # A computer with no NVIDIA card does not unpack the graphics-card files; one with a card does.
        self.assertEqual((program.installed(), (folder / "program" / "lib" / "ollama" / "libggml-base.so").exists(),
                          (folder / "program" / "lib" / "ollama" / "cuda_v12").exists()), (True, True, False))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["home", "models", "program", "program.log", "program.pid"])
        card = self.program("card", graphics=True)
        self.assertIsNone((await self.added(card, "tiny:1b"))["error"])
        self.assertTrue((self.root / "card" / "program" / "lib" / "ollama" / "cuda_v12" / "big.so").exists())

        # What is here and what can use tools; a model that cannot is said so at the end of its download.
        self.assertEqual((await self.added(program, "plain:1b"))["tools"], False)
        self.assertEqual([(row["id"], row["tools"], row["prompt"], row["context"]) for row in await program.models()],
                         [("plain:1b", False, 0.0, 16_384), ("tiny:1b", True, 0.0, 16_384)])
        again = await program.statement("tiny:1b")
        self.assertEqual((again["present"], again["tools"], again["have"], again["model_bytes"], again["program_bytes"]),
                         (True, True, ["tiny:1b"], 0, 0))
        self.assertEqual((await program.statement("thinker:1b"))["program_bytes"], 0)  # the program is paid for once
        for name, words in (("missing:1b", "ollama.com/library has no model called missing:1b"),
                            ("newer:1b", "the model newer:1b needs a newer model program than this runtime installs")):
            program._stated = name  # its size was "shown": the library stand-in knows no such model
            program.begin(name)
            self.assertEqual((await self.finished(program))["error"], words)

        # Stopping ends it. A program a killed window left behind is ended by the next start, and only that one.
        pid = program._process.pid
        program.stop()
        program.stop()
        self.assertTrue(gone(pid) and not (folder / "program.pid").exists())
        left = self.program()
        await left.ready()
        orphan, left._process = left._process, None  # as after a kill: nobody stops it
        next_ = self.program()
        port = await next_.ready()
        orphan.wait(5)
        self.assertTrue(gone(orphan.pid) and next_.running() and port == next_.port)
        self.assertEqual((await next_.models())[1]["id"], "tiny:1b")
        self.passed.append(OWN_PORT)

    async def given(self, program, name, data, pieces=1):
        """Bring one made-up file in the way the window does: said first, sent in order, then begun."""
        said = await program.file_statement(name, len(data))
        step = -(-len(data) // pieces)
        for at in range(0, len(data), step):
            program.file_piece(at, data[at:at + step])
        program.begin_file()
        return said, await self.finished(program)

    async def test_a_model_file_of_his_own_is_said_first_handed_over_once_and_tried(self):
        program, folder = self.program(), self.root / "here"
        good = model_file("tools", 5_000)
        digest = hashlib.sha256(good).hexdigest()
        # Said first: the name it gets, its size, and that the program has to come down before it. Nothing is kept yet.
        said = await program.file_statement("C:\\Users\\him\\models\\My Model-Q4_K_M.gguf", len(good))
        self.assertEqual(said, {"model": "my-model-q4_k_m:file", "file": "My Model-Q4_K_M.gguf", "file_bytes": len(good),
                                "present": False, "tools": None, "program_bytes": len(self.library.packed), "memory": 8 * GIB, "fits": True,
                                "enough": True, "piece": 8 * 2**20,
                                "program": {"file": "ollama-linux-amd64.tar.zst", "from": "downloads.test", "version": "0.0.test"}})
        self.assertEqual((self.library.asked, program.installed(), list(folder.iterdir())), ([], False, []))
        with self.assertRaisesRegex(ValueError, "the file is not all here; pick it again"):
            program.begin_file()
        with self.assertRaisesRegex(ValueError, "this window was not told about it first"):
            program.file_piece(0, good)  # the refusal above forgot the file
        # A file that is too big for this computer's memory, or its disk, is said so before anything is copied.
        self.assertEqual((await program.file_statement("big.gguf", 7 * GIB))["fits"], False)
        with unittest.mock.patch.object(local_models.shutil, "disk_usage", return_value=types.SimpleNamespace(free=GIB)):
            tight = await program.file_statement("tight.gguf", len(good))
        self.assertEqual(tight["enough"], False)
        with self.assertRaisesRegex(ValueError, "this window was not told about it first"):
            program.file_piece(0, good)
        # What is not one whole model file is refused by its name, and by its first four letters, with nothing kept.
        for name, words in (("notes.txt", "model files end in .gguf"), (".gguf", "model files end in .gguf"),
                            ("mmproj-My-Model-f16.gguf", "the part of a model that reads pictures, not the model itself"),
                            ("big-00001-of-00003.gguf", "split over several files"), ("---.gguf", "letters or numbers")):
            with self.assertRaisesRegex(ValueError, words):
                await program.file_statement(name, 100)
        for size in (0, 8, 257 * GIB):
            with self.assertRaisesRegex(ValueError, "empty, or too big to be a model"):
                await program.file_statement("x.gguf", size)
        await program.file_statement("renamed.gguf", 100)
        with self.assertRaisesRegex(ValueError, "starts with the letters GGUF. Nothing was kept"):
            program.file_piece(0, b"PK\x03\x04" + b"x" * 96)
        await program.file_statement("x.gguf", len(good))
        program.file_piece(0, good[:1_000])
        self.assertEqual((folder / "file.part").read_bytes(), good[:1_000])
        for at, data in ((0, good[:10]), (2_000, good[2_000:]), (1_000, b"")):
            with self.assertRaisesRegex(ValueError, "did not arrive whole and in order|not told about it first"):
                program.file_piece(at, data)
        self.assertEqual(list(folder.iterdir()), [])

        # In pieces and in order: the program comes down first (it was said), the file is moved into the program's
        # own store under its SHA-256, not copied a second time, made a model and loaded once with a chat's window.
        said, job = await self.given(program, "My Model-Q4_K_M.gguf", good, pieces=3)
        self.assertEqual((job["error"], job["step"], job["tools"], job["loads"], job["model"]), (None, "done", True, None, "my-model-q4_k_m:file"))
        self.assertEqual(self.library.asked, [self.library.pin["url"]])
        self.assertEqual(((folder / "models" / "blobs" / f"sha256-{digest}").read_bytes(), (folder / "file.part").exists()), (good, False))
        self.assertEqual(json.loads((folder / "models" / "loads.jsonl").read_text()),
                         {"model": "my-model-q4_k_m:file", "stream": False, "options": {"num_ctx": 16_384}})
        self.assertEqual([(row["id"], row["tools"], row["name"], row["prompt"]) for row in await program.models()],
                         [("my-model-q4_k_m:file", True, "my-model-q4_k_m:file · 1 MB", 0.0)])
        again = await program.file_statement("My Model-Q4_K_M.gguf", len(good))
        self.assertEqual((again["present"], again["tools"], again["program_bytes"]), (True, True, 0))
        # The same file under another name is the same file to the program: nothing is moved or sent twice.
        _, job = await self.given(program, "Same Again.gguf", good)
        self.assertEqual((job["error"], [row["id"] for row in await program.models()]), (None, ["my-model-q4_k_m:file", "same-again:file"]))

        # One that can only talk says so; one this program does not know, or this computer cannot hold, is in the
        # list and says why it did not load, in plain words; what the program itself said is not shown.
        for kind, tools, words in (("plain", False, None), ("alien", True, "does not know the kind of model alien:file is yet"),
                                   ("heavy", True, "does not have the free memory heavy:file needs")):
            _, job = await self.given(program, kind + ".gguf", model_file(kind))
            self.assertEqual((job["error"], job["tools"]), (None, tools))
            self.assertTrue(job["loads"] is None if words is None else words in job["loads"] and "GiB" not in job["loads"]
                            and "llama" not in job["loads"], job)
        self.assertEqual(local_models.why_not("Template Error:\n  line 3 " + "x" * 300, "m:file"),
                         "the model program on this computer refused the request for m:file (it said: Template Error: line 3 " + "x" * 177 + ")")
        self.assertEqual(local_models.why_not("", "m:file"), "the model program on this computer refused the request for m:file")
        # A file with the right first letters that is no model: nothing is added and its copy is taken away again.
        junk = model_file("junk!")
        _, job = await self.given(program, "junk.gguf", junk)
        self.assertEqual(job["error"], "the model program could not read junk.gguf as a model, so nothing was added")
        self.assertFalse((folder / "models" / "blobs" / f"sha256-{hashlib.sha256(junk).hexdigest()}").exists() or (folder / "file.part").exists())
        self.assertNotIn("junk:file", [row["id"] for row in await program.models()])

        # Removing takes the model and what the program kept for it; the same file under another name keeps its copy.
        self.assertEqual(await program.remove("same-again:file"), "same-again:file")
        self.assertTrue((folder / "models" / "blobs" / f"sha256-{digest}").exists())
        await program.remove("my-model-q4_k_m:file")
        self.assertFalse((folder / "models" / "blobs" / f"sha256-{digest}").exists())
        with self.assertRaisesRegex(ValueError, "the model my-model-q4_k_m:file is not on this computer"):
            await program.remove("my-model-q4_k_m:file")
        self.assertEqual([row["id"] for row in await program.models()], ["alien:file", "heavy:file", "plain:file"])

        # A program that keeps its files some other way is sent the file through its own door instead.
        (folder / "models" / "elsewhere").write_text("")
        _, job = await self.given(program, "Other Way.gguf", good)
        self.assertEqual((job["error"], job["tools"], job["loads"]), (None, True, None))
        self.assertEqual(((folder / "models" / "own" / digest).read_bytes(), (folder / "models" / "blobs" / f"sha256-{digest}").exists(),
                          (folder / "file.part").exists()), (good, False, False))
        # A disk that fills in the middle of a file is not left full: what had arrived is taken away again.
        await program.file_statement("full.gguf", len(good))
        program.file_piece(0, good[:100])
        with unittest.mock.patch("builtins.open", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            program.file_piece(100, good[100:200])
        self.assertFalse((folder / "file.part").exists())
        with self.assertRaisesRegex(ValueError, "this window was not told about it first"):
            program.file_piece(100, good[100:200])
        # A window closed while a file is on its way leaves no half of it behind.
        await program.file_statement("half.gguf", len(good))
        program.file_piece(0, good[:100])
        program.stop()
        self.assertFalse((folder / "file.part").exists())
        self.passed.append(OWN_FILE)

    async def test_names_sizes_and_what_fits(self):
        self.assertEqual([canonical(name) for name in ("qwen3", "qwen3:4b", " someone/model:Q4_K_M ")],
                         ["qwen3:latest", "qwen3:4b", "someone/model:Q4_K_M"])
        for odd in ("", "Qwen3", "hf.co/someone/model", "qwen3:4b extra", "../x", "qwen3:", "a" * 70, None):
            with self.assertRaisesRegex(ValueError, "give the model's name as ollama.com/library writes it"):
                canonical(odd)
        # A file's model name is its own file name in the letters a model name can have, and is one canonical() takes.
        named = [local_models.named_for(name) for name in ("Qwen3-0.6B-Q4_K_M.gguf", "/home/him/gemma 4 (E4B) it.GGUF", "a" * 64 + ".gguf", "x..gguf")]
        self.assertEqual(named, ["qwen3-0.6b-q4_k_m:file", "gemma-4-e4b-it:file", "a" * 64 + ":file", "x:file"])
        # A long name keeps its start and its end, so two versions of one model stay two models (the hourly run's
        # second look, 2026-12-27: cut at 64, both became one name and the second file was called already here).
        long = "DavidAU-Qwen3.5-9B-Heretic-Uncensored-Thinking-Instruct-Abliterated-GGUF-"
        one, two = (local_models.named_for(long + version + ".gguf") for version in ("IQ3_M", "Q4_K_M"))
        self.assertTrue(one != two and one.endswith("-iq3_m:file") and two.endswith("-q4_k_m:file") and one.startswith("davidau-qwen3.5-9b-heretic"), (one, two))
        self.assertEqual([len(name.partition(":")[0]) <= 64 for name in (one, two)], [True, True])
        named += [one, two]
        self.assertEqual([canonical(name) for name in named], named)
        self.assertEqual([suggested(int(size * GIB)) for size in (31, 7.6, 7.4, 4.6, 4.4, 0)],
                         ["qwen3:4b", "qwen3:4b", "qwen3:1.7b", "qwen3:1.7b", "qwen3:0.6b", "qwen3:0.6b"])
        with self.assertRaisesRegex(ValueError, "https only"):
            local_models.fetch("http://downloads.test/x")
        # The real pin is one https file at the maker's own releases, named with its size and SHA-256.
        pin = local_models.PIN
        self.assertTrue(pin["url"].startswith("https://github.com/ollama/ollama/releases/download/v" + pin["version"] + "/")
                        and pin["url"].endswith("/" + pin["file"]) and len(pin["sha256"]) == 64 and pin["bytes"] > 10**9)
        # The engine's budgets for a model here fit its window beside the tools; a slow machine gets time.
        program = self.program()
        program.reserved = 18_528
        fitted = program.limits(OPEN_SEAT_LIMITS)
        self.assertEqual((fitted.context_bytes, fitted.tool_result_bytes, fitted.output_bytes, fitted.provider_seconds),
                         (12_192, 3_048, 16_384, 1_800))
        with self.assertRaisesRegex(ValueError, "the model program is not on this computer yet"):
            await program.ready()


class HereWindow(ApisWindow):
    def __init__(self, root, library):
        self.library = library
        super().__init__(root)

    def apis(self):
        self.program = LocalProgram(self.root / "local-model", pin=self.library.pin, fetch=self.library.fetch,
                                    memory=8 * GIB, graphics=False)
        return Connections(self.config, self.keys, write=tryout.private_write, inside=(self.root / "work",),
                           network=self.network, timeout=20, presets=presets(), local=self.program)

    def close(self):
        super().close()
        self.program.stop()

    def download(self, model):
        said = self.post("/chat/local/size", model=model)
        if not said["present"]:
            self.post("/chat/local/setup", model=model)
            end = time.monotonic() + 15
            while not (job := self.http.get("/chat/local").json()["job"])["finished"]:
                if time.monotonic() > end:
                    raise AssertionError(job)
                time.sleep(0.02)
            if job["error"]:
                raise AssertionError(job)
        return said

    def asked(self):
        return [json.loads(line) for line in (self.root / "local-model" / "models" / "chats.jsonl").read_text().splitlines()]


@unittest.skipIf(httpx is None or shutil.which("zstd") is None, "the api extras or zstd are not installed")
class InTheWindow(unittest.TestCase):
    passed = []

    @classmethod
    def tearDownClass(cls):
        for line in cls.passed:
            print(line)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.library = Library(archive(self.root))

    def window(self):
        window = HereWindow(self.root, self.library)
        self.addCleanup(window.close)
        return window

    def test_a_model_on_this_computer_is_added_with_no_key_and_does_a_tool_job(self):
        window = self.window()
        offers = window.http.get("/chat/apis").json()["offers"]
        self.assertEqual(offers[-1], {"label": LABEL, "name": "On this computer", "keys": None, "here": True,
                                      "about": "A small model that runs on this computer. No key, no cost"})
        self.assertEqual(window.http.get("/chat/local").json()["installed"], False)
        # Before anything is downloaded: adding is refused, and so is a download whose size was not asked for.
        for path, body, words in (("/chat/apis", {"api": LABEL, "model": "tiny:1b"}, "the model program is not on this computer yet"),
                                  ("/chat/local/setup", {"model": "tiny:1b"}, "ask how big it is first")):
            refused = window.http.post(path, json=body)
            self.assertEqual((refused.status_code, words in refused.text), (422, True), refused.text)
        self.assertEqual(self.library.asked, [])

        said = window.download("tiny:1b")
        self.assertEqual((said["model_bytes"], said["program_bytes"], said["program"]["from"]), (600, len(self.library.packed), "downloads.test"))
        window.download("thinker:1b")
        window.download("plain:1b")
        # With no model named, a new conversation starts with one that can use tools, not with the one that only talks.
        added = window.post("/chat/apis", api=LABEL)
        self.assertEqual(added, {"label": LABEL, "name": "On this computer", "models": 3, "model": "@this-computer/thinker:1b", "tools": True})
        added = window.post("/chat/apis", api=LABEL, model="tiny:1b")
        self.assertEqual(added, {"label": LABEL, "name": "On this computer", "models": 3, "model": "@this-computer/tiny:1b", "tools": True})
        self.assertEqual(window.http.get("/chat/apis").json()["connected"], [
            {"label": LABEL, "name": "On this computer", "model": "tiny:1b", "here": True, "host": "this computer"}])
        self.assertEqual(window.http.get("/chat/setup").json()["model"], "@this-computer/tiny:1b")
        listed = {row["id"]: (row["api"], row["prompt"], row["completion"], row["tools"]) for row in window.http.get("/chat/models").json()}
        self.assertEqual(listed, {"@this-computer/tiny:1b": ("On this computer", 0.0, 0.0, True),
                                  "@this-computer/thinker:1b": ("On this computer", 0.0, 0.0, True),
                                  "@this-computer/plain:1b": ("On this computer", 0.0, 0.0, False)})

        # A conversation: the model asks for a file by the tool's plain name, the runtime writes it, it answers.
        key = window.post("/chats", text="Write hello.txt with the word hello in it")["id"]
        view = window.rest(key)
        self.assertEqual((kinds(view, "model")[-1]["text"], (self.root / "work" / "hello.txt").read_text(), view["model"]),
                         ("I wrote hello.txt.", "hello", "@this-computer/tiny:1b"))
        first, second = window.asked()
        names = [tool["function"]["name"] for tool in first["tools"]]
        self.assertTrue("file_write" in names and not any(name.startswith("xt_") for name in names), names)
        self.assertEqual((first["model"], first["options"]["num_ctx"], first["options"]["num_predict"], "think" in first),
                         ("tiny:1b", 16_384, 4_096, False))
        self.assertLessEqual(len(json.dumps(first)) / 2.5 + first["options"]["num_predict"], 16_384)
        self.assertEqual([(m["role"], m.get("tool_name")) for m in second["messages"][-2:]], [("assistant", None), ("tool", "file_write")])
        # Its brief says what stays here and what does not: its own answers, and not what a tool sends out.
        self.assertIn("Model: on this computer. You are tiny:1b, run by a program on the operator's own machine. Your own "
                      "answers go to no provider. A tool that reaches outside (a search, a page, the terminal's internet, "
                      "a picture, a clip, a connected app) still sends what you put into it.", first["messages"][0]["content"])
        # A model that thinks is asked to, so its thinking stays apart from its answer.
        window.post(f"/chats/{key}/messages", text="Once more", model="@this-computer/thinker:1b")
        window.rest(key)
        self.assertEqual((window.asked()[-1]["model"], window.asked()[-1]["think"]), ("thinker:1b", True))
        # The record names the seat both times; no cap and no cost belong to it.
        with sqlite3.connect(self.root / "state.sqlite") as record:
            marks = [json.loads(row[0]) for row in record.execute("select payload from event where kind = 'hosted_seat' order by id")]
        self.assertEqual([(mark["seat"], mark["provider"], mark["model"], mark["host"], "caps" in mark) for mark in marks],
                         [("LOCAL", LABEL, "tiny:1b", "this computer", False), ("LOCAL", LABEL, "thinker:1b", "this computer", False)])

        # A model with no tools is not turned away: it is offered none, told so at the end of its brief, and talks.
        key = window.post("/chats", text="Say something", model="@this-computer/plain:1b")["id"]
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "I can only talk.")
        only = window.asked()[-1]
        self.assertEqual((only["model"], only["tools"]), ("plain:1b", []))
        self.assertTrue(only["messages"][0]["content"].endswith("\n\n" + local_models.WORDS_ONLY), only["messages"][0]["content"][-200:])
        self.assertIn("this model has none. Answer in words only", local_models.WORDS_ONLY)

        # A computer without the memory for a model says so in plain words; what the program said is not shown.
        window.download("nomem:1b")
        key = window.post("/chats", text="Anything", model="@this-computer/nomem:1b")["id"]
        reason = kinds(window.rest(key), "ended")[-1]["reason"]
        self.assertTrue("this computer does not have the free memory nomem:1b needs" in reason and "9.9 GiB" not in reason, reason)
        key = window.post("/chats", text="Anything", model="@this-computer/never:1b")["id"]
        self.assertIn("the model never:1b is not on this computer; download it with the APIs button", kinds(window.rest(key), "ended")[-1]["reason"])

        # The wall on addresses stands: another company is still https by name, and cannot take this one's place.
        for body, words in (({"api": "other", "key": KEYS["acme"], "name": "Mine", "address": "http://127.0.0.1:11434/v1"}, "plain http is refused"),
                            ({"api": "other", "key": KEYS["acme"], "name": "Mine", "address": "https://localhost/v1"}, "no address, no localhost"),
                            ({"api": "other", "key": KEYS["acme"], "name": "This computer", "address": "https://api.acme.test/v1"}, "give it a name of its own"),
                            ({"api": "openrouter"}, "that does not look like an API key")):
            refused = window.http.post("/chat/apis", json=body)
            self.assertEqual((refused.status_code, words in refused.text), (422, True), refused.text)

        # A restart finds it again and starts the program only when it is needed. Removing it takes the seat
        # away and leaves the program and the models where they are.
        pid = window.program._process.pid
        window.http.close()
        window.server.should_exit = True
        window.thread.join(15)
        window.program.stop()
        self.assertTrue(gone(pid))
        window.start()
        self.assertEqual((window.http.get("/chat/local").json()["running"], window.http.get("/chat/setup").json()["model"]),
                         (False, "@this-computer/tiny:1b"))
        self.assertEqual(len(window.http.get("/chat/models").json()), 4)
        self.assertTrue(window.http.get("/chat/local").json()["running"])
        window.post(f"/chat/apis/{LABEL}/remove")
        self.assertEqual((window.http.get("/chat/apis").json()["connected"], (window.config / "local-model.json").exists()), ([], False))
        self.assertTrue(window.program.installed() and json.loads((self.root / "local-model" / "models" / "have.json").read_text()))
        self.passed.append(IN_WINDOW)

    def test_his_own_model_file_goes_in_through_the_window_and_a_model_comes_off_again(self):
        window = self.window()

        def bring(name, data, step=2_000):
            said = window.post("/chat/local/file", name=name, bytes=len(data))
            for at in range(0, len(data), step):
                got = window.http.post(f"/chat/local/file/piece?at={at}", content=data[at:at + step])
                self.assertEqual((got.status_code, got.json()), (200, {"got": min(len(data), at + step)}), got.text)
            self.assertEqual(window.http.post("/chat/local/file/done").status_code, 202)
            end = time.monotonic() + 15
            while not (job := window.http.get("/chat/local").json()["job"])["finished"]:
                self.assertLess(time.monotonic(), end, job)
                time.sleep(0.02)
            return said, job

        self.assertEqual(window.http.get("/chat/local/models").json(), [])
        # Nothing is taken before it is said: a piece, or the end, with no file named is refused.
        for path, content, words in (("/chat/local/file/piece?at=0", b"GGUF", "this window was not told about it first"),
                                     ("/chat/local/file/done", b"", "the file is not all here; pick it again")):
            refused = window.http.post(path, content=content)
            self.assertEqual((refused.status_code, words in refused.text), (422, True), refused.text)
        refused = window.http.post("/chat/local/file", json={"name": "notes.txt", "bytes": 10})
        self.assertEqual((refused.status_code, "model files end in .gguf" in refused.text), (422, True))
        window.post("/chat/local/file", name="wrong.gguf", bytes=5_000)
        refused = window.http.post("/chat/local/file/piece?at=0", content=b"\x7fELF" + b"\0" * 4_996)
        self.assertEqual((refused.status_code, "starts with the letters GGUF. Nothing was kept" in refused.text), (422, True))
        window.post("/chat/local/file", name="long.gguf", bytes=9 * 2**20)
        self.assertEqual(window.http.post("/chat/local/file/piece?at=0", content=b"GGUF" + b"\0" * (8 * 2**20)).status_code, 413)
        self.assertEqual((self.library.asked, window.program.installed()), ([], False))

        # His file, in pieces: said first with the program it needs, then a model in the list, free, with tools.
        said, job = bring("Qwen3-0.6B-Q4_K_M.gguf", model_file("tools", 5_000))
        self.assertEqual((said["model"], said["program_bytes"], said["present"], said["enough"], said["fits"]),
                         ("qwen3-0.6b-q4_k_m:file", len(self.library.packed), False, True, True))
        self.assertEqual((job["error"], job["step"], job["tools"], job["loads"]), (None, "done", True, None))
        said, job = bring("Talker.gguf", model_file("plain", 3_000))
        self.assertEqual((said["program_bytes"], job["error"], job["tools"]), (0, None, False))
        self.assertEqual([(row["id"], row["tools"]) for row in window.http.get("/chat/local/models").json()],
                         [("qwen3-0.6b-q4_k_m:file", True), ("talker:file", False)])
        added = window.post("/chat/apis", api=LABEL, model="talker:file")
        self.assertEqual((added["model"], added["tools"], added["models"]), ("@this-computer/talker:file", False, 2))
        key = window.post("/chats", text="Say something")["id"]
        self.assertEqual((kinds(window.rest(key), "model")[-1]["text"], window.asked()[-1]["tools"]), ("I can only talk.", []))
        key = window.post("/chats", text="Write hello.txt with the word hello in it", model="@this-computer/qwen3-0.6b-q4_k_m:file")["id"]
        self.assertEqual((kinds(window.rest(key), "model")[-1]["text"], (self.root / "work" / "hello.txt").read_text()), ("I wrote hello.txt.", "hello"))

        # Removing the one new conversations start with moves them to the one that is left; removing the last one
        # disconnects "On this computer". The program stays, and a model that is not here says so.
        removed = window.post("/chat/local/remove", model="talker:file")
        self.assertEqual(removed, {"removed": "talker:file", "left": ["qwen3-0.6b-q4_k_m:file"], "model": "@this-computer/qwen3-0.6b-q4_k_m:file"})
        self.assertEqual((window.http.get("/chat/setup").json()["model"], json.loads((window.config / "local-model.json").read_text())),
                         ("@this-computer/qwen3-0.6b-q4_k_m:file", {"model": "qwen3-0.6b-q4_k_m:file"}))
        self.assertEqual([row["id"] for row in window.http.get("/chat/models").json()], ["@this-computer/qwen3-0.6b-q4_k_m:file"])
        key = window.post("/chats", text="Anything", model="@this-computer/talker:file")["id"]
        self.assertIn("the model talker:file is not on this computer", kinds(window.rest(key), "ended")[-1]["reason"])
        refused = window.http.post("/chat/local/remove", json={"model": "talker:file"})
        self.assertEqual((refused.status_code, "the model talker:file is not on this computer" in refused.text), (422, True))
        removed = window.post("/chat/local/remove", model="qwen3-0.6b-q4_k_m:file")
        self.assertEqual(removed, {"removed": "qwen3-0.6b-q4_k_m:file", "left": [], "model": None})
        self.assertEqual((window.http.get("/chat/apis").json()["connected"], (window.config / "local-model.json").exists(),
                          window.http.get("/chat/local/models").json(), window.program.installed()), ([], False, [], True))
        self.assertEqual(sorted(p.name for p in (self.root / "local-model" / "models" / "blobs").iterdir()), [])
        self.passed.append(IN_AND_OUT)

    def test_a_model_here_beside_a_hosted_one_keeps_each_ones_budgets(self):
        window = self.window()
        apis = window.program  # the same program the window's server uses
        connections = Connections(window.config, window.keys, write=tryout.private_write, inside=(self.root / "work",), local=apis)
        connections.reserve(18_528)
        self.assertEqual(connections.limits_for("maker/one", OPEN_SEAT_LIMITS), OPEN_SEAT_LIMITS)
        self.assertEqual(connections.limits_for("@openai/gpt", OPEN_SEAT_LIMITS), OPEN_SEAT_LIMITS)
        here = connections.limits_for("@this-computer/tiny:1b", OPEN_SEAT_LIMITS)
        self.assertEqual((here.context_bytes, here.provider_seconds), (12_192, 1_800))
        self.assertEqual(Connections(window.config, window.keys, write=tryout.private_write).offers()[-1]["label"], "xai")
        seat = apis.seat("tiny")
        self.assertEqual((seat.model, seat.sibling("thinker:1b").model, seat.context_tokens, seat.timeout), ("tiny:latest", "thinker:1b", 16_384, 1_800))
        with self.assertRaises(ProviderRefused) as refused:
            asyncio.run(anext(seat.generate([{"role": "user", "content": "hi"}], [], None)))
        self.assertEqual((str(refused.exception), refused.exception.sent),
                         ("the model program is not on this computer yet; add it with the APIs button", False))

        # What the guide says about moving: a conversation with a model here reached no provider, and moved to a
        # hosted model it takes what was said here with it.
        window.download("tiny:1b")
        window.post("/chat/apis", api=LABEL, model="tiny:1b")
        key = window.post("/chats", text="Write hello.txt, and keep this to yourself")["id"]
        window.rest(key)
        self.assertEqual([line for line, _, _ in window.provider.requests if line.startswith("POST")], [])
        window.post("/chat/apis", api="openrouter", key=KEYS["openrouter"])
        window.provider.replies = [said("Hosted here.")]
        window.post(f"/chats/{key}/messages", text="And now you", model="maker/one")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Hosted here.")
        sent = [body for line, _, body in window.provider.requests if line.startswith("POST")]
        self.assertEqual(len(sent), 1)
        self.assertIn("keep this to yourself", json.dumps(sent[0]["messages"]))
        self.passed.append(WHAT_GOES)


if __name__ == "__main__":
    unittest.main()
