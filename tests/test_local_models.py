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
import unittest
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
             "own window and the record named it; a model with no tools, no memory or no download was refused in plain words; "
             "the wall on addresses stood.")
SIZES = {"tiny:1b": 600, "thinker:1b": 700, "plain:1b": 500, "nomem:1b": 800}
# The made-up program: `ollama serve` on OLLAMA_HOST. What it was started with, what it holds and every chat
# request it got are files in its own models folder, where a test reads them.
PROGRAM = r'''#!%s
import json, os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
if sys.argv[1:] != ["serve"]:
    sys.exit(2)
host, port = os.environ["OLLAMA_HOST"].split(":")
store = os.environ["OLLAMA_MODELS"]
os.makedirs(store, exist_ok=True)
with open(os.path.join(store, "started.json"), "w") as file:
    json.dump({key: value for key, value in os.environ.items() if key.startswith("OLLAMA_") or key == "HOME"}, file)
SIZES = %r


def have():
    try:
        with open(os.path.join(store, "have.json")) as file:
            return json.load(file)
    except OSError:
        return []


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
            return self.answer(200, {"models": [{"name": name, "size": SIZES[name], "digest": "d-" + name} for name in have()]})
        self.answer(404, {"error": "not found"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        model = body.get("model")
        if self.path == "/api/show":
            if model not in have():
                return self.answer(404, {"error": "model '%%s' not found" %% model})
            return self.answer(200, {"capabilities": ["completion"] + ([] if model.startswith("plain") else ["tools"])
                                     + (["thinking"] if model.startswith("thinker") else [])})
        if self.path == "/api/pull":
            if model.startswith("missing"):
                return self.answer(200, [{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}], lines=True)
            if model.startswith("newer"):
                return self.answer(200, [{"error": "pull model manifest: 412: this model requires a newer version of Ollama"}], lines=True)
            total = SIZES[model]
            with open(os.path.join(store, "have.json.new"), "w") as file:
                json.dump(sorted(set(have()) | {model}), file)
            os.replace(os.path.join(store, "have.json.new"), os.path.join(store, "have.json"))
            return self.answer(200, [{"status": "pulling manifest"},
                                     {"status": "pulling a", "digest": "sha256:a", "total": total, "completed": total // 2},
                                     {"status": "pulling a", "digest": "sha256:a", "total": total, "completed": total},
                                     {"status": "verifying sha256 digest"}, {"status": "success"}], lines=True)
        if self.path == "/api/chat":
            with open(os.path.join(store, "chats.jsonl"), "a") as file:
                file.write(json.dumps(body) + "\n")
            if model.startswith("nomem"):
                return self.answer(500, {"error": "model requires more system memory (9.9 GiB) than is available (1.0 GiB)"})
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

    async def test_names_sizes_and_what_fits(self):
        self.assertEqual([canonical(name) for name in ("qwen3", "qwen3:4b", " someone/model:Q4_K_M ")],
                         ["qwen3:latest", "qwen3:4b", "someone/model:Q4_K_M"])
        for odd in ("", "Qwen3", "hf.co/someone/model", "qwen3:4b extra", "../x", "qwen3:", "a" * 70, None):
            with self.assertRaisesRegex(ValueError, "give the model's name as ollama.com/library writes it"):
                canonical(odd)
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
        refused = window.http.post("/chat/apis", json={"api": LABEL, "model": "plain:1b"})
        self.assertEqual((refused.status_code, "the model plain:1b cannot use tools, so it cannot do the work here" in refused.text), (422, True))
        added = window.post("/chat/apis", api=LABEL, model="tiny:1b")
        self.assertEqual(added, {"label": LABEL, "name": "On this computer", "models": 2, "model": "@this-computer/tiny:1b"})
        self.assertEqual(window.http.get("/chat/apis").json()["connected"], [
            {"label": LABEL, "name": "On this computer", "model": "tiny:1b", "here": True, "host": "this computer"}])
        self.assertEqual(window.http.get("/chat/setup").json()["model"], "@this-computer/tiny:1b")
        listed = {row["id"]: (row["api"], row["prompt"], row["completion"], row["tools"]) for row in window.http.get("/chat/models").json()}
        self.assertEqual(listed, {"@this-computer/tiny:1b": ("On this computer", 0.0, 0.0, True),
                                  "@this-computer/thinker:1b": ("On this computer", 0.0, 0.0, True)})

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
                      "a picture, a connected app) still sends what you put into it.", first["messages"][0]["content"])
        # A model that thinks is asked to, so its thinking stays apart from its answer.
        window.post(f"/chats/{key}/messages", text="Once more", model="@this-computer/thinker:1b")
        window.rest(key)
        self.assertEqual((window.asked()[-1]["model"], window.asked()[-1]["think"]), ("thinker:1b", True))
        # The record names the seat both times; no cap and no cost belong to it.
        with sqlite3.connect(self.root / "state.sqlite") as record:
            marks = [json.loads(row[0]) for row in record.execute("select payload from event where kind = 'hosted_seat' order by id")]
        self.assertEqual([(mark["seat"], mark["provider"], mark["model"], mark["host"], "caps" in mark) for mark in marks],
                         [("LOCAL", LABEL, "tiny:1b", "this computer", False), ("LOCAL", LABEL, "thinker:1b", "this computer", False)])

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
        self.assertEqual(len(window.http.get("/chat/models").json()), 3)
        self.assertTrue(window.http.get("/chat/local").json()["running"])
        window.post(f"/chat/apis/{LABEL}/remove")
        self.assertEqual((window.http.get("/chat/apis").json()["connected"], (window.config / "local-model.json").exists()), ([], False))
        self.assertTrue(window.program.installed() and json.loads((self.root / "local-model" / "models" / "have.json").read_text()))
        self.passed.append(IN_WINDOW)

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
