"""Tryout mode: one command that opens the chat window on this machine (run plan v11, items 36, 39, 41).

Grandpa's words of 2026-12-24: "I want a place where we can plug in any model", "you dont have to
restrict it ... I just wanted this thing ready to rip when I was ready" (decisions
runtime_plan_v11_yes_20261224 and runtime_tryout_no_restriction_word_20261224).

    xenteck tryout            # start it and open the chat window
    xenteck tryout check      # say what is ready and what is missing; starts nothing

What the mode changes, and only here: an open seat uses the scopes in FREE without asking (the networked
terminal, web search, page reading, the headless browser, and everyday work in the seat's own GitHub account;
merging, making public and creating a repository there still ask). What it does not change: the server listens
on this machine only; look-ups and the terminal reach public addresses only, never this machine or its
network; the key stays in its private file and never reaches the seat; every step is in the record; and
anything outside FREE and the workspace still asks.

The key file, the APIs' profiles and the gateway's settings live in one private folder (CONFIG), the
workspace and the record in another (HOME). APIs and the seat's own GitHub account are added, changed and
taken away in the window (connections.py, seat_github.Account).
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys

from . import hosted, seat_github
from .connections import CAPS, FIRST, PRESETS, Connections
from .connected_apps import Connectors
from .local_models import LocalProgram, offered as runs_models
from .picture_maker import PictureMaker
from .preferences import Preferences

FREE = frozenset({"shell:gateway", "web:search", "web:fetch", "web:browse", seat_github.SCOPE})
CONFIG = Path("~/.config/xenteck")
HOME = Path("~/xenteck-tryout")
PORT = 8765
SEARCH = "http://127.0.0.1:8888"
NETWORK = "xenteck-gateway"
GATEWAY_PORT = 3128
IMAGE = "xenteck-seat:local"
DOCKER_SOCKET = Path("/var/run/docker.sock")
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
OPENROUTER = {key: PRESETS[FIRST][key] for key in ("endpoint", "protocol", "model")} | {
    "label": FIRST, "key_name": FIRST, "caps": CAPS}
MODEL_SECONDS = 900


def folder(path):
    path = path.expanduser()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def private_write(path, body):
    """Replace one private file whole (mode 600), so a crash never leaves half of it."""
    path = Path(path).expanduser()
    folder(path.parent)
    fresh = path.with_name(path.name + "." + secrets.token_hex(6))
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(body)
        os.replace(fresh, path)
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def save_key(name, *, path=None, ask=None, out=print):
    """Ask the operator for one key with nothing shown, and put it in the private key file. The key is
    never printed, never an argument and never in an environment. True when it was saved."""
    path = Path(path or hosted.DEFAULT_KEYS).expanduser()
    if not hosted._LABEL.fullmatch(name):
        out("A key's name is 1 to 48 lowercase letters, digits, dots, dashes or underscores.")
        return False
    keys = {}
    if path.exists():
        checked, meta = hosted._plain_file(path, "key file", private=True)
        keys = hosted._read(checked, meta, "key file")
    if ask is None:
        from getpass import getpass as ask
    key = ask(f"Paste the key for {name} and press Enter (nothing will show): ").strip()
    if not hosted._KEY.fullmatch(key):
        out("That does not look like a key, so nothing was saved.")
        return False
    private_write(path, json.dumps(keys | {name: key}))
    out(f"Saved the key for {name}. It stays in your private key file on this machine.")
    return True


def _run(*argv, seconds=15):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=seconds)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def terminal(config):
    """({options for the seat's terminal}, what is missing, in words)."""
    docker = shutil.which("docker")
    if docker is None or not DOCKER_SOCKET.exists():
        return {}, "Docker's own engine is not running here"
    ask = (docker, f"--host=unix://{DOCKER_SOCKET}")
    image = _run(*ask, "image", "inspect", "--format", "{{.Id}}", IMAGE)
    if not image:
        return {}, f"the seat's image {IMAGE} is not built"
    options = {"shell_image": image, "shell_seconds": 1_800}
    if _run(*ask, "network", "inspect", "--format", "{{.Internal}}", NETWORK) != "true":
        return options, "its internet is off: the gateway's network is not set up"
    path = config / "gateway.json"
    if not path.exists():
        from .gateway import ANY
        private_write(path, json.dumps({"network": NETWORK, "port": GATEWAY_PORT, "allow": [ANY]}) + "\n")
    return options | {"shell_gateway": str(path)}, None


async def _searches(origin):
    """True when the search service on this machine answers. It is asked whether it is up, not to search: until
    2026-12-31 every start of the window sent the word "xenteck" to the search engines of the open internet, from
    the operator's own address."""
    from .search import SearchUnavailable, SearxngSearch
    try:
        return await SearxngSearch(origin).up()
    except (SearchUnavailable, OSError, ValueError, TimeoutError):
        return False


def empty(path):
    """The terminal's /tmp starts empty with each start of the window, as on a computer that was restarted.
    A link in it is removed, never followed."""
    if path.is_symlink() or not path.is_dir():
        return
    for entry in path.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def prepare(config, home, *, search=SEARCH, room=None):
    """Everything the chat window can use on this machine: (seat options, what it can do, what is missing).
    room: the project's own folder (projects.py). Its workspace, terminal home and /tmp are there; the operator's
    own things (skills he kept, preferences, models on this computer) stay in `home` for every project."""
    room = home if room is None else room
    options, missing = terminal(config)
    if "shell_image" in options:
        options["shell_home"] = str(folder(room / "home"))
        options["shell_tmp"] = str(folder(room / "tmp"))
    can, gaps = ["files"], []
    if "shell_image" in options:
        can.insert(0, "terminal with internet" if "shell_gateway" in options else "terminal")
    if missing:
        gaps.append("Terminal: " + missing)
    if asyncio.run(_searches(search)):
        options["seat_search"] = search
        can.append("web search")
    else:
        gaps.append(f"Web search: no search service answers at {search}")
    options["own_skills"] = str(folder(home / "skills"))
    options["preferences"] = Preferences(home / "preferences.txt", private_write)
    options["web_fetch"] = True
    can.append("reads pages")
    chrome = next((found for found in map(shutil.which, BROWSERS) if found), None)
    if chrome and os.geteuid() != 0:
        options["seat_browser"] = chrome
        can.append("browser")
    else:
        gaps.append("Browser: Chrome or Chromium is not installed here")
    keys = Path(hosted.DEFAULT_KEYS).expanduser()
    options["connectors"] = Connectors(config / "connectors", keys, write=private_write, inside=(room / "work",))
    if shutil.which("git"):
        options["github_account"] = seat_github.Account(config, keys, write=private_write, inside=(room / "work",))
    else:
        gaps.append("GitHub: Git is not installed here")
    # A model on this computer (local_models.py): offered wherever its program can run, fetched only when asked.
    local = LocalProgram(home / "local-model") if runs_models() else None
    apis = Connections(config, keys, write=private_write, inside=(room / "work",), timeout=MODEL_SECONDS, local=local)
    options["picture_maker"] = PictureMaker(config / "picture-model.json", apis, private_write)
    return options | {
        "hosted": True, "hosted_seat": apis,
        "seat_budget": "open", "wall_seconds": 14_400,
        "model_seconds": MODEL_SECONDS, "tryout": True,
    }, can, gaps


def _free_port(port):
    """Whether nothing listens on this port here. Connections a window left behind when it closed (the system
    keeps them for a minute) do not count, or closing it and opening it again would be refused."""
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _open(url):
    for command in (("wslview", url), ("powershell.exe", "-NoProfile", "-Command", "Start-Process", f"'{url}'"),
                    ("xdg-open", url)):
        if shutil.which(command[0]):
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def main(argv=None):
    os.umask(0o077)
    cli = argparse.ArgumentParser(prog="xenteck tryout", description="Open the chat window on this machine")
    cli.add_argument("action", nargs="?", choices=("start", "check"), default="start")
    cli.add_argument("--port", type=int, default=PORT)
    cli.add_argument("--search", default=SEARCH, metavar="ORIGIN", help="Your own search service (SearXNG) on this machine")
    cli.add_argument("--no-open", action="store_true", help="Print the address instead of opening it")
    cli.add_argument("--project", default=None, metavar="NAME",
                     help="Open this project: its own files, terminal home and conversations. Without it, the one "
                          "last chosen in the window, or the main one")
    args = cli.parse_args(argv)
    config, home = folder(CONFIG), folder(HOME)
    from .projects import MAIN, MAIN_SHOWN, Projects
    try:
        rooms = Projects(config, home, write=private_write, folder=folder)
        if args.project is not None:
            rooms.choose(args.project)  # asked for by name: made if new, and the one the next start opens too
        rooms.current = rooms.chosen()
    except (OSError, ValueError) as exc:
        print(f"It cannot start: {exc}", file=sys.stderr)
        return 2
    room = folder(rooms.room()) if rooms.current != MAIN else home
    work = folder(room / "work")
    from .governance import GovernanceHeld
    from .governed_surface import recover_on_start, selected_gate
    try:
        # An operator who enrolled the signed stop cord (XENTECK_GOVERNANCE_CONFIG, docs/GOVERNANCE_HOLD.md)
        # has it here too; without it this mode has the window's Stop and Stop everything.
        gate = selected_gate(None, outside=work)
        seat, can, gaps = prepare(config, home, search=args.search, room=room)
    except (GovernanceHeld, OSError, ValueError) as exc:
        print(f"It cannot start: {exc}", file=sys.stderr)
        return 2
    print("Project: " + (rooms.current or MAIN_SHOWN) + ".")
    print("Ready: " + ", ".join(can) + ".")
    for gap in gaps:
        print("Missing. " + gap + ".")
    connected = [entry["name"] for entry in seat["hosted_seat"].listing()]
    print("APIs: " + (", ".join(connected) + "." if connected else "none yet. The window asks for your first one."))
    if seat["connectors"].folder.is_dir() and (apps := sorted(path.stem for path in seat["connectors"].folder.glob("*.json"))):
        print("Connected apps: " + ", ".join(apps) + ".")
    account = seat.get("github_account")
    if account is not None and account.path.exists():
        print("GitHub: an account is saved.")
    if args.action == "check":
        return 0 if connected and not gaps else 1
    if not _free_port(args.port):
        print(f"Something is already using port {args.port}. If the chat window is already running, use that one.",
              file=sys.stderr)
        return 2
    empty(room / "tmp")
    import uvicorn
    from .api import create_app
    from .hearing import Hearing
    token = secrets.token_urlsafe(48)
    recover_on_start(gate)
    app = create_app(str(folder(room / "state") / "record.sqlite"), str(work), token, seat=seat, governance=gate,
                     chat={"can": can, "note": "\n".join(gaps), "hearing": Hearing(home / "voice"), "projects": rooms})
    url = f"http://127.0.0.1:{args.port}/window/#{token}"
    print(f"\nChat window: {url}\nIts files: {work}\nLeave this open while you use it. Ctrl+C stops everything.\n", flush=True)
    if not args.no_open:
        import threading
        threading.Timer(1.5, _open, (url,)).start()
    # Closing the terminal window this runs in hangs up on it. Stop then as Ctrl+C does, so that no program a
    # model started is left running in its container.
    signal.signal(signal.SIGHUP, lambda *_: signal.raise_signal(signal.SIGTERM))
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False, log_level="warning")
    finally:
        if seat["hosted_seat"].local is not None:
            seat["hosted_seat"].local.stop()  # the model program this window started, if it started one
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
