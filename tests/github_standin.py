"""A stand-in for GitHub on loopback, for tests only: the REST calls and the Git-over-HTTPS service that
src/xenteck/seat_github.py uses, over TLS with a certificate made for the test. Nothing here reaches GitHub.

It behaves as GitHub's documentation (read 2026-12-25) says the real one does, as far as these tests need:
a private repository is invisible without its owner's token, only that token may push to its owner's
repositories, a pull request needs a pushed branch, a merge needs the head commit it names, and a job's log is
a redirect to another host that takes no token. The Git part is Git's own `git http-backend`.
"""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import threading
from urllib.parse import parse_qs, urlsplit

from test_hosted_seats import proc_hits

API, SITE, LOGS = "api.github.com", "github.com", "logs.stand-in.test"
GIT = ["git", "-c", "user.name=Stand-in", "-c", "user.email=standin@example.invalid", "-c", "init.defaultBranch=main"]


def certificate(folder):
    """One self-signed certificate for the three names the bench may call."""
    folder.mkdir(parents=True, exist_ok=True)
    key, cert = folder / "standin.key", folder / "standin.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "1", "-subj", f"/CN={SITE}", "-addext",
                    f"subjectAltName=DNS:{SITE},DNS:{API},DNS:{LOGS}"], check=True, capture_output=True)
    return key, cert


class GitHub:
    """The accounts, repositories, pull requests, issues and test runs of the stand-in."""

    def __init__(self, folder, login, token):
        self.folder, self.login, self.token = Path(folder), login, token
        self.repos, self.pulls, self.issues, self.runs, self.logs = {}, {}, {}, {}, {}
        self.requests, self.hits = [], []
        self.stall = None  # a path fragment: such a request is held until `release` is set
        self.arrived, self.release = threading.Event(), threading.Event()
        self.repos_moved = {}
        self.trouble = {}  # "METHOD path" -> (status, body) answered instead, as when GitHub itself is in trouble
        key, cert = certificate(self.folder / "certs")
        self.cafile = cert
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (Handler,), {"hub": self}))
        self.server.daemon_threads = True
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(cert, key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True, do_handshake_on_connect=False)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def bare(self, repository):
        return self.folder / "repos" / (repository + ".git")

    def add(self, repository, files=None, *, private=True):
        """A repository with one commit on main holding files."""
        bare = self.bare(repository)
        bare.parent.mkdir(parents=True, exist_ok=True)
        work = self.folder / "seed"
        subprocess.run([*GIT, "init", "--quiet", str(work)], check=True)
        for name, text in (files or {"README.md": "# " + repository.split("/")[1] + "\n"}).items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        for command in (["add", "--all"], ["commit", "--quiet", "-m", "first commit"]):
            subprocess.run([*GIT, "-C", str(work), *command], check=True)
        subprocess.run([*GIT, "clone", "--quiet", "--bare", str(work), str(bare)], check=True)
        subprocess.run(["git", "-C", str(bare), "config", "http.receivepack", "true"], check=True)
        subprocess.run(["rm", "-rf", str(work)], check=True)
        self.repos[repository] = {"private": private}

    def tip(self, repository, branch):
        done = subprocess.run(["git", "-C", str(self.bare(repository)), "rev-parse", "--verify", "--quiet",
                               f"refs/heads/{branch}"], capture_output=True, text=True)
        return done.stdout.strip() or None

    def show(self, repository, branch, path):
        return subprocess.run(["git", "-C", str(self.bare(repository)), "show", f"{branch}:{path}"],
                              capture_output=True, text=True, check=True).stdout

    def view(self, repository):
        private = self.repos[repository]["private"]
        return {"full_name": repository, "name": repository.split("/")[1], "owner": {"login": repository.split("/")[0]},
                "private": private, "visibility": "private" if private else "public", "default_branch": "main",
                "size": self.repos[repository].get("size", 4), "pushed_at": "2026-12-25T00:00:00Z",
                "description": self.repos[repository].get("description")}


class Handler(BaseHTTPRequestHandler):
    hub = None
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass

    def body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            data = b""
            while size := int(self.rfile.readline().split(b";")[0], 16):
                data += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
            return data
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def answer(self, status, body=b"", headers=()):
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (OSError, ssl.SSLError):
            self.close_connection = True

    def serve(self):
        hub, host = self.hub, self.headers.get("Host", "").split(":")[0]
        body, auth = self.body(), self.headers.get("Authorization", "")
        hub.requests.append((self.command, host, self.path, bool(auth)))
        hub.hits.extend(proc_hits(hub.token))  # while the bench waits for this answer
        if hub.stall and hub.stall in self.path:
            hub.arrived.set()
            hub.release.wait(30)
            self.close_connection = True
            return
        if host == LOGS:
            self.answer(400 if auth else 200, hub.logs.get(self.path, "no such log").encode())
        elif host == SITE:
            self.git(body, auth)
        elif host == API:
            if auth and auth != "Bearer " + hub.token:
                # The real one may echo what it was sent; the bench must never show that.
                self.answer(401, {"message": "Bad credentials: " + auth})
            elif self.command + " " + self.path in hub.trouble:
                self.answer(*hub.trouble[self.command + " " + self.path])
            else:
                self.answer(*self.api(json.loads(body) if body else {}, bool(auth)))
        else:
            self.answer(421)

    do_GET = do_POST = do_PUT = do_PATCH = serve

    def git(self, body, auth):
        hub = self.hub
        parts = urlsplit(self.path)
        found = re.fullmatch(r"/([^/]+/[^/]+)\.git(/info/refs|/git-upload-pack|/git-receive-pack)", parts.path)
        repository = found and found.group(1)
        write = "git-receive-pack" in self.path
        good = auth.startswith("Basic ") and base64.b64decode(auth[6:]).decode().partition(":")[2] == hub.token
        mine = repository and repository.split("/")[0] == hub.login
        if auth and not good:
            return self.answer(403)
        if repository not in hub.repos or ((write or hub.repos[repository]["private"]) and not (good and mine)):
            return self.answer(404 if auth else 401, headers=[("WWW-Authenticate", 'Basic realm="GitHub"')])
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_PROJECT_ROOT": str(hub.folder / "repos"),
               "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": parts.path, "QUERY_STRING": parts.query,
               "REQUEST_METHOD": self.command, "CONTENT_TYPE": self.headers.get("Content-Type", ""),
               "CONTENT_LENGTH": str(len(body)), "REMOTE_USER": hub.login, "REMOTE_ADDR": "127.0.0.1",
               "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", ""),
               "GIT_PROTOCOL": self.headers.get("Git-Protocol", "")}
        done = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True)
        head, _, data = done.stdout.partition(b"\r\n\r\n")
        headers = [line.split(": ", 1) for line in head.decode().split("\r\n") if line]
        status = next((int(value.split()[0]) for name, value in headers if name == "Status"), 200)
        self.answer(status, data, [pair for pair in headers if pair[0] != "Status"])

    def api(self, body, known):
        hub, parts = self.hub, urlsplit(self.path)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        route = (self.command, parts.path)
        if route == ("GET", "/user"):
            return (200, {"login": hub.login}) if known else (401, {"message": "Requires authentication"})
        if route == ("GET", "/user/repos"):
            return 200, [hub.view(name) for name in hub.repos if name.split("/")[0] == hub.login]
        if route == ("POST", "/user/repos"):
            name = hub.login + "/" + body["name"]
            if name in hub.repos:
                return 422, {"message": "Repository creation failed.",
                             "errors": [{"message": "name already exists on this account"}]}
            hub.add(name, private=body.get("private", False))
            hub.repos[name]["description"] = body.get("description")
            return 201, hub.view(name)
        found = re.fullmatch(r"/repos/([^/]+/[^/]+)(/.*)?", parts.path)
        name, rest = (found.group(1), found.group(2) or "") if found else (None, "")
        mine = name is not None and name.split("/")[0] == hub.login
        if name in hub.repos_moved:
            return 301, {"message": "Moved Permanently"}, [("Location", hub.repos_moved[name])]
        if name not in hub.repos or (hub.repos[name]["private"] and not (known and mine)):
            return 404, {"message": "Not Found"}
        if self.command != "GET" and not mine:
            return 403, {"message": "Resource not accessible by personal access token"}
        if (self.command, rest) == ("GET", ""):
            return 200, hub.view(name)
        if (self.command, rest) == ("PATCH", ""):
            hub.repos[name]["private"] = body["private"]
            return 200, hub.view(name)
        if (self.command, rest) == ("POST", "/pulls"):
            head = hub.tip(name, body["head"])
            if head is None or head == hub.tip(name, body["base"]):
                return 422, {"message": "Validation Failed", "errors": [
                    {"message": f"No commits between {body['base']} and {body['head']}"}]}
            pulls = hub.pulls.setdefault(name, [])
            if any(p["head"]["ref"] == body["head"] and p["state"] == "open" for p in pulls):
                return 422, {"message": "Validation Failed", "errors": [
                    {"message": f"A pull request already exists for {name.split('/')[0]}:{body['head']}."}]}
            pulls.append({"number": len(pulls) + 1, "state": "open", "title": body["title"], "body": body.get("body"),
                          "head": {"ref": body["head"], "sha": head}, "base": {"ref": body["base"]}, "merged": False})
            return 201, pulls[-1]
        found = re.fullmatch(r"/pulls/(\d+)(/merge)?", rest)
        if found:
            pull = next((p for p in hub.pulls.get(name, []) if p["number"] == int(found.group(1))), None)
            if pull is None:
                return 404, {"message": "Not Found"}
            if self.command == "GET":
                return 200, pull
            if body.get("sha") != hub.tip(name, pull["head"]["ref"]):
                return 409, {"message": "Head branch was modified. Review and try the merge again."}
            subprocess.run(["git", "-C", str(hub.bare(name)), "update-ref", "refs/heads/" + pull["base"]["ref"],
                            body["sha"]], check=True)
            pull |= {"state": "closed", "merged": True}
            return 200, {"merged": True, "sha": body["sha"], "message": "Pull Request successfully merged"}
        if rest == "/issues":
            return 200, hub.issues.get(name, [])
        found = re.fullmatch(r"/issues/(\d+)(/comments)?", rest)
        if found:
            issue = next((i for i in hub.issues.get(name, []) if i["number"] == int(found.group(1))), None)
            if issue is None:
                return 404, {"message": "Not Found"}
            return 200, issue.get("replies", []) if found.group(2) else issue
        found = re.fullmatch(r"/git/ref/heads/(.+)", rest)
        if found:
            tip = hub.tip(name, found.group(1))
            return (200, {"ref": "refs/heads/" + found.group(1), "object": {"sha": tip}}) if tip else (
                404, {"message": "Not Found"})
        if rest == "/actions/runs":
            return 200, {"workflow_runs": [run for run in hub.runs.get(name, []) if run["head_branch"] == query.get("branch")]}
        found = re.fullmatch(r"/actions/runs/(\d+)/jobs", rest)
        if found:
            run = next(run for run in hub.runs[name] if run["id"] == int(found.group(1)))
            return 200, {"total_count": len(run["jobs"]), "jobs": run["jobs"]}
        found = re.fullmatch(r"/actions/jobs/(\d+)/logs", rest)
        if found:
            return 302, b"", [("Location", f"https://{LOGS}/job/{found.group(1)}?sig=short-lived")]
        return 404, {"message": "Not Found"}
