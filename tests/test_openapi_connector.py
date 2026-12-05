"""Review binding and actual anonymous GET transport on a generated service."""
import asyncio
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from xenteck import openapi_connector as connector


def fixture(origin, route="/inventory/items", operation="listItems"):
    def arg(name, kind, **limits):
        return {"name": name, "in": "query", "required": name == "category",
                "schema": {"type": kind, **limits}}
    return {"openapi": "3.1.0", "info": {"title": "Generated inventory", "version": "1"},
            "servers": [{"url": origin}],
            "paths": {route: {"get": {
                "operationId": operation, "parameters": [
                    arg("category", "string", minLength=2, maxLength=16),
                    arg("limit", "integer", minimum=1, maximum=4),
                    arg("compact", "boolean")],
                "responses": {"200": {"description": "Synthetic items", "content": {"application/json": {}}}},
            }}}}


@contextmanager
def service():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlsplit

    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            endpoint = urlsplit(self.path)
            query = parse_qs(endpoint.query)
            calls.append((endpoint.path, query, {k.lower(): v for k, v in self.headers.items()}))
            if query.get("category") == ["redirect"]:
                self.send_response(302)
                self.send_header("Location", "/must-not-follow")
                self.end_headers()
                return
            body = json.dumps({"inventory": ["synthetic washer"], "query": query}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join(5)


class OpenAPIConnector(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "catalog.json"
        self.store = self.root / "private"
        self.origin = "http://127.0.0.1:49152"
        self.write(fixture(self.origin))

    def write(self, declaration):
        self.path.write_text(json.dumps(declaration), encoding="utf-8")

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "connectors", "--store", str(self.store),
                                 *map(str, args)], capture_output=True, text=True, timeout=15,
                                env=os.environ | {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                                                  "XENTECK_MCP_TOKEN": "synthetic-not-for-this-connector"})
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        return json.loads(result.stdout) if ok else result.stderr

    def enroll(self, origin):
        reviewed = self.cli("openapi-preview", origin, "listItems", self.path)
        saved = self.cli("enroll", "products", "openapi-read", origin, "listItems", self.path,
                         "--expect", reviewed["catalog_sha256"])
        return reviewed, saved

    @unittest.skipIf(importlib.util.find_spec("httpx") is None, "requires HTTP extra for GET validation")
    def test_offline_preview_enrollment_status_and_stale_input(self):
        checked, saved = self.enroll(self.origin)
        self.assertFalse(checked["contacted"])
        self.assertFalse(saved["contacted"])
        self.assertEqual(saved["route"], "/inventory/items")
        self.assertEqual(saved, self.cli("status", "products"))
        self.assertFalse((self.store / "products.json").stat().st_mode & 0o077)
        self.assertNotIn(str(self.path), (self.store / "products.json").read_text())
        self.assertIn("already exists", self.cli("enroll", "products", "openapi-read", self.origin, "listItems",
                          self.path, "--expect", checked["catalog_sha256"], ok=False))
        self.assertIn("use openapi-get", self.cli("check", "products", ok=False))
        with self.path.open("a") as file:
            file.write(" ")
        self.assertIn("catalog changed", self.cli("openapi-get", "products", self.path, '{"category":"tools"}', ok=False))

    def test_rejects_ambiguous_catalog_overrides_and_wrong_route(self):
        for route in ("//example/other", "/items/{id}", "/a/../b", "/a%2fb", "/a?x=y"):
            with self.subTest(route=route):
                self.write(fixture(self.origin, route))
                with self.assertRaises(ValueError):
                    connector.catalog(self.path, self.origin, "listItems")
        base = fixture(self.origin)
        operation = base["paths"]["/inventory/items"]["get"]
        variants = [
            base | {"servers": [{"url": "http://127.0.0.1:49153"}]},
            base | {"security": [{"key": []}]},
            base | {"components": {"schemas": {"x": {"$ref": "#/elsewhere"}}}},
            base | {"paths": {"/inventory/items": {"post": operation}}},
            base | {"paths": {"/items": {"get": operation}, "/other": {"get": operation}}},
            base | {"paths": {"/items": {"get": operation | {"servers": [{"url": self.origin}]}}}},
            base | {"paths": {"/items": {"get": operation | {"requestBody": {}}}}},
        ]
        for i, invalid in enumerate(variants):
            with self.subTest(variant=i):
                self.write(invalid)
                with self.assertRaises(ValueError):
                    connector.catalog(self.path, self.origin, "listItems")
        self.write(base)
        for address in ("http://localhost:5000", "http://192.0.2.1:5000", self.origin + "/else",
                        self.origin + "@example.com", "http://127.0.0.1:65536"):
            with self.assertRaises(ValueError):
                connector.catalog(self.path, address, "listItems")

    def test_rejects_links_size_duplicate_keys_and_bad_query_types(self):
        checked = connector.catalog(self.path, self.origin, "listItems")
        query = connector.arguments('{"category":"shop tools","limit":4,"compact":false}', checked)
        self.assertEqual(query, {"category": "shop tools", "limit": "4", "compact": "false"})
        for query in ("{}", '{"category":"ab","category":"cd"}', '{"category":5}', '{"category":"x"}',
                      '{"category":"a://b"}', '{"category":"a&limit=4"}', '{"category":"abc","limit":true}',
                      '{"category":"abc","limit":5}', '{"category":"abc","compact":1}',
                      '{"category":"abc","extra":"https://example.com"}', " " * 2049):
            with self.subTest(query=query[:36]), self.assertRaises(ValueError):
                connector.arguments(query, checked)
        alias = self.root / "alias.json"
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            connector.catalog(alias, self.origin, "listItems")
        self.path.write_text('{"openapi":"3.1.0","openapi":"3.1.0"}')
        with self.assertRaises(ValueError):
            connector.catalog(self.path, self.origin, "listItems")
        self.path.write_bytes(b" " * (connector.CATALOG_BYTES + 1))
        with self.assertRaises(ValueError):
            connector.catalog(self.path, self.origin, "listItems")

    @unittest.skipIf(importlib.util.find_spec("httpx") is None, "requires HTTP extra")
    def test_rejects_bad_json_redirect_compression_and_excess_response(self):
        import httpx
        reviewed = connector.catalog(self.path, self.origin, "listItems")
        query = connector.arguments('{"category":"tools"}', reviewed)
        for status, headers, payload in (
                (302, {"location": "/else"}, b""),
                (200, {"content-type": "text/html"}, b"{}"),
                (200, {"content-type": "application/json", "content-encoding": "br"}, b""),
                (200, {"content-type": "application/json"}, b" " * (connector.RESPONSE_BYTES + 1)),
                (200, {"content-type": "application/json"}, b'{"private":"do not echo","broken":}'),
                (200, {"content-type": "application/json"}, b'{"infinite":1e999}'),
                (200, {"content-type": "application/json"}, b'{"surrogate":"\\ud800"}')):
            with self.subTest(status=status, headers=headers, size=len(payload)):
                calls = []
                def reply(request):
                    calls.append(request.url.path)
                    return httpx.Response(status, headers=headers, content=payload)
                with self.assertRaises(connector.OpenAPIUnavailable) as refusal:
                    asyncio.run(connector.fetch(reviewed, query, _transport=httpx.MockTransport(reply)))
                self.assertEqual(calls, ["/inventory/items"])
                self.assertNotIn("do not echo", str(refusal.exception))

    @unittest.skipUnless(os.environ.get("XENTECK_OPENAPI_SOCKET_TEST") == "1", "requires real loopback fixture")
    def test_real_cli_makes_one_exact_anonymous_get_and_never_follows_redirect(self):
        origin, calls = self.enterContext(service())
        self.write(fixture(origin))
        self.enroll(origin)
        self.assertEqual(calls, [])
        answer = self.cli("openapi-get", "products", self.path, '{"category":"shop tools","limit":2,"compact":true}')
        self.assertTrue(answer["untrusted"])
        self.assertEqual(answer["data"]["inventory"], ["synthetic washer"])
        endpoint, query, headers = calls[0]
        self.assertEqual(endpoint, "/inventory/items")
        self.assertEqual(query, {"category": ["shop tools"], "limit": ["2"], "compact": ["true"]})
        self.assertEqual(headers["host"], origin.removeprefix("http://"))
        self.assertFalse(headers.keys() & {"authorization", "cookie", "proxy-authorization"})
        self.assertIn("did not return", self.cli("openapi-get", "products", self.path, '{"category":"redirect"}', ok=False))
        self.assertEqual([item[0] for item in calls], ["/inventory/items", "/inventory/items"])
        self.path.write_text(self.path.read_text() + "\n")
        self.assertIn("catalog changed", self.cli("openapi-get", "products", self.path, '{"category":"tools"}', ok=False))
        self.assertEqual(len(calls), 2)
        print("Real OpenAPI CLI sent the enrolled anonymous GET and refused redirect and stale catalog")
