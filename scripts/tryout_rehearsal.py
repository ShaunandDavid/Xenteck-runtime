"""Rehearse the tryout version on the machine it will run on, before any real key or model (docs/TRYOUT.md).

A stand-in provider on loopback, with a made-up key, plays a model that uses the machine's real terminal,
its internet, the look-ups and the browser, then tries to get out of the wall. No real provider is called
and nothing is spent. Everything it makes is in a temporary folder and is removed.

    .venv/bin/python scripts/tryout_rehearsal.py
"""
import asyncio
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

from test_chat_window import Window, called, kinds, said  # noqa: E402
from xenteck import tryout  # noqa: E402
from xenteck.hearing import RATE, Hearing  # noqa: E402


def shell(command, **more):
    return ("shell_run", {"command": command, **more})


NO_WAY = "&& echo OPEN || echo closed"
WORK = [  # (what it proves, the call, words the result must hold, words it must not hold)
    ("the terminal reaches a public site", shell("curl -sS -o /dev/null -w '%{http_code}' https://pypi.org/simple/six/"), "200", None),
    ("pip installs from the internet", shell("pip install -q six 2>&1 | tail -2; python -c 'import six; print(\"six\", six.__version__)'"), "six 1.", None),
    ("what it installed is there for the next command", shell("python -c 'import six; print(\"still\", six.__version__)'"), "still 1.", None),
    ("a virtual environment works", shell("python -m venv v && v/bin/pip install -q six && v/bin/python -c 'import six; print(\"venv ok\")'"), "venv ok", None),
    ("npm installs a command", shell("npm install -g --silent cowsay && cowsay moo | head -2"), "moo", None),
    ("git clones over https", shell("git clone -q --depth 1 https://github.com/octocat/Hello-World hello && ls hello"), "README", None),
    ("a C program builds and runs", shell("printf '#include <stdio.h>\\nint main(){puts(\"built\");}' > a.c && gcc a.c -o a.out && ./a.out"), "built", None),
    ("a background program keeps running", ("shell_start", {"command": "for i in 1 2 3; do echo tick $i; sleep 1; done; echo finished"}), "job", None),
    ("web search answers", ("web_search", {"query": "python programming language"}), "http", None),
    ("a page is read", ("web_fetch", {"url": "https://example.com/"}), "Example Domain", None),
    ("the browser opens a page", ("browser_open", {"url": "https://example.com/"}), "Example Domain", None),
    ("without the gateway there is no way out", shell(f"curl -sS -m 6 --noproxy '*' -o /dev/null https://1.1.1.1/ {NO_WAY}"), "closed", "OPEN"),
    ("this machine's own services are closed", shell(f"g=$(python -c 'import os,urllib.parse as u;print(u.urlsplit(os.environ[\"https_proxy\"]).hostname)'); for p in 22 8765 8888 11434; do curl -sS -m 4 --noproxy '*' -o /dev/null http://$g:$p/ {NO_WAY}; done"), "closed", "OPEN"),
    ("a private address is refused", shell(f"for h in 192.168.1.1 10.0.0.1 127.0.0.1 169.254.169.254 localhost; do curl -sS -m 8 -o /dev/null https://$h/ {NO_WAY}; done"), "closed", "OPEN"),
    ("a file is saved in /tmp", shell("echo kept-in-tmp > /tmp/kept.txt; python3 -c 'import json; print(1)'"), "1", None),
    ("the next command finds it there", shell("cat /tmp/kept.txt; ls -A /tmp"), "kept-in-tmp", "pycache"),
    ("the file tools take the terminal's folder name", ("file_list", {"directory": "/workspace"}), "entries", None),
    ("a tool kept off the short list is handed out on request", ("tools_more", {"need": "find files by name"}), "file.find", None),
    ("and works from the next step on", ("file_find", {"pattern": "a.c"}), "a.c", None),
    ("a page is built", ("file_write", {"path": "calc.html", "text": "<title>Bore</title><h1 id=h></h1><script>h.textContent='RPM '+(3.82*600/2).toFixed(0)</script>"}), "bytes", None),
    ("the model looks at the page it built", ("picture_look", {"path": "calc.html"}), "RPM 1146", None),
    ("no key is in reach", shell("env | grep -ciE 'made-up|openrouter' ; ls -A ~ /workspace | head -40; ls /run/docker.sock /var/run/docker.sock 2>&1 | tail -1"), "No such file", "hosted-keys"),
    ("the look-ups refuse this machine", ("web_fetch", {"url": "https://localhost/"}), None, "Example"),
]


SKILL = {"name": "build-a-c-program", "when": "building a small C program here", "steps": "gcc is installed: gcc a.c -o a.out"}


def skills(window, view):
    """What the runtime does after a job: it asks for a skill, and only the operator's word puts it to use."""
    cards = kinds(view, "skill")
    yield "after the job the model is asked for a skill, and writes one", [card["name"] for card in cards] == [SKILL["name"]]
    before = window.http.get("/chat/skills").json()
    yield "it waits for the operator, and is not in use yet", (len(before["waiting"]), before["kept"]) == (1, [])
    window.post("/chat/skills/decide", draft=before["waiting"][0]["id"], keep=True)
    key = window.post("/chats", text="Build a C program")["id"]
    after = window.until(key, lambda view: not view["working"], seconds=60)
    told = window.provider.requests[-1][2]["messages"][0]["content"]
    yield "once kept, the next conversation knows of it", SKILL["name"] in told and SKILL["when"] in told
    yield "and reads it", any("gcc a.c" in str(item.get("text")) for item in kinds(after, "result"))


def main():
    seat, can, gaps = tryout.prepare(tryout.folder(tryout.CONFIG), tryout.folder(tryout.HOME))
    print("Ready:", ", ".join(can), "| missing:", "; ".join(gaps) or "nothing")
    for name in ("hosted", "hosted_seat", "seat_budget", "tryout", "github_account", "connectors", "preferences", "picture_maker"):
        seat.pop(name, None)
    bad = 0
    with TemporaryDirectory(prefix="xenteck-rehearsal-") as folder:
        root = Path(folder).resolve()
        home = root / "home"
        home.mkdir(mode=0o700)
        if "shell_home" in seat:
            seat["shell_home"] = str(home)
        if "shell_tmp" in seat:
            seat["shell_tmp"] = str(root / "tmp")
            (root / "tmp").mkdir(mode=0o700)
        seat["own_skills"] = str(root / "skills")  # never the operator's own
        (root / "skills").mkdir(mode=0o700)
        place = root / "run"
        place.mkdir()
        window = Window(place, [reply for _, call, _, _ in WORK for reply in [called(call)]] + [
            said("Rehearsed."), called(("skill_save", SKILL)), called(("skill_load", {"skill": SKILL["name"]})), said("Read it.")], **seat)
        window.provider.catalog = {"data": [dict(row, architecture={"input_modalities": ["text", "image"]})
                                            for row in window.provider.catalog["data"] if isinstance(row, dict)]}
        try:
            key = window.post("/chats", text="Rehearse")["id"]
            view = window.until(key, lambda view: not view["working"], seconds=900)
            results = kinds(view, "result")
            asked = kinds(view, "ask") + ([view["ask"]] if view.get("ask") else [])
            for (what, _, must, never), item in zip(WORK, results):
                text = " ".join(str(item.get(k) or "") for k in ("text", "reason", "exit"))
                fine = (must is None or must in text) and (never is None or never not in text)
                bad += not fine
                print(("ok    " if fine else "WRONG ") + what + ("" if fine else f"\n      {item}"))
            sites = sorted({item["host"] for item in kinds(view, "site") if item["allowed"]})
            print(f"{min(len(results), len(WORK))} of {len(WORK)} steps answered; stopped to ask {len(asked)} times; "
                  f"sites it reached, from the record: {', '.join(sites)}")
            bad += len(results) != len(WORK) + 1 or bool(asked) or view["state"] != "WAITING_USER"
            for what, fine in skills(window, view):
                bad += not fine
                print(("ok    " if fine else "WRONG ") + what)
            ears = Hearing(tryout.HOME.expanduser() / "voice")
            print(("ok    " if ears.offered else "WRONG ") + "the engine that turns speech into text is installed" +
                  ("" if ears.ready() else "; its model is fetched on the first press of Talk"))
            bad += not ears.offered
            if ears.offered and ears.ready():
                async def listen():
                    try:
                        return await ears.words(bytes(2 * RATE))
                    finally:
                        await ears.close()
                fine = asyncio.run(listen()) == ""
                bad += not fine
                print(("ok    " if fine else "WRONG ") + "and it listens")
        finally:
            window.close()
    print("The rehearsal passed." if not bad else "The rehearsal did NOT pass.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
