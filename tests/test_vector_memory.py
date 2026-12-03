from pathlib import Path
import os
import tempfile
import unittest

from xenteck.state import State
from xenteck.vector_memory import VectorMemory, encode


class VectorContractTests(unittest.TestCase):
    def test_finite_nonzero_numeric_vectors_only(self):
        self.assertEqual(encode([1, -0.5]), "[1.0,-0.5]")
        for value in ([0], [float("nan")], [float("inf")], [True], [10**1000], [1e-200], ["1"], []):
            with self.subTest(value_type=type(value[0]).__name__ if value else "empty"), self.assertRaises(ValueError):
                encode(value)


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires local pgvector fixture")
class VectorIntegrationTests(unittest.TestCase):
    def test_profile_scope_dimensions_expiration_and_delete(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        with tempfile.TemporaryDirectory(prefix="xtvec-") as temp:
            with pgserver.get_server(Path(temp) / "db", cleanup_mode="stop") as server:
                ledger = PostgresLedger(server.get_uri(database="postgres"), migrate=True)
                state = State(ledger, clock=lambda: 100.0)
                vectors = VectorMemory(ledger, install=True)
                candidates = [(state.remember(scope, "source", content, ttl), scope, profile, vector)
                              for scope, profile, content, vector, ttl in (
                                  ("a","fixture","closest",[1,0],None),
                                  ("a","fixture","next",[1,1],None),
                                  ("a","fixture","wrong dimensions",[1,0,0],None),
                                  ("a","different","wrong profile",[1,0],None),
                                  ("b","fixture","wrong scope",[1,0],None),
                                  ("a","fixture","expired",[1,0],3))]
                for memory_id, scope, profile, vector in candidates:
                    self.assertTrue(vectors.attach(scope, memory_id, profile, vector))
                self.assertFalse(vectors.attach("b", candidates[0][0], "fixture", [1,0]))
                bound = state.remember("a", "source", "bound note", workspace="workspace-a")
                self.assertFalse(vectors.attach("a", bound, "fixture", [1,0], workspace="workspace-b"))
                self.assertTrue(vectors.attach("a", bound, "fixture", [1,0], workspace="workspace-a"))
                self.assertEqual([item["id"] for item in vectors.nearest(
                    "a", "fixture", [1,0], now=104.0, workspace="workspace-a")], [bound])
                self.assertFalse(vectors.nearest("a", "fixture", [1,0], now=104.0, workspace="workspace-b"))
                rows = vectors.nearest("a", "fixture", [1,0], now=104.0)
                self.assertEqual([item["content"] for item in rows], ["closest","next"])
                self.assertEqual(rows[0]["source"], "source")
                self.assertTrue(state.forget("a", rows[0]["id"]))
                self.assertEqual([row["content"] for row in vectors.nearest("a","fixture",[1,0],now=104.0)], ["next"])
