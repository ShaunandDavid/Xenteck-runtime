"""Rehearse a model on this computer for real (docs/TRYOUT.md, "A model on this computer").

Unlike every test, this one downloads: the pinned program that runs models (1.8 GB, from github.com/ollama/ollama)
and one small model (qwen3:1.7b by default, 1.4 GB, from ollama.com/library). Both go into a temporary folder that
is removed at the end; the operator's own tryout folder is not touched. It then starts the chat window's own server
the way `xenteck tryout` does, with this machine's real terminal if it has one, adds the model through the window's
own routes and gives it one small job. No provider is called and no key exists.

    .venv/bin/python scripts/local_model_rehearsal.py [MODEL] [--file PATH.gguf]

It then removes that model through the window, and rehearses a model file of the operator's own (the Browse
button) with the kind of file he would pick: one small model file as LM Studio's own community publishes it
(Qwen3-0.6B-Q4_K_M.gguf, 0.48 GB, from huggingface.co, checked against its SHA-256), sent in through the window's
routes in pieces, the way the page sends a file he picked. With --file, that file is sent and none is downloaded.

It ends 0 when the path worked: the size said first, a checked download, the program on a loopback port of its own,
a real answer from the model in the record; then Remove taking the model off the disk, the file said first, kept
once under its SHA-256, made a model, loaded by the real program, and a real answer from it. Whether a model did the
job, and whether a file's model can use tools, are reported and are not the pass mark: they measure the model.
"""
import hashlib
import json
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from xenteck import tryout  # noqa: E402
from xenteck.api import create_app  # noqa: E402
from xenteck.local_models import LABEL, PIN, fetch  # noqa: E402

JOB = "Write a file named hello.txt that contains only the word hello. Then say in one sentence what you did."
# The file for the Browse leg: LM Studio's community build of a small model, at one commit of its repository, read
# and checked on 2026-12-27. It is the kind of file an operator has in his LM Studio folder.
OWN = {"file": "Qwen3-0.6B-Q4_K_M.gguf", "bytes": 484_219_808, "from": "huggingface.co/lmstudio-community/Qwen3-0.6B-GGUF",
       "sha256": "cd47557a67d7e8f2891d98b5e1dbf2988544569fdf4f1bdb30e92b71aa61b548",
       "url": "https://huggingface.co/lmstudio-community/Qwen3-0.6B-GGUF/resolve/3334d820ab76652cf6e242d7c6302b10f0951f23/"
              "Qwen3-0.6B-Q4_K_M.gguf"}


def own_addresses():
    """This machine's addresses other than loopback, where the program must not answer."""
    try:
        listed = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = [line.split()[3].split("/")[0] for line in listed.splitlines() if len(line.split()) > 3]
    return [address for address in found if not address.startswith("127.")]


def answers(address, port):
    try:
        with socket.create_connection((address, port), timeout=3):
            return True
    except OSError:
        return False


class Halt(Exception):
    """A leg that cannot go on; the check before it said why."""


def kept_for(models, model):
    """The file the program keeps for a model it downloaded, to see that Remove takes it off the disk."""
    name, _, tag = model.partition(":")
    listed = json.loads((models / "manifests" / "registry.ollama.ai" / "library" / name / tag).read_text())
    digest = next(layer["digest"] for layer in listed["layers"] if layer["mediaType"] == "application/vnd.ollama.image.model")
    return models / "blobs" / digest.replace(":", "-")


def own_file(folder):
    """Download the pinned community model file whole and check it; None if what came is not that file."""
    folder.mkdir()
    path, seen, size = folder / OWN["file"], hashlib.sha256(), 0
    with fetch(OWN["url"], None, 120) as reply, open(path, "wb") as out:
        while chunk := reply.read(1_048_576):
            size += len(chunk)
            if size > OWN["bytes"]:
                break
            seen.update(chunk)
            out.write(chunk)
    return path if size == OWN["bytes"] and seen.hexdigest() == OWN["sha256"] else None


def sha256(path):
    seen = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(8 * 2**20):
            seen.update(chunk)
    return seen.hexdigest()


def main(argv):
    given = None
    if "--file" in argv:
        at = argv.index("--file")
        given, argv = Path(argv[at + 1]).resolve(), argv[:at] + argv[at + 2:]
    model = argv[0] if argv else "qwen3:1.7b"
    bad, marks = 0, []

    def check(fine, what):
        nonlocal bad
        bad += not fine
        print(("ok    " if fine else "WRONG ") + what, flush=True)

    with TemporaryDirectory(prefix="xenteck-local-model-") as folder:
        root = Path(folder).resolve()
        config, home = tryout.folder(root / "config"), tryout.folder(root / "home")
        work = tryout.folder(home / "work")
        seat, can, gaps = tryout.prepare(config, home)
        print("Ready:", ", ".join(can), "| missing:", "; ".join(gaps) or "nothing", flush=True)
        program = seat["hosted_seat"].local
        if program is None:
            print("This machine cannot run the pinned program (it needs Linux on a 64-bit Intel or AMD processor).")
            return 1
        token = secrets.token_urlsafe(48)
        app = create_app(str(tryout.folder(home / "state") / "record.sqlite"), str(work), token, seat=seat, chat={"can": can})
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        http = httpx.Client(base_url=f"http://127.0.0.1:{port}", headers={"authorization": "Bearer " + token}, trust_env=False, timeout=120)

        def post(path, **body):
            answer = http.post(path, json=body)
            return answer.status_code, (answer.json() if answer.headers.get("content-type", "").startswith("application/json") else answer.text)

        try:
            status, early = post("/chat/local/setup", model=model)
            check(status == 422 and not program.installed(), "a download is refused before its size was shown")
            status, said = post("/chat/local/size", model=model)
            check(status == 200 and said["program_bytes"] == PIN["bytes"] and said["model_bytes"] > 0 and said["enough"]
                  and not program.installed() and not (home / "local-model" / "models").exists(),
                  f"the size is said first and nothing has come down: the program {said['program_bytes'] / 1e9:.2f} GB from "
                  f"{said['program']['from']}, {said['model']} {said['model_bytes'] / 1e9:.2f} GB from {said['library']}"
                  if status == 200 else f"the size could not be said: {said}")
            began = time.monotonic()
            status, _ = post("/chat/local/setup", model=model)
            job = {"finished": status != 202, "error": "it did not start"}
            while not job["finished"]:
                time.sleep(1)
                job = http.get("/chat/local").json()["job"]
            check(job["error"] is None and program.installed(),
                  f"the program came down, matched its SHA-256, was unpacked, started, and fetched {model} "
                  f"({time.monotonic() - began:.0f} s)" if job["error"] is None else f"the download failed: {job['error']}")
            log = (home / "local-model" / "program.log").read_text(errors="replace") if (home / "local-model" / "program.log").exists() else ""
            elsewhere = [address for address in own_addresses() if answers(address, program.port or 0)]
            check(bool(program.port) and program.port != 11434 and answers("127.0.0.1", program.port) and not elsewhere
                  and "Ollama cloud disabled: true" in log,
                  f"it answers on this machine's own loopback address only (port {program.port}, not 11434), with its cloud features off")
            status, added = post("/chat/apis", api=LABEL, model=model)
            listed = {row["id"]: row for row in http.get("/chat/models").json()}
            row = listed.get(f"@{LABEL}/{said['model']}", {}) if status == 201 else {}
            check(status == 201 and row.get("tools") is True and row.get("prompt") == 0.0,
                  "it was added with no key and is in the model list, free, with tools" if status == 201 else f"it could not be added: {added}")

            began = time.monotonic()
            status, started = post("/chats", text=JOB, model=f"@{LABEL}/{said['model']}")
            view = {"working": status == 201, "items": []}
            while view["working"] and time.monotonic() - began < 1_700:
                time.sleep(2)
                view = http.get(f"/chats/{started['id']}").json()
            took = time.monotonic() - began
            with sqlite3.connect(home / "state" / "record.sqlite") as record:
                rows = [(kind, json.loads(payload)) for kind, payload in record.execute(
                    "select kind, payload from event where kind in ('hosted_seat', 'model_usage') order by id")]
            marks = [payload for kind, payload in rows if kind == "hosted_seat"]
            usage = [payload for kind, payload in rows if kind == "model_usage" and payload.get("outcome") == "answered"]
            check(bool(usage) and not view["working"],
                  f"the model answered {len(usage)} time(s) in {took:.0f} s: " + ", ".join(
                      f"{u.get('prompt_tokens')} tokens in and {u.get('output_tokens')} out in {u.get('seconds', 0):.0f} s" for u in usage)
                  if usage else f"no answer from the model in {took:.0f} s: {[i for i in view['items'] if i['type'] == 'ended']}")
            check(bool(marks) and marks[0].get("seat") == "LOCAL" and marks[0].get("model") == said["model"],
                  "the record names the model and says it ran on this computer")
            target = work / "hello.txt"
            words = [item.get("text", "") for item in view["items"] if item["type"] == "model"]
            print(("The model did the job: hello.txt holds " + repr(target.read_text()[:40])) if target.exists() else
                  "The model answered but did not write the file (a small model sometimes does not). This is not the pass mark.")
            print("Its last words:", (words[-1] if words else "(none)")[:300].replace("\n", " "))

            # A model file of his own, the way the Browse button brings one in.
            models = home / "local-model" / "models"
            kept = kept_for(models, said["model"])
            status, removed = post("/chat/local/remove", model=said["model"])
            left = [row["id"] for row in http.get("/chat/local/models").json()]
            check(status == 200 and removed["removed"] == said["model"] and said["model"] not in left and not kept.exists()
                  and http.get("/chat/apis").json()["connected"] == [],
                  f"Remove took {said['model']} off this computer: out of the list, its file gone from the disk, the seat disconnected"
                  if status == 200 else f"it could not be removed: {removed}")
            source = given
            if source is None:
                began = time.monotonic()
                source = own_file(root / "own")
                check(source is not None, f"a model file as LM Studio's community publishes it came down and matched its SHA-256: "
                      f"{OWN['file']}, {OWN['bytes'] / 1e9:.2f} GB, from {OWN['from']} ({time.monotonic() - began:.0f} s)")
                if source is None:
                    raise Halt
            size, digest = source.stat().st_size, sha256(source)
            early = [http.post("/chat/local/file/piece?at=0", content=b"GGUF").status_code, http.post("/chat/local/file/done").status_code]
            check(early == [422, 422], "a piece of a file, or its end, is refused before the file was said")
            status, told = post("/chat/local/file", name=source.name, bytes=size)
            check(status == 200 and told["program_bytes"] == 0 and not told["present"] and told["enough"]
                  and not (home / "local-model" / "file.part").exists() and not (models / "blobs" / f"sha256-{digest}").exists(),
                  f"the file is said first and nothing has been kept: {source.name}, {size / 1e9:.2f} GB, would be the model {told['model']}"
                  + ("" if told.get("fits", True) else " (said: it may be too big for this machine's memory)")
                  if status == 200 else f"the file could not be said: {told}")
            began, at = time.monotonic(), 0
            with open(source, "rb") as file:
                while status == 200 and (chunk := file.read(told["piece"])):
                    status = http.post(f"/chat/local/file/piece?at={at}", content=chunk).status_code
                    at += len(chunk)
            status = http.post("/chat/local/file/done").status_code if status == 200 else status
            job = {"finished": status != 202, "error": f"the window refused it ({status})", "tools": None, "loads": None}
            while not job["finished"]:
                time.sleep(1)
                job = http.get("/chat/local").json()["job"]
            blobs = sorted(path.name for path in (models / "blobs").iterdir() if path.stat().st_size == size)
            check(job["error"] is None and blobs == [f"sha256-{digest}"] and not (home / "local-model" / "file.part").exists(),
                  f"it went in through the window in {-(-size // told['piece'])} pieces and is kept once, under its SHA-256, "
                  f"as the model {told['model']} ({time.monotonic() - began:.0f} s)"
                  if job["error"] is None else f"the file could not be made a model: {job['error']}")
            check(job["error"] is None and job["loads"] is None,
                  "the real program loaded it" if not job.get("loads") else f"the real program did not load it: {job['loads']}")
            print("The file's model can use tools." if job["tools"] else "The file's model can only talk: it was offered no tools.", flush=True)
            status, added = post("/chat/apis", api=LABEL, model=told["model"])
            rows = {row["id"]: row for row in http.get("/chat/local/models").json()}
            check(status == 201 and told["model"] in rows and added.get("tools") == job["tools"],
                  "it was added with no key and is in the list of models on this computer" if status == 201 else f"it could not be added: {added}")
            (work / "hello.txt").unlink(missing_ok=True)
            began = time.monotonic()
            status, started = post("/chats", text=JOB, model=f"@{LABEL}/{told['model']}")
            view = {"working": status == 201, "items": []}
            while view["working"] and time.monotonic() - began < 1_700:
                time.sleep(2)
                view = http.get(f"/chats/{started['id']}").json()
            words = [item.get("text", "") for item in view["items"] if item["type"] == "model"]
            check(bool(words) and not view["working"],
                  f"the model from the file answered in {time.monotonic() - began:.0f} s" if words else
                  f"no answer from the file's model: {[i for i in view['items'] if i['type'] == 'ended']}")
            print(("It did the job: hello.txt holds " + repr((work / "hello.txt").read_text()[:40])) if (work / "hello.txt").exists() else
                  "It answered but did not write the file. This is not the pass mark.")
            print("Its last words:", (words[-1] if words else "(none)")[:300].replace("\n", " "))
        except Halt:
            pass  # what stopped it was said by the check before it
        finally:
            http.close()
            server.should_exit = True
            thread.join(15)
            pid = program._process.pid if program._process is not None else None
            program.stop()
            check(pid is None or not Path(f"/proc/{pid}").exists() or Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] == "Z",
                  "the program is gone when the window stops")
    print("The local model rehearsal passed." if not bad else "The local model rehearsal did NOT pass.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
