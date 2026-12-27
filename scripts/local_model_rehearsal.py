"""Rehearse a model on this computer for real (docs/TRYOUT.md, "A model on this computer").

Unlike every test, this one downloads: the pinned program that runs models (1.8 GB, from github.com/ollama/ollama)
and one small model (qwen3:1.7b by default, 1.4 GB, from ollama.com/library). Both go into a temporary folder that
is removed at the end; the operator's own tryout folder is not touched. It then starts the chat window's own server
the way `xenteck tryout` does, with this machine's real terminal if it has one, adds the model through the window's
own routes and gives it one small job. No provider is called and no key exists.

    .venv/bin/python scripts/local_model_rehearsal.py [MODEL]

It ends 0 when the path worked: the size said first, a checked download, the program on a loopback port of its own,
and a real answer from the model in the record. Whether the model did the job is reported and is not the pass mark:
that measures the model, not the runtime.
"""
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
from xenteck.local_models import LABEL, PIN  # noqa: E402

JOB = "Write a file named hello.txt that contains only the word hello. Then say in one sentence what you did."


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


def main(argv):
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
