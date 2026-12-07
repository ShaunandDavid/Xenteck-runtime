"""Synthetic Vercel wire observation, explicit pinning, and redaction."""
import http.server
import json
import os
import select
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from xenteck import vercel_fixture as fixture
from xenteck.openapi_connector import OpenAPIUnavailable

_TEAM = "team_fixture_alpha"
_PROJECT = "prj_fixture_store"
_DEPLOYMENT = "dpl_fixture_revone"
_PROFILE = {"kind": "vercel-fixture", "version": 1, "origin": "http://127.0.0.1:34567",
            "team": _TEAM, "project": _PROJECT, "deployment": _DEPLOYMENT}
_RESPONSE = {"teamId": _TEAM, "projectId": _PROJECT, "id": _DEPLOYMENT, "readyState": "READY", "target": None,
             "url": "never-share-this-deployment.invalid", "errorMessage": "synthetic hidden log and payload"}
_DIGEST = fixture.fingerprint(_PROFILE)
_CLI = [sys.executable, "-m", "xenteck.cli", "connectors"]


class VercelFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = self.root / "profiles"

    def cli(self, *args):
        return subprocess.run([*_CLI, "--store", str(self.store), *args], capture_output=True,
                              text=True, timeout=15, env=os.environ | {
                                  "VERCEL_TOKEN": "not-a-real-token-fixture",
                                  "HTTP_PROXY": "http://127.0.0.1:1",
                                  "HTTPS_PROXY": "http://127.0.0.1:1", "NO_PROXY": "",
                              })

    def enroll(self, origin=_PROFILE["origin"]):
        return self.cli("enroll", "demo", "vercel-fixture", origin, "--team", _TEAM,
                        "--project", _PROJECT, "--deployment", _DEPLOYMENT)

    def test_only_closed_loopback_schema_and_synthetic_scope(self):
        for options in (
            {"origin": "https://api.vercel.com"}, {"origin": "http://localhost:34567"},
            {"origin": "http://127.0.0.1:99999"}, {"origin": "http://127.0.0.1:34567/?x=1"},
            {"origin": "http://127.0.0.1:34567/v13"}, {"team": "team_realprovider"},
            {"project": "prj_fixture_store/extra"}, {"deployment": "dpl_fixture_revone?x=1"},
            {"version": True}, {"credential_env": "VERCEL_TOKEN"}, {"method": "POST"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                fixture.validate(_PROFILE | options)
        self.assertNotEqual(_DIGEST, fixture.fingerprint(_PROFILE | {"project":"prj_fixture_other"}))
        self.assertEqual(_DIGEST, fixture.fingerprint(dict(reversed(tuple(_PROFILE.items())))))

    def test_projection_correlates_scope_and_does_not_claim_reachability(self):
        view = fixture.project_response(_PROFILE, _RESPONSE, _DIGEST)
        self.assertEqual(view, {"provider":"vercel", "simulated":True, "contacted":True, "untrusted":True,
                               "profile_sha256":_DIGEST, "deployment_state":"ready", "target":"preview",
                               "reachability":"not_checked", "authorizes_mutation":False})
        failed = fixture.project_response(_PROFILE, _RESPONSE | {"readyState":"ERROR","target":"production"}, _DIGEST)
        self.assertEqual((failed["deployment_state"], failed["target"]), ("error", "production"))
        for changed in (
            _RESPONSE | {"id":"dpl_fixture_other"}, _RESPONSE | {"teamId":"team_fixture_elsewhere"},
            _RESPONSE | {"projectId":"prj_fixture_other"}, _RESPONSE | {"readyState":"raw status"},
            _RESPONSE | {"target":"https://other.invalid"}, {k:v for k,v in _RESPONSE.items() if k!="target"}, [],
        ):
            with self.subTest(changed=changed), self.assertRaises(OpenAPIUnavailable):
                fixture.project_response(_PROFILE, changed, _DIGEST)

    def test_independent_profile_inventory_status_and_transfer_stay_offline(self):
        enrolled = self.enroll()
        self.assertEqual((enrolled.returncode,enrolled.stderr),(0,""))
        view = json.loads(enrolled.stdout)
        self.assertEqual(view["profile_sha256"],_DIGEST)
        self.assertTrue(view["simulated"])
        self.assertFalse(view["contacted"])
        self.assertNotIn(_TEAM,enrolled.stdout)
        self.assertEqual(json.loads(self.cli("status","demo").stdout),view)
        self.assertEqual(json.loads(self.cli("list").stdout)["profiles"],
                         [{"name":"demo","kind":"vercel-fixture","state":"valid"}])
        self.assertEqual(self.cli("check","demo").returncode,2)
        self.assertEqual(self.cli("search","demo","test").returncode,2)
        self.assertEqual(self.cli("deployment-observe","demo","--expect","0"*64).returncode,2)
        self.assertEqual(self.enroll().returncode,2)
        bundle = self.root / "demo.xtconnector.json"
        exported = self.cli("export-profile","demo",str(bundle))
        self.assertEqual((exported.returncode,exported.stderr),(0,""))
        imported = self.cli("import-profile","copy",str(bundle),"--expect",json.loads(exported.stdout)["bundle_sha256"])
        self.assertEqual((imported.returncode,imported.stderr),(0,""))
        self.assertEqual(json.loads(self.cli("status","copy").stdout)["profile_sha256"],_DIGEST)

    @unittest.skipUnless(os.environ.get("XENTECK_VERCEL_SOCKET_TEST") == "1", "requires local fixture socket")
    def test_bundled_peer_reports_an_exact_redacted_production_error(self):
        import http.client
        child = subprocess.Popen([sys.executable,"-m","scripts.vercel_fixture_service","--port","0",
                                  "--state","ERROR","--target","production"],
                                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            readable, _, _ = select.select([child.stdout],[],[],6)
            self.assertTrue(readable,"fixture did not announce its local endpoint")
            endpoint = json.loads(child.stdout.readline())
            self.assertEqual((endpoint["team"],endpoint["project"],endpoint["deployment"]),
                             (_TEAM,_PROJECT,_DEPLOYMENT))
            enrolled = self.enroll(endpoint["origin"])
            self.assertEqual((enrolled.returncode,enrolled.stderr),(0,""))
            pin = json.loads(enrolled.stdout)["profile_sha256"]
            conn = http.client.HTTPConnection("127.0.0.1",int(endpoint["origin"].rsplit(":",1)[1]),timeout=3)
            try:
                conn.request("POST","/v13/deployments/"+_DEPLOYMENT+"?teamId="+_TEAM)
                self.assertEqual(conn.getresponse().status,405)
            finally:
                conn.close()
            report = self.cli("deployment-observe","demo","--expect",pin)
            self.assertEqual((report.returncode,report.stderr),(0,""))
            view = json.loads(report.stdout)
            self.assertEqual((view["deployment_state"],view["target"]),("error","production"))
            self.assertNotIn("synthetic private message",report.stdout)
            self.assertNotIn("synthetic-fixture.invalid",report.stdout)
        finally:
            child.terminate()
            child.communicate(timeout=8)

    @unittest.skipUnless(os.environ.get("XENTECK_VERCEL_SOCKET_TEST") == "1", "requires local fixture socket")
    def test_real_local_cli_gets_one_exact_deployment_and_refuses_redirect_drift_and_leaks(self):
        seen, forbidden = [], []
        state = {"mode":"good"}
        test = self

        class Peer(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                seen.append((self.command,self.path,self.headers.get("Authorization"),self.headers.get("Cookie"),
                             self.headers.get("Referer"),self.headers.get("Accept-Encoding")))
                mode = state["mode"]
                if mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", other_origin+"/never")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if mode=="wrong-media" else "application/json")
                self.send_header("Set-Cookie", "private=synthetic")
                self.end_headers()
                payload = _RESPONSE | ({"projectId":"prj_fixture_other"} if mode=="crossed" else {})
                raw = json.dumps(payload).encode()
                if mode == "duplicate":
                    raw = b'{"id":"wrong",'+raw[1:]
                if mode == "large":
                    raw = b' ' * 40_000 + raw
                self.wfile.write(raw)

        class Other(http.server.BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass

            def do_GET(self):
                forbidden.append(self.path)
                self.send_response(200)
                self.end_headers()

        def serve(handler):
            server = http.server.ThreadingHTTPServer(("127.0.0.1",0),handler)
            t = Thread(target=server.serve_forever,daemon=True)
            t.start()
            test.addCleanup(server.server_close)
            test.addCleanup(t.join,2)
            test.addCleanup(server.shutdown)
            return "http://127.0.0.1:" + str(server.server_port)

        other_origin, origin = serve(Other), serve(Peer)
        enrolled = self.enroll(origin)
        self.assertEqual((enrolled.returncode,enrolled.stderr),(0,""))
        pin = json.loads(enrolled.stdout)["profile_sha256"]
        self.assertEqual(seen,[])
        self.assertEqual(self.cli("deployment-observe","demo","--expect","0"*64).returncode,2)
        self.assertEqual(seen,[])
        def observe():
            return self.cli("deployment-observe","demo","--expect",pin)
        observed = observe()
        self.assertEqual((observed.returncode,observed.stderr),(0,""))
        report = json.loads(observed.stdout)
        self.assertEqual(report, {"name":"demo",**fixture.project_response(_PROFILE, _RESPONSE, pin)})
        for mode in ("crossed","redirect","wrong-media","duplicate","large"):
            state["mode"] = mode
            refused = observe()
            self.assertEqual((refused.returncode,refused.stdout),(2,""))
            for private in ("synthetic hidden", "never-share", _PROJECT, self.root.name, origin, _DEPLOYMENT):
                self.assertNotIn(private,observed.stdout+refused.stderr)
        path = "/v13/deployments/"+_DEPLOYMENT+"?teamId="+_TEAM
        self.assertEqual(seen,[("GET",path,None,None,None,"identity")]*6)
        self.assertEqual(forbidden,[])
        print("Real loopback Vercel fixture observed only exact scoped GETs and withheld deployment details")
