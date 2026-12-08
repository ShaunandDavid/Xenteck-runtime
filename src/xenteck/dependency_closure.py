"""The exact two-wheel transitive fixture; no resolver or external project input."""
from hashlib import sha256
from pathlib import Path
import tempfile

from . import wheel_fixture as leaf
from .wheel_check import check
from .workspace import Workspace

PROJECT = "xenteck-label-probe"
MODULE = "xenteck_label_probe"
VERSION = "0.0.1"
NAME = f"{MODULE}-{VERSION}-py3-none-any.whl"
REQUIRES = f"{leaf.PROJECT}=={leaf.VERSION}"
SOURCE = b"""from xenteck_wheel_probe import VALUE

def label():
    return VALUE.upper()
"""
GOOD = b"""from xenteck_label_probe import label

def get_label():
    return label()
"""
BAD = b"""from xenteck_label_probe import label

def get_label():
    return label().lower()
"""
TEST = b"""import unittest
from xenteck_closure_project import get_label

class ClosureTest(unittest.TestCase):
    def test_label(self):
        self.assertEqual(get_label(), "XENTECK OFFLINE DEPENDENCY EVIDENCE")
"""
DRIVER = b"""import importlib
import pathlib
import sys
import unittest

source, installed, mode = sys.argv[1:]
sys.path[:0] = [source, installed]
for module in ("xenteck_label_probe", "xenteck_wheel_probe"):
    library = importlib.import_module(module)
    if pathlib.Path(library.__file__).resolve() != pathlib.Path(installed) / module / "__init__.py":
        raise SystemExit(78)

from xenteck_closure_test import ClosureTest
result = unittest.TestResult()
unittest.defaultTestLoader.loadTestsFromTestCase(ClosureTest).run(result)
if result.testsRun != 1 or result.skipped or result.errors:
    raise SystemExit(78)
if mode == "pass" and result.wasSuccessful():
    print("passed")
    raise SystemExit(0)
if mode == "regression" and len(result.failures) == 1:
    print("assertion_failed")
    raise SystemExit(1)
raise SystemExit(78)
"""
PINS = {'bad': 'dca0306b542cbca54ddc70feb4dcf4617dc5e28d42d631255f7cb1b6e7e1c0f2',
 'driver': '6550db148426fd455a73e7cb83ee4771d801830bb716a0fdd670789c9a5893c4',
 'good': '88053adbae475a654618827a00b7e912d0394b8dd0cefda8dc7d2cd9ba1519af',
 'lock': 'b47e134f00502e093ba65f3207f532b921f4704bbfd302567fc2023489fc442e',
 'manifest': 'c2a7327b61eadf3d1faa206113ef208108f00ac5a9b62ac9b5f52de30610c806',
 'test': '78417e36fdb300ea3301c120aa8f07b900faebd81affa1a4662a2d612376d8bc',
 'xenteck_label_probe-0.0.1-py3-none-any.whl': '3ac316747b6b3a50ccc6ac856f7fc05e30d57f6982c2bfb2fb73922d1bf7201b',
 'xenteck_wheel_probe-0.0.1-py3-none-any.whl': '9e814e2c68652bf317a8903b50cb43af81d111019a4c0e2bba8e31999dca2410'}
MANIFEST = f'[project]\nname = "xenteck-synthetic-closure"\ndependencies = ["{PROJECT}=={VERSION}"]\n'


def configured(leaf_bytes):
    return {NAME: leaf._assemble(PROJECT, MODULE, VERSION, SOURCE, requirement=REQUIRES), leaf.NAME: leaf_bytes}


def lock(wheels):
    return 'lock-version = "1.0"\ncreated-by = "xenteck-fixed-project-closure"\n' + "".join(
        f'''[[packages]]
name = "{project}"
version = "{version}"
[[packages.wheels]]
name = "{name}"
path = "wheelhouse/{name}"
size = {len(wheels[name])}
hashes = {{ sha256 = "{sha256(wheels[name]).hexdigest()}" }}
''' for project, version, name in ((PROJECT, VERSION, NAME), (leaf.PROJECT, leaf.VERSION, leaf.NAME))
    )


def sources():
    return {"good": GOOD, "bad": BAD, "test": TEST, "driver": DRIVER}


def verify(wheels):
    if type(wheels) is not dict or set(wheels) != {NAME, leaf.NAME} or any(
            type(data) is not bytes or len(data) > 4096 for data in wheels.values()):
        raise ValueError("fixed transitive wheel set is incomplete or invalid")
    pins = {**{name: sha256(data).hexdigest() for name, data in wheels.items()},
            **{name: sha256(data).hexdigest() for name, data in sources().items()},
            "manifest": sha256(MANIFEST.encode()).hexdigest(),
            "lock": sha256(lock(wheels).encode()).hexdigest()}
    if pins != PINS:
        raise ValueError("fixed transitive wheel, source or lock bytes changed")
    return pins


def preflight(wheels):
    pins = verify(wheels)
    with tempfile.TemporaryDirectory(prefix="xt-closure-review-") as temp:
        root = Path(temp)
        (root / "wheelhouse").mkdir()
        (root / "pyproject.toml").write_bytes(MANIFEST.encode())
        (root / "pylock.toml").write_bytes(lock(wheels).encode())
        for name, data in wheels.items():
            (root / "wheelhouse" / name).write_bytes(data)
        workspace = Workspace(root)
        for project, version, name in ((PROJECT, VERSION, NAME), (leaf.PROJECT, leaf.VERSION, leaf.NAME)):
            if check(workspace, project, version, name, pins["manifest"], pins["lock"])["status"] != "match":
                raise ValueError("fixed transitive wheel did not match its reviewed lock")
    return {"manifest_sha256": pins["manifest"], "lock_sha256": pins["lock"],
            "wheel_sha256": {name: pins[name] for name in wheels}}


# Executed only after the existing pinned Docker isolation/kernel setup.
RUN = r"""
import base64, hashlib, importlib.metadata, importlib.util, json, subprocess, sys

stage = "closure-input"
require(not list(root.iterdir()) and all(importlib.util.find_spec(name) is None for name in MODULES))
decoded = {name: base64.b64decode(data, validate=True) for name, data in WHEELS.items()}
require({name: hashlib.sha256(data).hexdigest() for name, data in decoded.items()} == HASHES)
environment = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
               "PIP_CONFIG_FILE": "/dev/null", "LC_ALL": "C.UTF-8"}

def install(label, filenames):
    run = root / label
    run.mkdir()
    target, temp = run / "installed", run / "temp"
    target.mkdir()
    temp.mkdir()
    for name in filenames:
        (run / name).write_bytes(decoded[name])
    (run / "requirements.txt").write_text("".join(
        f"./{name} --hash=sha256:{HASHES[name]}\n" for name in filenames), encoding="ascii")
    pip = subprocess.run([
        sys.executable, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
        "--no-cache-dir", "--no-input", "install", "--no-index", "--find-links=.",
        "--only-binary=:all:", "--require-hashes", "--no-compile", "--target", str(target),
        "-r", "requirements.txt",
    ], cwd=run, env=environment | {"TMPDIR": str(temp)}, stdin=subprocess.DEVNULL,
       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8)
    require(len(pip.stdout) <= 8192)
    return target, pip

stage = "closure-missing"
target, pip = install("missing", [DIRECT_WHEEL])
diagnostic = pip.stdout.decode("utf-8", errors="replace")
require(pip.returncode == 1 and not list(target.iterdir())
        and "No matching distribution found for " + REQUIRED in diagnostic)
observed = {"missing_transitive": [pip.returncode, "dependency_missing"]}

stage = "closure-install"
target, pip = install("complete", [DIRECT_WHEEL, LEAF_WHEEL])
require(pip.returncode == 0)
installed = {item.metadata["Name"]: [item.version, item.requires or []]
             for item in importlib.metadata.distributions(path=[str(target)])}
require(installed == EXPECTED_METADATA)

stage = "closure-tests"
for mode, source in [("pass", SOURCES["good"]), ("regression", SOURCES["bad"])]:
    directory = root / mode
    directory.mkdir()
    (directory / "xenteck_closure_project.py").write_bytes(source)
    (directory / "xenteck_closure_test.py").write_bytes(SOURCES["test"])
    child = subprocess.run([sys.executable, "-I", "-B", "-c", SOURCES["driver"].decode("ascii"),
                            str(directory), str(target), mode],
                           env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=5)
    require(len(child.stdout) <= 256)
    observed[mode] = [child.returncode, child.stdout.strip().decode("ascii", errors="replace")]
    require(observed[mode] == OUTCOMES[mode])
print(json.dumps(observed, sort_keys=True))
"""
OUTCOMES = {"missing_transitive": [1, "dependency_missing"],
            "pass": [0, "passed"], "regression": [1, "assertion_failed"]}


def command(wheels, *, root, kernel):
    from base64 import b64encode
    pins = verify(wheels)
    values = {
        "ROOT": root, "DIRECT_WHEEL": NAME, "LEAF_WHEEL": leaf.NAME, "REQUIRED": REQUIRES,
        "WHEELS": {name: b64encode(data).decode("ascii") for name, data in wheels.items()},
        "HASHES": {name: pins[name] for name in wheels},
        "MODULES": [MODULE, leaf.MODULE], "SOURCES": sources(), "OUTCOMES": OUTCOMES,
        "EXPECTED_METADATA": {PROJECT: [VERSION, [REQUIRES]], leaf.PROJECT: [leaf.VERSION, []]},
    }
    return ["-I", "-B", "-u", "-c", "".join(f"{key} = {value!r}\n" for key, value in values.items()) + kernel + RUN]
