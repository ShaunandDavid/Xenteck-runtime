"""Operator-owned, networkless container validation. Not registered as a model tool."""
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import re
import stat
import tempfile
from uuid import uuid4

from .workspace import Workspace

_LIMIT = 8_192
_CHECK = """
import ast, json, os
if os.geteuid() != 65534 or set(os.listdir('/sys/class/net')) != {'lo'}:
    raise SystemExit('isolation preflight failed')
try:
    fd = os.open('/xenteck-root-probe', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except OSError:
    pass
else:
    os.close(fd)
    raise SystemExit('root filesystem unexpectedly writable')
try:
    with open('/fixture/source.py', 'rb') as src:
        ast.parse(src.read(), filename='source.py')
except SyntaxError as exc:
    print(json.dumps({'valid': False, 'line': exc.lineno, 'column': exc.offset}))
else:
    print(json.dumps({'valid': True}))
"""


class SandboxUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class PythonSyntaxSandbox:
    executable: str
    socket: str
    image: str
    timeout: float = 15.0

    def __post_init__(self):
        if not Path(self.executable).is_absolute() or not Path(self.socket).is_absolute():
            raise ValueError("configure an absolute Docker executable and socket")
        if not re.fullmatch(r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}", self.image):
            raise ValueError("configure a preloaded, digest-pinned image")
        if not 1 <= self.timeout <= 60:
            raise ValueError("invalid sandbox timeout")

    def base(self):
        return [self.executable, "--host=unix://" + self.socket]

    def _container_options(self, name, staged):
        if not re.fullmatch(r"xenteck-[0-9a-f]{32}", name):
            raise ValueError("invalid container name")
        if not Path(staged).is_absolute() or any(mark in str(staged) for mark in (",", "\n", "\r")):
            raise ValueError("invalid staging directory")
        return [
            "--name", name, "--pull=never", "--init",
            "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=32", "--memory=128m", "--cpus=0.5", "--user=65534:65534",
            "--log-driver=none", "--entrypoint=/usr/local/bin/python",
            "--mount", f"type=bind,src={staged},dst=/fixture,readonly,bind-propagation=rprivate",
        ]

    def command(self, name, staged):
        return self.base() + ["run", "--rm", *self._container_options(name, staged),
                              self.image, "-I", "-B", "-c", _CHECK]

    async def _remove(self, name):
        try:
            proc = await asyncio.create_subprocess_exec(*self.base(), "rm", "-f", name,
                env={}, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
        except OSError:
            pass

    async def check(self, workspace: Workspace, path: str):
        if not path.endswith(".py"):
            raise ValueError("only Python files are supported")
        try:
            if not stat.S_ISSOCK(Path(self.socket).stat().st_mode):
                raise SandboxUnavailable("configured Docker socket is not available")
        except OSError:
            raise SandboxUnavailable("configured Docker socket is not available") from None
        source = await workspace.read(path)
        container = "xenteck-" + uuid4().hex
        with tempfile.TemporaryDirectory(prefix="xt-syntax-") as stage:
            # Container UID can read only this dedicated directory and exact fixture source.
            Path(stage).chmod(0o755)
            fixture = Path(stage) / "source.py"
            fixture.write_bytes(source.encode("utf-8"))
            fixture.chmod(0o444)
            try:
                proc = await asyncio.create_subprocess_exec(*self.command(container, Path(stage)),
                    env={}, stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            except OSError:
                raise SandboxUnavailable("could not start the configured Docker executable") from None
            try:
                async with asyncio.timeout(self.timeout):
                    data = bytearray()
                    while chunk := await proc.stdout.read(2048):
                        data.extend(chunk)
                        if len(data) > _LIMIT:
                            raise SandboxUnavailable("sandbox result exceeded its limit")
                    if await proc.wait():
                        raise SandboxUnavailable("container did not complete the isolation check")
                output = json.loads(data)
                if not isinstance(output.get("valid"), bool):
                    raise SandboxUnavailable("invalid sandbox result")
                return output
            except TimeoutError:
                raise SandboxUnavailable("container validation exceeded its time limit") from None
            except (UnicodeError, json.JSONDecodeError):
                raise SandboxUnavailable("invalid sandbox result") from None
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.communicate()
                await self._remove(container)


def main():
    import argparse
    import shutil

    parser = argparse.ArgumentParser(description="Check Python syntax in a configured local container")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--socket", default="/var/run/docker.sock")
    parser.add_argument("--docker", default=shutil.which("docker"))
    parser.add_argument("path")
    args = parser.parse_args()
    if not args.docker:
        parser.error("Docker executable is unavailable")
    try:
        result = asyncio.run(PythonSyntaxSandbox(args.docker, args.socket, args.image).check(
            Workspace(args.workspace), args.path))
    except (OSError, SandboxUnavailable, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
