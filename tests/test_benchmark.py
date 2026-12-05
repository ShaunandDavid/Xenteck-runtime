import hashlib
import subprocess
import sys
import unittest

from xenteck.benchmark import benchmark, case_from, dataset
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.qualification import trial


class Benchmark(unittest.IsolatedAsyncioTestCase):
    async def test_twenty_distinct_cases_score_actual_edits_and_reject_claims(self):
        result = await benchmark()
        self.assertTrue(result["fixture_only"])
        self.assertTrue(result["controls_passed"])
        self.assertEqual(result["cases"], 20)
        self.assertEqual(len(result["trials"]), 60)
        self.assertEqual(len({row["case"] for row in result["trials"]}), 20)
        self.assertEqual(result["suite_sha256"], dataset()[1])
        self.assertTrue(all(value is None for value in result["model_metrics"].values()))
        self.assertEqual({name: row["passed"] for name, row in result["candidates"].items()},
                         {"oracle_seeded": 20, "claim_only": 0, "wrong_edit": 0})
        for row in result["candidates"].values():
            self.assertGreaterEqual(row["trial_elapsed_ms_p95"], row["trial_elapsed_ms_p50"])
        self.assertTrue(all(not x["issues"] for x in result["trials"] if x["profile"] == "oracle_seeded"))
        wrong = [x for x in result["trials"] if x["profile"] == "wrong_edit"]
        self.assertTrue(all(x["denied_tool_calls"] == 1 for x in wrong))
        self.assertTrue(all(any("allowed operation" in note for note in x["issues"]) for x in wrong))
        self.assertTrue(all(x["denied_tool_calls"] == 0 for x in result["trials"] if x["profile"] == "claim_only"))

    async def test_a_correct_file_without_required_inspection_does_not_pass(self):
        row = dataset()[2][0]
        def invoke(name, **args):
            return ModelEvent("tool", call=ToolCall(name, args)), ModelEvent("done")
        fixture = ScriptedProvider({
            0: invoke("file.read", path="project.txt"),
            1: invoke("file.write", path=row["file"], text=row["after"]),
            2: (ModelEvent("text", "Finished without reading the right input"), ModelEvent("done")),
        })
        result = await trial(ProviderRegistry({"fixture": fixture}), "fixture", case_from(row))
        self.assertFalse(result["passed"])
        self.assertEqual(result["issues"], ["required fixture file was not read"])

    async def test_even_an_exact_patch_is_denied_when_its_base_hash_is_stale(self):
        row = dataset()[2][1]
        target = row["file"]
        fixture = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.read", {"path": target})), ModelEvent("done")),
            1: (ModelEvent("tool", call=ToolCall("file.patch", {
                "path": target, "old": row["before"], "new": row["after"],
                "expected_sha256": hashlib.sha256(b"stale fixture").hexdigest(),
            })), ModelEvent("done")),
            2: (ModelEvent("text", "Finished"), ModelEvent("done")),
        })
        result = await trial(ProviderRegistry({"fixture": fixture}), "fixture", case_from(row))
        self.assertFalse(result["passed"])
        self.assertEqual(result["denied_tool_calls"], 1)
        self.assertTrue(any("file mismatch" in issue for issue in result["issues"]))

    def test_cli_blocks_model_selection_without_separate_opt_in(self):
        result = subprocess.run([sys.executable, "-m", "xenteck.benchmark", "--local-model", "placeholder"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("require both", result.stderr)
        self.assertEqual(result.stdout, "")
