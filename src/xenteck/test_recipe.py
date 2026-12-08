"""Private saved inputs for the fixed operator Python test runner."""

import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from .governed_surface import add_options
from .execution_receipt import receipt_store_identity, selected_receipt_snapshot, validate_receipt_name
from .private_artifact import publish
from .workspace import Workspace

_MAX_RECIPE = 32_768
_FIELDS = {"version", "workspace", "workspace_sha256", "image", "timeout", "paths"}
_FOCUSED_FIELDS = _FIELDS | {"cases"}
_PREVIEW_ONLY = "/nonexistent/xenteck-preview-does-not-run-docker"


def _workspace_digest(workspace):
    return sha256(workspace.identity().encode()).hexdigest()


def _private_path(path):
    path = Path(path).absolute()
    info = path.parent.lstat()
    if (path.parent.resolve() != path.parent or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise ValueError("recipe must reside in a private, real operator-owned directory")
    return path


def _outside_workspace(path, workspace):
    if (workspace.root.resolve() != workspace.root or path.is_relative_to(workspace.root)
            or not all(c.isprintable() for c in str(workspace.root))):
        raise ValueError("select a real workspace and place the recipe outside it")


def _recipe_file_marker(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise ValueError("invalid private recipe file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _pairs(pairs):
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("duplicate recipe field")
        record[key] = value
    return record


def _cases(record):
    from .project_tests import normalize_project_test_cases

    if record["version"] == 1:
        return ()
    selected = record["cases"]
    if type(selected) is not list or not selected:
        raise ValueError("focused recipe requires an exact nonempty case list")
    canonical = normalize_project_test_cases(tuple(selected))
    if list(canonical) != selected:
        raise ValueError("focused recipe case list is not canonical")
    return canonical



def _read(path, *, expected_workspace=None, expected_file=None):
    path = _private_path(path)
    if expected_workspace is not None:
        _outside_workspace(path, expected_workspace)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        marker = _recipe_file_marker(os.fstat(stream.fileno()))
        if expected_file is not None and marker != expected_file:
            raise ValueError("recipe changed during preview")
        data = stream.read(_MAX_RECIPE + 1)
    if len(data) > _MAX_RECIPE:
        raise ValueError("recipe exceeds the byte limit")
    try:
        record = json.loads(data, object_pairs_hook=_pairs)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid recipe JSON") from exc
    if type(record) is not dict or type(record.get("version")) is not int or record["version"] not in (1, 2):
        raise ValueError("invalid recipe fields")
    required = _FIELDS if record["version"] == 1 else _FOCUSED_FIELDS
    if (set(record) != required or not isinstance(record["workspace"], str)
            or not Path(record["workspace"]).is_absolute() or not isinstance(record["image"], str)
            or type(record["timeout"]) not in {int, float} or not 1 <= record["timeout"] <= 60
            or not isinstance(record["paths"], list)
            or not all(isinstance(item, str) for item in record["paths"])):
        raise ValueError("invalid recipe fields")
    if any(f"tests/{case.split('.', 1)[0]}.py" not in record["paths"] for case in _cases(record)):
        raise ValueError("focused recipe does not select its exact test module")
    if expected_workspace is not None:
        if record["workspace"] != str(expected_workspace.root):
            raise ValueError("recipe does not belong to this workspace")
        workspace = expected_workspace
    else:
        workspace = Workspace(record["workspace"])
    _outside_workspace(path, workspace)
    if _workspace_digest(workspace) != record["workspace_sha256"]:
        raise ValueError("recipe workspace identity changed; create a new recipe")
    return record, workspace


async def preview_bound_recipe(path, workspace, identity):
    """Preview one explicit private recipe without opening any recorded foreign workspace."""
    from .project_tests import ProjectTests

    path = Path(path)
    if not path.is_absolute() or workspace.identity() != identity:
        raise ValueError("recipe requires the original workspace and an absolute private path")
    _outside_workspace(path, workspace)
    path = _private_path(path)
    marker = _recipe_file_marker(path.lstat())
    recipe, _ = _read(path, expected_workspace=workspace, expected_file=marker)
    # Keep the same numeric encoding used by the recipe CLI's snapshot path.
    value = recipe["timeout"]
    timeout = 20 if type(value) is int and value == 20 else float(value)
    runner = ProjectTests(_PREVIEW_ONLY, "/var/run/docker.sock", recipe["image"], timeout, cases=_cases(recipe))
    manifest, digest, _ = await runner.snapshot(workspace, recipe["paths"])
    if (manifest["workspace"] != identity or workspace.identity() != identity
            or _recipe_file_marker(_private_path(path).lstat()) != marker):
        raise ValueError("recipe or workspace changed during preview")
    view = {"paths": tuple(manifest["files"]), "timeout": manifest["timeout"],
            "image_digest": manifest["image"].split("@", 1)[1], "snapshot": digest}
    if "cases" in manifest:
        view["cases"] = tuple(manifest["cases"])
    return view


async def compare_recipe_receipt(path, workspace, store, name):
    """Compare a current confined preview with metadata from an explicit prior run."""
    validate_receipt_name(name)
    store = Path(store)
    _outside_workspace(store, workspace)
    identity = workspace.identity()
    store_identity = receipt_store_identity(store)
    current = await preview_bound_recipe(path, workspace, identity)
    state, recorded = selected_receipt_snapshot(store, name, store_identity)
    if workspace.identity() != identity:
        raise ValueError("workspace changed during comparison")
    relation = ("unknown" if recorded is None else
                "same_snapshot" if recorded == current["snapshot"] else "different_snapshot")
    return {"receipt_state": state, "snapshot_relation": relation}


def review_recipe_inputs(path, workspace, test, import_root, expected_sha256, depth):
    """Compare a saved selection with static local candidates; never build a run."""
    from .project_tests import is_project_test_path, validate_project_test_paths
    from .python_dependencies import dependency_walk

    path = Path(path)
    if not path.is_absolute() or not is_project_test_path(test):
        raise ValueError("choose an absolute private recipe and one selected test file")
    identity = workspace.identity()
    _outside_workspace(path, workspace)
    marker = _recipe_file_marker(_private_path(path).lstat())
    recipe, _ = _read(path, expected_workspace=workspace, expected_file=marker)
    validate_project_test_paths(recipe["paths"])
    selected = set(recipe["paths"])
    if test not in selected:
        raise ValueError("test is not in the saved selection")
    walk = dependency_walk(workspace, test, import_root, expected_sha256, depth,
                           allow_standalone_test=True)
    if workspace.identity() != identity or _recipe_file_marker(_private_path(path).lstat()) != marker:
        raise ValueError("recipe or workspace changed during review")
    candidates = {node["path"] for node in walk["nodes"]
                  if node["path"] != test and node["state"] == "inspected"}
    return {
        "basis": "bounded_static_local_candidates_only",
        "test_path": test,
        "depth_limit": depth,
        "selected_candidate_paths": sorted(candidates & selected),
        "missing_candidate_paths": sorted(candidates - selected),
        "frontier_sites": walk["frontier"],
        "uncertain_import_sites": sum(edge["disposition"] == "not_followed"
                                      or edge.get("member_resolution") == "not_established"
                                      for edge in walk["imports"]),
        "uninspected_candidates": sum(node["state"] != "inspected" for node in walk["nodes"]),
    }


def main(argv, *, runner_type, launch):
    parser = argparse.ArgumentParser(prog="xenteck project-tests recipe", description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    create = commands.add_parser("create", help="Save inputs without granting approval")
    create.add_argument("recipe")
    create.add_argument("--workspace", required=True)
    create.add_argument("--image", required=True)
    create.add_argument("--timeout", type=float, default=20)
    create.add_argument("--case", action="append", default=[], metavar="MODULE.CLASS.METHOD",
                        help="Save an exact focused unittest selection, not an approval (repeatable)")
    create.add_argument("paths", nargs="+")
    preview = commands.add_parser("preview", help="Compute a fresh approval fingerprint")
    preview.add_argument("recipe")
    compare = commands.add_parser(
        "compare-receipt", help="Compare current inputs with one earlier private test receipt, offline")
    compare.add_argument("recipe")
    compare.add_argument("--workspace", required=True)
    compare.add_argument("--store", required=True)
    compare.add_argument("--receipt", required=True)
    review = commands.add_parser("review-inputs", help="Find bounded static local candidates missing from a recipe")
    review.add_argument("recipe")
    review.add_argument("--workspace", required=True)
    review.add_argument("--test", required=True, help="One selected tests/test_*.py file")
    review.add_argument("--sha256", required=True, help="Exact selected test file digest")
    review.add_argument("--import-root", required=True, help="Visible import root relative to the workspace, or .")
    review.add_argument("--depth", required=True, type=int, choices=(1, 2, 3))
    run = commands.add_parser("run", help="Run a snapshot that has been separately approved")
    run.add_argument("recipe")
    add_options(run, epoch=True)
    run.add_argument("--approve", required=True, metavar="SNAPSHOT_SHA256")
    run.add_argument("--stream", action="store_true")
    run.add_argument("--receipt-dir")
    run.add_argument("--docker", help="Explicit trusted Docker executable; never stored")
    run.add_argument("--socket", help="Explicit local Docker socket; never stored")
    args = parser.parse_args(argv)
    if args.mode == "review-inputs":
        try:
            if not Path(args.workspace).is_absolute():
                raise ValueError("expected an absolute workspace")
            report = review_recipe_inputs(args.recipe, Workspace(args.workspace), args.test,
                                          args.import_root, args.sha256, args.depth)
        except (OSError, ValueError, RecursionError):
            parser.exit(2, "Could not review inputs. Check the original workspace, private recipe and test pin.\n")
        print(json.dumps(report, sort_keys=True))
        return 0
    if args.mode == "compare-receipt":
        try:
            if not Path(args.workspace).is_absolute():
                raise ValueError("expected an absolute workspace")
            result = asyncio.run(compare_recipe_receipt(
                args.recipe, Workspace(args.workspace), args.store, args.receipt))
        except (OSError, ValueError, RecursionError):
            parser.exit(2, "Could not compare. Check the original workspace, private recipe and receipt selection.\n")
        print(json.dumps(result, sort_keys=True))
        return 0
    try:
        if args.mode == "create":
            path = _private_path(args.recipe)
            workspace = Workspace(args.workspace)
            _outside_workspace(path, workspace)
            runner = runner_type(_PREVIEW_ONLY, "/var/run/docker.sock", args.image, args.timeout,
                                 cases=tuple(args.case))
            manifest, _, _ = asyncio.run(runner.snapshot(workspace, args.paths))
            record = {"version": 1, "workspace": str(workspace.root), "workspace_sha256": _workspace_digest(workspace),
                      "image": args.image, "timeout": args.timeout, "paths": list(manifest["files"])}
            if "cases" in manifest:
                record.update(version=2, cases=manifest["cases"])
            data = (json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n").encode()
            if len(data) > _MAX_RECIPE:
                raise ValueError("recipe exceeds the byte limit")
            publish(path, data)
            print(json.dumps({"created": True, "file_count": len(record["paths"])}))
            return 0
        recipe, workspace = _read(args.recipe)
        flags = ["--workspace", str(workspace.root), "--image", recipe["image"]]
        if type(recipe["timeout"]) is not int or recipe["timeout"] != 20:
            flags += ["--timeout", str(recipe["timeout"])]
        for case in _cases(recipe):
            flags.extend(("--case", case))
        if args.mode == "run":
            flags += ["--approve", args.approve]
            if args.governance_config is not None:
                flags += ["--governance-config", args.governance_config]
            if args.governance_generation is not None:
                flags += ["--governance-generation", str(args.governance_generation)]
            for name in ("docker", "socket", "receipt_dir"):
                value = getattr(args, name)
                if value is not None:
                    flags += ["--" + name.replace("_", "-"), value]
            if args.stream:
                flags += ["--stream"]
        return launch(flags + ["--", *recipe["paths"]])
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
