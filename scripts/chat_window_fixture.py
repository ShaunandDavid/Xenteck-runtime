"""The real chat window with a stand-in model behind it, for web/tests/chat-window.spec.js.

It starts the operator's own server the way tests/test_chat_window.py does: a stand-in HTTPS provider on
loopback with a made-up key, a workspace in a temporary folder, and one real MCP peer whose tool the
operator must allow each time. It prints one JSON line (where the window is, its code, the peer's own log)
and serves until its standard input closes. No real provider is called.

With the one argument `here` it starts the window the way tests/test_local_models.py does instead: no API
connected, and a model on this computer on offer, with a made-up program, release file and library behind it.
Nothing is downloaded from the internet and no real model runs.
"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

from test_chat_window import USAGE, Pieces, Window, called, said  # noqa: E402
from test_hosted_stream import END, chunk, counted  # noqa: E402
from test_seat_mcp import PEER, SCHEMA, input_contract  # noqa: E402
from xenteck.hosted import plain_name  # noqa: E402

WRITE, READ, LOOKUP = (plain_name(name) for name in ("file.write", "file.read", "mcp.notes.lookup"))
PROGRAM = 'print("hello from the window")\n'
# A model's own markup must reach the page as text. If it ran, the page's title would change.
ANSWER = ("Done. **hello.py** greets you:\n\n```python\n" + PROGRAM + "```\n\n- it is one line\n- it runs with Python\n\n"
          "<img src=x onerror=\"document.title='owned'\">")
closing = threading.Event()


def model(body):
    """What the stand-in says, decided only by the operator's newest message and the steps since."""
    messages = body["messages"]
    at = max(n for n, message in enumerate(messages) if message["role"] == "user")
    asked, steps = messages[at]["content"], sum(m["role"] == "assistant" for m in messages[at + 1:])
    if asked.startswith("Write a small program"):
        time.sleep(0.8 if steps else 2)  # so the page reads the record a few times and each step is seen to appear
        return [called((WRITE, {"path": "hello.py", "text": PROGRAM}), text="I will write it, then check it."),
                called((READ, {"path": "hello.py"})), said(ANSWER)][min(steps, 2)]
    if asked.startswith("Look up two words"):
        return [called((LOOKUP, {"term": "alpha"})), called((LOOKUP, {"term": "beta"})),
                said("Alpha is in the notes. You said no to beta, so I left it.")][min(steps, 2)]
    if asked.startswith("Think for a long time"):
        closing.wait(60)
        return said("This answer came too late.")
    if asked.startswith("Tell me a story"):
        words = "Once there was a **window** that showed each word as it came, and nobody had to wait.".split(" ")
        pieces = [item for word in words for item in (chunk(word + " "), 0.12)]
        return Pieces(*pieces, *([60.0] if "endless" in asked else []), chunk(stop="stop"), counted(USAGE), END)
    if asked.startswith("Which model"):
        return said("I am " + body["model"] + ".")
    return said("You said: " + asked)


class Always(list):
    """A reply list that never runs out: every request is answered by `model`."""

    def __bool__(self):
        return True

    def pop(self, index=-1):
        return model


def peer(folder):
    """The operator's file for one peer whose tool asks every time."""
    folder.mkdir(mode=0o700)
    (folder / "seat_peer_fixture.py").write_text(PEER)
    python = folder / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o700)
    log = folder / "peer.jsonl"
    path = folder / "seat-mcp.json"
    path.write_text(json.dumps({"version": 1, "peers": {"notes": {
        "command": str(python), "args": ["-m", "seat_peer_fixture", str(log), "valid", str(folder / "none"), json.dumps(SCHEMA)],
        "timeout": 20, "tools": {"lookup": {
            "description": "Look up a word in the team notes", "arguments": {"term": 64},
            "pin": input_contract("lookup", SCHEMA)[1], "risk": "ask"}}}}}))
    path.chmod(0o600)
    return path, log


def here():
    from test_local_models import HereWindow, Library, archive
    with TemporaryDirectory(prefix="xt-window-") as folder:
        root = Path(folder).resolve()
        window = HereWindow(root, Library(archive(root)))
        try:
            print(json.dumps({"url": window.url, "code": window.token, "peer_log": str(root / "none"),
                              "program": str(root / "local-model" / "program")}), flush=True)
            sys.stdin.read()
        finally:
            window.close()


def main():
    if sys.argv[1:] == ["here"]:
        return here()
    with TemporaryDirectory(prefix="xt-window-") as folder:
        root = Path(folder).resolve()
        path, log = peer(root / "operator")
        place = root / "run"
        place.mkdir()
        window = Window(place, seat_mcp=str(path))
        window.provider.replies = Always()
        try:
            print(json.dumps({"url": window.url, "code": window.token, "peer_log": str(log)}), flush=True)
            sys.stdin.read()
        finally:
            closing.set()
            window.close()


if __name__ == "__main__":
    main()
