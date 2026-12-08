"""Build and smoke-test one fixed, dependency-free Python zipapp in local Docker."""
import argparse
import asyncio
from base64 import b64decode
import binascii
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from . import dependency_rehearsal as sandbox
from .execution_receipt import socket_identity
from .sandbox import SandboxUnavailable

PURPOSE = "offline-zipapp-fixture"
SOURCES = {
    "__main__.py": b"from xt_build_probe.calculate import stock_total\nprint(stock_total(3, 7))\n",
    "xt_build_probe/__init__.py": b'"""Synthetic offline zipapp fixture."""\n',
    "xt_build_probe/calculate.py": b'def stock_total(quantity, each):\n    return f"Fixture stock total: {quantity * each}"\n',
}
EXPECTED_SMOKE = "Fixture stock total: 21"
SOURCE_SHA = "5ddf068b153f29d0c3d489eed905feae4046f72331984f33b3beb1fce3d685bb"
ZIP_LIMIT = 4096


def source_digest():
    record = {name: sha256(body).hexdigest() for name, body in SOURCES.items()}
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


# Only committed, source-pinned bytes get staged or executed. No project paths
# and no build tools, configuration, or libraries from the working directory.
_BUILD = r"""
import base64, hashlib, json, os, pathlib, subprocess, sys, zipapp

root = pathlib.Path(ROOT)
if list(root.iterdir()):
    raise SystemExit(78)
def stage(folder, with_entry):
    folder.mkdir()
    for name, data in sorted(SOURCES.items()):
        if not with_entry and name == "__main__.py":
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o644)
    for path in sorted(folder.rglob("*")):
        if path.is_dir():
            path.chmod(0o755)
        os.utime(path, (1704067200, 1704067200))

stage(root / "app", True)
stage(root / "broken", False)
archive = root / "artifact.pyz"
repeat = root / "repeat.pyz"
refused = root / "refused.pyz"
zipapp.create_archive(root / "app", archive, compressed=False)
zipapp.create_archive(root / "app", repeat, compressed=False)
try:
    zipapp.create_archive(root / "broken", refused, compressed=False)
except zipapp.ZipAppError as failure:
    if "Archive has no entry point" not in str(failure) or refused.exists():
        raise SystemExit(79) from None
else:
    raise SystemExit(79)

raw = archive.read_bytes()
if raw != repeat.read_bytes() or not 0 < len(raw) <= ZIP_LIMIT:
    raise SystemExit(80)
clean = root / "smoke"
clean.mkdir()
result = subprocess.run([sys.executable, "-I", "-B", str(archive)], cwd=clean, env={},
                        capture_output=True, check=False, timeout=4)
if result.returncode != 0 or result.stderr or result.stdout != (EXPECTED_SMOKE + "\n").encode("ascii"):
    raise SystemExit(81)
print(json.dumps({"artifact": base64.b64encode(raw).decode("ascii"), "sha256": hashlib.sha256(raw).hexdigest(),
                  "smoke": result.stdout.decode("ascii").strip(), "reproducible": True,
                  "missing_entrypoint": "refused_without_artifact"}, sort_keys=True))
"""


def command():
    if source_digest() != SOURCE_SHA:
        raise ValueError("closed zipapp source changed")
    local = {"ROOT": sandbox._ROOT, "SOURCES": SOURCES, "ZIP_LIMIT": ZIP_LIMIT, "EXPECTED_SMOKE": EXPECTED_SMOKE}
    program = "".join(f"{name} = {value!r}\n" for name, value in local.items()) + sandbox._KERNEL_CHECK + _BUILD
    return ["-I", "-B", "-u", "-c", program]


def verified_result(raw):
    """Check actual archive bytes independently without extracting or executing them."""
    try:
        record = json.loads(raw)
        if (not isinstance(record, dict)
                or set(record) != {"artifact", "sha256", "smoke", "reproducible", "missing_entrypoint"}
                or record["smoke"] != EXPECTED_SMOKE or record["reproducible"] is not True
                or record["missing_entrypoint"] != "refused_without_artifact"
                or not isinstance(record["artifact"], str) or len(record["artifact"]) > (ZIP_LIMIT + 2) // 3 * 4):
            raise ValueError()
        data = b64decode(record["artifact"], validate=True)
        digest = sha256(data).hexdigest()
        if digest != record["sha256"] or not 0 < len(data) <= ZIP_LIMIT or not data.startswith(b"PK\x03\x04"):
            raise ValueError()
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if (archive.comment or len(entries) != 4
                    or {item.filename for item in entries} != {*SOURCES, "xt_build_probe/"}):
                raise ValueError()
            for item in entries:
                expected = SOURCES.get(item.filename, b"")
                if (item.flag_bits or item.compress_type != ZIP_STORED or item.file_size != len(expected)
                        or item.compress_size != len(expected) or archive.read(item) != expected):
                    raise ValueError()
    except (BadZipFile, binascii.Error, KeyError, OSError, RuntimeError, TypeError, ValueError, RecursionError):
        raise SandboxUnavailable("zipapp fixture output or archive did not verify") from None
    return {"artifact_sha256": digest, "artifact_bytes": len(data), "reproducible": True,
            "smoke": EXPECTED_SMOKE, "missing_entrypoint": record["missing_entrypoint"]}


async def qualify(image, executable):
    args = command()
    if not sandbox._IMAGE.fullmatch(image) or not Path(executable).is_absolute():
        raise ValueError("use the local Docker socket and a preloaded digest-pinned Python image")
    socket = sandbox._SOCKET
    endpoint = socket_identity(socket)
    with tempfile.TemporaryDirectory(prefix="xt-zipapp-docker-") as empty:
        base = [executable, "--config", empty, "--host=unix://" + socket]
        code, result = await sandbox._docker(base, "image", "inspect", "--format={{.Id}}", image)
        image_id = result.decode("ascii", errors="replace").strip()
        if code or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise SandboxUnavailable("selected Python image is not preloaded locally")
        name = "xenteck-zipapp-" + uuid4().hex
        if socket_identity(socket) != endpoint:
            raise SandboxUnavailable("local Docker endpoint changed")
        identity = None
        try:
            code, output = await sandbox._docker([], *sandbox._create(base, name, image, args, purpose=PURPOSE))
            candidate = output.decode("ascii", errors="replace").strip()
            if code or not sandbox._ID.fullmatch(candidate):
                raise SandboxUnavailable("could not create the fixed zipapp container")
            identity = candidate
            code, output = await sandbox._docker(base, "inspect", "--type=container", identity, limit=32_768)
            document = json.loads(output)
            if code or type(document) is not list or len(document) != 1:
                raise SandboxUnavailable("could not inspect the fixed zipapp container")
            sandbox._verify(document[0], identity, name, image_id, args, purpose=PURPOSE)
            if socket_identity(socket) != endpoint:
                raise SandboxUnavailable("local Docker endpoint changed")
            code, output = await sandbox._docker(base, "start", "--attach", identity, secs=25, limit=8192)
            if code:
                raise SandboxUnavailable("fixed zipapp build or smoke run did not complete")
            evidence = verified_result(output)
        finally:
            if socket_identity(socket) != endpoint:
                raise SandboxUnavailable("cannot verify cleanup after local Docker endpoint changed")
            await sandbox._docker(base, "rm", "-f", identity or name)
            for criterion in [f"name=^/{name}$", *([f"id={identity}"] if identity else [])]:
                code, remaining = await sandbox._docker(base, "ps", "-aq", "--filter", criterion)
                if code or remaining.strip():
                    raise SandboxUnavailable("fixed zipapp container cleanup could not be verified")
    return {"status": "isolated_zipapp_fixture", "source_sha256": SOURCE_SHA,
            "image_id": image_id, **evidence, "container_removed": True,
            "workspace_build_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck zipapp-rehearsal", description=__doc__)
    parser.add_argument("--image", required=True, help="Preloaded digest-pinned Python image")
    args = parser.parse_args(argv)
    executable = shutil.which("docker")
    if not executable:
        parser.exit(2, "Local Docker is required; no host build fallback.\n")
    try:
        evidence = asyncio.run(qualify(args.image, executable))
    except SandboxUnavailable as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, ValueError, TimeoutError):
        parser.exit(2, "Fixed zipapp qualification failed; check the local fixture backend.\n")
    print(json.dumps(evidence, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
