"""Read-only prerequisite report for the disposable two-file browser rehearsal."""
import argparse
from html.parser import HTMLParser
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys

_PORTS = (8876, 8878)
_MIN_SCRATCH = 32 * 1024 * 1024
_UI_ASSET = re.compile(r"/console/assets/[a-zA-Z0-9_.-]{1,140}\.(?:js|css)")


def _file(path):
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _load(path, limit):
    if not _file(path):
        raise ValueError("missing or invalid file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("file is too large")
    return data


class _BuiltAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.references = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "script":
            self.references.append(values.get("src", ""))
        elif tag == "link" and values.get("rel") in {"stylesheet", "modulepreload"}:
            self.references.append(values.get("href", ""))


def console_matches(web):
    try:
        dom = _BuiltAssets()
        dom.feed(_load(web / "dist" / "index.html", 65_536).decode())
        dom.close()
        refs = dom.references
        return (0 < len(refs) <= 16 and all(isinstance(x, str) for x in refs)
                and any(x.endswith(".js") for x in refs)
                and all(_UI_ASSET.fullmatch(x) and _file(web / "dist" / x.removeprefix("/console/"))
                        for x in refs))
    except (OSError, ValueError):
        return False


def _same_version(web):
    try:
        lock = json.loads(_load(web / "package-lock.json", 1_048_576))["packages"]
        for name in ("@playwright/test", "playwright", "playwright-core"):
            installed = json.loads(_load(web / "node_modules" / name / "package.json", 65_536))["version"]
            if installed != lock["node_modules/" + name]["version"]:
                return False
        return _file(web / "node_modules" / "playwright" / "cli.js")
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _spawn(args, *, cwd, environment):
    try:
        result = subprocess.run(args, cwd=cwd, env=environment, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode != 0 or len(result.stdout) > 16_384:
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def shell_location(report):
    section = re.search(r"(?m)^Chrome Headless Shell .+\n[ \t]+Install location:[ \t]+([^\n]+)\n", report)
    if section:
        location = Path(section[1].strip())
        if location.is_absolute() and re.fullmatch(r"chromium_headless_shell-[0-9]{1,8}", location.name):
            return location
    return None


def _shell_present(web, node):
    # This official Playwright command prints locations; it downloads nothing.
    env = {"PATH": os.defpath, "LANG": "C", "HOME": str(Path.home())}
    cache = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if cache is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = cache
    report = _spawn([node, "node_modules/playwright/cli.js", "install", "--dry-run", "--only-shell", "chromium"],
                    cwd=web, environment=env)
    location = shell_location(report)
    if location is None:
        return False
    arch = {"x86_64": "linux64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}.get(platform.machine())
    if not arch:
        return False
    binary = location / f"chrome-headless-shell-{arch}" / "chrome-headless-shell"
    try:
        return _file(binary) and binary.stat().st_size > 0 and os.access(binary, os.X_OK)
    except OSError:
        return False


def _scratch_ok(path):
    if not path.is_absolute():
        return False
    try:
        info = path.lstat()
        trusted_parent = (info.st_uid == os.getuid() and not info.st_mode & 0o077) or (
            info.st_uid in {0, os.getuid()} and bool(info.st_mode & stat.S_ISVTX))
        return (stat.S_ISDIR(info.st_mode) and trusted_parent and os.access(path, os.W_OK | os.X_OK)
                and shutil.disk_usage(path).free >= _MIN_SCRATCH)
    except OSError:
        return False


def _available_ports():
    for port in _PORTS:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as guard:
                # Match the loopback servers; do not listen or connect anywhere.
                # Reuse permits sockets from a recently completed fixture in TIME_WAIT.
                guard.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                guard.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def inspect(checkout, scratch):
    root, scratch = Path(checkout), Path(scratch)
    web = root / "web"
    steps = []

    def add(key, ok, fix):
        steps.append({"check": key, "result": "pass" if ok else "blocked", **({} if ok else {"next": fix})})

    release = platform.release().lower()
    host = ("wsl2_detected" if "wsl2" in release else "wsl_unverified" if "microsoft" in release
            else "linux" if sys.platform == "linux" else "unsupported")
    add("linux_host", host in {"wsl2_detected", "linux"},
        "Run inside Linux or a configured WSL2 distribution, not native PowerShell.")
    add("python_and_api", sys.version_info >= (3, 12) and
        all(find_spec(name) is not None for name in ("fastapi", "uvicorn", "httpx")),
        "Use the locked development Python environment with the API and test extras.")
    add("uv", shutil.which("uv") is not None, "Put the trusted uv executable on PATH.")
    add("npm", bool(shutil.which("npm") and shutil.which("npx")),
        "Install the npm and npx commands bundled with the trusted Node distribution.")
    node = shutil.which("node")
    version = (_spawn([node, "--version"], cwd=root, environment={"PATH": os.defpath, "LANG": "C"})
               if node else "")
    version_match = re.fullmatch(r"v([0-9]+)\.[0-9]+\.[0-9]+\s*", version)
    node_ok = bool(version_match and int(version_match[1]) >= 24)
    add("node", node_ok, "Use Node 24 or newer on the selected Linux or WSL2 host.")
    add("checkout", all(_file(root / p) for p in
                        ("uv.lock", "pyproject.toml", "scripts/console_fixture.py", "scripts/review_fixture.py",
                         "web/package-lock.json", "web/playwright.config.js", "web/tests/review.spec.js")),
        "Run from the XenTeck review checkout or supply --checkout.")
    add("private_scratch", _scratch_ok(scratch),
        "Choose a writable private directory or trusted sticky temp directory with 32 MiB available.")
    locked = _same_version(web)
    add("playwright_lock", locked, "From web/, install its locked Node development dependencies.")
    add("built_console", console_matches(web), "From web/, build the console and keep its generated assets.")
    add("headless_chromium", node_ok and locked and _shell_present(web, node),
        "Install this checkout's pinned Playwright Chromium shell before the rehearsal.")
    add("loopback_ports", _available_ports(), "Free localhost ports 8876 and 8878 before starting the rehearsal.")
    return {
        "schema": 1, "host": host, "ready_to_attempt": all(step["result"] == "pass" for step in steps),
        "checks": steps, "boundaries": {"service_started": False, "browser_launched": False,
                                        "credential_values_read": False, "physical_devices_tested": False,
                                        "private_remote_access_verified": False},
    }


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck host-preflight", description=__doc__)
    cli.add_argument("--checkout", default=".")
    cli.add_argument("--scratch", default=os.environ.get("TMPDIR") or "/tmp")
    args = cli.parse_args(argv)
    report = inspect(args.checkout, args.scratch)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0 if report["ready_to_attempt"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
