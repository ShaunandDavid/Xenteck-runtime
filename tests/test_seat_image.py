"""The seat image recipe: Python, Node, Bash and PowerShell for the seat shell (scoreboard row 2).

The recipe (infra/seat/Dockerfile) is built only from images this repository already pins
by digest, and fetches nothing at build time, so the same three pins always give the same
tools. The real-Docker case runs the four languages through ShellTool itself, with the
seat's own isolation flags; hosted CI builds the recipe and runs it.
"""
import asyncio
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import unittest

from xenteck.bash_job import IMAGE as PYTHON_IMAGE
from xenteck.node_project import IMAGE as NODE_IMAGE
from xenteck.powershell_rehearsal import IMAGE as POWERSHELL_IMAGE, VERSION as POWERSHELL_VERSION
from xenteck.shell_tool import LABEL, ShellTool
from xenteck.workspace import Workspace

RECIPE = Path(__file__).resolve().parents[1] / "infra" / "seat" / "Dockerfile"
PINNED = re.compile(r"[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}")


def instructions(text):
    """(keyword, rest) per Dockerfile instruction, continuation lines joined, comments dropped."""
    lines, current = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        current += line[:-1] + " " if line.endswith("\\") else line
        if not line.endswith("\\"):
            keyword, _, rest = current.partition(" ")
            lines.append((keyword.upper(), rest.strip()))
            current = ""
    return lines


class Recipe(unittest.TestCase):
    def setUp(self):
        self.steps = instructions(RECIPE.read_text())

    def test_built_only_from_the_repositorys_own_pins(self):
        bases = []
        for keyword, rest in self.steps:
            if keyword == "FROM":
                words = rest.split()  # image [AS name]; the build command picks linux/amd64
                self.assertRegex(words[0], PINNED)
                bases.append(words[0])
        self.assertEqual(sorted(bases), sorted([PYTHON_IMAGE, NODE_IMAGE, POWERSHELL_IMAGE]))
        # The image the seat runs is the PowerShell one; Python and Node are copied into it.
        final = [rest for keyword, rest in self.steps if keyword == "FROM"][-1]
        self.assertEqual(final.split()[0], POWERSHELL_IMAGE)
        for keyword, rest in self.steps:
            if keyword == "COPY" and rest.startswith("--from="):
                self.assertIn(rest.split()[0][len("--from="):], {"python", "node"})

    def test_fetches_nothing_while_building(self):
        self.assertNotIn("ADD", [keyword for keyword, _ in self.steps])
        fetches = re.compile(r"\b(curl|wget|apt-get|apt|dpkg|apk|dnf|yum)\b|\bpip3? install\b"
                             r"|\bnpm (install|ci|i|update)\b|https?://|\bgit (clone|fetch|pull)\b")
        for keyword, rest in self.steps:
            if keyword == "RUN":
                self.assertIsNone(fetches.search(rest.lower()), rest)
        print("The seat image recipe uses only pinned images from this repository and fetches nothing")

    def test_names_all_four_languages(self):
        text = RECIPE.read_text()
        for tool in ("/usr/local/bin/python3", "/usr/local/bin/node", "/usr/bin/pwsh", "bash"):
            self.assertIn(tool, text)


@unittest.skipUnless(os.getenv("XENTECK_TEST_SEAT_IMAGE_ID") and os.path.exists("/var/run/docker.sock"),
                     "requires the seat image built from infra/seat/Dockerfile and local Docker")
class RealSeatImage(unittest.TestCase):
    """Runs through ShellTool exactly as the seat does: networkless, read-only root, no
    capabilities, the caller's own user id, the workspace bind-mounted read-write."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        identity = os.environ["XENTECK_TEST_SEAT_IMAGE_ID"]
        self.assertRegex(identity, r"sha256:[0-9a-f]{64}")
        # A recipe built in CI has no registry digest until an operator pushes it. The tool
        # still needs a digest-pinned name to start; the run then uses the exact image id.
        self.shell = ShellTool(Workspace(self.work), "xenteck/seat@" + identity, docker="/usr/bin/docker")
        self.shell.image = identity

    def test_the_seat_runs_python_node_bash_and_powershell(self):
        command = (
            "python3 -c 'import sys, sqlite3, ssl, ctypes, json, zlib, venv, readline; "
            "open(\"python.txt\", \"w\").write(\"py\"); print(\"python\", sys.version.split()[0])'"
            " && node -e 'require(\"fs\").writeFileSync(\"node.txt\", \"js\"); console.log(\"node\", process.version)'"
            " && bash -c 'printf sh > bash.txt; echo bash ${BASH_VERSINFO[0]}'"
            " && pwsh -NoProfile -NonInteractive -Command "
            "'Set-Content -NoNewline -Path ps.txt -Value ps; \"pwsh \" + $PSVersionTable.PSVersion.ToString()'"
        )
        result = asyncio.run(self.shell.run(command))
        self.assertEqual(result["exit_code"], 0, result)
        words = dict(line.split(" ", 1) for line in result["output"].splitlines() if " " in line)
        self.assertTrue(words.get("python", "").startswith("3.12."), result)
        self.assertEqual(words.get("node"), "v" + NODE_IMAGE.split(":")[1].split("-")[0], result)  # v24.22.3
        self.assertEqual(words.get("bash"), "5", result)
        self.assertEqual(words.get("pwsh"), POWERSHELL_VERSION, result)
        for name, content in (("python.txt", "py"), ("node.txt", "js"), ("bash.txt", "sh"), ("ps.txt", "ps")):
            self.assertEqual((self.work / name).read_text(), content)
            self.assertEqual((self.work / name).stat().st_uid, os.getuid())
        leftovers = subprocess.run(["/usr/bin/docker", "ps", "--all", "--quiet", "--filter", "label=" + LABEL],
                                   capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(leftovers, "")
        print("The seat shell ran Python, Node, Bash and PowerShell from the seat image recipe")


if __name__ == "__main__":
    unittest.main()
