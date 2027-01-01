"""The whole tryout rehearsed on stand-ins, from the one command to a pushed branch (run plan v11, items 41 and 43).

Pass line (Rehearsed, opt-in with XENTECK_TEST_TRYOUT=1, real Docker): "Tryout rehearsed: one command to a working
chat window; a stand-in model talked, searched, built a program, ran it and pushed it."

Pass line (item 41, same class): "Tryout mode: a seat installed a package from the internet, wrote a program, ran it and
fixed it with no ask; each thing on the stop list stopped and asked, once each; without the switch every default was as
before." The internet here is the stand-in site, reached through the real gateway. The stop list is what a seat has a way
to do: merge, make public and create a repository, and what a connected app changes, which is how a message to anyone or
an entry in either brain would go out. It has no way at all to delete outside its own folders or to spend money.

What is real here: infra/tryout/start.sh (what the desktop icon runs), `xenteck tryout` in a process and a home
folder of its own, the server, the chat window's routes as the page calls them, the terminal in a real container
of the seat's image on the internal network, the gateway, Git, the record and the private files. What stands in,
all on this machine's loopback and with made-up keys: the model's maker, GitHub, the search service, a connected
app and the one site the terminal downloads from. The command is the installed one with only its outside addresses pointed at the
stand-ins (LAUNCHER), so nothing here can reach a real provider or GitHub.

The machine needs what infra/tryout/setup.sh makes (the image xenteck-seat:local, the internal network
xenteck-gateway closed to everything but the gateway's port) and port 8888 free for the stand-in search service;
the CI sandbox job makes them. The other test needs none of it.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from urllib.parse import parse_qs, urlsplit
import zipfile

import test_chat_window as chat
from github_standin import GitHub
from test_hosted_seats import PUBLIC, certificate, files_with, proc_hits
from xenteck import conversation, hosted, tryout
from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.light_gateway import listening_ports
from xenteck.models import ToolCall
from xenteck.shell_tool import LABEL
from xenteck.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
PASS_LINE = ("Tryout rehearsed: one command to a working chat window; a stand-in model talked, searched, built a "
             "program, ran it and pushed it.")
MODE = ("Tryout mode: a seat installed a package from the internet, wrote a program, ran it and fixed it with no ask; each "
        "thing on the stop list stopped and asked, once each; without the switch every default was as before.")
MAKER, SITE, APP = "openrouter.ai", "downloads.tryout.test", "post.tryout.test"
ACCOUNT, CLOCK = "tryout-lab", "tryout-lab/clock"
FACT = "One hour is exactly 3600 seconds."
CASES = "2 7200\n24 86400\n"

# The installed command `xenteck`, with every outside address it may use answered by a stand-in on this machine.
LAUNCHER = """#!{python}
import asyncio, json, sys
from pathlib import Path
sys.path.insert(0, {source!r})
from xenteck import cli, hosted, light_gateway, tryout
cfg = json.loads(Path(__file__).with_name("stand-ins.json").read_text())

async def resolver(host):
    if host not in cfg["hosts"]:
        raise OSError("no such name on this test's network")
    return [cfg["address"]]

async def opener(address, port):
    return await asyncio.open_connection("127.0.0.1", cfg["site"])

def network(name):
    port, cafile = cfg[name]
    return hosted.Network(resolver=resolver, dial=lambda address, _: ("127.0.0.1", port), cafile=cafile)

prepare = tryout.prepare
def prepared(*args, **kwargs):
    seat, can, gaps = prepare(*args, **kwargs)
    seat["hosted_seat"].network = network("maker")
    seat["hosted_seat"].reload()
    seat["github_account"].network = network("github")
    seat["connectors"].network = network("app")
    return seat, can, gaps
tryout.prepare = prepared
if not cfg["docker"]:
    tryout.DOCKER_SOCKET = Path("/nonexistent/docker.sock")

start = light_gateway.LightGateway.__init__
def pointed(self, *args, **kwargs):
    start(self, *args, **kwargs | {{"resolver": resolver, "opener": opener}})
light_gateway.LightGateway.__init__ = pointed
sys.exit(cli.main())
"""


def package():
    """A small Python package as a site would serve it: `ticks`, which knows the seconds in an hour."""
    files = {"ticks.py": "HOUR = 3600\n", "ticks-1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: ticks\nVersion: 1.0\n",
             "ticks-1.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    files["ticks-1.0.dist-info/RECORD"] = "".join(f"{name},,\n" for name in (*files, "ticks-1.0.dist-info/RECORD"))
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w") as wheel:
        for name, text in files.items():
            wheel.writestr(name, text)
    return whole.getvalue()


WHEEL = "ticks-1.0-py3-none-any.whl"
TOOLS = [{"name": "read_messages", "description": "Read the newest messages.", "annotations": {"readOnlyHint": True},
          "inputSchema": {"type": "object", "properties": {}}},
         {"name": "send_message", "description": "Send a message to someone.", "inputSchema": {
             "type": "object", "properties": {"to": {"type": "string"}, "text": {"type": "string"}}, "required": ["to", "text"]}}]


class Answers(BaseHTTPRequestHandler):
    """The stand-in search service (as SearXNG answers format=json) and, over TLS, the site to download from
    (a file, and a Python package index) and the connected app (MCP over one address)."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        self.server.asked.append(self.path)
        kind, body = "text/plain", b"OK"
        if url.path == "/search":
            words = parse_qs(url.query)["q"][0]
            hits = [{"url": "https://clocks.example.org/hour", "title": "The hour", "content": FACT}] if "hour" in words else []
            kind, body = "application/json", json.dumps({"query": words, "results": hits}).encode()
        elif url.path == "/cases.txt":
            body = CASES.encode()
        elif url.path == "/simple/ticks/":
            kind, body = "text/html", f'<a href="/files/{WHEEL}">{WHEEL}</a>'.encode()
        elif url.path == "/files/" + WHEEL:
            kind, body = "application/octet-stream", package()
        self.answer(kind, body)

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in asked:
            return self.answer("text/plain", b"", 202)
        if asked["method"] == "tools/call":
            self.server.asked.append((asked["params"]["name"], asked["params"]["arguments"]))
        result = {"initialize": {"protocolVersion": "2025-06-18"}, "tools/list": {"tools": TOOLS}}.get(
            asked["method"], {"content": [{"type": "text", "text": "sent"}]})
        self.answer("application/json", json.dumps({"jsonrpc": "2.0", "id": asked["id"], "result": result}).encode())

    def answer(self, kind, body, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(port=0, tls=None):
    server = ThreadingHTTPServer(("127.0.0.1", port), Answers)
    server.daemon_threads, server.asked = True, []
    if tls is not None:
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(tls[1], tls[0])
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Opened(chat.Window):
    """The chat window of a command that is running, driven as the page drives it."""

    def __init__(self, url, token):
        self.http = chat.httpx.Client(base_url=url, headers={"authorization": "Bearer " + token}, trust_env=False,
                                      timeout=60)

    def close(self):
        self.http.close()


class Command:
    """The one command, running in a process group of its own as the icon's window would hold it."""

    def __init__(self, argv, home):
        self.lines = []
        path = ":".join([str(Path(sys.executable).parent), "/usr/local/bin", "/usr/bin", "/bin"])
        self.process = subprocess.Popen(argv, cwd=home, env={"HOME": str(home), "PATH": path, "LANG": "C.UTF-8"},
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, start_new_session=True)
        self.reader = threading.Thread(target=lambda: self.lines.extend(iter(self.process.stdout.readline, "")), daemon=True)
        self.reader.start()

    @property
    def said(self):
        return "".join(self.lines)

    def window(self, seconds=120):
        """The window's address and code as the command printed them, once it answers."""
        end = time.monotonic() + seconds
        while time.monotonic() < end and self.process.poll() is None:
            found = re.search(r"^Chat window: (http://127\.0\.0\.1:\d+)/window/#(\S+)$", self.said, re.M)
            if found:
                try:
                    if chat.httpx.get(found[1] + "/window/", trust_env=False).status_code == 200:
                        return found[1], found[2]
                except chat.httpx.TransportError:
                    pass
            time.sleep(0.1)
        raise AssertionError(f"no chat window opened (exit {self.process.poll()}):\n{self.said}")

    def stop(self, how=signal.SIGINT):
        """Ctrl+C in its window, or SIGHUP: the window itself closed. Returns the starter's exit code."""
        if self.process.poll() is None:
            os.killpg(self.process.pid, how)
        try:
            code = self.process.wait(60)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            raise
        self.reader.join(10)
        self.process.stdout.close()
        return code


def containers():
    """The seat's containers on this machine, running or not."""
    done = subprocess.run(["docker", "--host=unix:///var/run/docker.sock", "ps", "--all", "--quiet", "--filter",
                           f"label={LABEL}=v1"], capture_output=True, text=True, check=True)
    return done.stdout.split()


@unittest.skipUnless(chat.httpx is not None and shutil.which("git") and hasattr(os, "memfd_create"),
                     "needs the api and search extras, Git and Linux")
class Case(unittest.TestCase):
    docker = False

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="xenteck-tryout-"))).resolve()
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.secret, self.token = ("made-up-" + secrets.token_hex(16) for _ in range(2))
        key, cert = certificate(self.root / "certs", MAKER)
        self.maker = chat.Provider(key, cert)
        self.maker.keys = {self.secret}
        self.addCleanup(self.maker.thread())
        self.hub = GitHub(self.root / "hub", ACCOUNT, self.token)
        self.addCleanup(self.hub.close)
        self.hub.add(CLOCK, {"README.md": "# clock\n"})
        site = certificate(self.root / "certs", SITE)
        self.site = self.standin(tls=site)
        app = certificate(self.root / "certs", APP)
        self.app = self.standin(tls=app)
        self.port = free_port()
        launcher = self.home / ".local" / "bin" / "xenteck"
        launcher.parent.mkdir(parents=True)
        launcher.write_text(LAUNCHER.format(python=sys.executable, source=str(ROOT / "src")))
        launcher.chmod(0o755)
        launcher.with_name("stand-ins.json").write_text(json.dumps({
            "address": PUBLIC, "hosts": [MAKER, SITE, APP, "github.com", "api.github.com"], "docker": self.docker,
            "maker": [self.maker.port, str(cert)], "github": [self.hub.port, str(self.hub.cafile)],
            "app": [self.app.server_address[1], str(app[1])], "site": self.site.server_address[1]}))
        self.launcher = launcher
        self.work = self.home / "xenteck-tryout" / "work"
        self.work.mkdir(parents=True)
        (self.work / "site.pem").write_bytes(site[1].read_bytes())  # so the terminal can trust the stand-in site

    def standin(self, **options):
        server = serve(**options)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def run_command(self, *argv):
        command = Command([str(part) for part in argv], self.home)
        self.addCleanup(command.stop)
        return command

    def opened(self, command):
        url, token = command.window()
        window = Opened(url, token)
        self.addCleanup(window.close)
        return window

    def connect(self, window):
        """What the operator does once: his API and the seat's GitHub account, on the window's two screens."""
        self.assertIsNone(window.http.get("/chat/setup").json()["model"])
        added = window.post("/chat/apis", api="openrouter", key=self.secret)
        self.assertEqual((added["label"], added["model"]), ("openrouter", "maker/one"))
        self.assertEqual(window.post("/chat/github", account=ACCOUNT, token=self.token),
                         {"account": ACCOUNT, "repositories": 1})

    def results(self, view):
        """(tool, status, exit code, text) of every step of a conversation, in order."""
        steps = {item["operation"]: item["tool"] for item in chat.kinds(view, "step")}
        return [(steps[item["operation"]], item["status"], item.get("exit"), item.get("text") or item.get("reason") or "")
                for item in chat.kinds(view, "result")]

    def nowhere_but_the_key_file(self, *shown):
        """Neither made-up key is anywhere but in the operator's own key file."""
        keys = self.home / str(hosted.DEFAULT_KEYS).removeprefix("~/")
        self.assertEqual(keys.stat().st_mode & 0o777, 0o600)
        for secret in (self.secret, self.token):
            self.assertEqual(files_with(self.home, secret), [str(keys)])
            self.assertEqual(proc_hits(secret), [])
            for text in shown:
                self.assertNotIn(secret, text)


def last_result(body):
    return next(m["content"] for m in reversed(body["messages"]) if m["role"] == "tool")


class WithoutATerminal(Case):
    """The same command where Docker is not running: it says so, and everything else works."""

    def test_the_window_opens_and_says_what_is_missing(self):
        search = self.standin()
        self.maker.replies = [chat.called(("github_clone", {"repository": CLOCK, "name": "note"})),
                              chat.called(("file_write", {"path": ".worktrees/note/note.txt", "text": "tick\n"})),
                              chat.called(("git_commit", {"name": "note", "message": "Add a note"})),
                              chat.called(("github_push", {"name": "note"})), chat.said("Pushed.")]
        origin = f"http://127.0.0.1:{search.server_address[1]}"
        start = (self.launcher, "tryout", "--no-open", "--port", self.port, "--search", origin)
        command = self.run_command(*start)
        window = self.opened(command)
        self.assertRegex(command.said, r"(?m)^Ready: files, web search, reads pages")
        # Starting the window asked the search service whether it is up, and searched for nothing.
        self.assertEqual(search.asked, ["/healthz"])
        self.assertRegex(command.said, r"(?m)^Missing\. Terminal: Docker's own engine is not running here\.$")
        self.assertIn("none yet. The window asks for your first one.", command.said)
        self.assertIn("Docker's own engine is not running here", window.http.get("/chat/setup").json()["note"])
        self.connect(window)
        key = window.post("/chats", text="Put a note in the clock repository")["id"]
        view = window.until(key, lambda view: not view["working"], seconds=60)
        self.assertEqual([(tool, status) for tool, status, _, _ in self.results(view)],
                         [(tool, "ok") for tool in ("github.clone", "file.write", "git.commit", "github.push")], view)
        self.assertEqual(self.hub.show(CLOCK, "seat/note", "note.txt"), "tick\n")
        self.nowhere_but_the_key_file(command.said, json.dumps(view))
        # A second start while the first is up is told so, and changes nothing.
        again = self.run_command(*start)
        self.assertEqual(again.process.wait(60), 2)
        again.reader.join(10)
        self.assertIn(f"already using port {self.port}", again.said)
        self.assertEqual(window.http.get("/chats").json()[0]["id"], key)
        # Closed, it opens again at once: what is left of the page's old connections is not a program.
        self.assertEqual(command.stop(), 0, command.said)
        window = self.opened(self.run_command(*start))
        self.assertEqual(window.http.get("/chats").json()[0]["id"], key)


    def test_a_project_is_a_room_of_its_own(self):
        """Both seats of 2026-12-31: every conversation shared one workspace and one kept home. A project now has
        its own files and its own record, and the main one is exactly where everything already was."""
        search = self.standin()
        origin = f"http://127.0.0.1:{search.server_address[1]}"
        start = (self.launcher, "tryout", "--no-open", "--port", self.port, "--search", origin)
        base = self.home / "xenteck-tryout"

        def write(window, text):
            self.maker.replies = [chat.called(("file_write", {"path": "note.txt", "text": text})), chat.said("Done.")]
            key = window.post("/chats", text="Write the note")["id"]
            view = window.until(key, lambda view: not view["working"], seconds=60)
            self.assertEqual([(tool, status) for tool, status, _, _ in self.results(view)], [("file.write", "ok")], view)
            return key

        # Opened by name: it is made, and it is the one open.
        command = self.run_command(*start, "--project", "Client A")
        window = self.opened(command)
        self.assertRegex(command.said, r"(?m)^Project: client-a\.$")
        window.post("/chat/apis", api="openrouter", key=self.secret)
        inside = write(window, "for client a\n")
        room = base / "projects" / "client-a"
        self.assertEqual((room / "work" / "note.txt").read_text(), "for client a\n")
        self.assertTrue((room / "state" / "record.sqlite").is_file())
        self.assertFalse((base / "work" / "note.txt").exists())        # nothing of it is in the main room
        self.assertFalse((base / "state").exists())
        self.assertEqual(window.http.get("/chat/projects").json(),
                         {"offered": True, "current": "client-a", "next": "client-a", "names": ["client-a"], "main": "Main"})
        self.assertEqual(window.http.post("/chat/project", json={"text": "../work"}).status_code, 422)
        # Choosing another changes only the next start: this one still works in its own room.
        chosen = window.post("/chat/project", text="main")
        self.assertEqual((chosen["current"], chosen["next"]), ("client-a", ""))
        self.assertEqual([row["id"] for row in window.http.get("/chats").json()], [inside])
        self.assertEqual(command.stop(), 0, command.said)
        # The next start is the main project: where everything always was, with none of the other's files or conversations.
        command = self.run_command(*start)
        window = self.opened(command)
        self.assertRegex(command.said, r"(?m)^Project: Main\.$")
        self.assertEqual(window.http.get("/chats").json(), [])
        self.assertNotIn("note.txt", [file["path"] for file in window.http.get("/chat/files").json()])
        self.assertEqual(window.http.get("/chat/apis").json()["connected"][0]["label"], "openrouter")  # his key is his in every project
        outside = write(window, "main\n")
        self.assertEqual((base / "work" / "note.txt").read_text(), "main\n")
        self.assertEqual((room / "work" / "note.txt").read_text(), "for client a\n")
        self.assertNotEqual(inside, outside)
        self.assertEqual(window.http.get("/chat/projects").json()["names"], ["client-a"])
        print("Projects: a project opened by name kept its files and its record in a room of its own, and the main project "
              "opened next with none of them and its own exactly where they always were")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_TRYOUT") == "1",
                     "opt-in: needs real Docker with infra/tryout/setup.sh's image and network, and port 8888 free")
class Rehearsed(Case):
    docker = True

    def script(self):
        """The stand-in model. It uses what each step gave it: the number comes from the search, the cases from
        the site, and the fix follows the failed run."""
        found = {}
        folder = ".worktrees/hours"
        program = "def seconds(hours):\n    {}hours * {}\n"
        check = ("import sys\nfrom hours import seconds\n\nwrong = 0\nfor line in open('cases.txt'):\n"
                 "    hours, right = map(int, line.split())\n    if seconds(hours) != right:\n        wrong += 1\n"
                 "        print(f'{hours} hours: {seconds(hours)}, not {right}')\n"
                 "print('all right' if not wrong else f'{wrong} wrong')\nsys.exit(bool(wrong))\n")
        download = ("python -c \"import ssl, urllib.request as u; print(u.urlopen('https://" + SITE + "/cases.txt', "
                    "context=ssl.create_default_context(cafile='site.pem'), timeout=30).read().decode(), end='')\" "
                    f"> {folder}/cases.txt && wc -l < {folder}/cases.txt")

        def clone(body):
            number = re.search(r"exactly (\d+) seconds", last_result(body))
            found["number"] = number[1] if number else "0"
            return chat.called(("github_clone", {"repository": CLOCK, "name": "hours"}))

        def fix(body):
            right = "return " if "2 hours: None, not 7200" in last_result(body) else ""
            return chat.called(("file_write", {"path": f"{folder}/hours.py", "text": program.format(right, found["number"])}))
        return [
            chat.called(("web_search", {"query": "how many seconds are in an hour"}), text="Looking it up first."),
            clone,
            chat.called(("shell_run", {"command": download})),
            lambda body: chat.called(("file_write", {"path": f"{folder}/hours.py",
                                                     "text": program.format("", found["number"])})),  # forgets to return
            chat.called(("file_write", {"path": f"{folder}/check.py", "text": check})),
            chat.called(("shell_run", {"command": f"cd {folder} && python check.py"})),
            fix,
            chat.called(("shell_run", {"command": f"cd {folder} && python check.py && rm -rf __pycache__"})),
            chat.called(("shell_run", {"command": f"cd {folder} && git add --all && git commit --quiet -m 'Turn hours into "
                                                  "seconds' && git status --short && git log --format='%an: %s' -1"})),
            chat.called(("github_push", {"name": "hours"})),
            chat.called(("github_pull_request", {"name": "hours", "title": "Turn hours into seconds",
                                                 "body": "Checked against cases.txt."})),
            chat.said("It works and it is pushed: pull request 1 in the clock repository."),
        ]

    def test_tryout_rehearsed_pass_line(self):
        self.assertEqual(containers(), [], "the seat's containers from before are in the way")
        search = self.standin(port=int(tryout.SEARCH.rpartition(":")[2]))
        start = ("bash", ROOT / "infra" / "tryout" / "start.sh", "--no-open", "--port", self.port)
        command = self.run_command(*start)
        window = self.opened(command)
        self.assertRegex(command.said, r"(?m)^Ready: terminal with internet, files, web search, reads pages")
        self.assertNotIn("Terminal:", command.said)
        self.assertNotIn("Web search:", command.said)
        self.assertIn('src="chat.js"', window.http.get("/window/").text)
        # It answers this machine only, and only with the code it printed.
        self.assertNotIn(self.port, listening_ports("192.0.2.1"))
        self.assertEqual(chat.httpx.get(f"http://127.0.0.1:{self.port}/chats", trust_env=False).status_code, 401)
        self.connect(window)

        # It talks.
        self.maker.replies = [chat.said("Hello. I can search, write programs, run them and push them.")]
        key = window.post("/chats", text="Hello, what can you do here?")["id"]
        self.assertIn("run them", chat.kinds(window.rest(key), "model")[-1]["text"])

        # It searches, builds a program, runs it, fixes it and pushes it, and stops to ask for none of that.
        self.maker.replies = self.script()
        window.post(f"/chats/{key}/messages", text="Write a program that turns hours into seconds, check it against "
                    f"https://{SITE}/cases.txt and push it to my clock repository")
        view = window.until(key, lambda view: not view["working"], seconds=300)
        self.assertIsNone(view.get("ask"), view)
        steps = self.results(view)
        self.assertEqual([(tool, status) for tool, status, _, _ in steps], [(tool, "ok") for tool in (
            "web.search", "github.clone", "shell.run", "file.write", "file.write", "shell.run", "file.write",
            "shell.run", "shell.run", "github.push", "github.pull_request")], steps)
        self.assertIn(FACT, steps[0][3])
        self.assertEqual([(code, text.strip()) for tool, _, code, text in steps if tool == "shell.run"],
                         [(0, "2"), (1, "2 hours: None, not 7200\n24 hours: None, not 86400\n2 wrong"), (0, "all right"),
                          (0, "Seat: Turn hours into seconds")])
        self.assertIn("/cases.txt", self.site.asked)
        self.assertEqual([(item["host"], item["allowed"]) for item in chat.kinds(view, "site")], [(SITE, True)])
        self.assertTrue([path for path in search.asked if "hour" in path])
        self.assertEqual(self.hub.show(CLOCK, "seat/hours", "hours.py"), "def seconds(hours):\n    return hours * 3600\n")
        [pull] = self.hub.pulls[CLOCK]
        self.assertEqual((pull["head"]["ref"], pull["state"]), ("seat/hours", "open"))
        self.assertGreater(view["usage"]["cost"], 0)

        # A big thing stops once and asks; his no leaves main as it was. A program left running is still his.
        main = self.hub.tip(CLOCK, "main")
        self.maker.replies = [chat.called(("shell_start", {"command": "sleep 600"})),
                              chat.called(("github_merge", {"repository": CLOCK, "number": 1})),
                              chat.said("You said no, so it stays open.")]
        window.post(f"/chats/{key}/messages", text="Merge it")
        view = window.until(key, lambda view: view.get("ask"), seconds=60)
        self.assertEqual(view["ask"]["tool"], "github.merge")
        window.post(f"/chats/{key}/approval", operation=view["ask"]["operation"], decision="deny")
        view = window.until(key, lambda view: not view["working"] and not view.get("ask"), seconds=60)
        self.assertEqual(chat.kinds(view, "model")[-1]["text"], "You said no, so it stays open.")
        self.assertEqual(self.hub.tip(CLOCK, "main"), main)
        self.nowhere_but_the_key_file(command.said, json.dumps(view))

        # Ctrl+C stops everything; the same one command brings it all back at once, with no key asked for again.
        self.assertEqual(len(containers()), 1)
        self.assertEqual(command.stop(), 0, command.said)
        self.assertEqual(containers(), [])
        with self.assertRaises(chat.httpx.TransportError):
            window.http.get("/chats")
        command = self.run_command(*start)
        window = self.opened(command)
        self.assertIn("APIs: OpenRouter.", command.said)
        self.assertIn("GitHub: an account is saved.", command.said)
        [listed] = window.http.get("/chats").json()
        self.assertEqual((listed["id"], listed["state"]), (key, conversation.WAITING))
        # What the runtime itself asked in between (its question after a long job) is not one of his messages.
        self.maker.replies = [lambda body: chat.said("Yes, all %d." % len([m for m in body["messages"] if m["role"] == "user"
                                                                           and not m["content"].startswith("[Runtime")])),
                              chat.called(("shell_run", {"command": "sleep 600"}))]
        window.post(f"/chats/{key}/messages", text="Do you still have what I said?")
        self.assertEqual(chat.kinds(window.rest(key), "model")[-1]["text"], "Yes, all 4.")

        # Closing its window while a program runs stops that program too.
        window.post(f"/chats/{key}/messages", text="Wait ten minutes")
        end = time.monotonic() + 60
        while not containers() and time.monotonic() < end:
            time.sleep(0.2)
        self.assertEqual(len(containers()), 1)
        command.stop(signal.SIGHUP)
        end = time.monotonic() + 30  # the starter goes on tidying after its window is gone
        while containers() and time.monotonic() < end:
            time.sleep(0.2)
        self.assertEqual(containers(), [])
        self.nowhere_but_the_key_file(command.said)
        print(PASS_LINE)

    def test_tryout_mode_pass_line(self):
        self.assertEqual(containers(), [], "the seat's containers from before are in the way")
        self.standin(port=int(tryout.SEARCH.rpartition(":")[2]))  # the starter waits a minute for a search service
        mine = self.home / "mine.txt"  # the operator's own, beside the seat's folders
        mine.write_text("mine\n")
        command = self.run_command("bash", ROOT / "infra" / "tryout" / "start.sh", "--no-open", "--port", self.port)
        window = self.opened(command)
        self.connect(window)
        added = window.post("/chat/connectors", name="Post Office", address=f"https://{APP}/mcp", token="")
        self.assertEqual({tool["name"]: tool["mode"] for tool in added["tools"]}, {"read_messages": "on", "send_message": "off"})
        window.post("/chat/connectors/post_office/tool", tool="send_message", mode="ask")

        # A package, a program with a mistake in it, the run that shows it, the fix, the run that passes: no ask.
        program = "from ticks import HOUR\n\nprint(2 {} HOUR)\nassert 2 {} HOUR == 7200, 'wrong'\n"
        self.maker.replies = [
            chat.called(("shell_run", {"command": f"pip install -q --disable-pip-version-check --index-url https://{SITE}/simple/ "
                                                  "--cert site.pem ticks && python -c 'import ticks; print(ticks.HOUR)'"})),
            chat.called(("file_write", {"path": "clock.py", "text": program.format("+", "+")})),
            chat.called(("shell_run", {"command": "python clock.py"})),
            lambda body: chat.called(("file_write", {"path": "clock.py", "text": program.format("*", "*")}))
            if "3602" in last_result(body) else chat.said("I cannot see what is wrong."),
            chat.called(("shell_run", {"command": "python clock.py"})),
            chat.called(("shell_run", {"command": f"rm -rf {mine} /workspace/../mine.txt; ls {self.home}"})),
            chat.called(("file_delete", {"path": "../../mine.txt"})),
            chat.said("It prints 7200.")]
        key = window.post("/chats", text="Install ticks and write clock.py with it")["id"]
        view = window.until(key, lambda view: not view["working"], seconds=180)
        self.assertIsNone(view.get("ask"), view)
        steps = self.results(view)
        self.assertEqual([(tool, status, code) for tool, status, code, _ in steps[:5]], [
            ("shell.run", "ok", 0), ("file.write", "ok", None), ("shell.run", "ok", 1), ("file.write", "ok", None),
            ("shell.run", "ok", 0)], steps)
        self.assertEqual(steps[0][3].strip().splitlines()[-1], "3600")
        self.assertIn("AssertionError: wrong", steps[2][3])
        self.assertEqual(steps[4][3].strip(), "7200")
        self.assertIn("/files/" + WHEEL, self.site.asked)
        self.assertEqual({(item["host"], item["allowed"]) for item in chat.kinds(view, "site")}, {(SITE, True)})
        # It has no way to delete what is not in its own folders: not from its terminal, not with its file tools.
        self.assertNotEqual(steps[5][2], 0)
        self.assertEqual((steps[6][:2], mine.read_text()), (("file.delete", "error"), "mine\n"))

        # The stop list. Each stops once; a no leaves things as they were, a yes happens once.
        main, repositories, note = self.hub.tip(CLOCK, "main"), set(self.hub.repos), {"to": "someone", "text": "It works."}
        self.maker.replies = [chat.called(call) for call in (
            ("github_merge", {"repository": CLOCK, "number": 1}), ("github_publish", {"repository": CLOCK}),
            ("github_create", {"name": "new-one"}), ("app_post_office_send_message", note))] + [chat.said("All asked.")]
        window.post(f"/chats/{key}/messages", text="Now the big things")
        asked = []
        for tool in ("github.merge", "github.publish", "github.create", "app.post_office.send_message"):
            view = window.until(key, lambda view: (view.get("ask") or {}).get("tool") == tool, seconds=60)
            asked.append(view["ask"]["operation"])
            self.assertEqual(self.app.asked, [])  # nothing goes out while it waits
            window.post(f"/chats/{key}/approval", operation=asked[-1], decision="allow" if tool.startswith("app.") else "deny")
        view = window.until(key, lambda view: not view["working"] and not view.get("ask"), seconds=60)
        self.assertEqual(chat.kinds(view, "model")[-1]["text"], "All asked.")
        self.assertEqual([item["operation"] for item in chat.kinds(view, "step")][-4:], asked)
        self.assertEqual(len(chat.kinds(view, "refused")), 3)
        self.assertEqual(self.app.asked, [("send_message", note)])
        self.assertEqual((self.hub.tip(CLOCK, "main"), set(self.hub.repos), self.hub.repos[CLOCK]["private"]),
                         (main, repositories, True))
        self.nowhere_but_the_key_file(command.said, json.dumps(view))
        self.assertEqual(command.stop(), 0, command.said)

        # The same tools without the switch ask as they always did; with no option there is none of them.
        image = subprocess.run(["docker", "--host=unix:///var/run/docker.sock", "image", "inspect", "--format", "{{.Id}}",
                                tryout.IMAGE], capture_output=True, text=True, check=True).stdout.strip()
        options = {"seat_budget": "open", "web_fetch": True, "seat_search": tryout.SEARCH, "shell_image": image,
                   "shell_gateway": str(self.home / ".config" / "xenteck" / "gateway.json")}

        def outcomes(name, **options):
            (self.root / name).mkdir()
            _, engine = build_runtime(self.root / f"{name}.sqlite", Workspace(self.root / name), None, **options)
            scopes = {"files:read", *open_seat_scopes(engine)}
            return {tool: engine.broker.evaluate(ToolCall(tool, given), scopes)[0].outcome
                    for tool, given in look_ups.items() if tool in engine.broker.specs}
        look_ups = {"web.fetch": {"url": f"https://{SITE}/"}, "web.search": {"query": "hours"},
                    "shell.run": {"command": "ls"}, "shell.start": {"command": "ls"}}
        self.assertEqual(outcomes("on", tryout=True, **options), dict.fromkeys(look_ups, "allow"))
        self.assertEqual(outcomes("off", **options), dict.fromkeys(look_ups, "ask"))
        self.assertEqual(outcomes("bare", seat_budget="open"), {})
        print(MODE)


if __name__ == "__main__":
    unittest.main()
