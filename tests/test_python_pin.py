"""The repository names the Python that uv must use, so a clean machine can follow the README.

Pass line: `.python-version` at the repository root names Python 3.12; every
`actions/setup-python` step in `.github/workflows` asks for that same version;
`pyproject.toml`'s `requires-python` admits it; and every locked package that ships
only CPython-specific wheels (no source distribution, no `py3`, `abi3` or `none`
wheel) has a wheel for it.

Why: `requires-python = ">=3.12"` alone lets uv pick whatever newer Python a machine
has first. On a box whose `python3` is 3.13, `uv sync --locked --all-extras` (the first
command of docs/SEAT_DRILL.md and of the README's broader rehearsal) failed with
"pgserver ... only has wheels with the following Python ABI tag: cp312". uv reads
`.python-version`, so naming 3.12 there makes the same command pick 3.12.
"""

from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pinned_version() -> str:
    return (ROOT / ".python-version").read_text(encoding="utf-8").strip()


def cpython_tag(version: str) -> str:
    major, minor = version.split(".")[:2]
    return f"cp{major}{minor}"


def wheel_tags(filename: str) -> tuple[str, str]:
    """(python tag, ABI tag) of a wheel file name: name-version[-build]-python-abi-platform.whl."""
    parts = filename.removesuffix(".whl").split("-")
    return parts[-3], parts[-2]


def cpython_only_packages(lock: dict) -> dict[str, set[str]]:
    """Locked packages with no source distribution and no wheel that any CPython 3 can use."""
    found: dict[str, set[str]] = {}
    for package in lock.get("package", []):
        wheels = package.get("wheels", [])
        if "sdist" in package or not wheels:
            continue
        tags = [wheel_tags(wheel["url"].rsplit("/", 1)[-1]) for wheel in wheels]
        portable = any(
            python.startswith("py3") or "py3" in python.split(".") or abi in {"abi3", "none"}
            for python, abi in tags
        )
        if not portable:
            found[f"{package['name']} {package['version']}"] = {
                tag for python, _ in tags for tag in python.split(".")
            }
    return found


class PythonPinTests(unittest.TestCase):
    def test_python_version_file_names_3_12(self):
        self.assertEqual(pinned_version(), "3.12")

    def test_hosted_ci_asks_for_the_same_python(self):
        asked = []
        for workflow in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
            text = workflow.read_text(encoding="utf-8")
            asked += re.findall(r"""python-version:\s*["']?([0-9.]+)["']?""", text)
        self.assertTrue(asked, "no setup-python step found in .github/workflows")
        self.assertEqual(set(asked), {pinned_version()})

    def test_requires_python_admits_the_pin(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        spec = project["requires-python"]
        match = re.fullmatch(r">=\s*(\d+)\.(\d+)", spec)
        self.assertIsNotNone(match, f"update this test for requires-python {spec!r}")
        floor = (int(match.group(1)), int(match.group(2)))
        pin = tuple(int(part) for part in pinned_version().split(".")[:2])
        self.assertGreaterEqual(pin, floor)

    def test_every_cpython_only_locked_package_has_a_wheel_for_the_pin(self):
        lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
        packages = cpython_only_packages(lock)
        self.assertIn("pgserver 0.1.4", packages, "the case this pin exists for is gone; recheck it")
        tag = cpython_tag(pinned_version())
        missing = sorted(name for name, tags in packages.items() if tag not in tags)
        self.assertEqual(missing, [], f"no {tag} wheel locked for these packages")

    def test_the_lock_check_catches_a_python_with_no_wheel(self):
        """Negative control: the same check run for 3.13 names pgserver, the failure seen on a clean box."""
        lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
        missing = sorted(name for name, tags in cpython_only_packages(lock).items() if "cp313" not in tags)
        self.assertEqual(missing, ["pgserver 0.1.4"])


if __name__ == "__main__":
    unittest.main()
