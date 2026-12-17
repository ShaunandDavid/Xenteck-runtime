"""Exercise private history through a freshly opened, authenticated ASGI app."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    from fastapi.testclient import TestClient
    from xenteck.api import create_app
except ImportError:
    TestClient = None

from xenteck.ledger import Ledger
from xenteck.state import State
from xenteck.workspace import Workspace


class HistoryScenarios:
    def prepare(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "work"
        self.other = self.root / "other"
        self.workspace.mkdir()
        self.other.mkdir()
        self.binding = Workspace(self.workspace).identity()
        self.other_binding = Workspace(self.other).identity()
        self.token = "synthetic-history-operator-token"
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def app(self, work=None, token=None):
        return self.enterContext(TestClient(create_app(self.db, work or self.workspace,
                                                       token or self.token, allowed_hosts=("testserver",),
                                                       postgres_dsn=self.dsn)))

    def seed(self, profile="history-fixture", workspace=None, created=1700000000):
        task = self.ledger.create("synthetic private prompt", profile=profile,
                                  scopes=["files:read"], workspace=workspace or self.binding)
        with self.ledger.transaction() as db:
            db.execute("UPDATE task SET created=? WHERE id=?", (created, task))
        return task

    def test_filters_exact_workspace_and_projects_only_summary_metadata(self):
        target = self.seed()
        State(self.ledger).schedule(target, 0, workspace=self.binding)
        foreign = self.seed(workspace=self.other_binding)
        unrelated = self.seed(profile="another-profile")
        self.ledger.cancel(unrelated)
        with self.ledger.transaction() as db:
            self.ledger._append(db, target, "tool_result", {"content": "synthetic hidden tool payload"})
        app = self.app()
        self.assertEqual(app.get("/task-history").status_code, 401)
        self.assertEqual(app.get("/task-history", headers=self.headers | {"Host": "foreign"}).status_code, 400)
        params = {"profile": "history-fixture", "state": "NEW", "created_since": "1700000000"}
        response = app.get("/task-history", params=params, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json(), {"items": [{
            "id": target, "profile": "history-fixture", "state": "NEW", "created": 1700000000,
            "turns": 0, "queue_state": "PENDING", "queue_attempts": 0, "usage": None,
        }], "next": None})
        for private in ("synthetic private prompt", "synthetic hidden tool payload", "files:read", foreign,
                        self.binding, self.token):
            self.assertNotIn(private, response.text)
        for expected, selection in (([target], {"task_prefix": target}), ([], {"task_prefix": foreign}),
                                    ([unrelated], {"state": "CANCELLED"}), ([], {"created_since": "1700000001"})):
            found = app.get("/task-history", params=selection, headers=self.headers).json()
            self.assertEqual([row["id"] for row in found["items"]], expected)
        other = self.app(self.other)
        self.assertEqual([r["id"] for r in other.get("/task-history", headers=self.headers).json()["items"]],
                         [foreign])

    def test_restart_retains_tied_cursor_and_refuses_crossed_or_invalid_filters(self):
        tasks = sorted((self.seed() for _ in range(5)), reverse=True)
        self.seed(workspace=self.other_binding)
        app = self.app()
        first = app.get("/task-history?limit=2&profile=history-fixture", headers=self.headers).json()
        self.assertEqual([r["id"] for r in first["items"]], tasks[:2])
        later = self.ledger.create("new after first page", profile="history-fixture", workspace=self.binding)
        reopened = self.app()
        query = {"limit": "2", "profile": "history-fixture", "cursor": first["next"]}
        found = reopened.get("/task-history", params=query, headers=self.headers).json()
        self.assertEqual([r["id"] for r in found["items"]], tasks[2:4])
        last = reopened.get("/task-history", params=query | {"cursor": found["next"]}, headers=self.headers)
        self.assertEqual([r["id"] for r in last.json()["items"]], tasks[4:])
        self.assertIsNone(last.json()["next"])
        self.assertNotIn(later, [row["id"] for row in found["items"]])
        for invalid in (query | {"profile": ""}, query | {"limit": "1"},
                        query | {"cursor": "a" + first["next"]}, {"created_since": "NaN"},
                        {"state": "UNKNOWN"}, {"limit": "51"}, {"task_prefix": "111%"},
                        {"workspace": self.binding}):
            self.assertEqual(reopened.get("/task-history", params=invalid,
                                          headers=self.headers).status_code, 422, invalid)
        self.assertEqual(reopened.get("/task-history?state=NEW&state=NEW", headers=self.headers).status_code, 422)
        self.assertEqual(self.app(self.other).get("/task-history", params=query,
                                                 headers=self.headers).status_code, 422)
        rotated = "synthetic-rotated-history-token-1"
        self.assertEqual(self.app(token=rotated).get("/task-history", params=query,
                              headers={"Authorization": "Bearer " + rotated}).status_code, 422)


@unittest.skipIf(TestClient is None, "requires API extras")
class SQLiteTaskHistory(HistoryScenarios, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.db, self.dsn = self.root / "state.sqlite", None
        self.ledger = Ledger(self.db)


@unittest.skipIf(TestClient is None or os.environ.get("XENTECK_RUN_POSTGRES_TESTS") != "1",
                 "requires disposable PostgreSQL and API extras")
class PostgresTaskHistory(HistoryScenarios, unittest.TestCase):
    def setUp(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        self.prepare()
        server = pgserver.get_server(self.root / "pg", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        self.db, self.dsn = None, server.get_uri(database="postgres")
        self.ledger = PostgresLedger(self.dsn, migrate=True)
