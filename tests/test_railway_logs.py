"""Exact Railway fixture log pages: no live service or raw diagnostic output."""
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

from xenteck import railway_logs as logs
from xenteck.openapi_connector import OpenAPIUnavailable

_SCOPE = {"project":"prj_fixture_store","service":"svc_fixture_checkout",
          "environment":"env_fixture_review","deployment":"dpl_fixture_revone"}
_PROFILE = {"kind":"railway-fixture","version":1,"origin":"http://127.0.0.1:34567",**_SCOPE}
_ENTRY = {"sequence":1,"level":"info","code":"build_started","message":"PRIVATE_MESSAGE"}
_PAGE = {"id":_SCOPE["deployment"],"projectId":_SCOPE["project"],"serviceId":_SCOPE["service"],
         "environmentId":_SCOPE["environment"],"after":0,"hasMore":False,"entries":[_ENTRY]}
_ENABLED = os.environ.get("XENTECK_RAILWAY_SOCKET_TEST") == "1"


def wire(page):
    return {"data":{"fixtureDeploymentLogs":page}}


class RailwayLogs(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = self.root / "profiles"

    def call(self, *args):
        r = subprocess.run([sys.executable,"-m","xenteck.cli","connectors","--store",str(self.store),*args],
                           capture_output=True,text=True,timeout=12,check=False,
                           env=os.environ | {"RAILWAY_TOKEN":"PRIVATE_TOKEN","HTTP_PROXY":"http://127.0.0.1:1",
                                             "ALL_PROXY":"http://127.0.0.1:1","NO_PROXY":""})
        for marker in ("PRIVATE_", "synthetic raw fixture diagnostic", "synthetic private log trace"):
            self.assertNotIn(marker,r.stdout+r.stderr)
        return r

    def json_ok(self, *args):
        r=self.call(*args)
        self.assertEqual(r.returncode,0,r.stderr)
        return json.loads(r.stdout)

    def enroll(self, origin):
        return self.json_ok("enroll","local","railway-fixture",origin,
                            *(arg for key,value in _SCOPE.items() for arg in ("--"+key,value)))

    def test_fingerprint_binds_scope_and_each_requested_page(self):
        base = logs.preview(_PROFILE,0,3)
        self.assertFalse(base["contacted"])
        self.assertFalse(base["authorizes_mutation"])
        self.assertNotIn(_SCOPE["project"],str(base))
        changed = [logs.preview(_PROFILE,1,3), logs.preview(_PROFILE,0,2),
                   logs.preview(_PROFILE | {"environment":"env_fixture_other"},0,3)]
        self.assertEqual(len({row["request_sha256"] for row in [base,*changed]}),4)
        for after,limit in ((True,3), (0,True),(-1,1),(10001,1),(0,0),(0,9)):
            with self.assertRaises(ValueError):
                logs.preview(_PROFILE,after,limit)
        self.enroll(_PROFILE["origin"])
        output=self.json_ok("railway-log-preview","local","--after","0","--limit","3")
        self.assertEqual(output,{"name":"local",**base})
        self.assertEqual(self.call("railway-logs","local","--after","1","--limit","3",
                                   "--expect",base["request_sha256"]).returncode,2)

    def test_strict_page_projection_refuses_crossed_scope_and_bad_cursor_or_shape(self):
        reviewed=logs.preview(_PROFILE,0,1)
        good=logs.project(_PROFILE,wire(_PAGE | {"hasMore":True}),reviewed)
        self.assertEqual(good["events"],[{"sequence":1,"level":"info","code":"build_started"}])
        self.assertEqual(good["next_after"],1)
        for change in ({"id":"dpl_fixture_wrong"},{"projectId":"prj_fixture_wrong"},
                       {"serviceId":"svc_fixture_wrong"},{"environmentId":"env_fixture_wrong"},
                       {"after":1},{"after":True},{"hasMore":1},{"hasMore":True,"entries":[]},
                       {"entries":[_ENTRY,_ENTRY]},{"entries":[_ENTRY | {"sequence":2}]},
                       {"entries":[_ENTRY | {"level":"error"}]},{"entries":[_ENTRY | {"code":"other"}]},
                       {"entries":[_ENTRY | {"message":"x"*257}]},{"deploymentUrl":"PRIVATE_URL"}):
            with self.subTest(change=change),self.assertRaises(OpenAPIUnavailable):
                logs.project(_PROFILE,wire(_PAGE | change),reviewed)
        with self.assertRaises(OpenAPIUnavailable):
            logs.project(_PROFILE,wire(_PAGE) | {"errors":[{"message":"PRIVATE_TRACE"}]},reviewed)

    @unittest.skipUnless(_ENABLED,"requires real loopback fixture")
    def test_real_exact_reads_have_no_proxy_credentials_redirect_or_automatic_next_page(self):
        seen, followed = [], []
        mode = ["good"]

        class Foreign(http.server.BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_POST(self):
                followed.append(self.path)
                self.send_error(500)

        class Peer(http.server.BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["content-length"])))
                seen.append((self.path,dict(self.headers),body))
                if mode[0]=="redirect":
                    self.send_response(307)
                    self.send_header("Location",f"http://127.0.0.1:{foreign.server_port}/other")
                    self.end_headers()
                    return
                after=body["variables"]["after"]
                reply=wire(_PAGE | {"after":after,"hasMore":not after,"entries":[_ENTRY | {
                    "sequence":after+1,"message":"PRIVATE_LOG_TEXT"}]})
                if mode[0]=="partial":
                    reply["errors"]=[{"message":"PRIVATE_TRACE"}]
                if mode[0]=="cross":
                    reply["data"]["fixtureDeploymentLogs"]["serviceId"]="svc_fixture_wrong"
                raw=json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(raw)))
                self.send_header("Set-Cookie","x=synthetic")
                self.end_headers()
                self.wfile.write(raw)

        with http.server.ThreadingHTTPServer(("127.0.0.1",0),Peer) as peer, \
                http.server.ThreadingHTTPServer(("127.0.0.1",0),Foreign) as foreign:
            threads=[Thread(target=s.serve_forever,daemon=True) for s in (peer,foreign)]
            for thread in threads:
                thread.start()
            try:
                self.enroll(f"http://127.0.0.1:{peer.server_port}")
                args=lambda i: ("local","--after",str(i),"--limit","1")
                first=self.json_ok("railway-log-preview",*args(0))["request_sha256"]
                second=self.json_ok("railway-log-preview",*args(1))["request_sha256"]
                self.assertFalse(seen)
                wrong=self.call("railway-logs",*args(1),"--expect",first)
                self.assertEqual((wrong.returncode,wrong.stdout),(2,""))
                self.assertFalse(seen)
                first_page=self.json_ok("railway-logs",*args(0),"--expect",first)
                self.assertEqual(first_page["next_after"],1)
                self.assertEqual(len(seen),1)
                self.assertIsNone(self.json_ok("railway-logs",*args(1),"--expect",second)["next_after"])
                for variant in ("redirect","partial","cross"):
                    mode[0]=variant
                    refusal=self.call("railway-logs",*args(1),"--expect",second)
                    self.assertEqual((refusal.returncode,refusal.stdout),(2,""))
                self.assertEqual(len(seen),5)
                self.assertFalse(followed)
                for i,(route,headers,body) in enumerate(seen):
                    self.assertEqual(route,"/graphql/v2")
                    self.assertEqual(body["operationName"],"XenTeckFixtureLogPage")
                    self.assertEqual(body["query"],logs.QUERY)
                    self.assertEqual(body["variables"],{"id":_SCOPE["deployment"],"after":int(i>0),"limit":1})
                    self.assertTrue({"authorization","cookie","referer","proxy-authorization"}.isdisjoint(
                        k.lower() for k in headers))
            finally:
                for server in (peer,foreign):
                    server.shutdown()
                for thread in threads:
                    thread.join(4)
        print("Real loopback Railway log fixture reopened two exact pages without credentials, raw messages, or automatic paging",
              flush=True)

    @unittest.skipUnless(_ENABLED,"requires real loopback fixture")
    def test_bundled_service_returns_closed_crash_events(self):
        command=[sys.executable,"-m","scripts.railway_fixture_service","--port","0","--state","CRASHED"]
        child=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            ready,_,_=select.select([child.stdout],[],[],5)
            self.assertTrue(ready)
            info=json.loads(child.stdout.readline())
            self.enroll(info["origin"])
            args=("local","--after","3","--limit","2")
            pin=self.json_ok("railway-log-preview",*args)["request_sha256"]
            result=self.json_ok("railway-logs",*args,"--expect",pin)
            self.assertEqual(result["events"],[{"sequence":4,"level":"error","code":"process_exited"},
                                               {"sequence":5,"level":"warning","code":"restart_queued"}])
            self.assertIsNone(result["next_after"])
        finally:
            child.terminate()
            child.communicate(timeout=6)
