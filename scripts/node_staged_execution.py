"""Run only the fixed staged ESM fixture through the pinned isolated Node backend."""
import argparse
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts import node_staging_rehearsal as staging
from scripts import qualify_node_tests as worker
from xenteck.node_candidate import _LIMIT, _stage, _verify_archive
from xenteck.node_tests import SnapshotMismatch, snapshot
from xenteck.workspace import Workspace

_CASES = ("baseline", "regression")
_REGRESSION = b"export const cents = 171;\n"


def _fixed_modules(scenario):
    if scenario not in _CASES:
        raise ValueError("unknown fixed staged Node outcome")
    return staging._BYTES | ({staging._SOURCE: _REGRESSION} if scenario == "regression" else {})


def _worker_files():
    files = {name: (worker._ROOT / name).read_bytes() for name in worker._INPUTS}
    if any(sha256(data).hexdigest() != worker._INPUTS[name] for name, data in files.items()):
        raise ValueError("staged Node worker inputs differ from the verified fixture")
    # Reuse the hash-pinned isolation and empty-order assertions. Replace only
    # the inline mixed-order test with the exact staged test entrypoint.
    copy = b"COPY runner.cjs suite.cjs ./\n"
    marker = b"\ntest('mixed order',"
    if files["Dockerfile"].count(copy) != 1 or files["suite.cjs"].count(marker) != 1:
        raise ValueError("staged Node worker splice no longer matches reviewed inputs")
    files["Dockerfile"] = files["Dockerfile"].replace(copy, copy + b"COPY staged/ ./staged/\n")
    files["suite.cjs"] = files["suite.cjs"].split(marker, 1)[0] + b"\nrequire('./staged/test/order.test.mjs');\n"
    return files


def _build_context(destination, candidate, reviewed, archive_sha, scenario):
    expected = _fixed_modules(scenario)
    if _verify_archive(candidate, reviewed) != archive_sha:
        raise ValueError("candidate archive hash changed before use")
    # Reopen into a single bounded buffer, pin it again, and copy only the
    # two known names. No archive extraction, tree traversal, or discovery.
    with os.fdopen(os.open(candidate, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT or sha256(raw).hexdigest() != archive_sha:
        raise ValueError("candidate archive changed at build context capture")
    with ZipFile(BytesIO(raw)) as archive:
        exact = {name: archive.read(name) for name in expected}
    if exact != expected:
        raise ValueError("candidate is not the fixed committed staged Node case")
    files = _worker_files() | {"staged/" + name: data for name, data in exact.items()}
    destination.mkdir(mode=0o700)
    for name, data in files.items():
        entry = destination / name
        entry.parent.mkdir(parents=True, exist_ok=True)
        with entry.open("xb") as output:
            output.write(data)
    return {name: sha256(data).hexdigest() for name, data in sorted(files.items())}


async def _prepare(root):
    work = root / "workspace"
    private = root / "private"
    work.mkdir()
    private.mkdir(mode=0o700)
    for name, data in _fixed_modules("baseline").items():
        entry = work / name
        entry.parent.mkdir(exist_ok=True)
        entry.write_bytes(data)
    (work / "package.json").write_text("unselected and intentionally invalid\n")
    selection = Workspace(work), [staging._SOURCE], [staging._TEST]
    baseline = await snapshot(*selection)
    contexts = {}
    for scenario in _CASES:
        if scenario == "regression":
            (work / staging._SOURCE).write_bytes(_REGRESSION)
            stale = private / "stale.zip"
            try:
                await _stage(*selection, baseline["snapshot_sha256"], stale)
            except SnapshotMismatch:
                if stale.exists():
                    raise ValueError("stale selection unexpectedly produced a candidate")
            else:
                raise ValueError("stale selection was not refused")
        preview = baseline if scenario == "baseline" else await snapshot(*selection)
        candidate = private / f"{scenario}.zip"
        staged = await _stage(*selection, preview["snapshot_sha256"], candidate)
        context = root / f"build-{scenario}"
        # _verify_archive expects the stored preview object, not derived stage metadata.
        hashes = _build_context(context, candidate, preview, staged["archive_sha256"], scenario)
        contexts[scenario] = (context, {"archive_sha256": staged["archive_sha256"], "inputs": hashes})
    left, right = (contexts[case][1]["inputs"] for case in _CASES)
    if set(left) != set(right) or {p for p in left if left[p] != right[p]} != {"staged/" + staging._SOURCE}:
        raise ValueError("staged Node cases must differ only in the imported fixture sibling")
    return contexts


def _verify_context(context, hashes):
    workspace = Workspace(context)
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("closed Node build context was redirected")
    files = set(hashes)
    dirs = {parent.as_posix() for name in files for parent in Path(name).parents} - {"."}
    observed = set()
    for entry in context.rglob("*"):
        name = entry.relative_to(context).as_posix()
        info = entry.lstat()
        if stat.S_ISDIR(info.st_mode) and name in dirs:
            continue
        if not stat.S_ISREG(info.st_mode) or name not in files:
            raise ValueError("closed Node build context contains unexpected metadata")
        with workspace.entry(name) as (fd, filename):
            data = workspace._read(fd, filename).encode("utf-8")
        if sha256(data).hexdigest() != hashes[name]:
            raise ValueError("closed Node build context bytes changed")
        observed.add(name)
    if observed != files:
        raise ValueError("closed Node build context is missing expected files")


def _build_image(root, context, hashes, endpoint, scenario):
    _verify_context(context, hashes)
    config = root / "docker"
    iid = root / f"image-{scenario}"
    worker._unchanged(endpoint)
    worker.local_docker("build", "--network=none", "--iidfile", str(iid), str(context), timeout=180, config=config)
    image = iid.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("expected immutable staged Node image identity")
    observed = worker._one(worker.local_docker("image", "inspect", image))
    if (observed.get("Id") != image or observed.get("Os") != "linux"
            or not worker._config_matches(observed.get("Config", {}), worker._ENV)):
        raise ValueError("unexpected staged Node image configuration")
    worker._unchanged(endpoint)
    return image


def _build_and_run(root, context, hashes, endpoint, scenario):
    image = _build_image(root, context, hashes, endpoint, scenario)
    return {"image_id": image, **asyncio.run(worker._run(image, endpoint, scenario))}


def rehearse():
    endpoint = worker.socket_identity(worker.SOCKET)
    with TemporaryDirectory(prefix="xenteck-node-staged-execution-") as temporary:
        root = Path(temporary).resolve()
        (root / "docker").mkdir(mode=0o700)
        prepared = asyncio.run(_prepare(root))
        cases = {}
        for scenario, (context, evidence) in prepared.items():
            cases[scenario] = evidence | _build_and_run(root, context, evidence["inputs"], endpoint, scenario)
        if cases["baseline"]["image_id"] == cases["regression"]["image_id"]:
            raise ValueError("staged Node inputs unexpectedly produced identical images")
        return {"schema_version": 1, "mode": "fixed_staged_esm_in_networkless_docker",
                "stale_preview_refused_before_build": True, "cases": cases}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        print(json.dumps(rehearse(), sort_keys=True))
    except OSError:
        parser.exit(2, "Fixed staged Node execution needs the trusted local Docker backend and fixture.\n")
    except TimeoutError:
        parser.exit(2, "Fixed staged Node execution timed out.\n")
    except ValueError as exc:
        parser.exit(2, f"Fixed staged Node execution could not verify: {exc}\n")


if __name__ == "__main__":
    main()
