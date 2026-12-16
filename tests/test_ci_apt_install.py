"""CI apt installs survive an apt source the step does not use failing `apt-get update`.

Hosted CI run 49868561689 (the push run on claude/runtime-build 08b6623, 2026-12-16) went
red after its full suite had passed: the speech step's `sudo apt-get update` exited 100
because the runner image's own packages.microsoft.com source answered 403 ("is no longer
signed"), although ffmpeg comes from Ubuntu's archive and those lists had been fetched.
`scripts/ci_apt_install.sh` runs `apt-get update`, reports a failure as a CI warning and
installs from the lists it did fetch; the install, and each step's own checks after it,
still decide the step.

The stubbed class and the workflow check always run. The real class runs only with
XENTECK_TEST_REAL_APT=1 (hosted CI's test job sets it): it needs root or passwordless sudo,
changes the machine's apt sources while it runs, and installs and then purges one package
it builds itself.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_apt_install.sh"
WARNING = "::warning::apt-get update exited {}; installing from the package lists it did fetch"
PROBE = "xenteck-ci-apt-probe"
# apt-get as a command: at the start of a line, after ; & | ( or after sudo and its options.
# The pass lines quoted in a workflow ("A failed apt-get update ...") do not match.
APT_COMMAND = re.compile(r"(?m)(?:^|[;&|(]|\bsudo(?:\s+-\S+)*)\s*apt-get\b.*$")

STUB_SUDO = """#!/bin/sh
exec "$@"
"""
STUB_APT = """#!/bin/sh
printf '%s\\n' "$*" >> "$APT_LOG"
case "$1" in
  update) exit "$UPDATE_RC" ;;
  install) exit "$INSTALL_RC" ;;
esac
exit 99
"""


class StubbedApt(unittest.TestCase):
    """The script's decisions, with `sudo` and `apt-get` replaced by logging stand-ins."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        stubs = self.scratch / "bin"
        stubs.mkdir()
        for name, text in (("sudo", STUB_SUDO), ("apt-get", STUB_APT)):
            path = stubs / name
            path.write_text(text)
            path.chmod(0o755)
        self.log = self.scratch / "apt.log"
        self.path = f"{stubs}:/usr/bin:/bin"

    def run_script(self, update, install, *arguments):
        environment = {"PATH": self.path, "APT_LOG": str(self.log),
                       "UPDATE_RC": str(update), "INSTALL_RC": str(install)}
        done = subprocess.run(["bash", str(SCRIPT), *arguments], env=environment,
                              capture_output=True, text=True, timeout=30)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return done, calls

    def test_update_failure_warns_and_the_install_decides(self):
        if os.geteuid() == 0:
            self.skipTest("run as an ordinary user: as root the script calls apt-get without sudo")
        arguments = ("-y", "--no-install-recommends", "ffmpeg")
        expected_calls = ["update", "install -y --no-install-recommends ffmpeg"]

        done, calls = self.run_script(0, 0, *arguments)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, expected_calls)
        self.assertNotIn("::warning::", done.stdout + done.stderr)

        done, calls = self.run_script(100, 0, *arguments)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, expected_calls)
        self.assertIn(WARNING.format(100), done.stdout.splitlines())

        done, calls = self.run_script(100, 100, *arguments)
        self.assertEqual(done.returncode, 100)
        self.assertEqual(calls, expected_calls)
        self.assertIn(WARNING.format(100), done.stdout.splitlines())

        done, calls = self.run_script(0, 100, *arguments)
        self.assertEqual(done.returncode, 100)
        self.assertEqual(calls, expected_calls)
        self.assertNotIn("::warning::", done.stdout + done.stderr)

        done, calls = self.run_script(0, 0, "-y", "-qq", "runsc")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls, ["update", "install -y -qq runsc"])

        done, calls = self.run_script(0, 0)
        self.assertEqual(done.returncode, 2)
        self.assertEqual(calls, [])
        self.assertIn("usage:", done.stderr)
        print("A failed apt-get update warned and the install still decided the step; "
              "a failed install failed it")


class WorkflowsUseIt(unittest.TestCase):
    """No workflow step runs `apt-get` itself; the speech and gVisor installs use the script."""

    def test_no_workflow_runs_apt_get_directly(self):
        texts = {path.name: path.read_text(encoding="utf-8")
                 for path in sorted((ROOT / ".github" / "workflows").glob("*.yml"))}
        self.assertTrue(texts, "no workflow found in .github/workflows")
        for name, text in texts.items():
            self.assertEqual(APT_COMMAND.findall(text), [], name)
        calls = "".join(texts.values())
        self.assertIn("bash scripts/ci_apt_install.sh -y --no-install-recommends ffmpeg", calls)
        self.assertIn("bash scripts/ci_apt_install.sh -y -qq runsc", calls)


@unittest.skipUnless(os.environ.get("XENTECK_TEST_REAL_APT") == "1",
                     "set XENTECK_TEST_REAL_APT=1 to change this machine's apt sources for real")
class RealApt(unittest.TestCase):
    """Real apt: a broken local source makes `apt-get update` fail; a local package still installs."""

    def setUp(self):
        self.as_root = [] if os.geteuid() == 0 else ["sudo", "-n"]
        self.sources = Path("/etc/apt/sources.list.d")
        self.scratch = Path(tempfile.mkdtemp(prefix="xenteck-ci-apt-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.scratch.chmod(0o755)  # apt may read file: sources as its own sandbox user.
        self.good = self.scratch / "good"
        self.broken = self.scratch / "broken"  # Exists, but has no Release and no Packages file.
        self.good.mkdir(mode=0o755)
        self.broken.mkdir(mode=0o755)
        self.lists = [self.sources / f"{PROBE}-good.list", self.sources / f"{PROBE}-broken.list"]
        # Checked before the cleanup is registered, so a package of that name is never purged.
        self.assertFalse(self.installed(), f"{PROBE} is already installed on this machine")
        self.assertFalse(any(path.exists() for path in self.lists), "probe sources already exist")
        self.addCleanup(self.restore)

    def root(self, *command, **options):
        return subprocess.run([*self.as_root, *command], capture_output=True, text=True,
                              timeout=600, **options)

    def restore(self):
        self.root("dpkg", "--purge", PROBE)
        self.root("rm", "-f", *map(str, self.lists))

    def build_probe(self):
        package = self.scratch / "package"
        (package / "DEBIAN").mkdir(parents=True)
        (package / "DEBIAN" / "control").write_text(
            f"Package: {PROBE}\nVersion: 1.0\nArchitecture: all\n"
            "Maintainer: XenTeck CI <ci@invalid>\n"
            "Description: empty package for the CI apt install test\n")
        deb = self.good / f"{PROBE}_1.0_all.deb"
        done = subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(package), str(deb)],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        control = subprocess.run(["dpkg-deb", "--field", str(deb)], capture_output=True, text=True,
                                 timeout=60, check=True).stdout.rstrip("\n")
        data = deb.read_bytes()
        (self.good / "Packages").write_text(
            f"{control}\nFilename: ./{deb.name}\nSize: {len(data)}\n"
            f"SHA256: {hashlib.sha256(data).hexdigest()}\n\n")
        for path in self.good.iterdir():
            path.chmod(0o644)

    def write_source(self, path, line):
        done = self.root("tee", str(path), input=line + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)

    def installed(self):
        done = subprocess.run(["dpkg-query", "-W", "-f", "${Status}", PROBE],
                              capture_output=True, text=True, timeout=60)
        return done.returncode == 0 and done.stdout == "install ok installed"

    def test_a_failing_source_does_not_stop_the_install(self):
        self.build_probe()
        self.write_source(self.lists[0], f"deb [trusted=yes] file:{self.good} ./")
        self.write_source(self.lists[1], f"deb file:{self.broken} ./")

        plain = self.root("apt-get", "update")
        self.assertNotEqual(plain.returncode, 0, "the broken source did not make apt-get update fail")
        self.assertIn(str(self.broken), plain.stdout + plain.stderr)

        done = subprocess.run(["bash", str(SCRIPT), "-y", "--no-install-recommends", PROBE],
                              capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(WARNING.format(plain.returncode), done.stdout.splitlines())
        self.assertTrue(self.installed())
        print(f"Real apt-get update failed on a broken source (exit {plain.returncode}) "
              "and the package still installed from the lists it fetched")
        print("A real apt-get update failed on a broken source and the package still installed")


if __name__ == "__main__":
    unittest.main()
