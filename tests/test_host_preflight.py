"""Preflight detects incomplete builds, bad scratch storage and busy fixture ports."""
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.host_preflight import (_available_ports, _same_version, _scratch_ok,
                                    _shell_present, console_matches, inspect, shell_location)


class HostPreflightTests(unittest.TestCase):
    def test_console_requires_actual_local_asset_and_rejects_external_ref(self):
        with TemporaryDirectory() as temp:
            web = Path(temp)
            dist = web / "dist"
            assets = dist / "assets"
            assets.mkdir(parents=True)
            html = dist / "index.html"
            html.write_text('<script type="module" src="/console/assets/main.js"></script>')
            self.assertFalse(console_matches(web))
            (assets / "main.js").write_text("void 0;")
            self.assertTrue(console_matches(web))
            html.write_text('<script src="https://example.org/console/assets/main.js"></script>')
            self.assertFalse(console_matches(web))
            html.write_text('<script type="module"></script>')
            self.assertFalse(console_matches(web))
            html.write_text('<script src></script>')
            self.assertFalse(console_matches(web))

    def test_locked_playwright_versions_all_match(self):
        with TemporaryDirectory() as temp:
            web = Path(temp)
            names = ("@playwright/test", "playwright", "playwright-core")
            packages = {"node_modules/" + name: {"version": "1.2.3"} for name in names}
            (web / "package-lock.json").write_text(json.dumps({"packages": packages}))
            for name, payload in packages.items():
                directory = web / name
                directory.mkdir(parents=True)
                (directory / "package.json").write_text(json.dumps(payload))
            (web / "node_modules" / "playwright" / "cli.js").touch()
            self.assertTrue(_same_version(web))
            (web / "node_modules" / "playwright-core" / "package.json").write_text('{"version":"1.2.0"}')
            self.assertFalse(_same_version(web))

    def test_correct_pinned_shell_required_not_just_an_installed_browser(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            expected = root / "chromium_headless_shell-42"
            stale = root / "chromium_headless_shell-41"
            for folder in (expected, stale):
                (folder / "chrome-headless-shell-linux64").mkdir(parents=True)
            binary = expected / "chrome-headless-shell-linux64" / "chrome-headless-shell"
            old = stale / "chrome-headless-shell-linux64" / "chrome-headless-shell"
            old.write_bytes(b"synthetic-executable-marker")
            old.chmod(0o700)
            report = f"Chrome Headless Shell 100 (playwright chromium-headless-shell v42)\n  Install location: {expected}\n"
            self.assertEqual(shell_location(report), expected)
            self.assertIsNone(shell_location(report.replace("Chrome Headless Shell", "FFmpeg")))
            with (patch("xenteck.host_preflight._spawn", return_value=report) as spawn,
                  patch("xenteck.host_preflight.platform.machine", return_value="x86_64")):
                self.assertFalse(_shell_present(root, sys.executable))
                binary.write_bytes(b"synthetic-executable-marker")
                self.assertFalse(_shell_present(root, sys.executable))
                binary.chmod(0o700)
                self.assertTrue(_shell_present(root, sys.executable))
                self.assertEqual(spawn.call_args.args[0][-4:], ["install", "--dry-run", "--only-shell", "chromium"])

    def test_unsafe_scratch_and_incomplete_checkout_do_not_report_ready(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            scratch = root / "scratch"
            scratch.mkdir(mode=0o700)
            self.assertTrue(_scratch_ok(scratch))
            scratch.chmod(0o777)
            self.assertFalse(_scratch_ok(scratch))
            with patch("xenteck.host_preflight._available_ports", return_value=True):
                result = inspect(root, scratch)
            results = {r["check"]: r["result"] for r in result["checks"]}
            self.assertEqual(results["checkout"], "blocked")
            self.assertEqual(results["private_scratch"], "blocked")
            self.assertFalse(result["ready_to_attempt"])
            self.assertNotIn(str(root), json.dumps(result))
            self.assertFalse(any(result["boundaries"].values()))
            self.assertEqual(list(root.iterdir()), [scratch])

    @unittest.skipUnless(os.environ.get("XENTECK_PREFLIGHT_SOCKET_TEST") == "1", "requires local socket bind")
    def test_busy_loopback_port_is_detected_without_connecting(self):
        with socket.socket() as bound:
            bound.bind(("127.0.0.1", 0))
            assigned = bound.getsockname()[1]
            bound.listen(1)
            with patch("xenteck.host_preflight._PORTS", (assigned,)):
                self.assertFalse(_available_ports())
            bound.close()
            with patch("xenteck.host_preflight._PORTS", (assigned,)):
                self.assertTrue(_available_ports())
