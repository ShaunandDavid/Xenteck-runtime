"""The seat shell under a governance hold, with a real Docker daemon.

test_hold_direct_paths.SeatShellUnderHold proves the same three cases with a stand-in
Docker client. Here every container really runs. The test asks the daemon what it has
through its own Docker client, separate from the runtime's. For the two cases where the
runtime cannot confirm a removal, it is given a wrapper around the real docker command
that refuses only `rm`. Every other call reaches the real daemon, so the container a
lease stays unverified for is really still there.

A fourth case is scoreboard row 14's second drill (a hold while shell.run runs, signed
review, clearance, the same task resumes) with that real daemon in place of the
scoreboard's stand-in Docker.

These run in hosted CI's sandbox job, which has native Docker and a preloaded image.
"""
import asyncio
import json
import os
import subprocess
import sys
from time import monotonic
import unittest

import test_hold_direct_paths as direct
from xenteck.context_window import turns as saved_turns
from xenteck.engine import LEASE_EVENT, UNKNOWN_OUTCOME, Engine
from xenteck.governance import GovernanceHeld, WorkLease
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.shell_tool import OWNER, SCOPE as SHELL_SCOPE, ShellTool, owner
from xenteck.workspace import Workspace

DOCKER = "/usr/bin/docker"
IMAGE = os.getenv("XENTECK_TEST_SANDBOX_IMAGE")
LATE = 8  # seconds the background job sleeps before it writes late.txt

# The runtime's docker for the unconfirmed cases: the real command, except that `rm` is
# refused, and logged, while the marker file exists.
REFUSE_RM = '''#!{python}
import json, os, sys
args = sys.argv[1:]
rest = args
while rest and (rest[0] == "--config" or rest[0].startswith("--host=")):
    rest = rest[2:] if rest[0] == "--config" else rest[1:]
if rest[:1] == ["rm"] and os.path.exists({marker!r}):
    with open({log!r}, "a") as log:
        log.write(json.dumps(rest) + "\\n")
    sys.exit(1)
os.execv({docker!r}, [{docker!r}, *args])
'''


@unittest.skipUnless(direct.LINUX and os.getuid() != 0 and IMAGE and os.path.exists(DOCKER)
                     and os.path.exists("/var/run/docker.sock"),
                     "requires an ordinary user, local Docker and a preloaded digest-pinned image")
class SeatShellUnderHoldWithRealDocker(direct.Enrolled):
    def setUp(self):
        super().setUp()
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.marker, self.refused = self.root / "refuse-rm", self.root / "refused.jsonl"
        self.wrapper = self.root / "docker"
        self.wrapper.write_text(REFUSE_RM.format(python=sys.executable, marker=str(self.marker),
                                                 log=str(self.refused), docker=DOCKER))
        self.wrapper.chmod(0o755)
        self.addCleanup(self.remove_mine)

    def daemon(self, *args, check=True):
        """The test's own Docker client, independent of the runtime's."""
        return subprocess.run([DOCKER, *args], capture_output=True, text=True, timeout=30, check=check)

    def mine(self):
        """Every seat shell container this test process owns, as (full id, state)."""
        raw = self.daemon("ps", "--all", "--no-trunc", "--filter", f"label={OWNER}={owner()}",
                          "--format", "{{.ID}} {{.State}}").stdout
        return [tuple(line.split()) for line in raw.splitlines() if line.strip()]

    def gone(self, identity):
        """True only when the daemon lists no such container and cannot inspect it."""
        listed = self.daemon("ps", "--all", "--quiet", "--no-trunc", "--filter", "id=" + identity).stdout
        return not listed.strip() and self.daemon("inspect", identity, check=False).returncode != 0

    def name(self, identity):
        return self.daemon("inspect", "--format", "{{.Name}}", identity).stdout.strip().lstrip("/")

    def refused_removals(self, name):
        if not self.refused.exists():
            return []
        rows = [json.loads(line) for line in self.refused.read_text().splitlines()]
        return [row for row in rows if row[-1] == name]

    def remove_mine(self):
        for identity, _ in self.mine():
            self.daemon("rm", "--force", identity, check=False)

    def seat(self, provider, docker):
        shell = ShellTool(self.ws, IMAGE, docker=docker, seconds=60)
        engine = Engine(Ledger(self.root / "seat.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), shell.spec(), *shell.job_specs()]),
                        workspace=self.ws.identity(), governance=self.gate)
        engine.releases.append(shell.release)
        task = engine.ledger.create("build it", scopes=("files:read", "files:write", OPEN_SEAT, SHELL_SCOPE),
                                    workspace=self.ws.identity(), profile="fixture")
        return shell, engine, task

    async def held_job(self, docker):
        """An open seat starts a real background job and keeps thinking.

        Returns the job's running container and when it was first seen running."""
        class Slow:
            async def generate(self, messages, tools, settings):
                if settings.prior_turns == 0:
                    command = f"sleep {LATE}; echo late > late.txt"
                    yield ModelEvent("tool", call=ToolCall("shell.start", {"command": command}))
                else:
                    await asyncio.sleep(120)
                yield ModelEvent("done")

        shell, engine, task = self.seat(Slow(), docker)
        running = asyncio.create_task(engine.run(task))
        self.addCleanup(running.cancel)
        await self.until(lambda: shell.jobs, 30, "the background job to start")
        deadline = monotonic() + 30
        while monotonic() < deadline:
            found = [identity for identity, state in await asyncio.to_thread(self.mine) if state == "running"]
            if found:
                return shell, running, found, monotonic()
            await asyncio.sleep(0.05)
        self.fail("the job's container never ran")

    async def test_hold_stops_a_real_background_container_and_an_independent_client_sees_it_gone(self):
        shell, running, found, seen = await self.held_job(DOCKER)
        self.assertEqual(len(found), 1)
        [identity] = found
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 30)
        settled = monotonic() - seen
        self.assertLess(settled, LATE - 1, "the hold settled too late for the write check to mean anything")
        self.assertEqual(shell.jobs, {})
        self.assertTrue(await asyncio.to_thread(self.gone, identity), "the daemon still has the job's container")
        self.assertEqual(self.blocking(), [])  # removal was confirmed by the daemon, so nothing waits for review
        await asyncio.sleep(seen + LATE + 2 - monotonic())
        self.assertFalse((self.work / "late.txt").exists())  # the job's process really ended
        self.assertEqual(await asyncio.to_thread(self.mine), [])
        self.reconcile_and_clear([])
        print("A hold stopped a real background shell container; an independent Docker client saw it gone "
              "and its later write never landed")

    async def test_refused_removal_under_a_hold_keeps_the_lease_while_the_real_container_runs_on(self):
        shell, running, found, seen = await self.held_job(str(self.wrapper))
        [identity] = found
        name = self.name(identity)
        self.marker.touch()  # from now on the runtime's `rm` is refused; the daemon is untouched
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 30)
        self.assertLess(monotonic() - seen, LATE - 1, "the hold settled too late for the write check to mean anything")
        self.assertFalse((self.work / "late.txt").exists())
        leases = self.blocking()
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("worker", "unverified")])
        self.assertEqual([row[:2] for row in self.refused_removals(name)], [["rm", "--force"]])
        # What "unverified" stands for, seen by an independent client: the container is still running ...
        self.assertEqual(await asyncio.to_thread(self.mine), [(identity, "running")])
        # ... and its write lands after the hold settled.
        await self.until(lambda: (self.work / "late.txt").exists(), LATE + 10, "the container's late write")
        self.assertEqual((self.work / "late.txt").read_text(), "late\n")
        self.daemon("rm", "--force", identity)  # the operator's own cleanup, before signed review
        self.assertTrue(await asyncio.to_thread(self.gone, identity))
        self.reconcile_and_clear(leases)
        print("A refused removal under a hold kept the task lease unverified while the real container "
              "kept running and wrote after the hold")

    async def test_refused_removal_after_a_real_foreground_command_keeps_the_tool_lease_unverified(self):
        calls = {0: (ModelEvent("tool", call=ToolCall("shell.run", {"command": "echo hi"})), ModelEvent("done")),
                 1: (ModelEvent("text", "finished"), ModelEvent("done"))}
        shell, engine, task = self.seat(ScriptedProvider(calls), str(self.wrapper))
        self.marker.touch()
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        [result] = [event["payload"] for event in engine.ledger.events(task) if event["kind"] == "tool_result"]
        self.assertEqual((result["status"], result["code"]), ("error", "ShellUnconfirmed"))
        leases = self.blocking()
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("tool", "unverified")])
        [(identity, state)] = await asyncio.to_thread(self.mine)
        self.assertEqual(state, "exited")  # the command ended, but its container is still on the daemon
        self.assertEqual([row[:2] for row in self.refused_removals(self.name(identity))], [["rm", "--force"]])
        self.daemon("rm", "--force", identity)
        self.assertTrue(await asyncio.to_thread(self.gone, identity))
        # With no hold in effect, signed human review alone settles the lease (since 2026-12-12).
        self.assertEqual(self.submit("reconcile", leases[0]["id"] + ":" + "c" * 64, 1).returncode, 0)
        self.assertEqual(self.blocking(), [])
        print("A refused removal after a real foreground command kept the tool lease unverified "
              "and the exited container listed")

    async def test_hold_mid_real_command_then_signed_review_of_its_lease_resumes_the_same_task(self):
        """Scoreboard row 14's second drill with a real Docker daemon. A hold lands while a
        real shell.run container runs and stops the task; an independent Docker client sees
        that container gone, and its later write never lands. Resuming while held is refused
        and starts nothing. The only blocking lease is the call's own tool lease, the one the
        ledger names. After signed review of that lease and signed clearance the same task
        resumes: the call is recorded, and told to the model, as unknown; it never runs
        again; and the model's next shell.run runs in a new real container and finishes."""
        first = f"echo start >> starts.txt; sleep {LATE}; echo late > late.txt"
        calls = {0: (ModelEvent("tool", call=ToolCall("shell.run", {"command": first})), ModelEvent("done")),
                 1: (ModelEvent("tool", call=ToolCall("shell.run", {"command": "cat /etc/hostname > after.txt"})),
                     ModelEvent("done")),
                 2: (ModelEvent("text", "finished"), ModelEvent("done"))}
        shell, engine, task = self.seat(ScriptedProvider(calls), DOCKER)
        running = asyncio.create_task(engine.run(task))
        self.addCleanup(running.cancel)
        deadline = monotonic() + 30
        found = []
        while not found and monotonic() < deadline:
            if (self.work / "starts.txt").exists():  # the command itself is under way, not only its container
                found = [identity for identity, state in await asyncio.to_thread(self.mine) if state == "running"]
            if not found:
                await asyncio.sleep(0.05)
        self.assertEqual(len(found), 1, "the command's container never ran")
        [identity], seen = found, monotonic()
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 30)
        self.assertLess(monotonic() - seen, LATE - 1, "the hold settled too late for the write check to mean anything")
        self.assertTrue(await asyncio.to_thread(self.gone, identity), "the daemon still has the command's container")
        [named] = [event["payload"] for event in engine.ledger.events(task) if event["kind"] == LEASE_EVENT]
        leases = self.blocking()
        self.assertEqual([(lease["id"], lease["lane"], lease["status"]) for lease in leases],
                         [(named["lease"], "tool", "unverified")])
        # Held and unreviewed: resuming is refused before it reaches the call, and nothing starts.
        with self.assertRaises(GovernanceHeld):
            await engine.run(task)
        self.assertEqual(engine.ledger.get(task)["state"], "RUNNING")
        self.assertEqual(await asyncio.to_thread(self.mine), [])
        await asyncio.sleep(seen + LATE + 2 - monotonic())
        self.assertFalse((self.work / "late.txt").exists())  # the command's process really ended
        self.reconcile_and_clear(leases)
        row = await engine.run(task, generation=self.gate.open_generation()["generation"])
        events = engine.ledger.events(task)
        self.assertEqual(row["state"], "COMPLETE", [e["payload"] for e in events if e["kind"] == "failure"])
        results = [event["payload"] for event in events if event["kind"] == "tool_result"]
        self.assertEqual([(result["name"], result["status"]) for result in results],
                         [("shell.run", "unknown"), ("shell.run", "ok")])
        self.assertEqual(results[0], {"name": "shell.run", "operation": named["operation"], "status": "unknown",
                                      "reason": UNKNOWN_OUTCOME})
        told = [json.loads(message["content"]) for turn in saved_turns(events) for message in turn
                if message["role"] == "tool"]
        self.assertEqual(told[0], {"name": "shell.run", "status": "unknown", "reason": UNKNOWN_OUTCOME})
        self.assertEqual(told[1]["status"], "ok")
        self.assertEqual((self.work / "starts.txt").read_text(), "start\n")  # the interrupted call ran once
        self.assertFalse((self.work / "late.txt").exists())
        # Docker names a container's host after its id, so the second command ran in a new container.
        hostname = (self.work / "after.txt").read_text().strip()
        self.assertRegex(hostname, r"\A[0-9a-f]{12}\Z")
        self.assertNotEqual(hostname, identity[:12])
        self.assertEqual(await asyncio.to_thread(self.mine), [])
        self.assertEqual(self.blocking(), [])
        self.assertEqual(self.gate.settlement(WorkLease(named["generation"], named["lease"])), "human_reconciled")
        print("A hold stopped a real foreground shell container; after signed review of that call's own lease "
              "the same task resumed, the call was recorded unknown and never ran again, and the next command "
              "ran in a new real container")


if __name__ == "__main__":
    unittest.main()
