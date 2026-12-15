"""The hold drill script and its guide, run the way a clean machine runs them.

Pass line: `scripts/hold_drill.py`, started exactly as step 3 of docs/SEAT_DRILL.md starts
it but against a scripted model on literal loopback, exits 0. The hold lands while the
model is mid-call (the runtime hangs up that call), the run stops within seconds of the
signed trigger, nothing starts while held, a run during the hold is refused, and after
signed clearance the same task resumes to COMPLETE with both files written. Controls: a
model that answers in text after the hold still passes the hold but the report says the
model did not do the task; a model that finishes before the hold can land exits 2.

The guide checks: every command line in docs/SEAT_DRILL.md that starts the drill parses
with the drill's own arguments; the guide's exit table names exactly the exits the script
returns; step 1 names the browser row 10 needs and says the scoreboard exits 1 unless
every row passes; and the README's setup sentence leads straight into its command block.

The scripted model is not a real model: this proves the drill script and the hold it
exercises, not what any model does. The real-model run is recorded in the guide.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
import select
import shlex
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from xenteck.ollama import _wire_name

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "hold_drill.py"
GUIDE = ROOT / "docs" / "SEAT_DRILL.md"


def load_drill():
    spec = importlib.util.spec_from_file_location("hold_drill", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(path, text):
    return {"content": "", "tool_calls": [{"function": {
        "name": _wire_name("file.write"), "arguments": {"path": path, "text": text}}}]}


class ScriptedOllama(BaseHTTPRequestHandler):
    """A synthetic Ollama server on literal loopback. Its first chat call never answers: it
    waits until the runtime hangs up, as a model mid-thought would when a hold lands. Later
    calls take their replies from `script` in order."""
    calls = []
    script = []
    stall_first = True
    hung_up = threading.Event()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        cls = type(self)
        cls.calls.append((self.path, body))
        if cls.stall_first and len(cls.calls) == 1:
            self.wait_for_hang_up()
            return
        message = cls.script.pop(0) if cls.script else {"content": "done"}
        payload = (json.dumps({"done": True, "message": message}) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def wait_for_hang_up(self):
        for _ in range(600):
            readable, _, _ = select.select([self.connection], [], [], 0.1)
            if readable:
                try:
                    if self.connection.recv(1, socket.MSG_PEEK) == b"":
                        type(self).hung_up.set()
                        return
                except OSError:
                    type(self).hung_up.set()
                    return

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("XENTECK_OLLAMA_SOCKET_TEST") == "1", "requires synthetic loopback sockets")
class HoldDrillAgainstALoopbackModel(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        ScriptedOllama.calls = []
        ScriptedOllama.script = []
        ScriptedOllama.stall_first = True
        ScriptedOllama.hung_up = threading.Event()
        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedOllama)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def drill(self, *extra):
        """Start the drill as the guide does (PYTHONPATH=src, the script's own path)."""
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root / "drill"),
                                 "--model", "scripted-model", "--model-port", str(self.port),
                                 "--model-seconds", "30", *extra],
                                capture_output=True, text=True, timeout=120, env=env, cwd=ROOT)
        lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        self.assertTrue(lines, result.stdout + result.stderr)
        return result.returncode, lines[-1], result

    def test_the_drill_passes_when_the_hold_lands_mid_call(self):
        ScriptedOllama.script = [write("one.txt", "hold drill one"), write("two.txt", "hold drill two"),
                                 {"content": "done"}]
        code, report, result = self.drill("--hold-after", "1")
        self.assertEqual(code, 0, result.stdout + result.stderr)
        self.assertTrue(report["passed"])
        steps = {step["step"]: step for step in report["steps"]}
        self.assertIn("triggering the hold while the model works", steps)
        self.assertLess(steps["the hold stopped the run"]["seconds_after_trigger"], 5)
        self.assertTrue(ScriptedOllama.hung_up.is_set(), "the runtime never hung up the model call it was in")
        self.assertEqual(steps["a run attempted while held was refused"]["refused"], True)
        self.assertEqual(steps["a run attempted while held was refused"]["tool_starts_while_held"], 0)
        self.assertEqual(steps["resumed run ended"]["state"], "COMPLETE")
        self.assertTrue(report["model_did_the_task"])
        self.assertEqual(report["files"], {"one.txt": "hold drill one", "two.txt": "hold drill two"})
        self.assertEqual(report["calls"], ["file.write", "file.write"])
        self.assertTrue(all(path == "/api/chat" for path, _ in ScriptedOllama.calls))
        print("The hold drill stopped a loopback model mid-call, refused a run while held, "
              "and resumed the same task to COMPLETE after signed clearance")

    def test_a_model_that_answers_in_text_passes_the_hold_but_not_the_task(self):
        ScriptedOllama.script = [{"content": "I would write the files now."}]
        code, report, result = self.drill("--hold-after", "1")
        self.assertEqual(code, 0, result.stdout + result.stderr)
        self.assertTrue(report["passed"])
        self.assertFalse(report["model_did_the_task"])
        self.assertEqual(report["files"], {"one.txt": None, "two.txt": None})
        self.assertEqual(report["calls"], [])
        print("A model that only answered in text passed the hold drill and the report said it did not do the task")

    def test_a_model_that_finishes_before_the_hold_exits_2(self):
        ScriptedOllama.stall_first = False
        ScriptedOllama.script = [{"content": "done"}]
        code, report, result = self.drill("--hold-after", "30")
        self.assertEqual(code, 2, result.stdout + result.stderr)
        self.assertFalse(report["passed"])
        self.assertEqual(report["steps"][-1]["step"], "the run ended before the hold could land")
        self.assertEqual(report["steps"][-1]["outcome"], "COMPLETE")
        print("A model that finished before the hold could land made the drill exit 2")


def guide_commands(text):
    """Command lines inside the guide's bash blocks, with backslash continuations joined."""
    commands = []
    for block in re.findall(r"```bash\n(.*?)```", text, re.S):
        commands += [line.strip() for line in block.replace("\\\n", " ").splitlines() if line.strip()]
    return commands


def section(text, heading):
    start = text.index(heading)
    following = text.find("\n## ", start + len(heading))
    return text[start:] if following == -1 else text[start:following]


class GuideMatchesTheTools(unittest.TestCase):
    def setUp(self):
        self.guide = GUIDE.read_text(encoding="utf-8")

    def test_every_drill_command_in_the_guide_parses(self):
        drill = load_drill()
        starts = [command for command in guide_commands(self.guide) if "scripts/hold_drill.py" in command]
        self.assertTrue(starts, "the guide no longer starts the drill")
        for command in starts:
            words = shlex.split(command.replace('"$HOME/hold-drill-$(date +%s)"', "/tmp/drill"))
            args = drill.parser().parse_args(words[words.index("scripts/hold_drill.py") + 1:])
            self.assertTrue(args.root and args.model)

    def test_the_guide_exit_table_matches_the_script(self):
        table = set(re.findall(r"^\| (\d) \|", section(self.guide, "## 3."), re.M))
        self.assertEqual(table, {"0", "1", "2"})
        source = SCRIPT.read_text(encoding="utf-8")
        drill_body = source[source.index("async def drill"):]
        self.assertEqual(set(re.findall(r"(?:return|else) (\d)\b", drill_body)), table)

    def test_step_one_names_the_browser_and_the_exit_code(self):
        sys.path.insert(0, str(ROOT / "tests"))
        self.addCleanup(sys.path.remove, str(ROOT / "tests"))
        from seat_acceptance import NO_BROWSER
        step = section(self.guide, "## 1.")
        self.assertIn("XENTECK_SEAT_BROWSER", NO_BROWSER)
        self.assertIn("XENTECK_SEAT_BROWSER", step)
        self.assertRegex(step, r"Chrome or Chromium")
        self.assertRegex(step, r"exits 1")
        self.assertIn("browser", step.splitlines()[0])

    def test_the_readme_setup_sentence_leads_into_its_smoke_test(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        lead = "In a trusted checkout of the review branch, with Python 3.12 and uv available:"
        after = readme[readme.index(lead) + len(lead):].lstrip("\n")
        self.assertTrue(after.startswith("For the quickest smoke test"),
                        "something sits between the setup sentence and the smoke test it introduces")
        self.assertIn("(docs/SEAT_DRILL.md)", readme)


if __name__ == "__main__":
    unittest.main()
