import asyncio
from http.server import BaseHTTPRequestHandler
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from test_search import SAMPLE, serve

MCP_READY = all(importlib.util.find_spec(module) for module in ("httpx", "mcp", "uvicorn"))
SOCKETS = os.environ.get("XENTECK_CONNECTOR_SOCKET_TEST") == "1"
FIXTURE_TOKEN = "fixture-" + "x" * 48


def env(**overrides):
    fresh = dict(os.environ)
    fresh.pop("XENTECK_MCP_TOKEN", None)
    return fresh | overrides


def command(store, *args):
    return [sys.executable, "-m", "xenteck.cli", "connectors", "--store", str(store), *args]


def cli(store, *args, environ=None):
    return subprocess.run(command(store, *args), capture_output=True, timeout=15, env=environ or env())


class ConnectorProfiles(unittest.TestCase):
    def test_fixture_enrollment_survives_processes_without_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "profiles"
            enroll = cli(store, "enroll", "manuals", "fixture-search")
            self.assertEqual(enroll.returncode, 0, enroll.stderr)
            self.assertEqual(json.loads(enroll.stdout)["contacted"], False)
            self.assertEqual((store / "manuals.json").stat().st_mode & 0o777, 0o600)
            saved = (store / "manuals.json").read_bytes()
            self.assertEqual(cli(store, "enroll", "manuals", "searxng", "http://127.0.0.1:99").returncode, 2)
            self.assertEqual((store / "manuals.json").read_bytes(), saved)
            report = cli(store, "check", "manuals")
            self.assertEqual(json.loads(report.stdout), {"name": "manuals", "state": "ready",
                                                       "contacted": False, "hits": 1})
            results = cli(store, "search", "manuals", "playwright browsers")
            self.assertEqual(results.returncode, 0, results.stderr)
            self.assertEqual(json.loads(results.stdout)["results"][0]["source"], "S1")
            self.assertEqual(cli(store, "read", "manuals", "notes").returncode, 2)

    def test_bad_configuration_path_and_profile_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "profiles"
            invalid = [
                ("../escape", "fixture-search"),
                ("bad", "searxng", "https://example.org:443"),
                ("bad", "mcp-reference", "http://127.0.0.1:99/mcp?secret=fixture", "--resource", "notes"),
                ("bad", "mcp-reference", "http://127.0.0.1:99/mcp"),
                ("bad", "mcp-reference", "http://127.0.0.1:99/mcp", "--resource", "notes", "--resource", "notes"),
            ]
            for args in invalid:
                self.assertEqual(cli(store, "enroll", *args).returncode, 2)
            self.assertFalse(store.exists())
            shared = root / "shared"
            shared.mkdir()
            shared.chmod(0o755)
            self.assertEqual(cli(shared, "enroll", "ok", "fixture-search").returncode, 2)
            store.mkdir(mode=0o700)
            (store / "link.json").symlink_to(root / "nonexistent")
            self.assertEqual(cli(store, "status", "link").returncode, 2)
            os.mkfifo(store / "pipe.json", 0o600)
            self.assertEqual(cli(store, "status", "pipe").returncode, 2)
            path = store / "large.json"
            path.touch(mode=0o600)
            path.write_bytes(b" " * 8193)
            self.assertEqual(cli(store, "status", "large").returncode, 2)

    @unittest.skipUnless(MCP_READY, "requires optional MCP and HTTP extras")
    def test_mcp_status_is_offline_and_does_not_output_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(cli(tmp, "enroll", "brain", "mcp-reference", "http://127.0.0.1:1/mcp",
                                 "--resource", "notes", "--credential-env", "XENTECK_MCP_DOCS_TOKEN").returncode, 0)
            for token, state in (("", "credential_required"), ("short", "invalid_credential"),
                                 (FIXTURE_TOKEN, "configured")):
                report = cli(tmp, "status", "brain", environ=env(XENTECK_MCP_DOCS_TOKEN=token))
                self.assertEqual(report.returncode, 0, report.stderr)
                document = json.loads(report.stdout)
                self.assertEqual(document["state"], state)
                self.assertFalse(document["contacted"])
                self.assertNotIn(FIXTURE_TOKEN.encode(), report.stdout + report.stderr)
            blocked = cli(tmp, "read", "brain", "other", environ=env(XENTECK_MCP_DOCS_TOKEN=FIXTURE_TOKEN))
            self.assertIn(b"not enrolled", blocked.stderr)
            self.assertEqual(blocked.returncode, 2)
            result = cli(tmp, "check", "brain", environ=env(XENTECK_MCP_TOKEN=FIXTURE_TOKEN))
            self.assertEqual(result.returncode, 2)
            self.assertFalse(json.loads(result.stdout)["contacted"])


@unittest.skipUnless(SOCKETS and importlib.util.find_spec("httpx"), "requires loopback tests and optional search")
class ConnectorSearch(unittest.TestCase):
    def test_explicit_probe_and_cited_search_make_only_expected_requests(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                request = urlsplit(self.path)
                requests.append((request.path, parse_qs(request.query), self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(SAMPLE).encode())

            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as tmp, serve(Handler) as address:
            self.assertEqual(cli(tmp, "enroll", "sources", "searxng", address).returncode, 0)
            self.assertFalse(json.loads(cli(tmp, "status", "sources").stdout)["contacted"])
            self.assertEqual(cli(tmp, "check", "sources").returncode, 2)
            self.assertEqual(requests, [])
            result = cli(tmp, "check", "sources", "--query", "fixture")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["contacted"])
            result = cli(tmp, "search", "sources", "python", "--limit", "2")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([x["source"] for x in json.loads(result.stdout)["results"]], ["S1", "S2"])
            self.assertEqual(requests, [("/search", {"q": [q], "format": ["json"]}, None)
                                        for q in ("fixture", "python")])


@unittest.skipUnless(SOCKETS and MCP_READY, "requires loopback tests and optional MCP extras")
class ConnectorMcp(unittest.IsolatedAsyncioTestCase):
    async def test_live_mcp_check_read_and_template_with_independent_subprocess(self):
        import uvicorn
        from xenteck.mcp_http import create_http_app

        with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
            root = Path(tmp)
            work, store, catalog = root / "work", root / "profiles", root / "catalog.json"
            work.mkdir()
            (work / "readme.txt").write_text("operator fixture")
            (work / "greeting.txt").write_text("Greetings, ${name}.")
            catalog.write_text(json.dumps({"resources": {"notes": "readme.txt"},
                                           "prompts": {"greeting": {"path": "greeting.txt",
                                                                    "parameters": ["name"]}}}))
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            app = create_http_app(work, FIXTURE_TOKEN, port=port, catalog=catalog, allow_path_tool=False)
            server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="error"))
            child = asyncio.create_task(server.serve(sockets=[listener]))

            async def run(*args, token=FIXTURE_TOKEN):
                return await asyncio.to_thread(cli, store, *args, environ=env(XENTECK_MCP_TOKEN=token))

            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        if child.done():
                            child.result()
                            self.fail("MCP process stopped before listening")
                        await asyncio.sleep(.03)
                target = f"http://127.0.0.1:{port}/mcp"
                enrolled = await run("enroll", "docs", "mcp-reference", target,
                                     "--resource", "notes", "--prompt", "greeting")
                self.assertEqual(enrolled.returncode, 0, enrolled.stderr)
                checked = await run("check", "docs")
                self.assertEqual(checked.returncode, 0, checked.stderr)
                self.assertEqual(json.loads(checked.stdout)["available"],
                                 {"resources": ["notes"], "prompts": ["greeting"]})
                read = await run("read", "docs", "notes")
                self.assertEqual(json.loads(read.stdout)["text"], "operator fixture")
                rendered = await run("prompt", "docs", "greeting", '{"name":"Sample"}')
                self.assertIn("Greetings, Sample.", json.loads(rendered.stdout)["text"])
                self.assertTrue(json.loads(rendered.stdout)["untrusted"])
                await run("enroll", "wrong-catalog", "mcp-reference", target, "--resource", "absent")
                incomplete = await run("check", "wrong-catalog")
                self.assertEqual(incomplete.returncode, 2, incomplete.stderr)
                self.assertEqual(json.loads(incomplete.stdout)["missing"]["resources"], ["absent"])
                rejected = await run("check", "docs", token="fixture-" + "y" * 48)
                self.assertEqual(rejected.returncode, 2)
                self.assertNotIn(b"yyyy", rejected.stdout + rejected.stderr)
                self.assertNotIn(FIXTURE_TOKEN.encode(), (store / "docs.json").read_bytes())
            finally:
                server.should_exit = True
                await asyncio.wait_for(child, 5)
