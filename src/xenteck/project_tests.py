"""Run explicitly selected Python unit tests on the operator's local isolated daemon.

This is an operator CLI, not a tool available to models or to the web service.
"""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import stat
import tempfile
from uuid import uuid4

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

    async def docker(self, args, limit):
        proc = await asyncio.create_subprocess_exec(
            *args, env={}, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            output = bytearray()
            while chunk := await proc.stdout.read(2048):
                output.extend(chunk)
                if len(output) > limit:
                    raise SandboxUnavailable("container output exceeded its limit")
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

    async def run_tests(self, workspace, paths, approved_digest):
        _, digest, files = await self.snapshot(workspace, paths)
        if digest != approved_digest:
            raise ValueError("approval does not match this input snapshot; preview again")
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
                    _, output = await self.docker(self.base() + ["start", "--attach", name], MAX_OUTPUT)
                    code, status = await self.docker(self.base() + [
                        "inspect", "--type=container", "--format={{.State.Status}} {{.State.ExitCode}}", name], 4096)
                    if code or status.strip() not in {b"exited 0", b"exited 1", b"exited 2"}:
                        raise SandboxUnavailable("container did not return an expected test exit status")
                    return {"snapshot": digest, "exit_code": int(status.strip()[-1:]),
                            "output": output.decode("utf-8", errors="replace")}
            except TimeoutError:
                raise SandboxUnavailable("project tests exceeded the time limit") from None
            except OSError:
                raise SandboxUnavailable("could not start the configured Docker executable") from None
            finally:
                try:
                    await self.cleanup(name)
                except (OSError, TimeoutError) as exc:
                    raise SandboxUnavailable(f"could not verify container removal: {name}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--socket", default="/var/run/docker.sock")
    parser.add_argument("--docker", default=shutil.which("docker"))
    parser.add_argument("--timeout", type=float, default=20)
    parser.add_argument("--approve", metavar="SNAPSHOT_SHA256")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    if not args.docker:
        parser.error("Docker executable is unavailable")
    try:
        workspace = Workspace(args.workspace)
        runner = ProjectTests(args.docker, args.socket, args.image, args.timeout)
        if args.approve is None:
            manifest, digest, _ = asyncio.run(runner.snapshot(workspace, args.paths))
            print(json.dumps({"manifest": manifest, "snapshot": digest}, indent=2))
            return 0
        result = asyncio.run(runner.run_tests(workspace, args.paths, args.approve))
    except (OSError, ValueError, SandboxUnavailable) as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Project test run cancelled.\n")
    # JSON escapes terminal control codes in untrusted test output.
    print(json.dumps(result))
    return result["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
