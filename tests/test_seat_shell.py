"""Seat shell: Bash in a disposable, networkless container over the bound workspace."""
import asyncio
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_agents import CALLER
from xenteck.shell_tool import LABEL, MAX_INPUT, MAX_JOBS, NETWORK, SCOPE, ShellTool, ShellUnavailable
from xenteck.workspace import Workspace

IMAGE = "fixture/shell@sha256:" + "a" * 64
OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)
FAKE = '''#!{python}
import json, os, sys
args = sys.argv[1:]
while args and (args[0] == "--config" or args[0].startswith("--host=")):
    args = args[2:] if args[0] == "--config" else args[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[0] == "ps" and "--format" in args and os.path.exists({ps!r}):
    sys.stdout.write(open({ps!r}).read())
if args[0] == "run":
    mount = next(a for a in args if a.startswith("type=bind,src=") and ",dst=/workspace," in a)
    os.chdir(mount.split(",")[1][len("src="):])
    os.execv("/bin/bash", ["/bin/bash", "-c", args[-1]])
'''


def shell_call(command):
    return ModelEvent("tool", call=ToolCall("shell.run", {"command": command}))


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.log = self.root / "docker.log"
        self.docker = self.root / "docker"
        self.ps = self.root / "ps.txt"
        self.docker.write_text(FAKE.format(python=sys.executable, log=str(self.log), ps=str(self.ps)))
        self.docker.chmod(0o755)
        self.sock = self.root / "docker.sock"
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.sock))
        self.addCleanup(server.close)

    def shell(self, **options):
        return ShellTool(self.ws, IMAGE, docker=str(self.docker), socket=str(self.sock), **options)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def removed(self):
        runs = [args[args.index("--name") + 1] for args in self.calls() if args[0] == "run"]
        removals = [args[-1] for args in self.calls() if args[:2] == ["rm", "--force"]]
        return runs, removals


class Policy(Base):
    def test_refuses_root_unpinned_images_and_bad_limits(self):
        for options in ({"uid": 0}, {"gid": 0}, {"seconds": 0}, {"seconds": 3_601}, {"output_bytes": 10}):
            with self.assertRaises(ValueError, msg=options):
                self.shell(**options)
        for image in ("python:3.12-slim", "", None, "sha256:" + "a" * 63, "sha256:" + "A" * 64, "latest@sha256:x"):
            with self.assertRaises(ValueError):
                ShellTool(self.ws, image, docker=str(self.docker), socket=str(self.sock))
        with self.assertRaises(ValueError):
            ShellTool(self.ws, IMAGE, docker="docker", socket=str(self.sock))
        for runtime in ("runc", "kata", "", "runsc --privileged"):
            with self.assertRaises(ValueError):
                self.shell(runtime=runtime)
        self.assertIn("--runtime=runsc", self.shell(runtime="runsc").argv("x", self.root, "true"))
        self.assertFalse(any(a.startswith("--runtime") for a in self.shell().argv("x", self.root, "true")))
        # A local image id is as immutable as a repository digest (a seat image built here).
        ShellTool(self.ws, "sha256:" + "b" * 64, docker=str(self.docker), socket=str(self.sock))

    def test_container_is_networkless_and_sees_only_the_workspace(self):
        (self.work / ".git").mkdir()
        (self.work / ".ssh").mkdir()
        (self.work / ".env").write_text("SECRET=1")
        shell = self.shell(uid=1234, gid=2345)
        argv = shell.argv("xenteck-shell-x", self.root / "cfg", "make test")
        self.assertEqual(argv[-3:], [IMAGE, "-c", "make test"])
        self.assertNotIn("--rm", argv)
        for flag in (NETWORK, "--cap-drop=ALL", "--read-only", "--security-opt=no-new-privileges",
                     "--pull=never", "--user=1234:2345", "--workdir=/workspace", "--label", LABEL + "=v1",
                     "--env=PYTHONPYCACHEPREFIX=/tmp/pycache"):
            self.assertIn(flag, argv)
        self.assertEqual(NETWORK, "--network=none")
        mounts = [argv[i + 1] for i, item in enumerate(argv) if item == "--mount"]
        root = str(self.work.resolve())
        self.assertEqual(mounts, [
            f"type=bind,src={root},dst=/workspace,bind-propagation=rprivate",
            f"type=bind,src={root}/.git,dst=/workspace/.git,readonly,bind-propagation=rprivate",
            "type=tmpfs,dst=/workspace/.ssh,tmpfs-size=65536",
            "type=bind,src=/dev/null,dst=/workspace/.env,readonly",
        ])
        self.assertFalse(any("docker.sock" in mount for mount in mounts))
        for bad in ("", "   ", "echo \0 hi", "x" * 20_000):
            with self.assertRaises(ValueError):
                shell.argv("xenteck-shell-x", self.root / "cfg", bad)
        (self.work / ".git").rmdir()
        (self.work / ".git").symlink_to(self.root)
        with self.assertRaises(ShellUnavailable):
            shell.argv("xenteck-shell-x", self.root / "cfg", "ls")

    def test_open_seat_runs_the_shell_without_asking_and_a_plain_grant_still_asks(self):
        provider = ScriptedProvider({0: (shell_call("echo built > out.txt; echo done"), ModelEvent("done")),
                                     1: (ModelEvent("text", text="finished"), ModelEvent("done"))})
        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), self.shell().spec()]), workspace=self.ws.identity())
        task = engine.ledger.create("build it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        [result] = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual(json.loads(result["content"]),
                         {"exit_code": 0, "timed_out": False, "truncated": False, "output": "done\n"})
        self.assertEqual((self.work / "out.txt").read_text(), "built\n")
        guarded = Engine(Ledger(self.root / "b.sqlite"),
                         ProviderRegistry({"fixture": ScriptedProvider({0: (shell_call("ls"), ModelEvent("done"))})}),
                         Broker([self.shell().spec()]), workspace=self.ws.identity())
        task = guarded.ledger.create("look", scopes=("files:read", SCOPE), workspace=self.ws.identity(),
                                     profile="fixture")
        self.assertEqual(asyncio.run(guarded.run(task))["state"], "WAITING_APPROVAL")

    def test_runtime_offers_the_shell_only_when_an_image_is_configured(self):
        with patch("shutil.which", return_value=str(self.docker)):
            _, engine = build_runtime(self.root / "a.sqlite", self.ws, None, shell_image=IMAGE, shell_seconds=45)
            self.assertEqual(engine.broker.specs["shell.run"].timeout, 75)
            self.assertEqual(engine.broker.specs["shell.run"].handler.__self__.output_bytes, 1_024)
            _, opened = build_runtime(self.root / "o.sqlite", self.ws, None, shell_image=IMAGE, seat_budget="open")
            self.assertEqual(opened.broker.specs["shell.run"].handler.__self__.output_bytes, 49_152)
            self.assertIn(SCOPE, open_seat_scopes(engine))
            with self.assertRaises(ValueError):
                build_runtime(self.root / "b.sqlite", None, None, shell_image=IMAGE)
        _, plain = build_runtime(self.root / "c.sqlite", self.ws, None)
        self.assertNotIn("shell.run", plain.broker.specs)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        with self.assertRaises(ValueError):
            build_runtime(self.root / "d.sqlite", self.ws, None, shell_seconds=10)
        with patch("shutil.which", return_value=None), self.assertRaises(ValueError):
            build_runtime(self.root / "e.sqlite", self.ws, None, shell_image=IMAGE)


class TypedArguments(Base):
    def test_shell_takes_an_optional_integer_timeout_and_strict_types(self):
        from xenteck.policy import ToolSpec
        spec = self.shell(seconds=60).spec()
        self.assertEqual(spec.schema()["parameters"], {
            "type": "object", "additionalProperties": False, "required": ["command"],
            "properties": {"command": {"type": "string"},
                           "timeout": {"type": "integer", "minimum": 0, "maximum": 60}}})
        broker = Broker([spec])
        scopes = ("files:read", SCOPE)
        for arguments, outcome in (({"command": "ls"}, "ask"), ({"command": "ls", "timeout": 5}, "ask"),
                                   ({"command": "ls", "timeout": "5"}, "deny"), ({"command": "ls", "timeout": True}, "deny"),
                                   ({"command": "ls", "timeout": 61}, "deny"), ({"command": "ls", "timeout": -1}, "deny"),
                                   ({"timeout": 5}, "deny"), ({"command": "ls", "extra": "x"}, "deny"),
                                   ({"command": 7}, "deny")):
            decision, _ = broker.evaluate(ToolCall("shell.run", arguments), scopes)
            self.assertEqual(decision.outcome, outcome, arguments)
        for bad in ({"types": {"ghost": "integer"}}, {"types": {"command": "float"}}, {"optional": frozenset({"ghost"})}):
            with self.assertRaises(ValueError):
                ToolSpec("x.y", "x", {"command": 9}, "s", "ask", spec.handler, **bad)
        flag = ToolSpec("x.flag", "x", {"on": 1}, "s", "allow", spec.handler, types={"on": "boolean"})
        self.assertTrue(flag.accepts({"on": False}))
        self.assertFalse(flag.accepts({"on": 0}))
        self.assertEqual(flag.schema()["parameters"]["properties"], {"on": {"type": "boolean"}})

    def test_model_chosen_timeout_cuts_a_command_short(self):
        provider = ScriptedProvider({0: (ModelEvent("tool", call=ToolCall("shell.run", {"command": "echo a; sleep 20",
                                                                                      "timeout": 1})),
                                         ModelEvent("done")),
                                     1: (ModelEvent("text", text="finished"), ModelEvent("done"))})
        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([self.shell().spec()]), workspace=self.ws.identity())
        task = engine.ledger.create("try", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        [result] = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual(json.loads(result["content"])["timed_out"], True)
        with self.assertRaises(ValueError):
            asyncio.run(self.shell(seconds=5).run("ls", timeout=6))
        print("The model passed an integer timeout to the shell and the call stopped at it")


class Lifecycle(Base):
    def test_failures_come_back_as_results_and_long_output_keeps_both_ends(self):
        result = asyncio.run(self.shell().run("echo oops >&2; exit 3"))
        self.assertEqual(result, {"exit_code": 3, "timed_out": False, "truncated": False, "output": "oops\n"})
        result = asyncio.run(self.shell(output_bytes=1_024).run("printf 'A%.0s' {1..3000}; printf 'Z%.0s' {1..600}"))
        self.assertTrue(result["truncated"])
        self.assertTrue(result["output"].startswith("A" * 512))
        self.assertTrue(result["output"].endswith("Z" * 512))
        self.assertIn("[... 2576 bytes omitted ...]", result["output"])
        runs, removals = self.removed()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs, removals)

    def test_timeout_and_cancel_both_remove_the_container(self):
        result = asyncio.run(self.shell(seconds=1).run("echo started; sleep 20"))
        self.assertEqual((result["exit_code"], result["timed_out"], result["output"]), (None, True, "started\n"))

        async def cancelled():
            running = asyncio.create_task(self.shell().run("sleep 20"))
            await asyncio.sleep(0.5)
            running.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await running

        asyncio.run(cancelled())
        runs, removals = self.removed()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs, removals)

    def test_first_command_sweeps_containers_whose_owner_died(self):
        from xenteck.shell_tool import OWNER, owner
        self.assertEqual(owner().split(":")[0], str(os.getpid()))
        argv = self.shell().argv("xenteck-shell-x", self.root / "cfg", "ls")
        self.assertIn(OWNER + "=" + owner(), argv)
        self.ps.write_text(f"dead 999999999:12\nlive {owner()}\nold \nreused {os.getpid()}:1\n")
        shell = self.shell()
        asyncio.run(shell.run("true"))
        asyncio.run(shell.run("true"))
        swept = [args[-1] for args in self.calls() if args[:2] == ["rm", "--force"] and not args[-1].startswith("xenteck-")]
        self.assertEqual(swept, ["dead", "old", "reused"])
        print("The first shell command removed containers left by dead owners and kept a live worker's")

    def test_missing_socket_is_an_operator_problem(self):
        shell = ShellTool(self.ws, IMAGE, docker=str(self.docker), socket=str(self.root / "absent.sock"))
        with self.assertRaises(ShellUnavailable):
            asyncio.run(shell.run("ls"))
        self.assertEqual(self.calls(), [])


class Jobs(Base):
    """Background jobs: shell.start, shell.output and shell.stop."""

    def assert_cleaned(self, launched):
        # A job killed at once may never log its own "run" line, but its removal is always logged.
        runs, removals = self.removed()
        self.assertEqual(len(set(removals)), launched)
        self.assertLessEqual(set(runs), set(removals))

    def run_as(self, task, coroutine):
        async def scoped():
            token = CALLER.set((task, None))
            try:
                return await coroutine()
            finally:
                CALLER.reset(token)
        return scoped()

    def test_job_runs_in_background_and_output_is_read_in_pieces(self):
        shell = self.shell()

        async def scenario():
            started = await shell.start("echo one; sleep 1; echo two; exit 4")
            self.assertEqual(started["running"], True)
            job = started["job"]
            await asyncio.sleep(0.5)
            early = await shell.output(job)
            final = await shell.output(job, wait=10)
            again = await shell.output(job)
            return early, final, again

        early, final, again = asyncio.run(self.run_as("t1", scenario))
        self.assertEqual((early["running"], early["output"]), (True, "one\n"))
        self.assertEqual((final["running"], final["exit_code"], final["timed_out"], final["output"]),
                         (False, 4, False, "two\n"))
        self.assertEqual(again["output"], "")
        self.assert_cleaned(1)
        print("A background shell job ran while the seat kept working and its output was read in pieces")

    def test_seat_types_into_a_running_job_and_reads_the_replies(self):
        shell = self.shell()

        async def scenario():
            job = (await shell.start("read a; echo got:$a; read b; echo got:$b"))["job"]
            first = await shell.input(job, "one\n")
            second = await shell.input(job, "two\n")
            replies = await shell.output(job, wait=10)
            fed = (await shell.start("cat"))["job"]
            await shell.input(fed, "piped\n", close=True)
            ended = await shell.output(fed, wait=10)
            return first, second, replies, ended

        first, second, replies, ended = asyncio.run(self.run_as("t1", scenario))
        self.assertEqual((first["written"], first["closed"], second["written"]), (4, False, 4))
        self.assertEqual((replies["running"], replies["exit_code"], replies["output"]),
                         (False, 0, "got:one\ngot:two\n"))
        self.assertEqual((ended["running"], ended["exit_code"], ended["output"]), (False, 0, "piped\n"))
        runs = [args for args in self.calls() if args[0] == "run"]
        self.assertTrue(all("--interactive" in args for args in runs))
        self.assert_cleaned(2)
        print("The seat typed lines into a running job and read its replies")

    def test_input_refuses_finished_foreign_and_oversized_jobs_and_shell_run_has_no_input(self):
        shell = self.shell()

        async def scenario():
            done = (await shell.start("true"))["job"]
            await shell.output(done, wait=10)
            with self.assertRaisesRegex(ValueError, "no longer reading input"):
                await shell.input(done, "late\n")
            live = (await shell.start("sleep 30"))["job"]
            for bad in ("x" * (MAX_INPUT + 1), "nul\0"):
                with self.assertRaises(ValueError):
                    await shell.input(live, bad)
            with self.assertRaises(ValueError):
                await shell.input(live, "x", close="yes")
            closed = await shell.input(live, "", close=True)
            with self.assertRaisesRegex(ValueError, "no longer reading input"):
                await shell.input(live, "again\n")
            await shell.release("t1")
            return live, closed

        live, closed = asyncio.run(self.run_as("t1", scenario))
        self.assertEqual((closed["written"], closed["closed"]), (0, True))

        async def stranger():
            with self.assertRaisesRegex(ValueError, "no such job"):
                await shell.input(live, "hello\n")

        asyncio.run(self.run_as("t2", stranger))
        asyncio.run(shell.run("cat"))  # stdin is closed: cat ends at once instead of waiting
        run_args = [args for args in self.calls() if args[0] == "run"][-1]
        self.assertNotIn("--interactive", run_args)

    def test_stop_removes_the_container_and_jobs_are_capped_per_task(self):
        shell = self.shell()

        async def scenario():
            jobs = [(await shell.start("sleep 30"))["job"] for _ in range(MAX_JOBS)]
            with self.assertRaises(ValueError):
                await shell.start("sleep 30")
            stopped = await shell.stop(jobs[0])
            replacement = await shell.start("sleep 30")
            await shell.release("t1")
            return stopped, replacement

        stopped, replacement = asyncio.run(self.run_as("t1", scenario))
        self.assertEqual((stopped["running"], stopped["stopped"]), (False, True))
        self.assertNotIn("exit_code", stopped)
        self.assertTrue(replacement["job"].startswith("job-"))
        self.assert_cleaned(MAX_JOBS + 1)
        self.assertEqual(shell.jobs, {})

    def test_jobs_belong_to_the_task_that_started_them(self):
        shell = self.shell()

        async def scenario():
            job = (await self.run_as("t1", lambda: shell.start("sleep 30")))["job"]
            other = (await self.run_as("t2", lambda: shell.start("sleep 30")))["job"]
            with self.assertRaises(ValueError):
                await self.run_as("t2", lambda: shell.output(job))
            with self.assertRaises(ValueError):
                await self.run_as("t2", lambda: shell.stop(job))
            with self.assertRaises(ValueError):
                await shell.start("ls")  # no running task at all
            await shell.release("t1")
            self.assertEqual(list(shell.jobs), [other])
            self.assertTrue((await self.run_as("t2", lambda: shell.output(other)))["running"])
            await shell.release("t2")

        asyncio.run(scenario())
        self.assert_cleaned(2)

    def test_a_finished_run_stops_the_jobs_it_left_running(self):
        shell = self.shell()
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("shell.start", {"command": "sleep 3; echo late > late.txt"})),
                ModelEvent("done")),
            1: (ModelEvent("text", text="finished"), ModelEvent("done"))})
        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), shell.spec(), *shell.job_specs()]), workspace=self.ws.identity())
        engine.releases.append(shell.release)
        task = engine.ledger.create("build it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        [result] = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual(result["status"], "ok")
        self.assertTrue(json.loads(result["content"])["running"])
        self.assertEqual(shell.jobs, {})
        self.assert_cleaned(1)
        import time
        time.sleep(3.5)
        self.assertFalse((self.work / "late.txt").exists())

    def test_cancelling_the_task_stops_its_jobs(self):
        shell = self.shell()

        class Slow:
            async def generate(self, messages, tools, settings):
                if settings.prior_turns == 0:
                    yield ModelEvent("tool", call=ToolCall("shell.start", {"command": "sleep 30"}))
                else:
                    await asyncio.sleep(30)
                yield ModelEvent("done")

        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": Slow()}),
                        Broker([*self.ws.specs(), shell.spec(), *shell.job_specs()]), workspace=self.ws.identity())
        engine.releases.append(shell.release)
        task = engine.ledger.create("build it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")

        async def scenario():
            running = asyncio.create_task(engine.run(task))
            for _ in range(100):
                await asyncio.sleep(0.05)
                if shell.jobs:
                    break
            await asyncio.sleep(0.3)
            engine.ledger.cancel(task)
            return await asyncio.wait_for(running, 10)

        self.assertEqual(asyncio.run(scenario())["state"], "CANCELLED")
        self.assertEqual(shell.jobs, {})
        self.assert_cleaned(1)

    def test_runtime_offers_jobs_with_the_shell(self):
        with patch("shutil.which", return_value=str(self.docker)):
            _, engine = build_runtime(self.root / "a.sqlite", self.ws, None, shell_image=IMAGE)
        for name in ("shell.start", "shell.output", "shell.stop", "shell.input"):
            self.assertEqual(engine.broker.specs[name].scope, SCOPE)
        self.assertIn("shell.input", engine.broker.specs)

        def shell_releases(runtime):  # subagents register a release of their own
            return [r for r in runtime.releases if isinstance(getattr(r, "__self__", None), ShellTool)]

        self.assertEqual(len(shell_releases(engine)), 1)
        _, plain = build_runtime(self.root / "c.sqlite", self.ws, None)
        self.assertNotIn("shell.start", plain.broker.specs)
        self.assertEqual(shell_releases(plain), [])


@unittest.skipUnless(os.getenv("XENTECK_TEST_SANDBOX_IMAGE") and os.path.exists("/var/run/docker.sock"),
                     "requires a preloaded digest-pinned image and local Docker")
class RealDocker(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.image = os.environ["XENTECK_TEST_SANDBOX_IMAGE"]
        self.docker = "/usr/bin/docker"

    def shell(self, **options):
        return ShellTool(self.ws, self.image, docker=self.docker, **options)

    def leftovers(self):
        return subprocess.run([self.docker, "ps", "--all", "--quiet", "--filter", "label=" + LABEL],
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_real_container_writes_the_workspace_and_nothing_else(self):
        (self.work / ".git").mkdir()
        config = self.work / ".git" / "config"
        config.write_bytes(b"[core]\n\tbare = false\n")
        (self.work / ".env").write_text("SECRET=1\n")
        result = asyncio.run(self.shell().run(
            "echo hi > made.txt; id -u; ls /sys/class/net; cat .env; echo '[core] fsmonitor = x' >> .git/config;"
            " echo git=$?; ln -s /etc/passwd leak; echo ok"))
        self.assertEqual(result["exit_code"], 0, result)
        lines = result["output"].splitlines()
        self.assertEqual(lines[0], str(os.getuid()))
        self.assertEqual(lines[1], "lo")
        self.assertNotIn("SECRET=1", result["output"])
        self.assertIn("git=1", lines)
        self.assertEqual(lines[-1], "ok")
        made = self.work / "made.txt"
        self.assertEqual(made.read_text(), "hi\n")
        self.assertEqual(made.stat().st_uid, os.getuid())
        self.assertEqual(config.read_bytes(), b"[core]\n\tbare = false\n")
        self.assertEqual((self.work / ".env").read_text(), "SECRET=1\n")
        with self.assertRaises(Exception):
            asyncio.run(self.ws.read("leak"))
        self.assertEqual(self.leftovers(), "")

    def test_real_timeout_and_open_seat_run_leave_no_container(self):
        from xenteck.shell_tool import OWNER
        subprocess.run([self.docker, "create", "--label", LABEL + "=v1", "--label", OWNER + "=999999999:1",
                        "--name", "xenteck-shell-orphan", self.image, "true"], check=True, capture_output=True)
        result = asyncio.run(self.shell(seconds=3).run("echo started; sleep 60"))
        self.assertEqual((result["timed_out"], result["output"]), (True, "started\n"))
        self.assertEqual(self.leftovers(), "")
        provider = ScriptedProvider({0: (shell_call("python3 -c 'print(6*7)' > answer.txt"), ModelEvent("done")),
                                     1: (ModelEvent("text", text="finished"), ModelEvent("done"))})
        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), self.shell().spec()]), workspace=self.ws.identity(),
                        wall_seconds=120)
        task = engine.ledger.create("build it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual((self.work / "answer.txt").read_text(), "42\n")
        self.assertEqual(self.leftovers(), "")
        print("Open seat ran Bash in a real networkless container, wrote the workspace and left no container")

    def test_real_background_job_writes_the_workspace_and_is_removed_when_the_run_ends(self):
        shell = self.shell(seconds=60)
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("shell.start", {"command": "echo early > early.txt; sleep 50"})),
                ModelEvent("done")),
            1: (shell_call("for i in $(seq 100); do [ -f early.txt ] && break; sleep 0.2; done; cat early.txt"),
                ModelEvent("done")),
            2: (ModelEvent("tool", call=ToolCall("shell.output", {"job": "unknown"})), ModelEvent("done")),
            3: (ModelEvent("text", text="finished"), ModelEvent("done"))})
        engine = Engine(Ledger(self.root / "a.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), shell.spec(), *shell.job_specs()]), workspace=self.ws.identity(),
                        wall_seconds=120)
        engine.releases.append(shell.release)
        task = engine.ledger.create("build it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        results = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual([r["status"] for r in results], ["ok", "ok", "error"])  # an unknown job id is refused
        self.assertEqual(json.loads(results[1]["content"])["output"], "early\n")  # a foreground run saw the job's file
        self.assertEqual((self.work / "early.txt").read_text(), "early\n")
        self.assertEqual(shell.jobs, {})
        self.assertEqual(self.leftovers(), "")
        print("A real background job wrote the workspace and its container was removed when the run ended")

    def test_real_container_job_reads_lines_the_seat_types(self):
        shell = self.shell(seconds=60)

        async def scenario():
            token = CALLER.set(("t1", None))
            try:
                job = (await shell.start("read a; echo got:$a; python3 -c 'print(input()[::-1])'"))["job"]
                await shell.input(job, "hello\n")
                await shell.input(job, "drawer\n", close=True)
                return await shell.output(job, wait=30)
            finally:
                await shell.release("t1")
                CALLER.reset(token)

        result = asyncio.run(scenario())
        self.assertEqual((result["exit_code"], result["output"]), (0, "got:hello\nreward\n"), result)
        self.assertEqual(self.leftovers(), "")
        print("A real container job read the lines the seat typed and was removed")


if __name__ == "__main__":
    unittest.main()
