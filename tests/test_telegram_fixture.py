"""Independent clients exercise a fixed one-use reminder over real local HTTP."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import sys
from threading import Thread
import unittest
from unittest.mock import patch

from scripts.telegram_fixture_service import FixtureService
from xenteck import telegram_fixture as fixture

try:
    import httpx
except ImportError:
    httpx = None

_INSTANCE = "tg_fixture_" + "0" * 32
_LOCAL = "http://127.0.0.1:32133"
_TEXT = "A XenTeck operation is waiting for review. Open your trusted XenTeck review surface separately."
_MARKER = "Real loopback Telegram fixture accepted one fixed reminder and refused replays without approval authority"


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever, daemon=True, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=2)


class TelegramFixture(unittest.TestCase):
    def cli(self, command, origin, instance, expect=None, **kwargs):
        args = [sys.executable, "-m", "xenteck.cli", "telegram-fixture", command, "--origin", origin,
                "--instance", instance]
        if expect is not None:
            args += ["--expect", expect]
        return subprocess.run(args, timeout=14, capture_output=True, text=True, **kwargs)

    def test_offline_review_is_closed_and_binds_origin_instance_and_notice(self):
        local = fixture.preview(_LOCAL, _INSTANCE)
        self.assertEqual(local["status"], "preview_offline")
        self.assertFalse(local["contacted"] or local["authorizes_review"] or local["live_delivery"])
        self.assertEqual(local["request"]["request"], {"chat_id": "xenteck-synthetic-inbox", "text": _TEXT})
        self.assertEqual(local["request"]["method"], "POST")
        self.assertEqual(local["request"]["route"], "/xenteck-fixture/telegram/sendMessage")
        pin = local["request_sha256"]
        for origin, instance in ((_LOCAL, "tg_fixture_" + "1" * 32), ("http://127.0.0.1:32134", _INSTANCE)):
            self.assertNotEqual(fixture.preview(origin, instance)["request_sha256"], pin)
        with patch.object(fixture, "FIXTURE_REVIEW_TEXT", "different fixed text"):
            self.assertNotEqual(fixture.preview(_LOCAL, _INSTANCE)["request_sha256"], pin)
        p = self.cli("preview", _LOCAL, _INSTANCE)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout), local)

    def test_off_origin_invalid_instance_and_stale_pin_refuse_before_transport(self):
        for origin in ("http://localhost:9000", "https://127.0.0.1:9000", "http://127.0.0.1:65536",
                       "http://127.0.0.1:9/path", "http://127.0.0.1:9?query", "http://[::1]:9000",
                       "http://user@127.0.0.1:9000", "https://api.telegram.org"):
            with self.subTest(origin=origin), self.assertRaisesRegex(ValueError, "literal loopback"):
                fixture.preview(origin, _INSTANCE)
        for instance in ("@somebody", "123456", "tg_fixture_" + "g" * 32):
            with self.assertRaisesRegex(ValueError, "synthetic instance"):
                fixture.preview(_LOCAL, instance)
        with patch.dict(sys.modules, {"httpx": None}):
            with self.assertRaisesRegex(ValueError, "review differs"):
                asyncio.run(fixture.deliver(_LOCAL, _INSTANCE, "a" * 64))
            with self.assertRaisesRegex(ValueError, "search extra"):
                asyncio.run(fixture.deliver(_LOCAL, _INSTANCE, fixture.preview(_LOCAL, _INSTANCE)["request_sha256"]))

    def test_acknowledgement_validation_has_no_live_or_authority_fields(self):
        item = {"message_id": 1, "chat": {"id": "xenteck-synthetic-inbox", "type": "synthetic"}, "text": _TEXT}
        result = {"ok": True, "result": item, "fixture_instance": _INSTANCE}
        projected = fixture._project(_INSTANCE, result, "pin")
        self.assertEqual(projected, {"status": "fixture_acknowledged", "simulated": True, "contacted": True,
                                     "authorizes_review": False, "live_delivery": False, "request_sha256": "pin"})
        for bad in ({"ok": False}, result | {"ok": 1}, result | {"private_trace": "do not reveal"},
                    result | {"fixture_instance": "different"},
                    result | {"result": item | {"message_id": True}},
                    result | {"result": item | {"text": "private raw content"}},
                    result | {"result": item | {"chat": {"id": "other", "type": "synthetic"}}}):
            with self.assertRaises(fixture.FixtureUnconfirmed) as cm:
                fixture._project(_INSTANCE, bad, "pin")
            self.assertIn("unconfirmed", str(cm.exception))
            self.assertNotIn("private", str(cm.exception))

    @unittest.skipUnless(httpx and os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires real local sockets")
    def test_real_cli_exact_message_is_accepted_once_and_native_replay_refused(self):
        with serving(FixtureService()) as server:
            args = (server.origin, server.instance)
            preview = self.cli("preview", *args)
            self.assertEqual((preview.returncode, preview.stderr), (0, ""))
            self.assertFalse(server.accepted)
            pin = json.loads(preview.stdout)["request_sha256"]
            stale = self.cli("send", *args, "0" * 64)
            self.assertEqual((stale.returncode, stale.stdout, server.accepted), (2, "", False))
            bad = httpx.post(server.origin + fixture.ROUTE, json={"chat_id": "changed", "text": _TEXT},
                             headers={fixture.FIXTURE_HEADER: server.instance}, trust_env=False, timeout=3)
            self.assertEqual((bad.status_code, server.accepted), (400, False))
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.cli("send", *args, pin), range(2)))
            self.assertEqual(sorted(p.returncode for p in results), [0, 3])
            good, bad = sorted(results, key=lambda p: p.returncode)
            self.assertTrue(server.accepted)
            body = json.loads(good.stdout)
            self.assertFalse(body["authorizes_review"] or body["live_delivery"])
            self.assertNotIn(_TEXT, good.stdout)
            self.assertNotIn(server.instance, good.stdout)
            self.assertEqual((body["status"], body["request_sha256"]), ("fixture_acknowledged", pin))
            self.assertEqual(bad.stdout, "")
            self.assertIn("no retry", bad.stderr)
        print(_MARKER, flush=True)

    @unittest.skipUnless(httpx and os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires real local sockets")
    def test_lost_ack_is_not_claimed_as_success_and_replay_has_no_new_effect(self):
        with serving(FixtureService(drop_reply=True)) as server:
            args = (server.origin, server.instance)
            pin = fixture.preview(*args)["request_sha256"]
            p = self.cli("send", *args, pin)
            self.assertEqual((p.returncode, p.stdout), (3, ""))
            self.assertTrue(server.accepted)
            self.assertIn("unconfirmed", p.stderr)
            p = self.cli("send", *args, pin)
            self.assertEqual((p.returncode, p.stdout), (3, ""))

    @unittest.skipUnless(httpx and os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires real local sockets")
    def test_anonymous_exact_post_ignores_proxy_and_refuses_redirect_without_followup(self):
        requests = []

        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                requests.append((self.path, dict(self.headers),
                                 json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(307)
                self.send_header("Location", "/refuse-followup")
                self.send_header("Set-Cookie", "untrusted=example")
                self.end_headers()

            def do_GET(self):
                requests.append((self.path, dict(self.headers), {}))
                self.send_error(400)

        with serving(ThreadingHTTPServer(("127.0.0.1", 0), Redirect)) as server:
            origin = f"http://127.0.0.1:{server.server_port}"
            pin = fixture.preview(origin, _INSTANCE)["request_sha256"]
            p = self.cli("send", origin, _INSTANCE, pin, env=os.environ | {
                "HTTP_PROXY": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                "TELEGRAM_BOT_TOKEN": "SYNTHETIC_PRIVATE_TEST_SENTINEL",
            })
            self.assertEqual((p.returncode, p.stdout), (3, ""))
            self.assertEqual(len(requests), 1)
            path, headers, payload = requests[0]
            self.assertEqual(path, "/xenteck-fixture/telegram/sendMessage")
            self.assertEqual(headers[fixture.FIXTURE_HEADER], _INSTANCE)
            self.assertEqual(payload, {"chat_id": "xenteck-synthetic-inbox", "text": _TEXT})
            self.assertFalse({"authorization", "proxy-authorization", "cookie", "referer"} & {k.lower() for k in headers})
            self.assertNotIn("SYNTHETIC_PRIVATE_TEST_SENTINEL", str(requests) + p.stderr)
