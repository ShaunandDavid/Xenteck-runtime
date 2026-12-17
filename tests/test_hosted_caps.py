"""Hosted caps (run plan v9, item 20, D2): token caps from the provider's own counts, a named stopped state,
going on only after the operator raises the cap, and what the operator sees.

Everything runs against stand-in HTTPS servers on loopback with their own test certificates and a made-up key.

Pass line: "Hosted caps: a task stopped at its token cap in a named state and went on only after the operator
raised it; the daily cap stopped a second task; a hosted task with no cap was refused; the record, console and
API showed provider label, model and usage."

The console part is web/tests/hosted-seat.spec.js. This file prints RECORD_LINE (the pass line with "the record
and API" in place of "the record, console and API") once, after all four of its tests passed in the same run. The
CI console job runs both in one step and prints the plan's pass line only after both lines were seen.
"""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from xenteck import hosted
from xenteck.cli import build_runtime, main as cli_main
from xenteck.ledger import Conflict
from xenteck.ollama import _wire_name
from xenteck.workspace import Workspace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_hosted_seats import Lab, StandIn, certificate, reply  # noqa: E402

PASS_LINE = ("Hosted caps: a task stopped at its token cap in a named state and went on only after the operator raised "
             "it; the daily cap stopped a second task; a hosted task with no cap was refused; the record, console and "
             "API showed provider label, model and usage.")
RECORD_LINE = PASS_LINE.replace("the record, console and API", "the record and API")
WRITE = _wire_name("file.write")


def write_call(path):
    return {"role": "assistant", "content": None, "tool_calls": [{"id": "w", "type": "function", "function": {
        "name": WRITE, "arguments": json.dumps({"path": path, "text": "written\n"})}}]}


def kinds(ledger, task):
    return [e["kind"] for e in ledger.events(task)]


def capped(ledger, task):
    return [e["payload"] for e in ledger.events(task) if e["kind"] == hosted.CAP_EVENT]


class Caps(unittest.TestCase):
    parts = set()

    @classmethod
    def tearDownClass(cls):
        if cls.parts == {"task", "day", "no cap", "seen"}:
            print(RECORD_LINE)

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))
        self.key, self.cert = certificate(self.lab.cert_dir, "provider.test")

    def tearDown(self):
        self.folder.cleanup()

    def caps(self, task, day):
        self.lab.profile = self.lab.write_profile("caps.json", "https://provider.test/v1/chat/completions",
                                                  caps={"tokens_per_task": task, "tokens_per_day": day})

    def cli(self, *argv):
        """The operator's own command, as `xenteck` would run it (no hosted flags: raising sends nothing).

        The CLI sets the process umask to 077, as it should for itself; put this test process's back, or
        every later test in the same run would make private files where it means to make open ones."""
        previous = os.umask(0o077)
        try:
            code = cli_main(["--db", str(self.lab.root / "state.sqlite"), "--workspace", str(self.lab.work), *argv])
        except SystemExit as exc:
            code = exc.code
        finally:
            os.umask(previous)
        return code

    def test_a_task_stops_at_its_cap_and_goes_on_only_after_the_operator_raises_it(self):
        self.caps(task=150, day=100_000)
        standin = StandIn(self.key, self.cert, replies=[
            reply(write_call("one.txt"), {"prompt_tokens": 120, "completion_tokens": 30}),
            reply({"role": "assistant", "content": "done"}, {"prompt_tokens": 160, "completion_tokens": 5})])

        async def first():
            await standin.start()
            try:
                ledger, engine = self.lab.runtime(self.lab.network(standin.port, self.cert))
                task = self.lab.task(ledger, engine)
                row = await engine.run(task)
                again = await engine.run(task)  # the operator resumes without raising: nothing is sent
                return ledger, task, row, again
            finally:
                await standin.stop()

        ledger, task, row, again = asyncio.run(first())
        self.assertEqual(row["state"], hosted.CAPPED)
        self.assertEqual(again["state"], hosted.CAPPED)
        self.assertEqual(len(standin.requests), 1)
        self.assertEqual(capped(ledger, task), [{"provider": "standin", "model": "stand-in-model", "cap": "task",
                                                 "used": 150, "limit": 150}])
        self.assertEqual((self.lab.work / "one.txt").read_text(), "written\n")

        # Raising to no more than what was used is refused; a real raise is recorded with who raised it.
        self.assertEqual(self.cli("raise-cap", task, "150"), 2)
        self.assertEqual(self.cli("raise-cap", task, "1000"), 0)
        raised = [e["payload"] for e in ledger.events(task) if e["kind"] == hosted.RAISE_EVENT]
        self.assertEqual([(r["tokens_per_task"], r["was"], r["used"]) for r in raised], [(1000, 150, 150)])
        self.assertTrue(raised[0]["by"].startswith("uid:"))

        async def second():
            await standin.start()
            try:
                ledger, engine = self.lab.runtime(self.lab.network(standin.port, self.cert))
                return await engine.run(task)
            finally:
                await standin.stop()

        row = asyncio.run(second())
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(len(standin.requests), 2)
        order = kinds(ledger, task)
        self.assertLess(order.index(hosted.CAP_EVENT), order.index(hosted.RAISE_EVENT))
        self.assertLess(order.index(hosted.RAISE_EVENT), order.index(hosted.RESUME_EVENT))
        self.assertEqual(order.count("model_usage"), 2)
        # The raise is the operator's: not for a task that is not hosted, never one that is finished.
        self.assertEqual(self.cli("raise-cap", task, "5000"), 2)
        local = ledger.create("not hosted", workspace=Workspace(self.lab.work).identity())
        with self.assertRaisesRegex(ValueError, "hosted task"):
            hosted.raise_cap(ledger, local, 10, "uid:0")
        print("A hosted task stopped at its token cap in CAP_REACHED, sent nothing more on resume, and went on "
              "only after the operator raised its cap")
        type(self).parts.add("task")

    def test_the_daily_cap_stops_a_second_task_before_it_sends_anything(self):
        self.caps(task=150, day=150)
        standin = StandIn(self.key, self.cert, replies=[
            reply({"role": "assistant", "content": "first done"}, {"prompt_tokens": 100, "completion_tokens": 50}),
            reply({"role": "assistant", "content": "never asked"}, {"prompt_tokens": 1, "completion_tokens": 1})])

        async def main():
            await standin.start()
            try:
                ledger, engine = self.lab.runtime(self.lab.network(standin.port, self.cert))
                # The first task is offered no tools, so its one answer finishes it.
                first = ledger.create("first task", profile=hosted.PROFILE, scopes=("files:read",),
                                      workspace=engine.workspace)
                second = self.lab.task(ledger, engine, "second task")
                return ledger, first, await engine.run(first), second, await engine.run(second)
            finally:
                await standin.stop()

        ledger, first, done, second, stopped = asyncio.run(main())
        self.assertEqual(done["state"], "COMPLETE")
        self.assertEqual(stopped["state"], hosted.CAPPED)
        self.assertEqual(capped(ledger, second), [{"provider": "standin", "model": "stand-in-model", "cap": "day",
                                                   "used": 150, "limit": 150}])
        self.assertEqual(len(standin.requests), 1)
        self.assertNotIn("model_usage", kinds(ledger, second))
        # A raise of the task's own cap does not lift the provider's daily cap.
        self.assertEqual(self.cli("raise-cap", second, "1000"), 0)

        async def resume():
            await standin.start()
            try:
                ledger, engine = self.lab.runtime(self.lab.network(standin.port, self.cert))
                return await engine.run(second)
            finally:
                await standin.stop()
        self.assertEqual(asyncio.run(resume())["state"], hosted.CAPPED)
        self.assertEqual(len(standin.requests), 1)
        print("The provider's daily cap stopped a second hosted task in CAP_REACHED before it sent anything")
        type(self).parts.add("day")

    def test_unreported_usage_stops_the_task_and_no_cap_is_refused(self):
        self.caps(task=100_000, day=1_000_000)
        standin = StandIn(self.key, self.cert, replies=[reply(write_call("u.txt"))])  # no usage block

        async def main():
            await standin.start()
            try:
                ledger, engine = self.lab.runtime(self.lab.network(standin.port, self.cert))
                task = self.lab.task(ledger, engine)
                return ledger, task, await engine.run(task)
            finally:
                await standin.stop()

        ledger, task, row = asyncio.run(main())
        self.assertEqual(row["state"], hosted.CAPPED)
        self.assertEqual(capped(ledger, task)[0]["cap"], "unreported")
        # A hosted profile without caps, or with one missing, is refused before anything is read or sent.
        for caps in (None, {"tokens_per_task": 10}, {"tokens_per_day": 10}, {}):
            body = {"caps": caps} if caps is not None else {}
            profile = self.lab.write_profile("nocap.json", "https://provider.test/v1/chat/completions", **body)
            if caps is None:
                data = json.loads(profile.read_text())
                del data["caps"]
                profile.write_text(json.dumps(data))
            with self.assertRaises(ValueError, msg=caps) as caught:
                build_runtime(self.lab.root / "nocap.sqlite", Workspace(self.lab.work), None, hosted=True,
                              hosted_profile=str(profile), hosted_keys=str(self.lab.keys))
            self.assertRegex(str(caught.exception), "caps")
        print("A hosted reply without token counts stopped its task in CAP_REACHED; a hosted profile without caps "
              "was refused")
        type(self).parts.add("no cap")

    def test_the_record_the_api_and_the_history_show_provider_model_and_usage(self):
        from fastapi.testclient import TestClient
        from xenteck.api import create_app
        self.caps(task=150, day=100_000)
        standin = StandIn(self.key, self.cert, replies=[
            reply(write_call("api.txt"), {"prompt_tokens": 120, "completion_tokens": 30}),
            reply({"role": "assistant", "content": "done"}, {"prompt_tokens": 170, "completion_tokens": 4})])
        stop = standin.thread()
        self.addCleanup(stop)
        token = "t" * 40
        seat = {"seat_budget": "open", "hosted": True, "hosted_profile": str(self.lab.profile),
                "hosted_keys": str(self.lab.keys), "hosted_network": self.lab.network(standin.port, self.cert)}
        app = create_app(self.lab.root / "api.sqlite", self.lab.work, token, seat=seat)
        with TestClient(app, base_url="http://localhost") as client:
            headers = {"Authorization": "Bearer " + token}
            made = client.post("/tasks", headers=headers, json={"prompt": "write api.txt", "open_seat": True})
            self.assertEqual(made.status_code, 201, made.text)
            key = made.json()["id"]
            self.assertEqual(made.json()["profile"], hosted.PROFILE)
            run = client.post(f"/tasks/{key}/resume", headers=headers)
            self.assertEqual(run.status_code, 200, run.text)
            view = client.get(f"/tasks/{key}", headers=headers).json()
            history = client.get("/task-history", headers=headers).json()
        self.assertEqual(view["state"], hosted.CAPPED)
        self.assertEqual({k: view["seat"][k] for k in ("seat", "provider", "model", "host")},
                         {"seat": "HOSTED", "provider": "standin", "model": "stand-in-model", "host": "provider.test"})
        self.assertEqual(view["seat"]["caps"], {"tokens_per_task": 150, "tokens_per_day": 100_000})
        self.assertEqual((view["usage"]["prompt_tokens"], view["usage"]["output_tokens"], view["usage"]["model_calls"]),
                         (120, 30, 1))
        self.assertEqual(view["cap_reached"], {"provider": "standin", "model": "stand-in-model", "cap": "task",
                                               "used": 150, "limit": 150})
        entry = next(item for item in history["items"] if item["id"] == key)
        self.assertEqual((entry["state"], entry["usage"]["prompt_tokens"], entry["usage"]["output_tokens"]),
                         (hosted.CAPPED, 120, 30))
        self.assertNotIn(self.lab.secret, json.dumps([view, history]))
        self.assertEqual(self.lab.leaked(), [])
        print("The task's record, the API and the task history showed the hosted provider, its model, its caps "
              "and the usage the provider reported")
        type(self).parts.add("seen")


if __name__ == "__main__":
    unittest.main()
