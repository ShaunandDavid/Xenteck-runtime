"""Stage a fixed synthetic Node test selection without launching JavaScript."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from xenteck.node_candidate import _stage
from xenteck.node_tests import SnapshotMismatch, snapshot
from xenteck.workspace import Workspace

_SOURCE = "src/order.mjs"
_TEST = "test/order.test.mjs"
_BYTES = {
    _SOURCE: b"export const cents = 170;\n",
    _TEST: b"import { cents } from '../src/order.mjs';\n"
           b"import assert from 'node:assert/strict';\n"
           b"import { test } from 'node:test';\n"
           b"test('mixed order', () => assert.equal(cents, 170, 'fixture subtotal regression'));\n",
}


async def rehearse():
    with TemporaryDirectory(prefix="xenteck-node-staging-") as tmp:
        root = Path(tmp).resolve()
        source, private = root / "workspace", root / "private"
        source.mkdir()
        private.mkdir(mode=0o700)
        for path, data in _BYTES.items():
            (source / path).parent.mkdir(exist_ok=True)
            (source / path).write_bytes(data)
        (source / "package.json").write_bytes(b"not a package configuration to load\n")
        workspace = Workspace(source)
        select = (workspace, [_SOURCE], [_TEST])
        preview = await snapshot(*select)
        pin = preview["snapshot_sha256"]
        target = private / "candidate.zip"
        result = await _stage(*select, pin, target)
        with ZipFile(target) as independent:
            if set(independent.namelist()) != {*_BYTES, "selection.json"}:
                raise ValueError("independent read observed an unexpected file")
            for name, data in _BYTES.items():
                if independent.read(name) != data or (source / name).read_bytes() != data:
                    raise ValueError("independent read disagreed with the staged or source bytes")
        if sha256(target.read_bytes()).hexdigest() != result["archive_sha256"]:
            raise ValueError("independent archive hash check failed")
        (source / _SOURCE).write_bytes(b"export const cents = 171;\n")
        stale = private / "stale.zip"
        try:
            await _stage(*select, pin, stale)
        except SnapshotMismatch:
            if stale.exists():
                raise ValueError("stale selection created an archive")
        else:
            raise ValueError("stale selection was accepted")
        if sha256(target.read_bytes()).hexdigest() != result["archive_sha256"]:
            raise ValueError("source edit altered the existing candidate archive")
        return {"schema_version": 1, "mode": "synthetic_node_staging_without_execution",
                "file_count": len(_BYTES), "archive_sha256": result["archive_sha256"],
                "source_preserved_at_stage": True, "stale_preview_refused": True,
                "staged_independently": True, "execution_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        print(json.dumps(asyncio.run(rehearse()), sort_keys=True))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Synthetic staging rehearsal did not complete: {exc}\n")


if __name__ == "__main__":
    main()
