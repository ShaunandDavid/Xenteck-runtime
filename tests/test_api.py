import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from xenteck.ledger import AUDIT_PAGE_SIZE, Ledger
from xenteck.skill_context import EVENT as SKILL_EVENT
from xenteck.workspace import Workspace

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
        self.db = root / "state.sqlite"
        self.client = TestClient(create_app(self.db, self.work, self.token,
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


    def test_event_cursor_paging_redaction_and_workspace_refusal(self):
        store = Ledger(self.db)
        workspace = Workspace(self.work).identity()
        task = store.create("audit fixture", workspace=workspace)
        foreign = store.create("foreign fixture", workspace="other-workspace")
        with store.transaction() as db:
            store._append(db, task, SKILL_EVENT, {"excerpt": "PRIVATE_AUDIT_CONTEXT"})
            for number in range(AUDIT_PAGE_SIZE * 2):
                store._append(db, task, "fixture", {"n": number})
        endpoint = f"/tasks/{task}/events"
        first = self.client.get(endpoint, headers=self.headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers["cache-control"], "no-store")
        events = [json.loads(line[6:]) for line in first.text.splitlines() if line.startswith("data: ")]
        self.assertEqual([e["seq"] for e in events], list(range(1, AUDIT_PAGE_SIZE * 2 + 3)))
        self.assertEqual(events[1]["payload"], {"private": True})
        self.assertNotIn("PRIVATE_AUDIT_CONTEXT", first.text)
        resume = self.client.get(endpoint + "?after=1", headers=self.headers | {"Last-Event-ID": "128"})
        self.assertEqual([line for line in resume.text.splitlines() if line.startswith("id: ")],
                         ["id: 129", "id: 130"])
        self.assertEqual(self.client.get(endpoint).status_code, 401)
        self.assertEqual(self.client.get(f"/tasks/{foreign}/events", headers=self.headers).status_code, 404)
        for suffix in ("?after=-1", "?after=1&after=2", "?after=%2B1", "?after=100000000000"):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.client.get(endpoint + suffix, headers=self.headers).status_code, 422)
        duplicates = [("Authorization", "Bearer " + self.token), ("Last-Event-ID", "1"), ("Last-Event-ID", "2")]
        self.assertEqual(self.client.get(endpoint, headers=duplicates).status_code, 422)

    def test_audit_snapshot_does_not_drop_a_concurrently_committed_pause(self):
        writer = Ledger(self.db)
        workspace = Workspace(self.work).identity()
        key = writer.create("pause after read", workspace=workspace)
        writer.change(writer.get(key), target="PLANNING")
        writer.change(writer.get(key), target="RUNNING")
        last = writer.events(key)[-1]["seq"]
        read_page = Ledger.audit_page
        before_commit = []

        def interleave(reader, task_id, scope, after):
            observed = read_page(reader, task_id, scope, after)
            if not before_commit:
                # A split follow-up state read would see this newly committed
                # pause while still holding the earlier empty event page.
                before_commit.append(observed)
                writer.change(writer.get(key), target="WAITING_APPROVAL")
                self.assertEqual(writer.get(key)["state"], "WAITING_APPROVAL")
            return observed

        with patch.object(Ledger, "audit_page", interleave):
            response = self.client.get(f"/tasks/{key}/events", headers=self.headers | {"Last-Event-ID": str(last)})
        self.assertEqual(before_commit, [("RUNNING", [], False)])
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(events, writer.events(key, after=last))
        self.assertEqual(events[0]["payload"]["to"], "WAITING_APPROVAL")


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

    def test_workflow_progress_is_explicit_bound_read_only_and_redacted(self):
        from xenteck.profiles import load_profiles
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, graphs = root/"work", root/"graphs"
            work.mkdir()
            graphs.mkdir()
            db = root/"state.sqlite"
            token = "private-workflow-progress-fixture-only"
            headers = {"Authorization":"Bearer "+token}
            profiles = load_profiles(Path(__file__).resolve().parents[1]/"examples/workflow-profiles.json")
            client = TestClient(create_app(db, work, token, allowed_hosts=("testserver",),
                                          workflow_root=graphs, workflow_profiles=profiles))
            nodes = [
                {"label":"part-a","prompt":"PRIVATE_PROGRESS_PROMPT","profile":"worker",
                 "scopes":["files:write"],"output":"output.txt"},
                {"label":"later","prompt":"PRIVATE_PROGRESS_DEPENDENT","profile":"summarizer",
                 "depends_on":["part-a"]},
            ]
            created = client.post("/workflows", headers=headers, json={"nodes":nodes,"parallel":2})
            self.assertEqual(created.status_code,201,created.text)
            key = created.json()["id"]
            workflow = f"/workflows/{key}"
            route = workflow+"/progress"
            self.assertEqual(client.get(route).status_code,401)
            empty = TestClient(create_app(root/"empty.sqlite",work,token,allowed_hosts=("testserver",)))
            self.assertEqual(empty.get(route,headers=headers).status_code,404)
            self.assertEqual(client.get("/workflows/not-a-workflow/progress",headers=headers).status_code,404)
            pre = client.get(route,headers=headers)
            self.assertEqual(pre.headers["cache-control"],"no-store")
            self.assertEqual({n["label"]:n["reason"] for n in pre.json()["nodes"]},
                             {"later":"waiting_for_prerequisite","part-a":"eligible_on_next_valid_tick"})
            self.assertEqual(client.post(workflow+"/run",headers=headers).json()["executed"]["status"],"WAITING")
            state = client.get(workflow,headers=headers).json()
            ledger = Ledger(db)
            ids = [row["task_id"] for row in state["nodes"]]
            events = {task_id:ledger.events(task_id) for task_id in ids}
            marked = client.get(route,headers=headers)
            self.assertEqual(marked.status_code,200)
            data = marked.json()
            self.assertEqual(set(data),{"mode","authorizes_execution","observed_at","due","max_parallel",
                                       "active_nodes","cancelled","nodes"})
            self.assertIs(data["authorizes_execution"],False)
            self.assertEqual({n["label"]:n["reason"] for n in data["nodes"]},
                             {"later":"waiting_for_prerequisite","part-a":"waiting_approval_state"})
            for value in (*ids,key,token,"PRIVATE_PROGRESS","output.txt","operation"):
                self.assertNotIn(value,marked.text)
            self.assertEqual(client.get(workflow,headers=headers).json(),state)
            self.assertEqual({task_id:ledger.events(task_id) for task_id in ids},events)

            original = graphs/key
            held = graphs/"held"
            original.rename(held)
            original.mkdir()
            self.assertEqual(client.get(route,headers=headers).status_code,404)
            original.rmdir()
            original.symlink_to(held,target_is_directory=True)
            self.assertEqual(client.get(route,headers=headers).status_code,404)
