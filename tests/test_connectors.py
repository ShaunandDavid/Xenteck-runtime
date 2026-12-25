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
from unittest.mock import patch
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


@unittest.skipUnless(hasattr(os, "O_PATH"), "requires Linux descriptor paths")
class ConnectorInventory(unittest.TestCase):
    def test_missing_store_stays_absent_and_empty_store_is_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "profiles"
            missing = cli(store, "list")
            self.assertEqual(missing.returncode, 0, missing.stderr)
            self.assertEqual(json.loads(missing.stdout), {
                "profiles": [], "store_exists": False, "complete": True, "contacted": False,
            })
            self.assertFalse(store.exists())
            store.mkdir(mode=0o700)
            empty = cli(store, "list")
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertEqual(json.loads(empty.stdout), {**json.loads(missing.stdout), "store_exists": True})
            alias = root / "alias"
            alias.symlink_to(store, target_is_directory=True)
            self.assertEqual(cli(alias, "list").returncode, 2)
            store.chmod(0o755)
            self.assertEqual(cli(store, "list").returncode, 2)

    def test_reopens_enrollments_and_retains_safe_neighbors_without_reading_credentials_or_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "profiles"
            cases = (
                ("search", "searxng", "http://127.0.0.1:43210"),
                ("brain", "mcp-reference", "http://127.0.0.1:43211/mcp", "--resource", "private-notes",
                 "--credential-env", "XENTECK_MCP_INVENTORY_TEST_TOKEN"),
                ("manuals", "fixture-search"),
            )
            for args in cases:
                enrolled = cli(store, "enroll", *args)
                self.assertEqual(enrolled.returncode, 0, enrolled.stderr)

            def put(name, data, mode=0o600):
                path = store / name
                path.touch(mode=mode)
                path.write_bytes(data)
                return path

            put("broken.json", b"{INVALID_PRIVATE_VALUE")
            put("too-big.json", b"x" * 8193)
            put("public.json", (store / "manuals.json").read_bytes(), mode=0o644)
            put("Other.json", b"ignored invalid name")
            outside = root / "external.json"
            outside.touch(mode=0o600)
            outside.write_bytes((store / "manuals.json").read_bytes())
            os.link(outside, store / "hard.json")
            (store / "link.json").symlink_to(outside)
            (store / "folder.json").mkdir(mode=0o700)
            os.mkfifo(store / "pipe.json", 0o600)
            # Same CLI entry point in a distinct process, with independent
            # observers for socket attempts and I/O opens of named entries.
            guard = """
import os, sys
from xenteck.cli import main
blocked = {"folder.json", "hard.json", "link.json",
           "pipe.json", "public.json", "too-big.json"}
def observe(event, args):
    if event.startswith("socket."):
        raise AssertionError("inventory attempted a socket operation")
    if event == "open" and isinstance(args[0], str) and args[0] in blocked and not args[2] & os.O_PATH:
        raise AssertionError("inventory opened an unsafe entry for I/O")
sys.addaudithook(observe)
raise SystemExit(main())
"""
            plain = cli(store, "list")
            guarded = subprocess.run([sys.executable, "-c", guard, "connectors", "--store", str(store), "list"],
                                     capture_output=True, timeout=8,
                                     env=env(XENTECK_MCP_INVENTORY_TEST_TOKEN=FIXTURE_TOKEN))
            self.assertEqual(guarded.returncode, 0, guarded.stderr)
            self.assertEqual(plain.stdout, guarded.stdout)
            observed = json.loads(guarded.stdout)
            wanted = {
                "brain": "mcp-reference", "manuals": "fixture-search", "search": "searxng",
                **{name: None for name in ("broken", "folder", "hard", "link", "pipe", "public", "too-big")},
            }
            self.assertEqual(observed, {
                "profiles": [
                    {"name": name, "kind": kind, "state": "valid"} if kind else {"name": name, "state": "invalid"}
                    for name, kind in sorted(wanted.items())
                ],
                "store_exists": True, "complete": True, "contacted": False,
            })
            for private in (str(store), "43210", "43211", "XENTECK_MCP_INVENTORY_TEST_TOKEN", FIXTURE_TOKEN,
                            "private-notes", "INVALID_PRIVATE_VALUE"):
                self.assertNotIn(private.encode(), guarded.stdout + guarded.stderr)

    def test_directory_changed_during_inventory_is_not_reported_as_complete(self):
        from xenteck import connectors
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "profiles"
            self.assertEqual(cli(store, "enroll", "manuals", "fixture-search").returncode, 0)
            initial = connectors._inventory_row

            def replace(directory, pinned_fds, name):
                store.rename(root / "old")
                store.mkdir(mode=0o700)
                return initial(directory, pinned_fds, name)

            with patch.object(connectors, "_inventory_row", side_effect=replace):
                report = connectors._inventory(store)
            self.assertFalse(report["complete"])
            self.assertEqual(report["reason"], "store_changed")
            self.assertEqual(report["profiles"], [])

    def test_entry_budget_counts_ignored_files_and_never_presents_partial_inventory(self):
        from xenteck.connectors import _INVENTORY_ENTRIES
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "profiles"
            self.assertEqual(cli(store, "enroll", "manuals", "fixture-search").returncode, 0)
            for i in range(_INVENTORY_ENTRIES - 1):
                (store / f"ignore-{i}.txt").touch()
            bounded = cli(store, "list")
            self.assertEqual(bounded.returncode, 0, bounded.stderr)
            self.assertEqual(len(json.loads(bounded.stdout)["profiles"]), 1)
            (store / "overflow.txt").touch()
            over = cli(store, "list")
            self.assertEqual(over.returncode, 2, over.stderr)
            self.assertEqual(json.loads(over.stdout), {
                "profiles": [], "store_exists": True, "complete": False, "contacted": False,
                "reason": "entry_limit", "entry_limit": _INVENTORY_ENTRIES,
            })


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
