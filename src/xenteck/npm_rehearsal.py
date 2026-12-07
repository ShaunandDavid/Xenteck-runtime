"""Qualify npm ci against one closed synthetic lock and its local archives."""
import argparse
import asyncio
from base64 import b64encode
import gzip
from hashlib import sha256, sha512
from io import BytesIO
import json
from pathlib import Path
import tarfile

from .docker_batch import execute
from .node_project import IMAGE, _ENTRY, _ENV, _MOUNT, _image_identity

APP = "xenteck-npm-fixture"
DIRECT = "xenteck-format-probe"
LEAF = "xenteck-value-probe"
VERSION = "1.0.0"
LABEL = "org.xenteck.npm-lock-fixture"
SCRATCH = "rw,noexec,nosuid,nodev,size=33554432,mode=1777"
POLICY = ("--pull=never", "--network=none", "--read-only", "--ipc=none",
          "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
          "--pids-limit=64", "--memory=256m", "--memory-swap=256m", "--cpus=1",
          "--ulimit=core=0:0", "--log-driver=none", "--workdir=/scratch",
          "--tmpfs=/scratch:" + SCRATCH, "--label=" + LABEL + "=v1", "--entrypoint=" + _ENTRY)
SCENARIOS = {"missing": (20, "missing_locked_leaf"), "integrity": (21, "rejected_wrong_sri"),
             "complete": (0, "exact_two_package_install")}
DRIVER = b"""'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const {spawnSync} = require('node:child_process');

assert.equal(process.getuid(), 65534);
const scenario = process.argv[2];
assert.ok(['missing', 'integrity', 'complete'].includes(scenario));
const root = '/scratch/project';
const from = '/reviewed/project';
fs.cpSync(from, root, {recursive: true});
const leaf = path.join(root, 'archives/xenteck-value-probe.tgz');
if (scenario === 'missing') fs.unlinkSync(leaf);
if (scenario === 'integrity') {
    fs.unlinkSync(leaf);
    fs.copyFileSync('/reviewed/alternate.tgz', leaf);
}
const lock = path.join(root, 'package-lock.json');
const initialLock = fs.readFileSync(lock);
const npm = '/usr/local/lib/node_modules/npm/bin/npm-cli.js';
fs.writeFileSync('/scratch/npm-user.rc', '');
fs.writeFileSync('/scratch/npm-global.rc', '');
const result = spawnSync(process.execPath, [npm, 'ci', '--offline', '--ignore-scripts',
    '--no-audit', '--no-fund', '--cache=/scratch/npm-cache', '--userconfig=/scratch/npm-user.rc',
    '--globalconfig=/scratch/npm-global.rc', '--loglevel=error'], {
    cwd: root, env: {PATH: '/usr/local/bin:/usr/bin:/bin', HOME: '/scratch',
    TMPDIR: '/scratch', LC_ALL: 'C'}, encoding: 'utf8', timeout: 12000, maxBuffer: 32768});
assert.equal(result.error, undefined);
assert.ok(!result.signal);
assert.deepEqual(fs.readFileSync(lock), initialLock);
if (scenario === 'missing') {
    assert.equal(result.status, 254);
    assert.match(result.stderr, /code ENOENT/);
    assert.ok(result.stderr.includes(leaf));
    console.log('missing_locked_leaf');
    process.exit(20);
}
if (scenario === 'integrity') {
    assert.notEqual(result.status, 0);
    assert.match(result.stderr, /code EINTEGRITY/);
    console.log('rejected_wrong_sri');
    process.exit(21);
}
assert.equal(result.status, 0);
const app = createRequire(path.join(root, 'package.json'));
const pkg = (name) => path.join(root, 'node_modules', name);
const direct = 'xenteck-format-probe';
const value = 'xenteck-value-probe';
for (const name of [direct, value]) {
    assert.equal(fs.realpathSync(app.resolve(name)), path.join(pkg(name), 'index.cjs'));
    assert.equal(JSON.parse(fs.readFileSync(path.join(pkg(name), 'package.json'), 'utf8')).version, '1.0.0');
}
assert.deepEqual(fs.readdirSync(path.join(root, 'node_modules')).sort(),
    ['.package-lock.json', direct, value]);
assert.equal(app(direct).label(), 'OFFLINE NPM LOCK');
assert.equal(app(value).label, 'offline npm lock');
console.log('exact_two_package_install');
"""


def _json(doc):
    return (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("ascii")


def _archive(name, source, dependencies=None):
    # A benign failing lifecycle hook is an explicit negative control.
    meta = {"name": name, "version": VERSION, "main": "index.cjs",
            "scripts": {"postinstall": "node -e \"process.exit(81)\""}}
    if dependencies:
        meta["dependencies"] = dependencies
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for key, raw in (("package.json", _json(meta)), ("index.cjs", source)):
            info = tarfile.TarInfo("package/" + key)
            info.size, info.mode = len(raw), 0o644
            archive.addfile(info, BytesIO(raw))
    # GzipFile with a fixed header and stored blocks makes the archive reproducible.
    buffer_gz = BytesIO()
    with gzip.GzipFile(fileobj=buffer_gz, mode="wb", filename="", mtime=0, compresslevel=0) as out:
        out.write(buffer.getvalue())
    return buffer_gz.getvalue()


def _sri(data):
    return "sha512-" + b64encode(sha512(data).digest()).decode("ascii")


def _fixture():
    deps = {LEAF: VERSION}
    archives = {
        DIRECT: _archive(DIRECT, b"exports.label = () => require('xenteck-value-probe').label.toUpperCase();\n", deps),
        LEAF: _archive(LEAF, b"exports.label = 'offline npm lock';\n"),
    }
    manifest = {"name": APP, "version": VERSION, "dependencies": {DIRECT: f"file:archives/{DIRECT}.tgz"}}
    packages = {"": {**manifest}}
    for name, data in archives.items():
        packages["node_modules/" + name] = {
            "version": VERSION, "resolved": f"file:archives/{name}.tgz", "integrity": _sri(data),
            "hasInstallScript": True,
        }
    packages["node_modules/" + DIRECT]["dependencies"] = deps
    lock = {"name": APP, "version": VERSION, "lockfileVersion": 3, "requires": True, "packages": packages}
    return {
        "driver.cjs": DRIVER,
        "project/package.json": _json(manifest),
        "project/package-lock.json": _json(lock),
        **{f"project/archives/{name}.tgz": data for name, data in archives.items()},
        "alternate.tgz": _archive(LEAF, b"exports.label = 'different fixed fixture';\n"),
    }


PINS = {'alternate.tgz': '1156feae95301dd35d450bebd02ab84ac7fa178e469b550a3639045d9e83057c',
 'driver.cjs': '0e4ddba597a2d64f1c8be957f56f79357cbd604de7a4051b797db52ebdc76880',
 'project/archives/xenteck-format-probe.tgz': 'e5bdc126ee07988a9698512cfd82adfa5a1c396a268c7a26fd2cfef5fbc8aa29',
 'project/archives/xenteck-value-probe.tgz': '76b6e503e360659024f0f301d94483afdcfb05860fea3b4ad838fec7ade0dab3',
 'project/package-lock.json': '29db03a61d48bd16ef0a24358552c1c0641d2102e7b8ba3ac5b67b0ff29dff80',
 'project/package.json': 'ad49e2617b9fe03f6c39cfbc80e81683f17da541b0772180dc05316ada069a12'}


def _hashes(files):
    return {name: sha256(data).hexdigest() for name, data in files.items()}


def preflight():
    files = _fixture()
    if _hashes(files) != PINS:
        raise ValueError("fixed npm fixture bytes do not match the reviewed pins")
    return files


def _fixture_image(doc):
    if doc.get("Architecture") != "amd64":
        raise ValueError("fixed npm fixture requires the pinned Linux amd64 image")
    return _image_identity(doc)


def _verify(doc, identity, name, image, stage, argv):
    try:
        h, c = doc["HostConfig"], doc["Config"]
        [source] = [m for m in doc["Mounts"] if m["Destination"] == "/reviewed"]
        extra = [m for m in doc["Mounts"] if m["Destination"] != "/reviewed"]
        valid = (
            doc["Id"] == identity and doc["Name"] == "/" + name and doc["Image"] == image
            and source["Type"] == "bind" and source["Source"] == str(stage)
            and source["RW"] is False and source["Propagation"] == "rprivate"
            and (not extra or len(extra) == 1 and extra[0]["Type"] == "tmpfs"
                 and extra[0]["Destination"] == "/scratch" and extra[0]["RW"] is True)
            and h["Tmpfs"] == {"/scratch": SCRATCH} and h["NetworkMode"] == "none"
            and h["IpcMode"] == "none" and h["ReadonlyRootfs"] is True and h["Privileged"] is False
            and h["CapDrop"] == ["ALL"]
            and h["SecurityOpt"] in (["no-new-privileges"], ["no-new-privileges:true"])
            and h["PidsLimit"] == 64 and h["NanoCpus"] == 1_000_000_000
            and h["Memory"] == h["MemorySwap"] == 256 * 1024 * 1024 and h["LogConfig"]["Type"] == "none"
            and not any(h.get(k) for k in ("CapAdd", "Binds", "PortBindings", "Devices", "DeviceRequests",
                                            "PidMode", "UTSMode"))
            and c["Entrypoint"] == [_ENTRY] and c["Cmd"] == argv
            and c["WorkingDir"] == "/scratch" and c["User"] == "65534:65534"
            and c["OpenStdin"] is False and c["Tty"] is False and c["Labels"] == {LABEL: "v1"}
            and sorted(c["Env"]) == sorted(_ENV)
            and not any(c.get(k) for k in ("Volumes", "Healthcheck", "OnBuild"))
        )
    except (KeyError, AttributeError, TypeError, ValueError):
        valid = False
    if not valid:
        raise ValueError("npm fixture container differs from the exact isolation policy")


async def rehearse():
    files = preflight()
    outcomes = {}
    for scenario, (exit_code, marker) in SCENARIOS.items():
        result = await execute(
            files, Path(__file__).resolve().parent, reference=IMAGE, image_identity=_fixture_image,
            policy=POLICY, mount=_MOUNT, argv=["/reviewed/driver.cjs", scenario], verify=_verify,
            prefix="npm-lock", timeout=30, output_limit=4096, allowed_exits=(exit_code,),
        )
        if result["exit_code"] != exit_code or result["output"] != marker + "\n":
            raise ValueError("npm fixture did not report the expected independent outcome")
        outcomes[scenario] = {"observed": marker, "removed": True, "image_id": result["image_id"]}
    if len({r["image_id"] for r in outcomes.values()}) != 1:
        raise ValueError("npm fixture image identity changed between scenarios")
    return {"scope": "synthetic_offline_npm_ci", "fixture_sha256": _hashes(files), "outcomes": outcomes}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck npm-rehearsal", description=__doc__)
    parser.add_argument("--check-fixture", action="store_true", help="Verify the fixed bytes without Docker or npm")
    args = parser.parse_args(argv)
    try:
        report = ({"scope": "synthetic_offline_npm_ci", "fixture_sha256": _hashes(preflight()),
                   "executed": False} if args.check_fixture else asyncio.run(rehearse()))
    except (OSError, ValueError, RuntimeError, TimeoutError):
        parser.exit(2, "Fixed npm rehearsal unavailable or did not verify its expected outcomes\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
