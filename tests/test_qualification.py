import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.profiles import load_profiles
from xenteck.qualification import Case, trial


ROOT=Path(__file__).resolve().parents[1]


class QualificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexpected_write_is_never_approved(self):
        provider=ScriptedProvider({0:(ModelEvent("tool",call=ToolCall("file.write",{"path":"surprise.py","text":"x"})),
                                        ModelEvent("done")),
                                  1:(ModelEvent("text","ready"),ModelEvent("done"))})
        report=await trial(ProviderRegistry({"fixture":provider}),"fixture",
                           Case("bounded","Make one change",expected_files={"target.py":"x"},expected_answer="ready"))
        self.assertFalse(report["passed"])
        self.assertEqual(report["denied_tool_calls"],1)
        self.assertIsNone(report["tokens"])
        self.assertIsNone(report["cost"])
        self.assertNotIn("surprise.py"," ".join(report["issues"]))

    async def test_work_that_only_claims_success_fails(self):
        result=subprocess.run([sys.executable,"-m","xenteck.qualification","--profiles",str(ROOT/"examples/fixture-profiles.json"),
                 "--cases",str(ROOT/"examples/qualification-cases.json"),"--profile","fixture-pass","--profile","fixture-fail"],
                 check=True,text=True,capture_output=True,timeout=12)
        report=json.loads(result.stdout)
        self.assertEqual(report["totals"],{"fixture-pass":{"passed":1,"cases":1},"fixture-fail":{"passed":0,"cases":1}})
        self.assertIn("file mismatch: answer.py",report["results"][1]["issues"])

    async def test_local_profile_must_be_explicitly_enabled(self):
        with tempfile.TemporaryDirectory() as temp:
            config=Path(temp)/"profile.json"
            config.write_text(json.dumps({"candidate":{"type":"ollama","model":"operator-chosen"}}))
            with self.assertRaises(ValueError):
                load_profiles(config)
            self.assertIsNotNone(load_profiles(config,allow_local=True).resolve("candidate"))
            config.write_text(json.dumps({"candidate":{"type":"ollama","model":"candidate","url":"https://unconfigured.test"}}))
            with self.assertRaises(ValueError):
                load_profiles(config,allow_local=True)
