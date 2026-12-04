"""Private saved inputs for the fixed operator Python test runner."""

import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

from .private_artifact import publish
from .workspace import Workspace

_MAX_RECIPE = 32_768
_FIELDS = {"version", "workspace", "workspace_sha256", "image", "timeout", "paths"}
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


def _read(path):
    path = _private_path(path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError("invalid private recipe file")
        data = stream.read(_MAX_RECIPE + 1)
    if len(data) > _MAX_RECIPE:
        raise ValueError("recipe exceeds the byte limit")
    try:
        record = json.loads(data)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid recipe JSON") from exc
    if (not isinstance(record, dict) or set(record) != _FIELDS or type(record["version"]) is not int
            or record["version"] != 1 or not isinstance(record["workspace"], str)
            or not Path(record["workspace"]).is_absolute() or not isinstance(record["image"], str)
            or type(record["timeout"]) not in {int, float} or not 1 <= record["timeout"] <= 60
            or not isinstance(record["paths"], list)
            or not all(isinstance(item, str) for item in record["paths"])):
        raise ValueError("invalid recipe fields")
    workspace = Workspace(record["workspace"])
    _outside_workspace(path, workspace)
    if _workspace_digest(workspace) != record["workspace_sha256"]:
        raise ValueError("recipe workspace identity changed; create a new recipe")
    return record, workspace


def main(argv, *, runner_type, launch):
    parser = argparse.ArgumentParser(prog="xenteck project-tests recipe", description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    create = commands.add_parser("create", help="Save inputs without granting approval")
    create.add_argument("recipe")
    create.add_argument("--workspace", required=True)
    create.add_argument("--image", required=True)
    create.add_argument("--timeout", type=float, default=20)
    create.add_argument("paths", nargs="+")
    preview = commands.add_parser("preview", help="Compute a fresh approval fingerprint")
    preview.add_argument("recipe")
    run = commands.add_parser("run", help="Run a snapshot that has been separately approved")
    run.add_argument("recipe")
    run.add_argument("--approve", required=True, metavar="SNAPSHOT_SHA256")
    run.add_argument("--stream", action="store_true")
    run.add_argument("--receipt-dir")
    run.add_argument("--docker", help="Explicit trusted Docker executable; never stored")
    run.add_argument("--socket", help="Explicit local Docker socket; never stored")
    args = parser.parse_args(argv)
    try:
        if args.mode == "create":
            path = _private_path(args.recipe)
            workspace = Workspace(args.workspace)
            _outside_workspace(path, workspace)
            runner = runner_type(_PREVIEW_ONLY, "/var/run/docker.sock", args.image, args.timeout)
            manifest, _, _ = asyncio.run(runner.snapshot(workspace, args.paths))
            record = {"version": 1, "workspace": str(workspace.root), "workspace_sha256": _workspace_digest(workspace),
                      "image": args.image, "timeout": args.timeout, "paths": list(manifest["files"])}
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
        if args.mode == "run":
            flags += ["--approve", args.approve]
            for name in ("docker", "socket", "receipt_dir"):
                value = getattr(args, name)
                if value is not None:
                    flags += ["--" + name.replace("_", "-"), value]
            if args.stream:
                flags += ["--stream"]
        return launch(flags + ["--", *recipe["paths"]])
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
