"""Disposable anonymous GraphQL peer serving exactly one synthetic deployment."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re

from xenteck.openapi_connector import _read_json
from xenteck import railway_logs
from xenteck.railway_fixture import ROUTE, STATES, envelope

SCOPE = {"project": "prj_fixture_store", "service": "svc_fixture_checkout",
         "environment": "env_fixture_review", "deployment": "dpl_fixture_revone"}


def _log_page(incoming, status, error):
    if type(incoming) is not dict or type(incoming.get("variables")) is not dict:
        raise ValueError
    variables = incoming["variables"]
    after, limit = variables.get("after"), variables.get("limit")
    if incoming != railway_logs.request(SCOPE["deployment"], after, limit):
        raise ValueError
    codes = ("build_started", "artifact_ready", "health_waiting") + (
        ("process_exited", "restart_queued") if status in {"CRASHED", "FAILED"} else ("deployment_ready",))
    rows = [{"sequence": i, "level": railway_logs._CODES[code], "code": code,
             "message": "synthetic raw fixture diagnostic, deliberately omitted"}
            for i, code in enumerate(codes, 1) if i > after]
    doc = {"data": {"fixtureDeploymentLogs": {
        "id": SCOPE["deployment"], "projectId": SCOPE["project"], "serviceId": SCOPE["service"],
        "environmentId": SCOPE["environment"], "after": after, "hasMore": len(rows) > limit, "entries": rows[:limit],
    }}}
    if error:
        doc["errors"] = [{"message": "synthetic private log trace"}]
    return doc


class Handler(BaseHTTPRequestHandler):
    server_version = "XenTeckRailwayFixture"
    sys_version = ""

    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def do_POST(self):
        lengths = self.headers.get_all("Content-Length", [])
        if (self.path != ROUTE or len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,3}", lengths[0])
                or int(lengths[0]) > 2048 or self.headers.get("Content-Type") != "application/json"
                or any(key in self.headers for key in ("Authorization", "Proxy-Authorization", "Cookie", "Referer",
                                                       "Content-Encoding", "Transfer-Encoding"))):
            self.send_error(400, "Not the anonymous fixture query")
            return
        try:
            size = int(lengths[0])
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError
            incoming = _read_json(raw)
            if incoming == envelope(SCOPE["deployment"]):
                doc = self._deployment()
            else:
                doc = _log_page(incoming, self.server.fixture_state, self.server.fixture_error)
        except (OSError, ValueError, RecursionError):
            self.send_error(400, "Not the exact fixture query")
            return
        data = json.dumps(doc).encode("ascii")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _deployment(self):
        record = {"id": SCOPE["deployment"], "projectId": SCOPE["project"], "serviceId": SCOPE["service"],
                  "environmentId": SCOPE["environment"], "status": self.server.fixture_state,
                  "url": "synthetic-railway-fixture.invalid", "meta": {"private": "synthetic hidden note"}}
        doc = {"data": {"deployment": record}}
        if self.server.fixture_error:
            doc["errors"] = [{"message": "synthetic private trace"}]
        return doc

    def _refuse(self):
        self.send_error(405, "Only the exact read-only query is accepted")

    do_GET = do_PUT = do_PATCH = do_DELETE = _refuse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8881)
    parser.add_argument("--state", choices=sorted(STATES), default="SUCCESS")
    parser.add_argument("--graphql-error", action="store_true", help="Return a partial GraphQL error as a refusal fixture")
    args = parser.parse_args()
    if args.port != 0 and not 1024 <= args.port <= 65535:
        parser.error("choose zero for a free port or a loopback port from 1024 to 65535")
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.fixture_state = args.state
            server.fixture_error = args.graphql_error
            print(json.dumps({"simulated": True, "origin": f"http://127.0.0.1:{server.server_port}", **SCOPE}),
                  flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 130
    except OSError:
        parser.exit(2, "Local fixture could not bind the selected loopback port.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
