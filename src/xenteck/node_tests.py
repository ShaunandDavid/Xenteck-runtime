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
    return {"manifest": manifest, "snapshot_sha256": _fingerprint(manifest), "execution_enabled": False}, contents


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def _fingerprint(manifest):
    return sha256(_canonical(manifest)).hexdigest()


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
    parser.add_argument("--workspace", help="Explicit workspace for file selection and project tests")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "verify", "stage"):
        sub = commands.add_parser(command)
        sub.add_argument("--source", action="append", default=[], metavar="FILE")
        sub.add_argument("--test", action="append", required=True, metavar="FILE")
        if command != "preview":
            sub.add_argument("--expect", required=True, metavar="SHA256")
        if command == "stage":
            sub.add_argument("--destination", required=True, metavar="NEW_PRIVATE_ZIP")
    inspect_parser = commands.add_parser("inspect-candidate")
    inspect_parser.add_argument("--archive", required=True, metavar="PRIVATE_ZIP")
    inspect_parser.add_argument("--expect-archive", required=True, metavar="SHA256")
    inspect_parser.add_argument("--expect-snapshot", required=True, metavar="SHA256")
    prepare = commands.add_parser("review-run", help="Prepare a private, nonauthorizing Node run review")
    prepare.add_argument("--archive", required=True, metavar="PRIVATE_ZIP")
    prepare.add_argument("--expect-archive", required=True, metavar="SHA256")
    prepare.add_argument("--expect-snapshot", required=True, metavar="SHA256")
    prepare.add_argument("--destination", required=True, metavar="NEW_PRIVATE_JSON")
    check = commands.add_parser("inspect-run-review", help="Verify a run review without authorizing it")
    check.add_argument("--archive", required=True, metavar="PRIVATE_ZIP")
    check.add_argument("--review", required=True, metavar="PRIVATE_JSON")
    check.add_argument("--expect-review", required=True, metavar="SHA256")
    for command in ("project-preview", "project-run"):
        sub = commands.add_parser(command)
        sub.add_argument("--source", action="append", default=[], metavar="FILE")
        sub.add_argument("--test", action="append", required=True, metavar="FILE")
        sub.add_argument("--timeout", type=int, default=15, metavar="SECONDS")
        sub.add_argument("--dependency-archive", metavar="PRIVATE_TGZ")
        sub.add_argument("--dependency-sha256", metavar="SHA256")
        sub.add_argument("--offline-package", nargs=2, action="append", metavar=("PRIVATE_TGZ", "SHA256"))
        sub.add_argument("--dependency-root", action="append", metavar="PACKAGE_NAME")
        if command == "project-run":
            sub.add_argument("--approve", required=True, metavar="RUN_SHA256")
    args = parser.parse_args(argv)
    try:
        if args.command in {"review-run", "inspect-run-review"}:
            if args.workspace is not None:
                parser.error("run review uses a private candidate, not a workspace")
            from .node_run_review import inspect_review, prepare_review
            if args.command == "review-run":
                report = prepare_review(args.archive, args.expect_archive, args.expect_snapshot, args.destination)
            else:
                report = inspect_review(args.archive, args.review, args.expect_review)
        elif args.command == "inspect-candidate":
            if args.workspace is not None:
                parser.error("inspect-candidate does not open a workspace")
            from .node_candidate import inspect_candidate
            report = inspect_candidate(args.archive, args.expect_archive, args.expect_snapshot)
        elif args.command in {"project-preview", "project-run"}:
            if args.workspace is None:
                parser.error("--workspace is required for project tests")
            from . import node_project
            from .node_archive import NodeArchiveMismatch
            from .sandbox import SandboxUnavailable
            workspace = Workspace(args.workspace)
            if (args.dependency_archive is None) != (args.dependency_sha256 is None):
                parser.error("supply both --dependency-archive and --dependency-sha256")
            dependency = ((args.dependency_archive, args.dependency_sha256)
                          if args.dependency_archive is not None else None)
            if (args.offline_package is None) != (args.dependency_root is None):
                parser.error("supply both --offline-package pairs and explicit --dependency-root names")
            package_set = ((args.offline_package, args.dependency_root)
                           if args.offline_package is not None else None)
            try:
                if args.command == "project-preview":
                    report = asyncio.run(node_project.preview(workspace, args.source, args.test, args.timeout,
                                                              dependency=dependency, package_set=package_set))
                else:
                    report = asyncio.run(node_project.run(workspace, args.source, args.test, args.timeout,
                                                          args.approve, dependency=dependency, package_set=package_set))
            except (node_project.NodeProjectMismatch, NodeArchiveMismatch) as exc:
                parser.exit(3, f"{exc}\n")
            except (SandboxUnavailable, OSError, TimeoutError):
                parser.exit(2, "Node project backend failed, exceeded its limits or did not confirm cleanup\n")
        else:
            if args.workspace is None:
                parser.error("--workspace is required for preview, verify and stage")
            workspace = Workspace(args.workspace)
            if args.command == "stage":
                from .node_candidate import _stage
                report = {"status": "candidate_staged",
                          **asyncio.run(_stage(workspace, args.source, args.test, args.expect, args.destination))}
            else:
                report = asyncio.run(observe(workspace, args.source, args.test, getattr(args, "expect", None)))
    except SnapshotMismatch as exc:
        parser.exit(3, f"{exc}\n")
    except FileExistsError:
        parser.exit(2, "destination already exists; choose a new private file\n")
    except (OSError, UnicodeError):
        parser.exit(2, "could not access the selected confined files or private candidate\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(report, sort_keys=True))
    return report["exit_code"] if args.command == "project-run" else 0


if __name__ == "__main__":
    raise SystemExit(main())
