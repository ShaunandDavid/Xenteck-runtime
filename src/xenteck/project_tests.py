"""Run explicitly selected Python unit tests on the operator's local isolated daemon.

This is an operator CLI, not a tool available to models or to the web service.
"""
import argparse
import asyncio
import codecs
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from uuid import uuid4

from . import governed_surface
from .governance import GovernanceHeld
from .execution_receipt import (
    ExecutionReceipt, backend_binding, compare_receipts, read_receipt, review_receipts, search_receipts, socket_identity,
)
from .sandbox import PythonSyntaxSandbox, SandboxUnavailable
from .workspace import Workspace

MAX_FILES = 64
MAX_OUTPUT = 16_384
LABEL = "org.xenteck.purpose=project-tests"
_PATH = r"(?:[A-Za-z_][A-Za-z0-9_]*/)*[A-Za-z_][A-Za-z0-9_]*\.py"
_TEST_PATH = re.compile(r"tests/test_[A-Za-z0-9_]+\.py")
_BOOTSTRAP = """
import errno, os, sys, unittest
if os.geteuid() != 65534 or set(os.listdir('/sys/class/net')) != {'lo'}:
    raise SystemExit(78)
for path in ('/tmp/xenteck-read-only-probe', '/fixture/xenteck-read-only-probe'):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        if exc.errno != errno.EROFS:
            raise SystemExit(78) from None
    else:
        os.close(fd)
        raise SystemExit(78)
with open('/proc/self/status') as status:
    fields = dict(line.rstrip().split(':', 1) for line in status if ':' in line)
if int(fields['CapEff'], 16) or fields['NoNewPrivs'].strip() != '1':
    raise SystemExit(78)
sys.path[:0] = ['/fixture', '/fixture/src']
suite = unittest.defaultTestLoader.discover('/fixture/tests', pattern='test_*.py')
if suite.countTestCases() == 0:
    print('No tests discovered.', file=sys.stderr)
    raise SystemExit(2)
raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
"""


_CASE_LIMIT = 16
_CASE = re.compile(r"(test_[A-Za-z0-9_]+)\.([A-Za-z_][A-Za-z0-9_]*)\.(test_[A-Za-z0-9_]+)", re.ASCII)
# Keep the legacy bootstrap unchanged, including its review fingerprint.
# The focused variant shares the exact same isolation probes.
_CASE_BOOTSTRAP = "import importlib.util, types\n" + _BOOTSTRAP.split("suite = ", 1)[0] + """
def unavailable():
    print('A selected test case is absent or invalid; no selected methods ran.', file=sys.stderr)
    raise SystemExit(2)

names = sys.argv[1:]
if not names:
    unavailable()
modules, pending = {}, []
for name in names:
    module_name, cls_name, test_name = name.split('.')
    if module_name not in modules:
        path = '/fixture/tests/' + module_name + '.py'
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            unavailable()
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            unavailable()
        modules[module_name] = module
    candidate = vars(modules[module_name]).get(cls_name)
    if (not isinstance(candidate, type) or not issubclass(candidate, unittest.TestCase)
            or candidate.__module__ != module_name
            or not isinstance(vars(candidate).get(test_name), types.FunctionType)):
        unavailable()
    pending.append((candidate, test_name))

# Validate the full list before beginning a run. Do not call load_tests,
# discover other modules or resolve a path through a user-supplied loader.
suite = unittest.TestSuite(cls(method) for cls, method in pending)
raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
"""


def is_project_test_path(path):
    return _TEST_PATH.fullmatch(path) is not None


def validate_project_test_paths(paths):
    if not paths or len(paths) > MAX_FILES or len(set(paths)) != len(paths):
        raise ValueError("provide 1–64 distinct Python files")
    if any(len(path) > 256 or not re.fullmatch(_PATH, path) for path in paths):
        raise ValueError("only relative Python paths with import-safe names are accepted")
    if not any(is_project_test_path(path) for path in paths):
        raise ValueError("select at least one tests/test_*.py file")


def normalize_project_test_cases(cases):
    if (not isinstance(cases, tuple) or len(cases) > _CASE_LIMIT
            or any(not isinstance(case, str) or len(case) > 180 or not _CASE.fullmatch(case)
                   for case in cases) or len(set(cases)) != len(cases)):
        raise ValueError("choose up to sixteen distinct cases as test_module.TestClass.test_method")
    return tuple(sorted(cases))


class ProjectTests(PythonSyntaxSandbox):
    def __init__(self, executable, socket, image, timeout=15.0, *, cases=()):
        super().__init__(executable, socket, image, timeout)
        object.__setattr__(self, "_cases", normalize_project_test_cases(cases))

    def __setattr__(self, name, value):
        if name == "_cases":
            raise AttributeError("case selection is immutable")
        super().__setattr__(name, value)

    def __delattr__(self, name):
        if name == "_cases":
            raise AttributeError("case selection is immutable")
        super().__delattr__(name)

    @property
    def cases(self):
        return self._cases

    def _bootstrap(self):
        return _CASE_BOOTSTRAP if self.cases else _BOOTSTRAP

    async def snapshot(self, workspace: Workspace, paths):
        validate_project_test_paths(paths)
        if any(f"tests/{case.split('.', 1)[0]}.py" not in paths for case in self.cases):
            raise ValueError("include the exact selected test module file in the reviewed snapshot")
        files = {path: (await workspace.read(path)).encode("utf-8") for path in sorted(paths)}
        manifest = {
            "runner": sha256((LABEL + self._bootstrap()).encode()).hexdigest(),
            "image": self.image,
            "timeout": self.timeout,
            "workspace": workspace.identity(),
            "files": {path: sha256(data).hexdigest() for path, data in files.items()},
        }
        if self.cases:
            manifest["cases"] = list(self.cases)
        digest = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        return manifest, digest, files

    def create_command(self, name, staged):
        return self.base() + [
            "create", *self._container_options(name, staged), "--label", LABEL, "--ipc=none",
            "--ulimit", "cpu=10:11", "--ulimit", "nofile=128:128", "--ulimit", "core=0:0",
            "--workdir=/fixture", self.image, "-I", "-B", "-u", "-c", self._bootstrap(), *self.cases,
        ]

    @staticmethod
    async def docker(args, limit, *, on_output=None):
        proc = await asyncio.create_subprocess_exec(
            *args, env={}, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            output = bytearray()
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace") if on_output else None
            while chunk := await proc.stdout.read(2048):
                if len(output) + len(chunk) > limit:
                    raise SandboxUnavailable("container output exceeded its limit")
                output.extend(chunk)
                if decoder and (text := decoder.decode(chunk)):
                    await on_output(text)
            if decoder and (text := decoder.decode(b"", final=True)):
                await on_output(text)
            return await proc.wait(), bytes(output)
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.communicate()

    async def cleanup(self, name, *, container_id=None):
        async with asyncio.timeout(5):
            _, _ = await self.docker(self.base() + ["rm", "--force", container_id or name], 4096)
            code, result = await self.docker(self.base() + [
                "ps", "--all", "--quiet", "--filter", f"name=^/{name}$"], 4096)
            if code or result.strip():
                raise SandboxUnavailable(f"could not verify container removal: {name}")
            if container_id is not None:
                code, remaining = await self.docker(self.base() + [
                    "ps", "--all", "--quiet", "--no-trunc", "--filter", f"id={container_id}"], 4096)
                if code or remaining.strip():
                    raise SandboxUnavailable("could not verify removal of the exact test container ID")

    async def run_tests(self, workspace, paths, approved_digest, *, on_output=None, receipt_dir=None, fence=None):
        """Run an approved snapshot; a trusted async observer may receive bounded text."""
        _, digest, files = await self.snapshot(workspace, paths)
        if digest != approved_digest:
            raise ValueError("approval does not match this input snapshot; preview again")
        extra = {"fence": fence} if fence is not None else {}
        if receipt_dir is None:
            return await self._run_approved(files, digest, on_output, **extra)
        receipt = ExecutionReceipt(receipt_dir, workspace, digest)

        async def observe(text):
            receipt.observe(text)
            if on_output is not None:
                await on_output(text)

        try:
            result = await self._run_approved(files, digest, observe, receipt, **extra)
        except asyncio.CancelledError:
            receipt.finish("cancelled")
            raise
        except Exception:
            receipt.finish("error")
            raise
        receipt.finish({0: "passed", 1: "failed", 2: "no_tests"}[result["exit_code"]])
        return result

    async def _run_approved(self, files, digest, on_output, receipt=None, *, fence=None):
        try:
            endpoint = socket_identity(self.socket)
        except OSError:
            raise SandboxUnavailable("configured Docker socket is not available") from None
        name = "xenteck-" + (receipt.run_id if receipt else uuid4().hex)
        with tempfile.TemporaryDirectory(prefix="xt-tests-") as directory:
            stage = Path(directory)
            stage.chmod(0o755)
            for path, data in files.items():
                dest = stage / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                for parent in dest.parents:
                    if parent == stage:
                        break
                    parent.chmod(0o755)
                dest.write_bytes(data)
                dest.chmod(0o444)

            container_id = None
            try:
                async with asyncio.timeout(self.timeout):
                    if fence is not None:
                        fence.check()
                    code, created = await self.docker(self.create_command(name, stage), 4096)
                    if code:
                        raise SandboxUnavailable("Docker refused the pinned test container")
                    if receipt or fence is not None:
                        identity = created.splitlines()[-1:]  # Docker prints the full ID on the last line.
                        if not identity or not re.fullmatch(rb"[0-9a-f]{64}", identity[0]):
                            raise SandboxUnavailable("Docker did not return a full container identifier")
                        if socket_identity(self.socket) != endpoint:
                            raise SandboxUnavailable("Docker socket changed before the run could be bound")
                        container_id = identity[0].decode("ascii")
                        if receipt:
                            receipt.bind(container_id, endpoint)
                    if fence is not None:
                        fence.check()
                    _, output = await self.docker(self.base() + ["start", "--attach", container_id if fence is not None else name], MAX_OUTPUT,
                                                  on_output=on_output)
                    code, status = await self.docker(self.base() + [
                        "inspect", "--type=container", "--format={{.State.Status}} {{.State.ExitCode}}",
                        container_id if fence is not None else name], 4096)
                    if code or status.strip() not in {b"exited 0", b"exited 1", b"exited 2"}:
                        raise SandboxUnavailable("container did not return an expected test exit status")
                    return {"snapshot": digest, "exit_code": int(status.strip()[-1:]),
                            "output": output.decode("utf-8", errors="replace")}
            except TimeoutError:
                raise SandboxUnavailable("project tests exceeded the time limit") from None
            except BrokenPipeError:
                raise
            except OSError:
                raise SandboxUnavailable("could not start the configured Docker executable") from None
            finally:
                try:
                    if fence is not None and socket_identity(self.socket) != endpoint:
                        raise SandboxUnavailable("test backend changed before cleanup")
                    await self.cleanup(name, **({"container_id": container_id} if fence is not None else {}))
                    if fence is not None and container_id is not None:
                        if socket_identity(self.socket) != endpoint:
                            raise SandboxUnavailable("test backend changed before cleanup readback")
                        fence.local_cleanup_confirmed()
                except (OSError, TimeoutError) as exc:
                    raise SandboxUnavailable(f"could not verify container removal: {name}") from exc


async def _write_event(fd, event):
    """Use a nonblocking fd so a slow pipe reader cannot hold the container open."""
    data = memoryview((json.dumps(event, ensure_ascii=True) + "\n").encode("ascii"))
    loop = asyncio.get_running_loop()
    while data:
        try:
            count = os.write(fd, data)
        except BlockingIOError:
            writable = loop.create_future()

            def ready():
                if not writable.done():
                    writable.set_result(None)

            loop.add_writer(fd, ready)
            try:
                await writable
            finally:
                loop.remove_writer(fd)
        else:
            if not count:
                raise BrokenPipeError("stream closed")
            data = data[count:]


def _stream_cli(runner, workspace, paths, digest, receipt_dir, *, gate=None, generation=None):
    fd = sys.stdout.fileno()
    blocking = os.get_blocking(fd)
    os.set_blocking(fd, False)

    async def on_output(text):
        # Each JSON record fits within Linux PIPE_BUF even with escaped Unicode.
        for offset in range(0, len(text), 240):
            await _write_event(fd, {"type": "output", "text": text[offset:offset + 240]})

    async def finish(event):
        async with asyncio.timeout(3):
            await _write_event(fd, event)

    async def run():
        async def invoke(fence):
            return await runner.run_tests(workspace, paths, digest, on_output=on_output, receipt_dir=receipt_dir,
                                          **({"fence": fence} if fence else {}))
        result = await governed_surface.run(gate, "terminal", invoke, generation=generation)
        await finish({"type": "result", "snapshot": result["snapshot"], "exit_code": result["exit_code"]})
        return result["exit_code"]

    try:
        try:
            return asyncio.run(run())
        except (BrokenPipeError, TimeoutError):
            return 2
        except (OSError, ValueError, SandboxUnavailable, GovernanceHeld) as exc:
            asyncio.run(finish({"type": "error", "message": str(exc), "exit_code": 2}))
            return 2
        except KeyboardInterrupt:
            asyncio.run(finish({"type": "cancelled", "exit_code": 130}))
            return 130
    except (BrokenPipeError, TimeoutError):
        return 2
    finally:
        os.set_blocking(fd, blocking)


async def observe_incomplete(receipt_dir, status, executable, socket):
    if status["state"] != "incomplete":
        return {"state": "not_required"}
    binding = backend_binding(receipt_dir, status["run_id"])
    if binding is None:
        return {"state": "unbound"}
    if not executable or not Path(executable).is_absolute() or not Path(socket).is_absolute():
        raise ValueError("configure an absolute Docker executable and socket")
    try:
        if socket_identity(socket) != binding["endpoint_sha256"]:
            return {"state": "unknown", "reason": "endpoint_changed"}
        identity = binding["container_id"]
        template = ('[{{json .Id}},{{json .Name}},{{json .State.Status}},'
                    '{{json (index .Config.Labels "org.xenteck.purpose")}}]')
        async with asyncio.timeout(3):
            code, output = await ProjectTests.docker(
                [executable, "--host=unix://" + socket, "container", "inspect",
                 "--format", template, identity], 4096)
        if socket_identity(socket) != binding["endpoint_sha256"]:
            return {"state": "unknown", "reason": "endpoint_changed"}
        if code:
            return {"state": "unknown", "reason": "container_not_observed"}
        projected = json.loads(output)
        if not isinstance(projected, list) or len(projected) != 4:
            return {"state": "unknown", "reason": "invalid_backend_response"}
        observed_id, name, state, purpose = projected
        if (observed_id != identity or name != "/xenteck-" + status["run_id"]
                or purpose != "project-tests"
                or state not in ("created", "running", "paused", "restarting", "exited", "dead", "removing")):
            return {"state": "unknown", "reason": "identity_mismatch"}
        return {"state": "observed", "container_state": state}
    except (OSError, ValueError, TypeError, SandboxUnavailable, TimeoutError):
        return {"state": "unknown", "reason": "observation_unavailable"}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "recipe":
        from .test_recipe import main as recipe_main
        return recipe_main(argv[1:], runner_type=ProjectTests, launch=main)
    if argv and argv[0] == "verify-stream":
        from .stream_receipt import verify_stream

        parser = argparse.ArgumentParser(prog="xenteck project-tests verify-stream",
                                         description="Match a private JSONL transcript to a saved test receipt")
        parser.add_argument("receipt_dir")
        parser.add_argument("transcript")
        args = parser.parse_args(argv[1:])
        try:
            print(json.dumps(verify_stream(args.receipt_dir, args.transcript, max_output=MAX_OUTPUT),
                             sort_keys=True))
            return 0
        except (ValueError, OSError, RecursionError):
            parser.exit(2, "Could not verify the private stream against the completed receipt.\n")
    if argv and argv[0] == "compare-receipts":
        parser = argparse.ArgumentParser(prog="xenteck project-tests compare-receipts",
                                         description="Compare two recorded test runs offline")
        parser.add_argument("store")
        parser.add_argument("before")
        parser.add_argument("after")
        args = parser.parse_args(argv[1:])
        try:
            print(json.dumps(compare_receipts(args.store, args.before, args.after), sort_keys=True))
            return 0
        except (ValueError, OSError) as exc:
            parser.exit(2, f"{exc}\n")
    if argv and argv[0] == "search-receipts":
        parser = argparse.ArgumentParser(prog="xenteck project-tests search-receipts",
                                         description="Search metadata in an absolute private test receipt store")
        parser.add_argument("store")
        parser.add_argument("--snapshot", help="Exact recorded snapshot SHA-256")
        parser.add_argument("--state", choices=("passed", "failed", "no_tests", "error",
                                               "cancelled", "incomplete", "unknown"))
        parser.add_argument("--limit", type=int, default=12)
        parser.add_argument("--cursor", help="Continuation from the same unchanged search")
        args = parser.parse_args(argv[1:])
        try:
            data = search_receipts(args.store, snapshot=args.snapshot, state=args.state,
                                   limit=args.limit, cursor=args.cursor)
            print(json.dumps(data, sort_keys=True))
            return 0
        except ValueError as exc:
            parser.exit(2, f"{exc}\n")
        except OSError:
            parser.exit(2, "Could not read the selected private receipt store.\n")
    if argv and argv[0] == "receipts":
        parser = argparse.ArgumentParser(prog="xenteck project-tests receipts",
                                         description="List metadata from a private local test receipt store")
        parser.add_argument("store")
        parser.add_argument("--limit", type=int, default=12)
        args = parser.parse_args(argv[1:])
        try:
            print(json.dumps(review_receipts(args.store, args.limit), sort_keys=True))
            return 0
        except (ValueError, OSError) as exc:
            parser.exit(2, f"{exc}\n")
    if argv and argv[0] == "status":
        parser = argparse.ArgumentParser(prog="xenteck project-tests status")
        parser.add_argument("receipt_dir")
        parser.add_argument("--observe-docker", action="store_true",
                            help="Read the exact bound container for an incomplete receipt")
        parser.add_argument("--docker", default=shutil.which("docker"))
        parser.add_argument("--socket", default="/var/run/docker.sock")
        args = parser.parse_args(argv[1:])
        try:
            status = read_receipt(args.receipt_dir)
            if args.observe_docker:
                status["backend_observation"] = asyncio.run(observe_incomplete(
                    args.receipt_dir, status, args.docker, args.socket))
            print(json.dumps(status, sort_keys=True))
            return 0
        except (ValueError, OSError) as exc:
            parser.exit(2, f"{exc}\n")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    governed_surface.add_options(parser, epoch=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--socket", default="/var/run/docker.sock")
    parser.add_argument("--docker", default=shutil.which("docker"))
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--approve", metavar="SNAPSHOT_SHA256")
    parser.add_argument("--receipt-dir", help="Create a new private run receipt directory outside the workspace")
    parser.add_argument("--stream", action="store_true", help="Emit JSONL output and final status for an approved run")
    parser.add_argument("--case", action="append", default=[], metavar="MODULE.CLASS.METHOD",
                        help="Only run this exact unittest case; include its tests/test_*.py file (repeatable)")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    if (args.stream or args.receipt_dir is not None) and args.approve is None:
        parser.error("--stream and --receipt-dir require an approved snapshot")

    if args.approve is not None and not args.docker:
        parser.error("Docker executable is unavailable")
    try:
        workspace = Workspace(args.workspace)
        runner = ProjectTests(args.docker or "/nonexistent/xenteck-preview-does-not-run-docker",
                              args.socket, args.image, args.timeout, cases=tuple(args.case))
        if args.approve is None:
            manifest, digest, _ = asyncio.run(runner.snapshot(workspace, args.paths))
            print(json.dumps({"manifest": manifest, "snapshot": digest}, indent=2))
            return 0
        gate = governed_surface.selected_gate(args.governance_config, outside=workspace.root)
        if args.stream:
            return _stream_cli(runner, workspace, args.paths, args.approve, args.receipt_dir, gate=gate,
                               generation=args.governance_generation)

        async def invoke(fence):
            return await runner.run_tests(workspace, args.paths, args.approve, receipt_dir=args.receipt_dir,
                                          **({"fence": fence} if fence else {}))

        result = asyncio.run(governed_surface.run(gate, "terminal", invoke, generation=args.governance_generation))
    except (OSError, ValueError, SandboxUnavailable, GovernanceHeld) as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Project test run cancelled.\n")
    # JSON escapes terminal control codes in untrusted test output.
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
