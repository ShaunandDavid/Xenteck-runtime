"""Disposable, credential-free local peer for the Vercel inspection adapter."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

TEAM = "team_fixture_alpha"
PROJECT = "prj_fixture_store"
DEPLOYMENT = "dpl_fixture_revone"
ROUTE = f"/v13/deployments/{DEPLOYMENT}?teamId={TEAM}"


class Handler(BaseHTTPRequestHandler):
    server_version = "XenTeckFixture"
    sys_version = ""

    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.path != ROUTE or any(key in self.headers for key in ("Authorization", "Cookie", "Referer")):
            self.send_error(404, "No matching anonymous fixture deployment")
            return
        snapshot = {"teamId": TEAM, "projectId": PROJECT, "id": DEPLOYMENT,
                    "readyState": self.server.fixture_state, "target": self.server.fixture_target,
                    "url": "synthetic-fixture.invalid", "errorMessage": "synthetic private message"}
        data = json.dumps(snapshot).encode("ascii")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _refuse_write(self):
        self.send_error(405, "Read-only fixture")

    do_POST = do_PATCH = do_DELETE = do_PUT = _refuse_write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8879, metavar="PORT")
    parser.add_argument("--state", choices=("INITIALIZING","QUEUED","BUILDING","READY","ERROR","CANCELED"),
                        default="READY")
    parser.add_argument("--target", choices=("preview","production"), default="preview")
    args = parser.parse_args()
    if args.port != 0 and not 1024 <= args.port <= 65535:
        parser.error("choose zero for a free port or a local port from 1024 to 65535")
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.fixture_state = args.state
            server.fixture_target = "production" if args.target == "production" else None
            print(json.dumps({"simulated": True, "origin": f"http://127.0.0.1:{server.server_port}",
                              "team": TEAM, "project": PROJECT, "deployment": DEPLOYMENT}), flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 130
    except OSError:
        parser.exit(2, "Local fixture could not bind the selected loopback port.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
