"""Preview and re-check an explicit JavaScript test file selection without executing it."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import re

from .workspace import Workspace

_MAX_FILES = 24
_MAX_TOTAL = 256 * 1024
_PATH = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_-]*/)*[A-Za-z_][A-Za-z0-9_.-]*\.(?:cjs|mjs)")
_TEST_SUFFIX = (".test.cjs", ".test.mjs")
_SHA = re.compile(r"[a-f0-9]{64}")


def _paths(sources, tests):
    chosen = [(path, "source") for path in sources] + [(path, "test") for path in tests]
    if not tests or len(chosen) > _MAX_FILES:
        raise ValueError("select at least one test and at most 24 files in total")
    if any(len(path) > 256 or not _PATH.fullmatch(path) for path, _ in chosen):
        raise ValueError("select explicit relative .cjs or .mjs module files with safe names")
    if any(path.endswith(_TEST_SUFFIX) != (role == "test") for path, role in chosen):
        raise ValueError("use .test.cjs or .test.mjs for test files only")
    if len({path.casefold() for path, _ in chosen}) != len(chosen):
        raise ValueError("select distinct paths without case aliases")
    return sorted(chosen)


async def _capture(workspace, sources, tests):
    """Capture one bounded byte set and describe it without granting authority."""
    selected = _paths(sources, tests)
    if workspace.root.resolve(strict=True) != workspace.root:
        raise ValueError("select an ordinary workspace root without symlink components")
    identity = workspace.identity()
    files, contents, total = [], {}, 0
    for path, role in selected:
        data = (await workspace.read(path)).encode("utf-8")
        if b"\0" in data:
            raise ValueError("selected files must be UTF-8 modules without NUL")
        total += len(data)
        if total > _MAX_TOTAL:
            raise ValueError("test snapshot exceeds 256 KiB")
        files.append({"path": path, "role": role, "bytes": len(data), "sha256": sha256(data).hexdigest()})
        contents[path] = data
    if workspace.root.resolve(strict=True) != workspace.root or workspace.identity() != identity:
        raise ValueError("selected workspace changed during the preview")
    manifest = {"schema_version": 1, "purpose": "node_test_selection_preview",
                "workspace_sha256": sha256(identity.encode("utf-8")).hexdigest(),
                "files": files, "total_bytes": total}
    wire = json.dumps(manifest, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {"manifest": manifest, "snapshot_sha256": sha256(wire).hexdigest(), "execution_enabled": False}, contents


async def snapshot(workspace, sources, tests):
    """Return only review metadata, never source bytes or authorization."""
    report, _ = await _capture(workspace, sources, tests)
    return report


class SnapshotMismatch(ValueError):
    pass


async def observe(workspace, sources, tests, expected=None):
    if expected is not None and not _SHA.fullmatch(expected):
        raise ValueError("provide the reviewed lowercase SHA-256")
    report = await snapshot(workspace, sources, tests)
    if expected is not None and not compare_digest(report["snapshot_sha256"], expected):
        raise SnapshotMismatch("selection, workspace or bytes changed; preview again")
    return {"status": "matches_preview" if expected is not None else "preview", **report}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck node-tests", description=__doc__)
    parser.add_argument("--workspace", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "verify"):
        sub = commands.add_parser(command)
        sub.add_argument("--source", action="append", default=[], metavar="FILE")
        sub.add_argument("--test", action="append", required=True, metavar="FILE")
        if command == "verify":
            sub.add_argument("--expect", required=True, metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        report = asyncio.run(observe(Workspace(args.workspace), args.source, args.test,
                                     getattr(args, "expect", None)))
    except SnapshotMismatch as exc:
        parser.exit(3, f"{exc}\n")
    except (OSError, UnicodeError):
        parser.exit(2, "could not read the selected regular UTF-8 files in the workspace\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
