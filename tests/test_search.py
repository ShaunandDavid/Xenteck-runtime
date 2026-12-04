"""Cited search with in-process transports and an actual loopback CLI fixture."""
import asyncio
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import sys
import threading
import unittest
from urllib.parse import parse_qs, urlsplit

from xenteck.search import FixtureSearch, SearxngSearch, SearchUnavailable, search

try:
    import httpx
except ImportError:
    httpx = None

SAMPLE = {"results": [
    {"url": "https://docs.python.org/3/library/unittest.html", "title": "<b>Python</b> tests",
     "content": "Use <b>unittest</b> &amp; fixtures."},
    {"url": "https://docs.python.org/3/library/unittest.html", "title": "Duplicate"},
    {"url": "javascript:alert(1)", "title": "Invalid source"},
    {"url": "http://127.0.0.1:80/rejected", "title": "Private link"},
    {"url": "https://user@docs.python.org/", "title": "Credential in result"},
    {"url": "https://git-scm.com/docs/git-diff", "title": "Git diff"},
]}


def cli(*args, env=None):
    return subprocess.run([sys.executable, "-m", "xenteck.search", *args],
                          env=env, capture_output=True, timeout=12)


class FixtureSearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_fixture_labels_and_query_rules(self):
        report = await search(FixtureSearch(), " Python tests ")
        self.assertEqual(report["provider"], "fixture")
        self.assertTrue(report["untrusted"])
        self.assertEqual(report["results"][0]["source"], "S1")
        self.assertEqual((await search(FixtureSearch(), "nonmatching"))["results"], [])
        for query, limit in [(" ", 1), ("a\nb", 1), ("x" * 257, 1), ("Python", 0), ("Python", True)]:
            with self.subTest(query=query, limit=limit), self.assertRaises(ValueError):
                await search(FixtureSearch(), query, limit=limit)
        self.assertEqual(cli("python").returncode, 2)

    async def test_config_may_only_designate_known_loopback_origin(self):
        for config in ("https://example.com:443", "http://localhost:8080", "http://127.0.0.1:65536",
                       "http://user@127.0.0.1:8080", "http://127.0.0.1:8080/search",
                       "http://127.0.0.1:8080/?redirect=1", "http://2130706433:8080", "http://[::ffff:127.0.0.1]:80"):
            with self.subTest(config=config), self.assertRaises(ValueError):
                SearxngSearch(config)


@unittest.skipUnless(httpx, "requires the optional search extra")
class SearxngAdapterTests(unittest.IsolatedAsyncioTestCase):
    def adapter(self, handler, *, seconds=3):
        return SearxngSearch("http://127.0.0.1:9733", timeout=seconds, _transport=httpx.MockTransport(handler))

    @staticmethod
    def response(status=200, *, data=None, raw=None, media="application/json", headers=None):
        block = raw if raw is not None else json.dumps(data).encode()
        return httpx.Response(status, headers={"content-type": media} | (headers or {}), stream=httpx.ByteStream(block))

    async def test_query_encoding_and_result_validity(self):
        def handler(req):
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.url.path, "/search")
            self.assertEqual(dict(req.url.params), {"q": "python & git", "format": "json"})
            self.assertNotIn("authorization", req.headers)
            return self.response(data=SAMPLE)
        result = await search(self.adapter(handler), "python & git", limit=2)
        self.assertEqual(result, {"provider": "searxng", "untrusted": True, "results": [
            {"source": "S1", "url": "https://docs.python.org/3/library/unittest.html",
             "title": "Python tests", "snippet": "Use unittest & fixtures."},
            {"source": "S2", "url": "https://git-scm.com/docs/git-diff", "title": "Git diff", "snippet": ""},
        ]})

    async def test_bad_responses_never_follow_redirect_or_fall_back(self):
        cases = [
            (self.response(302, headers={"location": "https://example.org/"}), "HTTP 302"),
            (self.response(403), "HTTP 403"),
            (self.response(media="text/html"), "did not return JSON"),
            (self.response(raw=b"{}"), "malformed"),
            (self.response(data={"results": {}}), "malformed"),
            (self.response(raw=b"x" * 262_145), "byte limit"),
            (self.response(headers={"content-encoding": "gzip"}), "content encoding"),
        ]
        for response, error in cases:
            requests = []
            def handler(req):
                requests.append(req)
                return response
            with self.subTest(error=error), self.assertRaisesRegex(SearchUnavailable, error):
                await search(self.adapter(handler), "fixture")
            self.assertEqual(len(requests), 1)

    async def test_deadline_and_empty_results(self):
        async def delayed(req):
            await asyncio.sleep(0.3)
            return self.response(data=SAMPLE)
        with self.assertRaisesRegex(SearchUnavailable, "timed out"):
            await search(self.adapter(delayed, seconds=0.05), "fixture")
        result = await search(self.adapter(lambda _: self.response(data={"results": []})), "fixture")
        self.assertEqual(result["results"], [])


@contextmanager
def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@unittest.skipUnless(httpx and os.environ.get("XENTECK_SEARCH_SOCKET_TEST") == "1",
                     "requires optional search extra and local socket fixture")
class RealLoopbackSearchTests(unittest.TestCase):
    def test_real_cli_sends_only_configured_search_and_ignores_proxy_environment(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlsplit(self.path)
                requests.append((parsed.path, parse_qs(parsed.query)))
                if parsed.path == "/search" and parsed.query.startswith("q=redirect&"):
                    self.send_response(302)
                    self.send_header("Location", "/other")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps(SAMPLE).encode())

            def log_message(self, *args):
                pass

        env = os.environ | {"ALL_PROXY": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}
        with serve(Handler) as address:
            result = cli("--searxng", address, "python & git", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([hit["source"] for hit in json.loads(result.stdout)["results"]], ["S1", "S2"])
            self.assertEqual(cli("--searxng", address, "redirect", env=env).returncode, 2)
        self.assertEqual(requests, [("/search", {"q": ["python & git"], "format": ["json"]}),
                                    ("/search", {"q": ["redirect"], "format": ["json"]})])
