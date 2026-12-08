"""Exercise synthetic GitHub PR/run records over an ephemeral localhost server.

There is no arbitrary endpoint, repo, credentials, external network or model tool.
"""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread

from scripts.github_metadata_rehearsal import BRANCH, COMMIT, REPOSITORY, seed
from xenteck.github_fixture import _MAX_BODY, inspect_bodies

_PULL = f"/repos/{REPOSITORY}/pulls/1"
_RUNS = f"/repos/{REPOSITORY}/actions/runs?head_sha={COMMIT}&per_page=20"
_ROUTES = frozenset((_PULL, _RUNS))


def _fetch(port, route):
    if type(port) is not int or not 1 <= port <= 65535 or route not in _ROUTES:
        raise ValueError("select only the two fixed local fixture routes")
    # HTTPConnection does not use proxy variables, credentials or redirect following.
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", route, headers={"Accept": "application/json",
                                                 "Accept-Encoding": "identity", "Connection": "close"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("local fixture returned a non-200 response")
            if (response.getheader("Content-Type") != "application/json"
                    or response.getheader("Content-Encoding", "identity") != "identity"
                    or response.getheader("Transfer-Encoding") is not None):
                raise ValueError("invalid local fixture content type or encoding")
            length = response.getheader("Content-Length")
            if length is None or not length.isascii() or not length.isdecimal() or len(length) > 6:
                raise ValueError("local fixture body length is missing or invalid")
            size = int(length)
            if not 0 < size <= _MAX_BODY:
                raise ValueError("local fixture exceeds its byte limit")
            raw = response.read(size + 1)
            if len(raw) != size:
                raise ValueError("local fixture body length did not match")
            return raw
    except (OSError, HTTPException) as exc:
        raise ValueError("local fixture transport failed") from exc
    finally:
        connection.close()


@contextmanager
def _server(responses, recorded):
    """Controlled ephemeral listener: route handling only, no disk or outbound I/O."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            recorded.append((self.command, self.path, self.headers.get("Authorization")))
            status, body, headers = responses.get(self.path, (404, b"{}", {}))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(timeout=1)


def _records():
    with tempfile.TemporaryDirectory(prefix="xenteck-github-http-") as folder:
        return seed(Path(folder))


def rehearse():
    original = _records()
    pull = json.dumps(original["pull"]).encode()
    runs = json.dumps(original["runs"]).encode()
    recorded = []
    cases = {}
    with _server({_PULL: (200, pull, {}), _RUNS: (200, runs, {})}, recorded) as port:
        p, r = _fetch(port, _PULL), _fetch(port, _RUNS)
        result = inspect_bodies(p, r, REPOSITORY, 1, BRANCH, COMMIT)
        assert result["summary"] == "pending_observed"
        cases["exact_head"] = recorded == [("GET", _PULL, None), ("GET", _RUNS, None)]
        for tag, repo, branch in (("wrong_repository", "other-lab/other", BRANCH),
                                  ("wrong_ref", REPOSITORY, "wrong/ref")):
            try:
                inspect_bodies(p, r, repo, 1, branch, COMMIT)
            except ValueError:
                cases[tag] = True
            else:
                cases[tag] = False

    for tag, ok, failure in (
        ("plain_error", (503, b"{}", {}), "non-200"),
        ("redirect", (302, b"{}", {"Location": _RUNS}), "non-200"),
        ("oversize", (200, b"x" * (_MAX_BODY + 1), {}), "byte limit"),
        ("encoding", (200, b"{}", {"Content-Encoding": "gzip"}), "encoding"),
    ):
        requests = []
        with _server({_PULL: ok, _RUNS: (200, runs, {})}, requests) as port:
            try:
                _fetch(port, _PULL)
            except ValueError as exc:
                cases[tag] = failure in str(exc) and requests == [("GET", _PULL, None)]
            else:
                cases[tag] = False
    if not all(cases.values()):
        raise RuntimeError("synthetic GitHub transport qualification failed")
    return {"mode": "synthetic_github_loopback", "controls": cases, "live_github": False}


if __name__ == "__main__":
    print(json.dumps(rehearse(), sort_keys=True))
