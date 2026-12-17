"""Hosted seats, OpenAI-compatible (run plan v9, item 19, D1): a keyed HTTPS connection under H1-H5 and H7.

Everything here runs against stand-in HTTPS servers on loopback, each with its own certificate made for the
test, and a made-up key. No real provider is called and no real key exists anywhere in this test.

Pass line: "Hosted seat, OpenAI-compatible: a task ran its tool calls through a stand-in HTTPS provider with a
key from the key file; the key appeared in no ledger event, log line, process argument, seat-tool environment or
room file; plain http, a wrong host, a redirect to another host, a private address, a missing key and a missing
hosted flag were each refused before anything was sent; a hold closed the call."

It is printed once, after the three tests that prove its parts have all passed in the same run.
"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest import mock
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

import xenteck
from xenteck import hosted
from xenteck.cli import add_seat_options, build_runtime, new_task_profile, open_seat_scopes, seat_options, status
from xenteck.ledger import OPEN_SEAT_TURNS
from xenteck.ollama import _wire_name
from xenteck.workspace import Workspace

PASS_LINE = ("Hosted seat, OpenAI-compatible: a task ran its tool calls through a stand-in HTTPS provider with a key "
             "from the key file; the key appeared in no ledger event, log line, process argument, seat-tool "
             "environment or room file; plain http, a wrong host, a redirect to another host, a private address, a "
             "missing key and a missing hosted flag were each refused before anything was sent; a hold closed the "
             "call.")
PUBLIC = "93.184.216.34"  # what the test resolver answers; dial() sends it to the stand-in on loopback
IMAGE = "fixture/seat@sha256:" + "a" * 64
WRITE, SHELL = _wire_name("file.write"), _wire_name("shell.run")

# Stand-in Docker client for the light room's shell: "run" becomes real Bash in the bind-mounted workspace
# with exactly the --env values the shell asked for. Every call logs its arguments and its own environment.
FAKE_DOCKER = '''#!{python}
import json, os, sys
args = sys.argv[1:]
while args and (args[0] == "--config" or args[0].startswith("--host=")):
    args = args[2:] if args[0] == "--config" else args[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps({{"argv": args, "environ": dict(os.environ)}}) + "\\n")
if args and args[0] == "run":
    mount = next(a for a in args if a.startswith("type=bind,src=") and ",dst=/workspace," in a)
    work = mount.split(",")[1][len("src="):]
    os.chdir(work)
    env = {{key: value.replace("/workspace", work, 1) if value.startswith("/workspace") else value
           for key, value in (a[len("--env="):].split("=", 1) for a in args if a.startswith("--env="))}}
    env["PATH"] = "/usr/bin:/bin:/usr/local/bin"
    os.execve("/bin/bash", ["/bin/bash", "-c", args[-1]], env)
'''

# Runs the real CLI in its own process. The only things it changes are where the hosted provider's
# address goes (the stand-in on loopback, trusted by its own certificate) and which Docker socket the
# shell checks (a stand-in socket): the operator's argv is passed through untouched.
WRAPPER = '''
import json, sys
from xenteck import hosted, shell_tool
import xenteck.cli as cli
cfg = json.loads(sys.argv[1])
async def resolver(host):
    return cfg["addresses"]
network = hosted.Network(resolver=resolver, dial=lambda address, port: ("127.0.0.1", cfg["port"]), cafile=cfg["cafile"])
build = cli.build_runtime
def built(*args, **kwargs):
    kwargs["hosted_network"] = network
    return build(*args, **kwargs)
cli.build_runtime = built
start = shell_tool.ShellTool.__init__
def pointed(self, *args, **kwargs):
    kwargs["socket"] = cfg["socket"]
    start(self, *args, **kwargs)
shell_tool.ShellTool.__init__ = pointed
sys.exit(cli.main(cfg["argv"]))
'''


def certificate(folder, name):
    """A self-signed certificate for one DNS name, made for this test only."""
    folder.mkdir(parents=True, exist_ok=True)
    key, cert = folder / f"{name}.key", folder / f"{name}.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                    "-days", "1", "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}"],
                   check=True, capture_output=True)
    return key, cert


def proc_hits(secret):
    """Every process argument list on this machine, and every environment this account may read, that
    holds the secret."""
    needle, hits = secret.encode(), []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        for part in ("cmdline", "environ"):
            try:
                if needle in (entry / part).read_bytes():
                    hits.append(f"{entry.name}/{part}")
            except OSError:
                pass  # gone, or another account's environment
    return hits


def files_with(root, secret, skip=()):
    needle = secret.encode()
    return [str(path) for path in Path(root).rglob("*")
            if path.is_file() and path not in skip and needle in path.read_bytes()]


def reply(message, usage=None):
    body = {"id": "standin", "object": "chat.completion", "choices": [{"index": 0, "message": message,
                                                                       "finish_reason": "stop"}]}
    if usage is not None:
        body["usage"] = usage
    return body


class StandIn:
    """A stand-in HTTPS provider on loopback for one host name.

    mode "script" answers each request with the next reply; "redirect" answers 307 to another host;
    "hang" reads the request and then waits for the bench to close the connection."""

    def __init__(self, key, cert, *, replies=(), mode="script", location=None, secret=None, expect=None):
        self.context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        self.context.load_cert_chain(cert, key)
        self.replies, self.mode, self.location, self.secret = list(replies), mode, location, secret
        self.expect = expect  # a key: any other Authorization is answered 401, as a provider would
        self.connections, self.requests, self.closed, self.hits = 0, [], [], []
        self.holding = threading.Event()
        self.server = self.port = None

    async def start(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0, ssl=self.context,
                                                 ssl_shutdown_timeout=2)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    def thread(self):
        """Serve from a loop of its own (for a CLI run in another process)."""
        loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self.start())
            ready.set()
            loop.run_forever()

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        ready.wait(10)

        def stop():
            asyncio.run_coroutine_threadsafe(self.stop(), loop).result(10)
            loop.call_soon_threadsafe(loop.stop)
            worker.join(10)
            loop.close()
        return stop

    async def serve(self, reader, writer):
        self.connections += 1
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            headers = {}
            for line in lines[1:]:
                if line:
                    name, _, value = line.partition(":")
                    headers[name.strip().lower()] = value.strip()
            body = json.loads(await reader.readexactly(int(headers.get("content-length", "0"))))
            self.requests.append((lines[0], headers, body))
            if self.secret is not None:
                self.hits.extend(proc_hits(self.secret))  # while the bench holds the call open
            if self.mode == "hang":
                self.holding.set()
                await reader.read()  # returns at end of stream: the bench closed the call
                self.closed.append(time.monotonic())
                return
            if self.expect is not None and headers.get("authorization") != "Bearer " + self.expect:
                # A provider may echo part of the key it refused; the bench must never show this body.
                data = json.dumps({"error": {"message": "Incorrect API key provided: "
                                             + headers.get("authorization", "")[-12:]}}).encode()
                writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Type: application/json\r\n"
                             b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(data) + data)
            elif self.mode == "redirect":
                writer.write(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: %s\r\nContent-Length: 0\r\n"
                             b"Connection: close\r\n\r\n" % self.location.encode())
            else:
                data = json.dumps(self.replies[len(self.requests) - 1]).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                             b"Connection: close\r\n\r\n" % len(data) + data)
            await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, ssl.SSLError):
            pass
        finally:
            writer.close()


class Lab:
    """The operator's side of a hosted seat: a workspace, a profile and a key file outside it, a made-up key."""

    def __init__(self, root, host="provider.test"):
        self.root = root
        self.work = root / "work"
        self.work.mkdir()
        self.private = root / "operator"
        self.private.mkdir(mode=0o700)
        self.secret = "made-up-key-" + secrets.token_hex(16)
        self.keys = self.private / "hosted-keys.json"
        self.keys.write_text(json.dumps({"standin": self.secret}))
        self.keys.chmod(0o600)
        self.profile = self.write_profile("profile.json", f"https://{host}/v1/chat/completions")
        self.cert_dir = root / "certs"

    def write_profile(self, name, endpoint, **changes):
        body = {"label": "standin", "endpoint": endpoint, "protocol": "openai", "model": "stand-in-model",
                "key_name": "standin", "caps": {"tokens_per_task": 100_000, "tokens_per_day": 1_000_000}} | changes
        path = self.private / name
        path.write_text(json.dumps(body))
        path.chmod(0o644)
        return path

    def network(self, port, cafile, addresses=(PUBLIC,), dialed=None):
        async def resolver(host):
            return list(addresses)

        def dial(address, _port):
            if dialed is not None:
                dialed.append(address)
            return ("127.0.0.1", port)
        return hosted.Network(resolver=resolver, dial=dial, cafile=str(cafile))

    def runtime(self, network, db="state.sqlite", **options):
        return build_runtime(self.root / db, Workspace(self.work), None, seat_budget="open", hosted=True,
                             hosted_profile=str(self.profile), hosted_keys=str(self.keys), hosted_network=network,
                             **options)

    def task(self, ledger, engine, prompt="say hello"):
        return ledger.create(prompt, profile=new_task_profile(engine, None), max_turns=OPEN_SEAT_TURNS,
                             scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)

    def leaked(self, skip=()):
        return files_with(self.root, self.secret, skip={self.keys, *skip})


def failure(ledger, task):
    return next((e["payload"]["code"] for e in reversed(ledger.events(task)) if e["kind"] == "failure"), "")


class HostedRules(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))

    def tearDown(self):
        self.folder.cleanup()

    def test_profile_and_key_file_rules(self):
        lab = self.lab
        profile = hosted.load_profile(lab.profile)
        self.assertEqual((profile.host, profile.path, profile.protocol, profile.model, profile.key_name),
                         ("provider.test", "/v1/chat/completions", "openai", "stand-in-model", "standin"))
        self.assertEqual(profile.mark(), {"seat": "HOSTED", "provider": "standin", "model": "stand-in-model",
                                          "protocol": "openai", "host": "provider.test",
                                          "caps": {"tokens_per_task": 100_000, "tokens_per_day": 1_000_000}})
        for endpoint, words in (("http://provider.test/v1/chat/completions", "plain http is refused"),
                                ("https://provider.test:8443/v1/chat/completions", "port 443"),
                                ("https://user:pw@provider.test/v1/chat/completions", "user name"),
                                ("https://93.184.216.34/v1/chat/completions", "DNS name"),
                                ("https://localhost/v1/chat/completions", "DNS name"),
                                ("https://provider.test/v1/chat/completions?x=1", "query"),
                                ("https://provider.test/v1/../admin", "plain path")):
            with self.assertRaises(ValueError, msg=endpoint) as caught:
                hosted.load_profile(lab.write_profile("bad.json", endpoint))
            self.assertIn(words, str(caught.exception))
        endpoint = "https://provider.test/v1/chat/completions"
        for changes in ({"protocol": "grpc"}, {"label": "Has Space"}, {"model": "a b"}, {"key_name": "../x"},
                        {"caps": {"tokens_per_task": 10}}, {"caps": {"tokens_per_task": 0, "tokens_per_day": 5}},
                        {"caps": {"tokens_per_task": 9, "tokens_per_day": 5}}, {"extra": 1}):
            with self.assertRaises(ValueError, msg=changes):
                hosted.load_profile(lab.write_profile("bad.json", endpoint, **changes))
        loose = lab.write_profile("loose.json", endpoint)
        loose.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "writable by others"):
            hosted.load_profile(loose)
        inside = lab.work / "profile.json"
        inside.write_text(lab.profile.read_text())
        with self.assertRaisesRegex(ValueError, "outside the workspace"):
            hosted.load_profile(inside, inside=(lab.work,))

        # The key file: the operator's own plain private file outside the workspace; the key itself is never
        # in a message, whatever is wrong.
        self.assertEqual(hosted.read_key(lab.keys, "standin"), lab.secret)
        messages = []
        for name, setup in (("missing", lambda p: None), ("group", lambda p: p.chmod(0o640)),
                            ("link", None), ("inside", None)):
            path = lab.private / f"{name}.json"
            if name == "link":
                path.symlink_to(lab.keys)
            elif name == "inside":
                path = lab.work / "keys.json"
                path.write_text(lab.keys.read_text())
                path.chmod(0o600)
            else:
                path.write_text(lab.keys.read_text())
                path.chmod(0o600)
                setup(path)
            with self.assertRaises(ValueError, msg=name) as caught:
                hosted.read_key(path, "other" if name == "missing" else "standin", inside=(lab.work,))
            messages.append(str(caught.exception))
        with mock.patch("os.geteuid", return_value=os.geteuid() + 1):
            with self.assertRaisesRegex(ValueError, "operator's own"):
                hosted.read_key(lab.keys, "standin")
        bad = lab.private / "bad-keys.json"
        bad.write_text(json.dumps({"standin": lab.secret + " tail", "short": "x"}))
        bad.chmod(0o600)
        for name in ("standin", "short"):
            with self.assertRaises(ValueError) as caught:
                hosted.read_key(bad, name)
            messages.append(str(caught.exception))
        self.assertIn("no key named other", messages[0])
        self.assertIn("readable by others", messages[1])
        self.assertIn("not a link", messages[2])
        self.assertIn("outside the workspace", messages[3])
        self.assertFalse([m for m in messages if lab.secret in m or "made-up-key" in m], messages)
        provider = hosted.provider(lab.profile, lab.keys)
        self.assertNotIn(lab.secret, repr(provider) + repr(vars(provider).get("seat_mark")))

    def test_default_is_unchanged_and_hosted_needs_its_own_flag(self):
        import argparse
        parser = argparse.ArgumentParser()
        add_seat_options(parser)
        options = seat_options(parser.parse_args([]))
        self.assertEqual((options["hosted"], options["hosted_profile"], options["hosted_keys"]), (False, None, None))
        ledger, engine = build_runtime(self.lab.root / "a.sqlite", Workspace(self.lab.work), "local-model",
                                       **options)
        self.assertNotIn(hosted.PROFILE, engine.providers.profiles)
        self.assertEqual(new_task_profile(engine, "local-model"), "local")
        self.assertEqual(engine.providers.resolve("local").port, 11434)  # the loopback Ollama port, as before
        ws = Workspace(self.lab.work)
        for options, words in (({"hosted": True}, "--hosted needs --hosted-profile"),
                               ({"hosted_profile": str(self.lab.profile)}, "pass --hosted"),
                               ({"hosted_keys": str(self.lab.keys)}, "--hosted-keys needs"),
                               ({"hosted": True, "hosted_profile": str(self.lab.profile), "model": "m"}, "not both"),
                               ({"hosted": True, "hosted_profile": str(self.lab.profile), "model_port": 9}, "--model-port")):
            model = options.pop("model", None)
            with self.assertRaises(ValueError, msg=options) as caught:
                build_runtime(self.lab.root / "b.sqlite", ws, model, **options)
            self.assertIn(words, str(caught.exception))


class HostedSeat(unittest.TestCase):
    parts = set()

    @classmethod
    def tearDownClass(cls):
        if cls.parts == {"ran", "refused", "held"}:
            print(PASS_LINE)

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))

    def tearDown(self):
        self.folder.cleanup()

    def test_a_task_runs_its_tool_calls_through_a_stand_in_https_provider(self):
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        calls = [{"id": "c1", "type": "function", "function": {"name": WRITE, "arguments": json.dumps(
                     {"path": "hosted.txt", "text": "written through the hosted seat\n"})}},
                 {"id": "c2", "type": "function", "function": {"name": SHELL, "arguments": json.dumps(
                     {"command": "env > env-seen.txt; echo the seat tool ran"})}}]
        standin = StandIn(key, cert, secret=lab.secret, replies=[
            reply({"role": "assistant", "content": None, "tool_calls": calls},
                  {"prompt_tokens": 120, "completion_tokens": 30}),
            reply({"role": "assistant", "content": "Wrote hosted.txt and ran the shell."},
                  {"prompt_tokens": 200, "completion_tokens": 12})])
        bindir = lab.root / "bin"
        bindir.mkdir()
        docker_log = lab.root / "docker.jsonl"
        (bindir / "docker").write_text(FAKE_DOCKER.format(python=sys.executable, log=str(docker_log)))
        (bindir / "docker").chmod(0o755)
        daemon = socket.socket(socket.AF_UNIX)
        daemon.bind(str(lab.root / "docker.sock"))
        self.addCleanup(daemon.close)
        stop = standin.thread()
        self.addCleanup(stop)
        argv = ["--db", str(lab.root / "state.sqlite"), "--workspace", str(lab.work), "--seat-budget", "open",
                "--shell-image", IMAGE, "--hosted-profile", str(lab.profile), "--hosted-keys", str(lab.keys),
                "--hosted", "start", "--open-seat", "Write hosted.txt, then run env in the shell"]
        config = {"argv": argv, "addresses": [PUBLIC], "port": standin.port, "cafile": str(cert),
                  "socket": str(lab.root / "docker.sock")}
        source = str(Path(xenteck.__file__).resolve().parents[1])
        env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONUNBUFFERED"}}
        env.update(PATH=f"{bindir}:{env.get('PATH', '/usr/bin:/bin')}", PYTHONPATH=source)
        done = subprocess.run([sys.executable, "-c", WRAPPER, json.dumps(config)], env=env, cwd=lab.root,
                              capture_output=True, timeout=120)
        out, err = done.stdout.decode(), done.stderr.decode()
        self.assertEqual(done.returncode, 0, err[-2000:])
        result = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(result["state"], "COMPLETE", out)
        self.assertEqual(result["profile"], hosted.PROFILE)
        self.assertEqual(result["seat"], {"seat": "HOSTED", "provider": "standin", "model": "stand-in-model",
                                          "protocol": "openai", "host": "provider.test",
                                          "caps": {"tokens_per_task": 100_000, "tokens_per_day": 1_000_000}})
        self.assertEqual((result["usage"]["prompt_tokens"], result["usage"]["output_tokens"]), (320, 42))

        # What reached the stand-in: the profile's path and host, the key from the key file, the seat's brief.
        self.assertEqual(len(standin.requests), 2)
        for line, headers, body in standin.requests:
            self.assertEqual(line, "POST /v1/chat/completions HTTP/1.1")
            self.assertEqual(headers["host"], "provider.test")
            self.assertEqual(headers["authorization"], "Bearer " + lab.secret)
            self.assertEqual(body["model"], "stand-in-model")
            self.assertIn("Model: hosted. You are stand-in-model at the provider standin",
                          body["messages"][0]["content"])
        self.assertEqual([m.get("tool_call_id") for m in standin.requests[1][2]["messages"] if m["role"] == "tool"],
                         ["call_2_0", "call_2_1"])
        self.assertEqual((lab.work / "hosted.txt").read_text(), "written through the hosted seat\n")

        # The record: the HOSTED mark before the first call, the tool results, and no key anywhere in it.
        ledger, _ = build_runtime(lab.root / "state.sqlite", Workspace(lab.work), None)
        task = result["id"]
        events = ledger.events(task)
        kinds = [e["kind"] for e in events]
        self.assertLess(kinds.index(hosted.SEAT_EVENT), kinds.index("model_usage"))
        ran = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual([(r["name"], r["status"]) for r in ran], [("file.write", "ok"), ("shell.run", "ok")])
        self.assertIn("the seat tool ran", ran[1]["content"])
        self.assertNotIn(lab.secret, json.dumps(events))
        self.assertNotIn(lab.secret, json.dumps(status(ledger, task)))
        # The seat tool's environment (inside the shell, and the Docker client the bench started): no key.
        seen = (lab.work / "env-seen.txt").read_text()
        self.assertIn("HOME=/tmp", seen)
        self.assertNotIn(lab.secret, seen)
        launches = [json.loads(line) for line in docker_log.read_text().splitlines()]
        self.assertTrue(any(entry["argv"][0] == "run" for entry in launches))
        self.assertNotIn(lab.secret, docker_log.read_text())
        # Process arguments and environments while the call was open, the CLI's output (its log lines),
        # and every file under the lab (state database, workspace, logs): no key, except in the key file.
        self.assertEqual(standin.hits, [])
        self.assertNotIn(lab.secret, out + err)
        self.assertNotIn(lab.secret, " ".join(argv) + json.dumps(config))
        self.assertEqual(lab.leaked(), [])
        print("A hosted-seat task ran its tool calls through a stand-in HTTPS provider with a made-up key from the "
              "key file, and the key was found only in the key file and the Authorization header")
        type(self).parts.add("ran")

    def test_refused_before_anything_was_sent(self):
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        other_key, other_cert = certificate(lab.cert_dir, "other.test")
        elsewhere_key, elsewhere_cert = certificate(lab.cert_dir, "elsewhere.test")
        refusals = {}

        async def main():
            good = StandIn(key, cert, replies=[reply({"role": "assistant", "content": "hi"})])
            impostor = StandIn(other_key, other_cert, replies=[reply({"role": "assistant", "content": "hi"})])
            redirecting = StandIn(key, cert, mode="redirect", location="https://elsewhere.test/v1/chat/completions")
            elsewhere = StandIn(elsewhere_key, elsewhere_cert, replies=[reply({"role": "assistant", "content": "x"})])
            for server in (good, impostor, redirecting, elsewhere):
                await server.start()
            try:
                # Refused before any state is opened or any connection made.
                cases = {"plain http": dict(hosted_profile=str(lab.write_profile(
                             "http.json", "http://provider.test/v1/chat/completions")), hosted=True),
                         "missing key": dict(hosted_profile=str(lab.write_profile(
                             "nokey.json", "https://provider.test/v1/chat/completions", key_name="absent")), hosted=True),
                         "missing hosted flag": dict(hosted_profile=str(lab.profile))}
                for name, options in cases.items():
                    try:
                        build_runtime(lab.root / f"{name}.sqlite", Workspace(lab.work), None,
                                      hosted_keys=str(lab.keys), hosted_network=lab.network(good.port, cert),
                                      **options)
                        refusals[name] = None
                    except ValueError as exc:
                        refusals[name] = str(exc)
                # Refused at the call: a private address (never dialled), a server that is not the named host
                # (TLS refuses before the request), and a redirect (never followed).
                dialed = []
                for name, network in (("private address", lab.network(good.port, cert, ["10.20.30.40"], dialed)),
                                      ("wrong host", lab.network(impostor.port, cert)),
                                      ("redirect", lab.network(redirecting.port, cert))):
                    ledger, engine = lab.runtime(network, db=f"{name}.sqlite")
                    task = lab.task(ledger, engine)
                    row = await engine.run(task)
                    events = ledger.events(task)
                    refusals[name] = (row["state"], failure(ledger, task),
                                      [e["kind"] for e in events].count("model_usage"),
                                      lab.secret in json.dumps(events))
                return good, impostor, redirecting, elsewhere, dialed
            finally:
                for server in (good, impostor, redirecting, elsewhere):
                    await server.stop()

        good, impostor, redirecting, elsewhere, dialed = asyncio.run(main())
        self.assertIn("plain http is refused", refusals["plain http"] or "")
        self.assertIn("no key named absent", refusals["missing key"] or "")
        self.assertIn("pass --hosted", refusals["missing hosted flag"] or "")
        self.assertEqual(refusals["private address"][:3], (
            "FAILED", "provider failed: HostedRefused: the provider's host provider.test resolves to an address "
                      "that is not public; nothing was sent", 0))
        self.assertEqual(dialed, [])
        self.assertEqual(good.connections, 0)  # nothing reached the provider in any of the cases above
        self.assertEqual(refusals["wrong host"][:3], (
            "FAILED", "provider failed: HostedRefused: the server is not provider.test: its certificate is not valid "
                      "for that name; nothing was sent", 0))
        self.assertEqual(impostor.requests, [])
        self.assertEqual(refusals["redirect"][:2], (
            "FAILED", "provider failed: HostedRefused: the provider at provider.test answered with a redirect, "
                      "which is never followed; nothing was sent anywhere else"))
        self.assertEqual(len(redirecting.requests), 1)
        self.assertEqual(elsewhere.connections, 0)
        self.assertFalse([name for name, value in refusals.items() if type(value) is tuple and value[3]])
        self.assertFalse([text for text in refusals.values() if type(text) is str and self.lab.secret in text])
        self.assertEqual(lab.leaked(), [])
        print("Plain http, a server that is not the named host, a redirect to another host, a private address, a "
              "missing key and a missing --hosted flag were each refused; none sent the request on, none "
              "recorded the key")
        type(self).parts.add("refused")

    @unittest.skipIf(Ed25519PrivateKey is None, "the approval extra is not installed")
    def test_a_hold_closes_the_call(self):
        from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        control = lab.root / "control"
        control.mkdir(mode=0o700)
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        system = "c" * 32
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *(k.public_key().public_bytes_raw() for k in keys))

        def signed(action, detail, signer):
            current = gate.open_generation()["generation"]
            command = ControlCommand(system, current, action, detail, uuid4().hex, int(time.time()) + 45)
            return command, keys[signer].sign(command.signable())

        async def main():
            standin = StandIn(key, cert, mode="hang")
            await standin.start()
            try:
                # A short call limit, so a bench that failed to close the call would still end this test.
                ledger, engine = lab.runtime(lab.network(standin.port, cert), governance=gate, model_seconds=20)
                task = lab.task(ledger, engine)
                runner = asyncio.create_task(engine.run(task))
                deadline = time.monotonic() + 20
                while not standin.holding.is_set() and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                self.assertTrue(standin.holding.is_set(), "the call never reached the stand-in")
                held_at = time.monotonic()
                gate.submit(*signed("trigger", "threshold_reached", 0))
                with self.assertRaises(GovernanceHeld):
                    await asyncio.wait_for(runner, 15)
                deadline = time.monotonic() + 5
                while not standin.closed and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                # While held, a new run sends nothing.
                with self.assertRaises(GovernanceHeld):
                    await engine.run(task)
                return ledger, task, standin, held_at
            finally:
                await standin.stop()

        async def late():
            # A hold that commits after the engine's own check but before the request is written (here,
            # while the provider's name is being resolved) is caught by the last check: nothing is sent.
            standin = StandIn(key, cert, replies=[reply({"role": "assistant", "content": "too late"})])
            await standin.start()
            try:
                base = lab.network(standin.port, cert)

                async def resolver(host):
                    gate.submit(*signed("trigger", "threshold_reached", 0))
                    return await base.resolver(host)
                network = hosted.Network(resolver=resolver, dial=base.dial, cafile=base.cafile)
                ledger, engine = lab.runtime(network, db="late.sqlite", governance=gate, model_seconds=20)
                task = lab.task(ledger, engine)
                with self.assertRaises(GovernanceHeld):
                    await engine.run(task)
                return standin
            finally:
                await standin.stop()

        ledger, task, standin, held_at = asyncio.run(main())
        self.assertEqual(len(standin.closed), 1, "the bench did not close the held call")
        self.assertLess(standin.closed[0] - held_at, 5)
        self.assertEqual((standin.connections, len(standin.requests)), (1, 1))
        self.assertNotIn(lab.secret, json.dumps(ledger.events(task)))
        for lease in gate.open_generation()["blocking"]:
            if lease["status"] == "unverified":
                gate.submit(*signed("reconcile", lease["id"] + ":" + "d" * 64, 1))
        gate.submit(*signed("clear", "human_clearance", 1))
        quiet = asyncio.run(late())
        self.assertEqual(quiet.requests, [])
        self.assertEqual(lab.leaked(), [])
        print("A hold closed a hosted call the provider was holding open; a hold that landed just before a request "
              "was written stopped it unsent; a run while held sent nothing")
        type(self).parts.add("held")


if __name__ == "__main__":
    unittest.main()
