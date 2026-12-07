"""Exact GraphQL query, response correlation, refusal and true local transport."""
import http.client
import http.server
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from xenteck import railway_fixture as fixture
from xenteck.openapi_connector import OpenAPIUnavailable, RESPONSE_BYTES

_SCOPE = {"project": "prj_fixture_store", "service": "svc_fixture_checkout",
          "environment": "env_fixture_review", "deployment": "dpl_fixture_revone"}
_PROFILE = {"kind": "railway-fixture", "version": 1, "origin": "http://127.0.0.1:34568", **_SCOPE}
_ITEM = {"id": "dpl_fixture_revone", "projectId": "prj_fixture_store", "serviceId": "svc_fixture_checkout",
         "environmentId": "env_fixture_review", "status": "SUCCESS", "url": "PRIVATE_HOST.invalid"}
_REQUEST = {"operationName": "XenTeckFixtureDeployment", "variables": {"id": "dpl_fixture_revone"},
            "query": "query XenTeckFixtureDeployment($id: String!) { "
                     "deployment(id: $id) { id projectId serviceId environmentId status } }"}
_PIN = fixture.fingerprint(_PROFILE)
_ENABLED = os.environ.get("XENTECK_RAILWAY_SOCKET_TEST") == "1"


class RailwayFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = self.root / "profiles"

    def cli(self, *args):
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "connectors", "--store", str(self.store), *args],
                                capture_output=True, text=True, timeout=12, env=os.environ | {
                                    "RAILWAY_TOKEN": "not-a-real-Railway-token", "HTTP_PROXY": "http://127.0.0.1:1",
                                    "ALL_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                                })
        self.assertNotIn("PRIVATE_HOST", result.stdout + result.stderr)
        self.assertNotIn("PRIVATE_TRACE", result.stdout + result.stderr)
        self.assertNotIn("not-a-real-Railway-token", result.stdout + result.stderr)
        return result

    def enroll(self, origin=_PROFILE["origin"]):
        args = [y for k, v in _SCOPE.items() for y in ("--" + k, v)]
        result = self.cli("enroll", "rail", "railway-fixture", origin, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_profile_closes_real_origins_variables_operations_and_wire_shape(self):
        for change in ({"origin": "https://backboard.railway.com"}, {"origin": "http://localhost:3000"},
                       {"origin": "http://127.0.0.1:3000/graphql/v2"}, {"origin": "http://127.0.0.1:70000"},
                       {"project": "prj_actual"}, {"service": "svc_fixture_name/.."},
                       {"environment": "env_fixture_x"}, {"deployment": "dpl_fixture_sneak?other=1"},
                       {"version": True}, {"credential_env": "RAILWAY_TOKEN"}, {"query": "query other"},
                       {"variables": {"id": "other"}}, {"operationName": "other"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fixture.validate(_PROFILE | change)
        self.assertEqual(fixture.envelope(_PROFILE["deployment"]), _REQUEST)
        self.assertNotEqual(_PIN, fixture.fingerprint(_PROFILE | {"environment": "env_fixture_other"}))

    def test_projection_refuses_partial_errors_crossed_scope_and_unknown_state(self):
        base = {"data": {"deployment": _ITEM}}
        report = fixture.project_response(_PROFILE, base | {"errors": [], "extensions": {"trace": "PRIVATE_TRACE"}}, _PIN)
        self.assertEqual(report, {"provider": "railway", "simulated": True, "contacted": True, "untrusted": True,
                                  "profile_sha256": _PIN, "deployment_state": "success",
                                  "reachability": "not_checked", "authorizes_mutation": False})
        for bad in (base | {"errors": [{"message": "PRIVATE_TRACE"}]}, base | {"errors": None},
                    base | {"errors": ""}, {"data": None}, {"data": {"deployment": None}},
                    *({"data": {"deployment": _ITEM | {k: "other"}}}
                      for k in ("id", "environmentId", "serviceId", "projectId", "status"))):
            with self.subTest(bad=bad), self.assertRaises(OpenAPIUnavailable):
                fixture.project_response(_PROFILE, bad, _PIN)

    def test_inventory_status_transfer_and_wrong_actions_are_offline(self):
        report = self.enroll()
        self.assertEqual(report["profile_sha256"], _PIN)
        self.assertFalse(report["contacted"])
        self.assertEqual(report["method"], "POST")
        self.assertNotIn(_SCOPE["service"], json.dumps(report))
        self.assertEqual(json.loads(self.cli("status", "rail").stdout), report)
        self.assertEqual(json.loads(self.cli("list").stdout)["profiles"],
                         [{"name": "rail", "kind": "railway-fixture", "state": "valid"}])
        for args in (("deployment-observe", "rail", "--expect", "1"*64), ("check", "rail"),
                     ("openapi-get", "rail", "unselected.json"), ("search", "rail", "something")):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args).returncode, 2)
        package = self.root / "rail.xtconnector.json"
        exported = self.cli("export-profile", "rail", str(package))
        self.assertEqual(exported.returncode, 0, exported.stderr)
        pin = json.loads(exported.stdout)["bundle_sha256"]
        restore = self.cli("import-profile", "copy", str(package), "--expect", pin)
        self.assertEqual(restore.returncode, 0, restore.stderr)
        self.assertEqual(json.loads(self.cli("status", "copy").stdout)["profile_sha256"], _PIN)

    @unittest.skipUnless(_ENABLED, "requires local fixture sockets")
    def test_independent_peer_sees_exact_query_and_no_followup_or_credentials(self):
        captured, extra = [], []
        state = {"case": "success"}

        class Sibling(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                extra.append(self.path)
                self.send_error(500)

        class Peer(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                captured.append((self.path, dict(self.headers), json.loads(sent)))
                mode = state["case"]
                if mode == "redirect":
                    self.send_response(307)
                    self.send_header("Location", f"http://127.0.0.1:{sibling.server_port}/other")
                    self.end_headers()
                    return
                snapshot = _ITEM | ({"environmentId": "env_fixture_other"} if mode == "cross" else {})
                body = {"data": {"deployment": snapshot}, "extensions": {"traceId": "PRIVATE_TRACE"}}
                if mode == "partial":
                    body["errors"] = [{"message": "PRIVATE_TRACE"}]
                data = json.dumps(body).encode("ascii")
                if mode == "duplicate":
                    data = b'{"data":null,' + data[1:]
                elif mode == "oversize":
                    data = b" " * (RESPONSE_BYTES + 1)
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Type", "text/html" if mode == "media" else "application/json")
                if mode == "encoding":
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Set-Cookie", "wrong=1")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Sibling) as sibling, \
                http.server.ThreadingHTTPServer(("127.0.0.1", 0), Peer) as peer:
            threads = [Thread(target=s.serve_forever, daemon=True) for s in (sibling, peer)]
            for thread in threads:
                thread.start()
            try:
                pin = self.enroll(f"http://127.0.0.1:{peer.server_port}")["profile_sha256"]
                self.assertEqual(self.cli("deployment-observe", "rail", "--expect", _PIN).returncode, 2)
                self.assertEqual(captured, [])
                good = self.cli("deployment-observe", "rail", "--expect", pin)
                self.assertEqual(good.returncode, 0, good.stderr)
                self.assertEqual(json.loads(good.stdout)["deployment_state"], "success")
                for mode in ("partial", "cross", "duplicate", "redirect", "oversize", "media", "encoding"):
                    state["case"] = mode
                    bad = self.cli("deployment-observe", "rail", "--expect", pin)
                    self.assertEqual((bad.returncode, bad.stdout), (2, ""), (mode, bad.stderr))
                self.assertEqual(len(captured), 8)
                self.assertEqual(extra, [])
                for route, headers, payload in captured:
                    self.assertEqual(route, "/graphql/v2")
                    self.assertEqual(payload, _REQUEST)
                    self.assertEqual(headers.get("Accept-Encoding"), "identity")
                    self.assertTrue({"authorization", "cookie", "referer", "proxy-authorization"}
                                    .isdisjoint(k.lower() for k in headers))
            finally:
                sibling.shutdown()
                peer.shutdown()
                for thread in threads:
                    thread.join(4)
        print("Real loopback Railway fixture observed only the exact anonymous GraphQL query and rejected partial errors",
              flush=True)

    @unittest.skipUnless(_ENABLED, "requires local fixture socket")
    def test_bundled_peer_refuses_altered_queries_and_projected_partial_errors(self):
        def exercise(error):
            args = [sys.executable, "-m", "scripts.railway_fixture_service", "--port", "0", "--state", "CRASHED"]
            if error:
                args.append("--graphql-error")
            child = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                ready, _, _ = select.select([child.stdout], [], [], 6)
                self.assertTrue(ready)
                announced = json.loads(child.stdout.readline())
                port = int(announced["origin"].rsplit(":", 1)[1])
                for method, payload, expected in (("GET", None, 405),
                                                  ("POST", json.dumps(_REQUEST | {"query": "query unexpected { typename }"}), 400)):
                    peer = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
                    try:
                        peer.request(method, "/graphql/v2", body=payload, headers={"Content-Type": "application/json"})
                        self.assertEqual(peer.getresponse().status, expected)
                    finally:
                        peer.close()
                pin = self.enroll(announced["origin"])["profile_sha256"]
                observed = self.cli("deployment-observe", "rail", "--expect", pin)
                if error:
                    self.assertEqual((observed.returncode, observed.stdout), (2, ""))
                    self.assertIn("returned errors", observed.stderr)
                    self.assertNotIn("synthetic private trace", observed.stderr)
                else:
                    self.assertEqual(observed.returncode, 0, observed.stderr)
                    self.assertEqual(json.loads(observed.stdout)["deployment_state"], "crashed")
                    self.assertNotIn("synthetic hidden note", observed.stdout)
            finally:
                child.terminate()
                child.communicate(timeout=6)
                (self.store / "rail.json").unlink(missing_ok=True)
        exercise(False)
        exercise(True)
