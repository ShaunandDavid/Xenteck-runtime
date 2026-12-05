from pathlib import Path
import tempfile
import unittest

try:
    from fastapi.testclient import TestClient
    from xenteck.api import create_app
except ImportError:
    TestClient = None


@unittest.skipIf(TestClient is None, "optional API dependencies not installed")
class ApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.work = root / "workspace"
        self.work.mkdir()
        (self.work / "input.txt").write_text("fixture input")
        self.token = "fixture-token-" * 4
        self.client = TestClient(create_app(root / "state.sqlite", self.work, self.token,
                                            allowed_hosts=("testserver",)))
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def test_access_and_bound_input(self):
        self.assertEqual(self.client.get("/health").status_code, 401)
        self.assertEqual(self.client.get("/health", headers=self.headers | {"Host": "foreign"}).status_code, 400)
        self.assertEqual(self.client.get("/health", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.post("/tasks", headers=self.headers, content=b" " * 21000).status_code, 413)
        self.assertEqual(self.client.post("/tasks", headers=self.headers, json={"prompt": "hi", "scopes": []}).status_code, 422)

    def test_api_approval_and_audit_stream_end_to_end(self):
        created = self.client.post("/tasks", headers=self.headers,
                                   json={"prompt": "fixture", "allow_file_write": True})
        self.assertEqual(created.status_code, 201)
        url = "/tasks/" + created.json()["id"]
        pending = self.client.post(url + "/resume", headers=self.headers).json()
        self.assertEqual(pending["state"], "WAITING_APPROVAL")
        self.assertEqual(self.client.post(url + "/approval", headers=self.headers,
                          json={"operation": "0" * 64, "decision": "allow"}).status_code, 409)
        approved = self.client.post(url + "/approval", headers=self.headers,
                                    json={"operation": pending["approval"]["operation"], "decision": "allow"})
        self.assertEqual(approved.status_code, 200)
        completed = self.client.post(url + "/resume", headers=self.headers).json()
        self.assertEqual(completed["state"], "COMPLETE")
        self.assertEqual((self.work / "result.txt").read_text(), "fixture complete\n")
        audit = self.client.get(url + "/events", headers=self.headers)
        self.assertIn("event: audit", audit.text)
        self.assertIn("COMPLETE", audit.text)
        self.assertEqual(audit.headers["cache-control"], "no-store")
        self.assertEqual(self.client.get(url + "/events", headers=self.headers | {"Last-Event-ID": "9999"}).text, "")


@unittest.skipIf(TestClient is None, "optional API dependencies not installed")
class WorkflowApiTests(unittest.TestCase):
    def test_console_is_static_and_workflow_auth_and_approvals_are_scoped(self):
        from xenteck.profiles import load_profiles
        root_repo=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            work=root/"work"
            work.mkdir()
            workers=root/"workers"
            workers.mkdir()
            static=root/"dist"
            static.mkdir()
            (static/"index.html").write_text("<h1>App shell</h1>")
            token="synthetic-workflow-api-token-only"
            headers={"Authorization":"Bearer "+token}
            client=TestClient(create_app(root/"state.sqlite",work,token,allowed_hosts=("testserver",),
                workflow_root=workers,workflow_profiles=load_profiles(root_repo/"examples/workflow-profiles.json"),
                console=static))
            html=client.get("/console/")
            self.assertIn("App shell",html.text)
            self.assertIn("frame-ancestors 'none'",html.headers["content-security-policy"])
            self.assertNotIn(token,html.text)
            self.assertEqual(client.get("/workflows").status_code,401)
            payload={"nodes":[
                {"label":"part-a","prompt":"write fixture","profile":"worker","scopes":["files:write"],"output":"output.txt"},
                {"label":"part-b","prompt":"write fixture","profile":"worker","scopes":["files:write"],"output":"output.txt"},
            ]}
            created=client.post("/workflows",headers=headers,json=payload)
            self.assertEqual(created.status_code,201)
            graph_id=created.json()["id"]
            route="/workflows/"+graph_id
            self.assertEqual(client.get("/workflows",headers=headers).json()["items"][0]["id"],graph_id)
            for _ in range(2):
                self.assertEqual(client.post(route+"/run",headers=headers).json()["executed"]["status"],"WAITING")
            graph=client.get(route,headers=headers).json()
            a,b=graph["nodes"]
            self.assertEqual(client.get("/tasks/"+a["task_id"],headers=headers).status_code,404)
            self.assertEqual(client.get("/tasks",headers=headers).json(),[])
            operation=a["task"]["approval"]["operation"]
            vote={"operation":operation,"decision":"allow"}
            self.assertEqual(client.post(route+"/nodes/part-b/approval",headers=headers,json=vote).status_code,409)
            self.assertEqual(client.post(route+"/nodes/part-a/approval",headers=headers,json=vote).status_code,200)
            self.assertEqual(client.post(route+"/run",headers=headers).json()["executed"]["status"],"COMPLETE")
            audit=client.get(route+"/nodes/part-a/events",headers=headers)
            self.assertTrue(any(e["kind"]=="approval" for e in audit.json()))
            self.assertEqual(client.post(route+"/cancel",headers=headers).json()["nodes"][1]["status"],"CANCELLED")
