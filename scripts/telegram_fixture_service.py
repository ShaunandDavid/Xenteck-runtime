"""One-use, in-memory Telegram-style message sink. Binds only IPv4 loopback."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
from secrets import token_hex
from threading import Lock

from xenteck.openapi_connector import _read_json
from xenteck.telegram_fixture import FIXTURE_CHAT, FIXTURE_HEADER, ROUTE, envelope


class Handler(BaseHTTPRequestHandler):
    server_version = "XenTeckTelegramFixture"
    sys_version = ""

    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def _json(self, code, value):
        raw = json.dumps(value).encode("ascii")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        headers = self.headers
        lengths = headers.get_all("Content-Length", [])
        if (self.path != ROUTE or headers.get_all(FIXTURE_HEADER, []) != [self.server.instance]
                or headers.get_all("Content-Type", []) != ["application/json"]
                or len(lengths) != 1 or not re.fullmatch(r"[1-9][0-9]{0,3}", lengths[0]) or int(lengths[0]) > 1024
                or any(x in headers for x in ("Authorization", "Proxy-Authorization", "Cookie", "Referer",
                                              "Content-Encoding", "Transfer-Encoding"))):
            self._json(400, {"ok": False})
            return
        try:
            size = int(lengths[0])
            raw = self.rfile.read(size)
            if len(raw) != size or _read_json(raw) != envelope():
                raise ValueError
        except (OSError, ValueError, RecursionError):
            self._json(400, {"ok": False})
            return
        with self.server.lock:
            if self.server.accepted:
                first = False
            else:
                self.server.accepted = True
                first = True
        if not first:
            self._json(409, {"ok": False})
            return
        if self.server.drop_reply:
            self.close_connection = True
            return
        self._json(200, {"ok": True, "fixture_instance": self.server.instance,
                         "result": {"message_id": 1, "chat": {"id": FIXTURE_CHAT, "type": "synthetic"},
                                    "text": envelope()["text"]}})

    def _refuse(self):
        self._json(405, {"ok": False})

    do_GET = do_HEAD = do_PUT = do_PATCH = do_DELETE = _refuse


class FixtureService(ThreadingHTTPServer):
    def __init__(self, port=0, *, drop_reply=False):
        if type(port) is not int or (port != 0 and not 1024 <= port <= 65535):
            raise ValueError("choose a free loopback port or a port from 1024 to 65535")
        self.instance = "tg_fixture_" + token_hex(16)
        self.accepted = False
        self.drop_reply = drop_reply
        self.lock = Lock()
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--drop-reply", action="store_true", help="Record once but drop the acknowledgement")
    args = parser.parse_args()
    try:
        with FixtureService(args.port, drop_reply=args.drop_reply) as server:
            print(json.dumps({"simulated": True, "origin": server.origin, "instance_id": server.instance}), flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError):
        parser.exit(2, "Local Telegram fixture could not bind the selected loopback port.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
