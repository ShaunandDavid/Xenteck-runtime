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
import stat
import sys
import tempfile
from uuid import uuid4

from .execution_receipt import ExecutionReceipt, read_receipt
from .sandbox import PythonSyntaxSandbox, SandboxUnavailable
from .workspace import Workspace

MAX_FILES = 64
MAX_OUTPUT = 16_384
LABEL = "org.xenteck.purpose=project-tests"
_PATH = r"(?:[A-Za-z_][A-Za-z0-9_]*/)*[A-Za-z_][A-Za-z0-9_]*\.py"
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


class ProjectTests(PythonSyntaxSandbox):
    async def snapshot(self, workspace: Workspace, paths):
        if not paths or len(paths) > MAX_FILES or len(set(paths)) != len(paths):
            raise ValueError("provide 1–64 distinct Python files")
        if any(len(path) > 256 or not re.fullmatch(_PATH, path) for path in paths):
            raise ValueError("only relative Python paths with import-safe names are accepted")
        if not any(re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", path) for path in paths):
            raise ValueError("select at least one tests/test_*.py file")
        files = {path: (await workspace.read(path)).encode("utf-8") for path in sorted(paths)}
        manifest = {
            "runner": sha256((LABEL + _BOOTSTRAP).encode()).hexdigest(),
            "image": self.image,
            "timeout": self.timeout,
            "workspace": workspace.identity(),
            "files": {path: sha256(data).hexdigest() for path, data in files.items()},
        }
        digest = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        return manifest, digest, files

    def create_command(self, name, staged):
        return self.base() + [
            "create", *self._container_options(name, staged), "--label", LABEL, "--ipc=none",
            "--ulimit", "cpu=10:11", "--ulimit", "nofile=128:128", "--ulimit", "core=0:0",
            "--workdir=/fixture", self.image, "-I", "-B", "-u", "-c", _BOOTSTRAP,
        ]

    async def docker(self, args, limit, *, on_output=None):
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

    async def cleanup(self, name):
        async with asyncio.timeout(5):
            _, _ = await self.docker(self.base() + ["rm", "--force", name], 4096)
            code, result = await self.docker(self.base() + [
                "ps", "--all", "--quiet", "--filter", f"name=^/{name}$"], 4096)
            if code or result.strip():
                raise SandboxUnavailable(f"could not verify container removal: {name}")

    async def run_tests(self, workspace, paths, approved_digest, *, on_output=None, receipt_dir=None):
        """Run an approved snapshot; a trusted async observer may receive bounded text."""
        _, digest, files = await self.snapshot(workspace, paths)
        if digest != approved_digest:
            raise ValueError("approval does not match this input snapshot; preview again")
        if receipt_dir is None:
            return await self._run_approved(files, digest, on_output)
        receipt = ExecutionReceipt(receipt_dir, workspace, digest)

        async def observe(text):
            receipt.observe(text)
            if on_output is not None:
                await on_output(text)

        try:
            result = await self._run_approved(files, digest, observe)
        except asyncio.CancelledError:
            receipt.finish("cancelled")
            raise
        except Exception:
            receipt.finish("error")
            raise
        receipt.finish({0: "passed", 1: "failed", 2: "no_tests"}[result["exit_code"]])
        return result

    async def _run_approved(self, files, digest, on_output):
        try:
            if not stat.S_ISSOCK(Path(self.socket).stat().st_mode):
                raise OSError()
        except OSError:
            raise SandboxUnavailable("configured Docker socket is not available") from None
        name = "xenteck-" + uuid4().hex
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

            try:
                async with asyncio.timeout(self.timeout):
                    code, _ = await self.docker(self.create_command(name, stage), 4096)
                    if code:
                        raise SandboxUnavailable("Docker refused the pinned test container")
                    _, output = await self.docker(self.base() + ["start", "--attach", name], MAX_OUTPUT,
                                                  on_output=on_output)
                    code, status = await self.docker(self.base() + [
                        "inspect", "--type=container", "--format={{.State.Status}} {{.State.ExitCode}}", name], 4096)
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
                    await self.cleanup(name)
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


def _stream_cli(runner, workspace, paths, digest, receipt_dir):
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
        result = await runner.run_tests(workspace, paths, digest, on_output=on_output, receipt_dir=receipt_dir)
        await finish({"type": "result", "snapshot": result["snapshot"], "exit_code": result["exit_code"]})
        return result["exit_code"]

    try:
        try:
            return asyncio.run(run())
        except (BrokenPipeError, TimeoutError):
            return 2
        except (OSError, ValueError, SandboxUnavailable) as exc:
            asyncio.run(finish({"type": "error", "message": str(exc), "exit_code": 2}))
            return 2
        except KeyboardInterrupt:
            asyncio.run(finish({"type": "cancelled", "exit_code": 130}))
            return 130
    except (BrokenPipeError, TimeoutError):
        return 2
    finally:
        os.set_blocking(fd, blocking)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "status":
        parser = argparse.ArgumentParser(prog="xenteck project-tests status")
        parser.add_argument("receipt_dir")
        args = parser.parse_args(argv[1:])
        try:
            print(json.dumps(read_receipt(args.receipt_dir), sort_keys=True))
            return 0
        except (ValueError, OSError) as exc:
            parser.exit(2, f"{exc}\n")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--socket", default="/var/run/docker.sock")
    parser.add_argument("--docker", default=shutil.which("docker"))
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--approve", metavar="SNAPSHOT_SHA256")
    parser.add_argument("--receipt-dir", help="Create a new private run receipt directory outside the workspace")
    parser.add_argument("--stream", action="store_true", help="Emit JSONL output and final status for an approved run")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    if (args.stream or args.receipt_dir is not None) and args.approve is None:
        parser.error("--stream and --receipt-dir require an approved snapshot")

    if not args.docker:
        parser.error("Docker executable is unavailable")
    try:
        workspace = Workspace(args.workspace)
        runner = ProjectTests(args.docker, args.socket, args.image, args.timeout)
        if args.approve is None:
            manifest, digest, _ = asyncio.run(runner.snapshot(workspace, args.paths))
            print(json.dumps({"manifest": manifest, "snapshot": digest}, indent=2))
            return 0
        if args.stream:
            return _stream_cli(runner, workspace, args.paths, args.approve, args.receipt_dir)
        result = asyncio.run(runner.run_tests(workspace, args.paths, args.approve, receipt_dir=args.receipt_dir))
    except (OSError, ValueError, SandboxUnavailable) as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Project test run cancelled.\n")
    # JSON escapes terminal control codes in untrusted test output.
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
