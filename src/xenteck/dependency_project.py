"""Fixed synthetic inputs for the dependency-bound project test."""
from hashlib import sha256
from pathlib import Path
import tempfile

from .wheel_check import check
from .wheel_fixture import EXPECTED_SHA256, NAME, PROJECT, VERSION
from .workspace import Workspace

GOOD = b"""def label():
    from xenteck_wheel_probe import VALUE
    return VALUE.upper()
"""
REGRESSION = b"""def label():
    from xenteck_wheel_probe import VALUE
    return VALUE.lower()
"""
TEST = b"""import unittest

from xenteck_project_fixture import label

class LabelTest(unittest.TestCase):
    def test_dependency_supplies_project_label(self):
        self.assertEqual(label(), "XENTECK OFFLINE DEPENDENCY EVIDENCE")
"""
# Executed with -I -B in a new Python process for each exact test observation.
DRIVER = b"""import sys
import unittest

mode, source, installed, dependency = sys.argv[1:]
sys.path[:0] = [source, installed]
from xenteck_project_test import LabelTest

class Result(unittest.TestResult):
    missing = False
    def addError(self, test, err):
        super().addError(test, err)
        self.missing = err[0] is ModuleNotFoundError and err[1].name == dependency

result = Result()
unittest.defaultTestLoader.loadTestsFromTestCase(LabelTest).run(result)
if result.testsRun != 1 or result.skipped:
    raise SystemExit(78)
if mode == "missing" and result.missing and len(result.errors) == 1 and not result.failures:
    print("missing_dependency")
    raise SystemExit(2)
if mode != "missing":
    import importlib
    from pathlib import Path
    module = importlib.import_module(dependency)
    if Path(module.__file__).resolve() != Path(installed) / dependency / "__init__.py":
        raise SystemExit(78)
if mode == "pass" and result.wasSuccessful():
    print("passed")
    raise SystemExit(0)
if mode == "regression" and not result.errors and len(result.failures) == 1:
    print("assertion_failed")
    raise SystemExit(1)
raise SystemExit(78)
"""
_SOURCE_DIGESTS = {
    "good": "2ff0ba767e586bc7878dbe6f77dedad17be987423ec730839ac6c695452e1c3e",
    "regression": "dd3e44623af10ee93ba084e448520bd9a4b2247c477e517460d89a11c704953e",
    "test": "f053429568f0ad85b36c0eebe2958f058c0f1a426d3c58c3ac1b143546e5062b",
    "driver": "f82cd636a3636a6e7988d328652029e4ef52777d5e691b87f27ff44d5e2f011d",
}
MANIFEST = f'[project]\nname = "xenteck-synthetic-project"\ndependencies = ["{PROJECT}=={VERSION}"]\n'
MANIFEST_SHA256 = "e8ee8879b42df63eda2abf809facd8a8abe3508b583f11defcd3aac05ed8d80f"
LOCK_SHA256 = "f8d4718f4164b0df2c6bea62a913011cbe500dc349151ade6d8beaa8aee2d644"


def _lock(length):
    return f"""lock-version = "1.0"
created-by = "xenteck-fixed-dependency-project"
[[packages]]
name = "{PROJECT}"
version = "{VERSION}"
[[packages.wheels]]
name = "{NAME}"
path = "wheelhouse/{NAME}"
size = {length}
hashes = {{ sha256 = "{EXPECTED_SHA256}" }}
"""


def fixed_sources():
    files = {"good": GOOD, "regression": REGRESSION, "test": TEST, "driver": DRIVER}
    if {key: sha256(data).hexdigest() for key, data in files.items()} != _SOURCE_DIGESTS:
        raise ValueError("fixed dependency project source bytes changed")
    return files


def preflight(wheel):
    """Create only a fresh synthetic review workspace; never accept external input."""
    fixed_sources()
    if sha256(wheel).hexdigest() != EXPECTED_SHA256:
        raise ValueError("fixed dependency project wheel bytes changed")
    with tempfile.TemporaryDirectory(prefix="xt-dependency-project-fixture-") as scratch:
        root = Path(scratch)
        (root / "wheelhouse").mkdir()
        (root / "wheelhouse" / NAME).write_bytes(wheel)
        (root / "pyproject.toml").write_bytes(MANIFEST.encode("utf-8"))
        (root / "pylock.toml").write_bytes(_lock(len(wheel)).encode("utf-8"))
        observed = check(Workspace(root), PROJECT, VERSION, NAME, MANIFEST_SHA256, LOCK_SHA256)
        if observed["status"] != "match" or observed["declared_size_matches"] is not True:
            raise ValueError("fixed dependency project wheel did not match its reviewed pair")
    return {"manifest_sha256": MANIFEST_SHA256, "lock_sha256": LOCK_SHA256, "wheel_sha256": EXPECTED_SHA256,
            "source_sha256": dict(_SOURCE_DIGESTS)}
