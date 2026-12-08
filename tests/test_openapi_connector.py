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


def record_contract():
    return {"type": "object", "additionalProperties": False, "required": ["count", "name"],
            "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 24},
                "count": {"type": "integer", "minimum": 1, "maximum": 5},
                "active": {"type": "boolean"},
            }}


def typed_fixture(origin, schema):
    body = fixture(origin)
    body["paths"]["/inventory/items"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] = schema
    return body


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
            payload = {"inventory": ["synthetic washer"], "query": query}
            if query.get("category") == ["contract"]:
                payload = [{"name": "steel washer", "count": 2}, {"name": "ring", "count": 1, "active": True}]
            elif query.get("category") == ["mismatch"]:
                payload = [{"name": "steel washer", "count": 2}, {"name": "private-out-of-contract", "count": True}]
            body = json.dumps(payload).encode()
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

    def invocation(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "connectors", "--store", str(self.store),
                                 *map(str, args)], capture_output=True, text=True, timeout=15,
                                env=os.environ | {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                                                  "XENTECK_MCP_TOKEN": "synthetic-not-for-this-connector"})
    def cli(self, *args, ok=True):
        result = self.invocation(*args)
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
        self.assertIsNone(checked["response_contract"])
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
        self.assertIs(answer["response_validated"], False)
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

    def test_unsupported_response_schema_refused_during_preview_and_enrollment(self):
        closed = record_contract()
        invalid_schemas = [
            None, False, {}, {"$ref": "#/components/schemas/record"},
            closed | {"additionalProperties": True},
            closed | {"required": ["missing"]},
            closed | {"required": ["name", "name"]},
            closed | {"required": [[]]},
            closed | {"allOf": []},
            closed | {"properties": {"count": {"type": "integer", "minimum": True}}},
            closed | {"properties": {"date": {"type": "string", "format": "date"}}},
            closed | {"properties": {"nested": closed}},
            closed | {"properties": {"recipient": {"type": ["string", "null"]}}},
            {"type": "array", "items": closed}, {"type": "array", "items": closed, "maxItems": 65},
        ]
        for schema in invalid_schemas:
            with self.subTest(schema=schema):
                self.write(typed_fixture(self.origin, schema))
                with self.assertRaises(ValueError):
                    connector.catalog(self.path, self.origin, "listItems")
        preview = self.invocation("openapi-preview", self.origin, "listItems", self.path)
        self.assertEqual(preview.returncode, 2, preview.stderr)
        self.assertEqual(preview.stdout, "")
        from hashlib import sha256
        failed = self.invocation("enroll", "products", "openapi-read", self.origin, "listItems", self.path,
                                 "--expect", sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(failed.returncode, 2, failed.stderr)
        self.assertFalse(self.store.exists())

    @unittest.skipIf(importlib.util.find_spec("httpx") is None, "requires HTTP extra")
    def test_closed_record_accepts_exact_types_and_rejects_drift_without_echo(self):
        import httpx
        self.write(typed_fixture(self.origin, record_contract()))
        reviewed = connector.catalog(self.path, self.origin, "listItems")
        self.assertEqual(reviewed["response_contract"], record_contract())
        query = connector.arguments('{"category":"tools"}', reviewed)

        def result(payload):
            transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))
            return asyncio.run(connector.fetch(reviewed, query, _transport=transport))

        valid = {"count": 2, "name": "steel washer"}
        self.assertEqual(result(valid)["data"], valid)
        self.assertIs(result(valid | {"active": False})["response_validated"], True)
        for payload in ({"name": "private-not-echoed"}, valid | {"other": "private-not-echoed"},
                        valid | {"count": True}, valid | {"active": 1}, valid | {"count": 2.0},
                        valid | {"count": 6}, valid | {"name": "x"}, valid | {"name": "é" * 25}, [valid]):
            with self.subTest(payload=payload), self.assertRaises(connector.OpenAPIUnavailable) as error:
                result(payload)
            self.assertEqual(str(error.exception), "local response does not match the reviewed response contract")

    @unittest.skipUnless(os.environ.get("XENTECK_OPENAPI_SOCKET_TEST") == "1", "requires real loopback fixture")
    def test_real_cli_validates_array_and_never_emits_partial_mismatch(self):
        origin, calls = self.enterContext(service())
        schema = {"type": "array", "maxItems": 2, "items": record_contract()}
        self.write(typed_fixture(origin, schema))
        reviewed, _ = self.enroll(origin)
        self.assertEqual(reviewed["response_contract"], schema)
        self.assertEqual(calls, [])
        valid = self.cli("openapi-get", "products", self.path, '{"category":"contract"}')
        self.assertIs(valid["response_validated"], True)
        self.assertIs(valid["untrusted"], True)
        self.assertEqual([item["name"] for item in valid["data"]], ["steel washer", "ring"])
        failure = self.invocation("openapi-get", "products", self.path, '{"category":"mismatch"}')
        self.assertEqual(failure.returncode, 2, failure.stderr)
        self.assertEqual(failure.stdout, "")
        self.assertEqual(failure.stderr.strip(), "local response does not match the reviewed response contract")
        self.write(typed_fixture(origin, schema | {"maxItems": 1}))
        self.assertIn("catalog changed",
                      self.cli("openapi-get", "products", self.path, '{"category":"contract"}', ok=False))
        self.assertEqual(len(calls), 2)
        fresh = self.cli("openapi-preview", origin, "listItems", self.path)
        self.cli("enroll", "one-item", "openapi-read", origin, "listItems", self.path,
                 "--expect", fresh["catalog_sha256"])
        capped = self.invocation("openapi-get", "one-item", self.path, '{"category":"contract"}')
        self.assertEqual(capped.returncode, 2, capped.stderr)
        self.assertEqual(capped.stdout, "")
        self.assertIn("reviewed response contract", capped.stderr)
        self.assertEqual(len(calls), 3)
        for path, query, headers in calls:
            self.assertEqual(path, "/inventory/items")
            self.assertIn(query["category"], (["contract"], ["mismatch"]))
            self.assertFalse(headers.keys() & {"authorization", "cookie", "proxy-authorization"})
        print("Real OpenAPI CLI validated a pinned response contract and refused mismatches without output")
