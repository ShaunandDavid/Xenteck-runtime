"""Qualify the trusted XenTeck source as an offline, non-editable wheel."""
import argparse
from base64 import urlsafe_b64encode
import csv
from email.parser import BytesParser
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
from zipfile import BadZipFile, ZipFile

_ROOT = Path(__file__).resolve().parents[1]
_MODULE = re.compile(r"[a-z_][a-z0-9_]*\.py")
_VERSION = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){2}")
_EXPECTED = {
    "version": 1, "outcome": "fixture_passed", "fixture_only": True,
    "approved_edits": 2, "denied_edits_applied": 0, "same_review_after_restore": True,
    "original_ledger_pending": True, "completed_resume_did_not_replay": True,
    "model_tested": False, "project_tests_ran": False, "release_authorized": False,
}
_META = {"METADATA", "WHEEL", "entry_points.txt", "top_level.txt", "RECORD"}
_BUILD_WHEELS = {
    "packaging-26.0-py3-none-any.whl": "b36f1fef9334a5588b4166f8bcd26a14e521f2b55e6b9de3aaa80d3ff7a37529",
    "setuptools-84.2.1-py3-none-any.whl": "ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2",
    "wheel-0.48.0-py3-none-any.whl": "3217dcc807155e45db462d7ef2431f5ddda0d7273b700d05a67b271ceb1287ab",
}


def _require(value, phase):
    if not value:
        raise ValueError(phase)


# The package's files that are not Python: the coding cases and the chat window (chat_api.py).
DATA = ["coding_cases.json", "chat_page.html", "chat_page.js", "chat_page.css"]


def _source_file(path, maximum):
    initial = path.lstat()
    _require(stat.S_ISREG(initial.st_mode) and initial.st_nlink == 1 and initial.st_size <= maximum,
             "trusted source selection")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        data = stream.read(maximum + 1)
        both = os.fstat(stream.fileno()), path.lstat()
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    marker = tuple(getattr(initial, key) for key in fields)
    _require(len(data) == initial.st_size and all(tuple(getattr(s, k) for k in fields) == marker for s in both),
             "source changed during capture")
    return data


def _source(checkout):
    package = checkout / "src" / "xenteck"
    _require(package.resolve(strict=True) == package and package.is_dir(), "trusted package directory")
    project = _source_file(checkout / "pyproject.toml", 65_536)
    config = tomllib.loads(project.decode("utf-8"))
    meta = config.get("project", {})
    _require(meta.get("name") == "xenteck-runtime" and _VERSION.fullmatch(meta.get("version", ""))
             and meta.get("dependencies") == [] and meta.get("scripts") == {"xenteck": "xenteck.cli:main"}
             and not meta.get("dynamic") and config.get("build-system") == {
                 "requires": ["setuptools==84.2.1", "wheel==0.48.0"], "build-backend": "setuptools.build_meta"
             }, "fixed package and build backend")
    _require(config.get("tool") == {"setuptools": {
        "packages": {"find": {"where": ["src"]}}, "package-data": {"xenteck": DATA}
    }}, "fixed package selection")
    files = {}
    for i, entry in enumerate(package.iterdir(), 1):
        _require(i <= 256, "package entry limit")
        if entry.name == "__pycache__":
            continue
        _require(_MODULE.fullmatch(entry.name) or entry.name in DATA, "unexpected package entry")
        files["xenteck/" + entry.name] = _source_file(entry, 512 * 1024)
    _require({"xenteck/__init__.py", "xenteck/cli.py", *("xenteck/" + name for name in DATA)} <= files.keys()
             and sum(map(len, files.values())) <= 4 * 1024 * 1024, "package content limit")
    return project, meta, files


def _audit(blob, version, files, extras):
    """Independently compare the wheel inventory and RECORD to exact staged bytes."""
    _require(len(blob) <= 4 * 1024 * 1024, "wheel byte limit")
    prefix = f"xenteck_runtime-{version}.dist-info/"
    expected = set(files) | {prefix + member for member in _META}
    with ZipFile(io.BytesIO(blob)) as archive:
        info = archive.infolist()
        _require(len(info) == len(expected) and {item.filename for item in info} == expected
                 and sum(item.file_size for item in info) <= 6 * 1024 * 1024
                 and all(not item.is_dir() and not stat.S_ISLNK(item.external_attr >> 16) for item in info),
                 "unexpected wheel inventory")
        data = {item.filename: archive.read(item) for item in info}
    _require(all(data[name] == payload for name, payload in files.items()), "packaged source byte mismatch")
    meta = BytesParser().parsebytes(data[prefix + "METADATA"])
    dependencies = meta.get_all("Requires-Dist", [])
    provision = meta.get_all("Provides-Extra", [])
    actual_extras = []
    for req in dependencies:
        dist, colon, marker = req.partition(";")
        match = re.fullmatch(r"""\s*extra\s*==\s*["']([a-z0-9-]+)["']\s*""", marker)
        _require(colon and match, "unexpected mandatory or conditional runtime dependency")
        actual_extras.append((match[1], dist.strip().replace(" ", "")))
    _require(sorted(actual_extras) == sorted((k, dep) for k, values in extras.items() for dep in values)
             and sorted(provision) == sorted(extras) and meta.get_all("Name") == ["xenteck-runtime"]
             and meta.get_all("Version") == [version], "distribution metadata changed")
    _require(data[prefix + "entry_points.txt"] == b"[console_scripts]\nxenteck = xenteck.cli:main\n"
             and data[prefix + "top_level.txt"] == b"xenteck\n", "unexpected installed entry point")
    header = BytesParser().parsebytes(data[prefix + "WHEEL"])
    _require(header.get_all("Tag") == ["py3-none-any"] and header.get_all("Root-Is-Purelib") == ["true"],
             "unexpected wheel compatibility")
    seen = set()
    for row in csv.reader(io.StringIO(data[prefix + "RECORD"].decode("utf-8"))):
        _require(len(row) == 3 and row[0] in data and row[0] not in seen, "invalid wheel RECORD")
        name, fingerprint, count = row
        seen.add(name)
        content = data[name]
        wanted = ("sha256=" + urlsafe_b64encode(sha256(content).digest()).decode().rstrip("="), str(len(content)))
        _require((fingerprint, count) == (("", "") if name == prefix + "RECORD" else wanted),
                 "wheel RECORD mismatch")
    _require(seen == expected, "incomplete wheel RECORD")


def _run(args, cwd, env, phase, *, reject=False):
    result = subprocess.run([str(a) for a in args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=45)
    _require(len(result.stdout) <= 65536 and len(result.stderr) <= 65536, phase)
    if reject:
        _require(result.returncode != 0 and b"hash mismatch" in result.stderr.lower(), phase)
    else:
        _require(result.returncode == 0, phase)
    return result.stdout


def _installed_recovery(root, executable, launch, env):
    """Exercise ordinary operator commands solely against disposable state."""
    workspace, other = root / "workspace", root / "other"
    original, restored = root / "original.sqlite", root / "restored.sqlite"
    baseline, output = b"offline CLI fixture input\n", b"fixture complete\n"
    for path in (workspace, other):
        path.mkdir(mode=0o700)
        (path / "input.txt").write_bytes(baseline)

    def cli(*args, db=original, work=workspace, refusal=None):
        command = [executable, "--db", db, "--workspace", work, *args]
        if refusal is not None:
            result = subprocess.run([str(arg) for arg in command], cwd=launch, env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            _require((result.returncode, result.stdout, result.stderr) == (2, b"", refusal),
                     "installed CLI did not enforce the expected refusal")
            return None
        return json.loads(_run(command, launch, env, "installed recovery CLI command"))

    def check_disk(path, applied=False):
        expected = {"input.txt": baseline}
        if applied:
            expected["result.txt"] = output
        _require({p.name: _source_file(p, 1024) for p in path.iterdir()} == expected,
                 "installed CLI changed unexpected fixture bytes")

    started = cli("start", "Installed offline CLI recovery fixture", "--allow-file-write")
    task = started.get("id", "")
    pending = started.get("approval", {})
    operation = pending.get("operation", "")
    _require(started["state"] == "WAITING_APPROVAL" and started["profile"] == "fixture"
             and re.fullmatch(r"[a-f0-9]{32}", task) and re.fullmatch(r"[a-f0-9]{64}", operation)
             and pending["name"] == "file.write"
             and pending["arguments"] == {"path": "result.txt", "text": output.decode()},
             "installed CLI pending review mismatch")
    check_disk(workspace)
    before = cli("events", task)
    _require(cli("backup", restored) == {"backup": str(restored)}
             and stat.S_IMODE(restored.lstat().st_mode) == 0o600,
             "installed CLI private backup mismatch")
    _require(cli("status", task, db=restored) == started, "installed CLI changed the restored review")
    _require(cli("list", db=restored, work=other) == [], "installed CLI exposed tasks across workspaces")
    hidden = b"task is not available in the selected workspace\n"
    for args in (("status", task), ("events", task), ("approve", task, operation, "allow"), ("resume", task)):
        cli(*args, db=restored, work=other, refusal=hidden)
    wrong = ("0" if operation[0] != "0" else "1") + operation[1:]
    not_pending = b"no matching pending approval\n"
    cli("approve", task, wrong, "allow", db=restored, refusal=not_pending)
    _require(cli("events", task, db=restored) == before, "installed CLI refusal changed the task audit")
    check_disk(workspace)
    check_disk(other)
    decision = cli("approve", task, operation, "allow", db=restored)
    _require(decision["state"] == "WAITING_APPROVAL" and decision.get("approval_state") == "allow",
             "installed CLI approval did not persist separately from dispatch")
    check_disk(workspace)
    final = cli("resume", task, db=restored)
    _require(final["state"] == "COMPLETE", "installed CLI failed to resume the reviewed task")
    check_disk(workspace, applied=True)
    check_disk(other)
    after = cli("events", task, db=restored)
    writes = [e["payload"]["operation"] for e in after if e["kind"] == "tool_started"
              and e["payload"]["name"] == "file.write"]
    decisions = [(e["payload"]["operation"], e["payload"]["decision"])
                 for e in after if e["kind"] == "approval"]
    results = [(e["payload"]["operation"], e["payload"]["status"])
               for e in after if e["kind"] == "tool_result" and e["payload"]["name"] == "file.write"]
    _require(after[:len(before)] == before and decisions == [(operation, "allow")]
             and writes == [operation] and results == [(operation, "ok")]
             and sum(e["kind"] == "state" and e["payload"]["to"] == "COMPLETE" for e in after) == 1,
             "installed CLI did not record exactly one reviewed write and completion")
    cli("approve", task, operation, "allow", db=restored, refusal=not_pending)
    _require(cli("resume", task, db=restored) == final and cli("events", task, db=restored) == after,
             "installed CLI replay changed terminal evidence")
    check_disk(workspace, applied=True)
    _require(cli("status", task) == started and cli("events", task) == before,
             "installed CLI changed the original pending ledger")
    return {"same_review_after_backup": True, "cross_workspace_refusals": 4,
            "mismatched_approval_refused": True, "approval_wrote_no_files": True,
            "reviewed_writes": 1, "duplicate_approval_refused": True, "terminal_resume_did_not_replay": True,
            "original_ledger_pending": True}


def _work(root, uv, build_wheels, source):
    project, meta, files = source
    home = root / "home"
    home.mkdir(mode=0o700)
    env = {"HOME": str(home), "PATH": os.defpath, "LANG": "C.UTF-8", "TZ": "UTC",
           "SOURCE_DATE_EPOCH": "946684800", "UV_CACHE_DIR": str(root / "empty-cache"), "UV_NO_PROGRESS": "1"}
    local_wheels = root / "build-wheels"
    local_wheels.mkdir()
    for name, digest in _BUILD_WHEELS.items():
        data = _source_file(build_wheels / name, 4 * 1024 * 1024)
        _require(sha256(data).hexdigest() == digest, "build dependency fingerprint mismatch")
        (local_wheels / name).write_bytes(data)
    py = Path(sys.executable).resolve(strict=True)
    flags = ["--offline", "--no-config", "--no-python-downloads"]
    version = meta["version"]
    name = f"xenteck_runtime-{version}-py3-none-any.whl"
    wheels = []
    for label in ("first", "second"):
        stage = root / label
        package = stage / "src" / "xenteck"
        package.mkdir(parents=True)
        (stage / "pyproject.toml").write_bytes(project)
        for path, content in files.items():
            (stage / "src" / path).write_bytes(content)
        output = root / (label + "-out")
        _run([uv, "build", *flags, "--no-sources", "--no-index", "--find-links", local_wheels,
              "--wheel", "--no-create-gitignore", "--python", py, "--out-dir", output, stage],
             root, env, "offline wheel build")
        _require(sorted(p.name for p in output.iterdir()) == [name], "unexpected build output")
        wheel = output / name
        blob = _source_file(wheel, 4 * 1024 * 1024)
        _audit(blob, version, files, meta.get("optional-dependencies", {}))
        wheels.append((wheel, blob))
    _require(wheels[0][1] == wheels[1][1], "wheel builds differ")
    wheel, blob = wheels[0]
    fingerprint = sha256(blob).hexdigest()

    # Neither cwd nor PYTHONPATH points to the checkout or to a staged tree.
    launch = root / "unrelated"
    launch.mkdir()
    venv = root / "installed"
    _run([uv, "venv", *flags, "--no-project", "--python", py, venv], launch, env, "fresh environment")
    interpreter = venv / "bin" / "python"
    packages = ["-I", "-c", "from importlib.metadata import distributions; "
                "import json; print(json.dumps(sorted(d.metadata['Name'] for d in distributions())))"]
    req = root / "wheel-requirement.txt"
    install = [uv, "pip", "install", *flags, "--no-index", "--no-deps", "--require-hashes",
               "--python", interpreter, "-r", req]
    wrong = ("0" if fingerprint[0] != "0" else "1") + fingerprint[1:]
    req.write_text(f"{wheel.as_uri()} --hash=sha256:{wrong}\n", encoding="ascii")
    _run(install, launch, env, "wrong wheel digest was not refused", reject=True)
    _require(json.loads(_run([interpreter, *packages], launch, env, "check refused environment")) == [],
             "wrong digest left a distribution installed")
    _require(_source_file(wheel, 4 * 1024 * 1024) == blob, "audited wheel changed before install")
    req.write_text(f"{wheel.as_uri()} --hash=sha256:{fingerprint}\n", encoding="ascii")
    _run(install, launch, env, "install exact audited wheel")
    _require(json.loads(_run([interpreter, *packages], launch, env, "check installed environment")) == ["xenteck-runtime"],
             "base install acquired another distribution")
    origin = _run([interpreter, "-I", "-c", "import xenteck; print(xenteck.__file__)"], launch, env,
                  "installed module origin").decode().strip()
    _require(Path(origin).resolve(strict=True).is_relative_to(venv), "module was not loaded from the wheel install")
    parent = root / "fixture-scratch"
    parent.mkdir(mode=0o700)
    raw = _run([venv / "bin" / "xenteck", "first-run", "--scratch-parent", parent], launch, env,
               "installed first-run fixture")
    report = json.loads(raw)
    _require(report == _EXPECTED and all(type(report[k]) is type(v) for k, v in _EXPECTED.items())
             and not any(parent.iterdir()), "installed first-run fixture or cleanup mismatch")
    recovery = _installed_recovery(root, venv / "bin" / "xenteck", launch, env)
    return {"installed_recovery": recovery, "wheel_sha256": fingerprint, "package_files": len(files), "two_builds_identical": True,
            "record_verified": True, "wrong_hash_rejected": True, "installed_base_only": True,
            "first_run": report, "published": False, "release_authorized": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-wheels", required=True, help="Absolute directory with the three pinned build wheels")
    args = parser.parse_args(argv)
    uv = shutil.which("uv")
    build_wheels = Path(args.build_wheels)
    if uv is None or not build_wheels.is_absolute() or not build_wheels.is_dir():
        parser.exit(2, "Wheel rehearsal needs trusted uv and the pinned wheels in an absolute directory.\n")
    os.umask(0o022)
    try:
        source = _source(_ROOT)
        with TemporaryDirectory(prefix="xenteck-wheel-rehearsal-", dir="/tmp") as directory:
            result = _work(Path(directory), Path(uv).resolve(strict=True), build_wheels, source)
        _require(_source(_ROOT) == source, "trusted source changed during rehearsal")
    except (BadZipFile, KeyError, OSError, RuntimeError, subprocess.SubprocessError, UnicodeError, ValueError) as exc:
        phase = exc.args[0] if type(exc) is ValueError else "build or verification error"
        parser.exit(2, f"Wheel rehearsal failed: {phase}. No distribution was published.\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
