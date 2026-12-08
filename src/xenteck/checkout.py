"""Prepare isolated, commit-bound task files and review proposed edits."""
import argparse
import asyncio
from difflib import unified_diff
from hashlib import sha256
import json
from itertools import islice
import os
import re
from pathlib import Path
import shutil
import stat

from .execution_receipt import _private_dir
from .private_artifact import publish as _private_publish
from .repository import Repository, RepositoryError, _OID, _valid_path
from .workspace import MAX_FILE, Workspace

_MAX_TOTAL = 1_048_576
_MANIFEST = "manifest.json"
_MAX_BUNDLE = 16 * _MAX_TOTAL
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _encoded(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


async def _head(repo):
    value = (await repo._git("rev-parse", "--verify", "HEAD", limit=128)).strip()
    if not _OID.fullmatch(value):
        raise RepositoryError("could not verify the checkout's HEAD")
    return value.decode("ascii")


async def _committed(repo, commit, paths, *, check_clean=False):
    if not isinstance(commit, str) or not _OID.fullmatch(commit.encode()):
        raise ValueError("select a complete Git commit ID")
    if (not 1 <= len(paths) <= 64 or len(set(paths)) != len(paths)
            or any(not _valid_path(path) for path in paths)):
        raise ValueError("select 1–64 distinct, confined paths")
    try:
        async with asyncio.timeout(30):
            await repo._verify_checkout()
            if await _head(repo) != commit:
                raise RepositoryError("source HEAD changed; prepare from the current commit")
            files = {}
            size = 0
            for path in sorted(paths):
                oid = repo._blob_id(
                    await repo._git("ls-tree", "-z", commit, "--", path), path, True)
                if not oid:
                    raise RepositoryError("each selected path must be a regular committed file")
                data = await repo._git("cat-file", "blob", oid[1].decode("ascii"))
                size += len(data)
                if size > _MAX_TOTAL:
                    raise RepositoryError("selected files exceed the total size limit")
                content = data.decode("utf-8")
                if check_clean:
                    indexed = repo._blob_id(
                        await repo._git("ls-files", "--stage", "-z", "--", path), path, False)
                    try:
                        working = await repo.workspace.read(path)
                    except FileNotFoundError:
                        working = None
                    if indexed != oid or working != content:
                        raise RepositoryError("a selected source file changed; proposal is stale")
                files[path] = content
            if await _head(repo) != commit:
                raise RepositoryError("source HEAD changed during inspection")
            return files
    except TimeoutError:
        raise RepositoryError("repository snapshot exceeded its time limit") from None


def _manifest(repo, workspace, commit, files):
    return {"version": 1, "source": repo.identity, "workspace": workspace.identity(),
            "commit": commit, "baseline": {path: _digest(text) for path, text in files.items()}}


def _destination(repo, path):
    target = Path(path).absolute()
    if (target.resolve() != target or target.is_relative_to(repo.root)
            or repo.root.is_relative_to(target) or not target.parent.is_dir()):
        raise ValueError("destination must be a real, separate path with an existing parent")
    return target


async def prepare(repo, dest, commit, paths):
    target = _destination(repo, dest)
    files = await _committed(repo, commit, paths)
    target.mkdir(mode=0o700)  # Never replace existing tasks.
    try:
        taskdir = target / "workspace"
        taskdir.mkdir(mode=0o700)
        workspace = Workspace(taskdir)
        for path, content in files.items():
            (taskdir / path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            await workspace.write(path, content)
        manifest = _manifest(repo, workspace, commit, files)
        await Workspace(target).write(_MANIFEST, _encoded(manifest))
        return {"commit": commit, "workspace": str(taskdir), "files": sorted(files)}
    except BaseException:
        shutil.rmtree(target)
        raise


def _verify_paths(workspace, expected):
    files, directories = set(expected), {}
    for path in sorted(files):
        parent = "."
        for part in Path(path).parts:
            directories.setdefault(parent, set()).add(part)
            parent = (Path(parent) / part).as_posix()
    queue = ["."]
    while queue:
        parent = queue.pop()
        allowed = directories[parent]
        present = set()
        with os.scandir(workspace.root / parent) as entries:
            for entry in islice(entries, len(allowed) + 1):
                path = (Path(parent) / entry.name).as_posix()
                if entry.is_dir(follow_symlinks=False):
                    if path not in directories:
                        raise RepositoryError("proposal contains an unapproved directory")
                    queue.append(path)
                elif path not in files:
                    raise RepositoryError("proposal contains an unapproved file")
                present.add(entry.name)
        if present != allowed:
            raise RepositoryError("proposal is missing a selected file")


async def _candidate(repo, dest):
    target = _destination(repo, dest)
    workspace = Workspace(target / "workspace")
    manifest = json.loads(await Workspace(target).read(_MANIFEST))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("baseline"), dict):
        raise RepositoryError("invalid workspace manifest")
    commit = manifest.get("commit")
    paths = tuple(manifest["baseline"])
    before = await _committed(repo, commit, paths, check_clean=True)
    if manifest != _manifest(repo, workspace, commit, before):
        raise RepositoryError("workspace manifest no longer matches its source and baseline")
    _verify_paths(workspace, paths)
    after = {path: await workspace.read(path) for path in before}
    if sum(len(text.encode("utf-8")) for text in after.values()) > _MAX_TOTAL:
        raise RepositoryError("proposal exceeds the total size limit")
    return manifest, before, after


async def propose(repo, dest):
    manifest, before, after = await _candidate(repo, dest)
    changes = []
    for path, baseline in before.items():
        updated = after[path]
        if updated != baseline:
            change = "".join(unified_diff(baseline.splitlines(keepends=True),
                                          updated.splitlines(keepends=True),
                                          fromfile="base", tofile="candidate"))
            changes.append({"path": path, "before": _digest(baseline), "after": _digest(updated),
                            "diff": change[:1600], "truncated": len(change) > 1600})
    return {"commit": manifest["commit"], "changes": changes,
            "proposal_sha256": _digest(_encoded({"manifest": manifest, "changes": changes}))}


def _lf_lines(value):
    # Only LF separates Git text lines. Preserve CR and missing final LF.
    *complete, last = value.split("\n")
    return [line + "\n" for line in complete] + ([last] if last else [])


def _full_diff(before, after):
    old, new = _lf_lines(before), _lf_lines(after)
    if len(old) + len(new) <= 4096:
        diff = unified_diff(old, new, fromfile="base", tofile="candidate")
    else:
        # A full replacement hunk bounds work for line-heavy files rather than clipping.
        def span(length):
            return "0,0" if not length else "1" if length == 1 else f"1,{length}"

        diff = ["--- base\n", "+++ candidate\n", f"@@ -{span(len(old))} +{span(len(new))} @@\n"]
        diff.extend("-" + line for line in old)
        diff.extend("+" + line for line in new)
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in diff)


def _bundle(commit, before, after):
    if any("\x00" in value for value in (*before.values(), *after.values())):
        raise RepositoryError("review bundles require text without NUL bytes")
    changes = []
    for path, baseline in before.items():
        updated = after[path]
        if updated != baseline:
            changes.append({"path": path, "before": _digest(baseline), "after": _digest(updated),
                            "diff": _full_diff(baseline, updated), "candidate": updated})
    if not changes:
        raise RepositoryError("no changed files to bundle")
    return {"version": 1, "commit": commit,
            "baseline": {path: _digest(value) for path, value in before.items()},
            "changes": changes}



async def export_bundle(repo, dest, artifact):
    """Write a fingerprinted private report, not an instruction to mutate Git."""
    target = _destination(repo, artifact)
    if target.is_relative_to(_destination(repo, dest)):
        raise ValueError("keep review bundles outside the task copy")
    manifest, before, after = await _candidate(repo, dest)
    bundle = _bundle(manifest["commit"], before, after)
    raw = _encoded(bundle).encode("ascii")
    if len(raw) > _MAX_BUNDLE:
        raise RepositoryError("review bundle exceeds the byte limit")
    _private_publish(target, raw)
    return {"commit": bundle["commit"], "bundle_sha256": sha256(raw).hexdigest(),
            "changed_paths": [change["path"] for change in bundle["changes"]]}


async def _verified_content(repo, artifact, expected_sha256, *, require_private=False):
    """Reconstruct the exact canonical review and the selected resulting bytes."""
    target = _destination(repo, artifact)
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise RepositoryError("review bundle must be a standalone regular file")
        if require_private and (meta.st_uid != os.geteuid() or stat.S_IMODE(meta.st_mode) != 0o600):
            raise RepositoryError("composition requires private operator-owned review bundles")
        raw = stream.read(_MAX_BUNDLE + 1)
    if len(raw) > _MAX_BUNDLE:
        raise RepositoryError("review bundle exceeds the byte limit")
    if sha256(raw).hexdigest() != expected_sha256:
        raise RepositoryError("review bundle fingerprint does not match")
    try:
        bundle = json.loads(raw.decode("ascii"))
        if not isinstance(bundle, dict) or not isinstance(bundle.get("baseline"), dict):
            raise ValueError
        changes = bundle["changes"]
        paths = tuple(sorted(bundle["baseline"]))
        if (not 1 <= len(paths) <= 64 or not isinstance(changes, list)
                or not 1 <= len(changes) <= len(paths)):
            raise ValueError
        candidates = {}
        for change in changes:
            path, value = change["path"], change["candidate"]
            if (path not in paths or path in candidates or not isinstance(value, str)
                    or len(value.encode("utf-8")) > MAX_FILE):
                raise ValueError
            candidates[path] = value
    except (KeyError, TypeError, ValueError, RecursionError):
        raise RepositoryError("invalid review bundle") from None
    before = await _committed(repo, bundle.get("commit"), paths, check_clean=True)
    after = before | candidates
    if sum(len(value.encode("utf-8")) for value in after.values()) > _MAX_TOTAL:
        raise RepositoryError("review exceeds the total size limit")
    verified = _bundle(bundle["commit"], before, after)
    # Comparing canonical bytes rejects altered metadata, duplicate JSON keys,
    # unknown fields, false digests, missing/altered diff lines and noncanonical order.
    if _encoded(verified).encode("ascii") != raw:
        raise RepositoryError("review bundle does not match its reconstructed contents")
    return verified, after


async def verify_bundle(repo, artifact, expected_sha256):
    """Verify against a trusted checkout, without writing any files."""
    verified, _ = await _verified_content(repo, artifact, expected_sha256)
    return {"bundle_sha256": expected_sha256, "review": verified}


def _materialized_manifest(review, after, fingerprint):
    changed = [item["path"] for item in review["changes"]]
    return {"version": 1, "commit": review["commit"], "review_sha256": fingerprint,
            "changed_paths": changed, "unchanged_paths": sorted(set(after) - set(changed)),
            "file_sha256": {path: _digest(text) for path, text in after.items()}}


def _read_candidate_bytes(workspace, path):
    """Reject materialized files that have become nonprivate or executable."""
    with workspace.entry(path) as (parent, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600):
                raise RepositoryError("candidate contains a nonprivate or nonregular file")
            data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise RepositoryError("candidate file exceeds the byte limit")
    return data


def _candidate_anchor(target):
    """Opaque snapshot selection, not approval or portable identity."""
    try:
        root_stat = _private_dir(target)
        work_stat = _private_dir(target / "workspace")
    except (OSError, ValueError) as exc:
        raise RepositoryError("select a complete private materialized candidate") from exc
    return _digest(_encoded([str(target), root_stat.st_dev, root_stat.st_ino, work_stat.st_dev, work_stat.st_ino]))


async def _checked_candidate(repo, artifact, dest, fingerprint):
    target = _destination(repo, dest)
    review_path = _destination(repo, artifact)
    if review_path.is_relative_to(target):
        raise ValueError("keep the original review outside the candidate directory")
    review, after = await _verified_content(repo, artifact, fingerprint)
    return await _check_candidate_contents(repo, target, review, after, fingerprint)


async def _check_candidate_contents(repo, target, review, after, fingerprint):
    binding = _candidate_anchor(target)
    candidate = Workspace(target)
    with os.scandir(target) as entries:
        if {entry.name for entry in islice(entries, 3)} != {"workspace", "candidate.json"}:
            raise RepositoryError("candidate layout is incomplete or contains unrelated entries")
    workspace = Workspace(target / "workspace")
    workspace_identity = workspace.identity()
    manifest = _materialized_manifest(review, after, fingerprint)
    if _read_candidate_bytes(candidate, "candidate.json") != _encoded(manifest).encode("ascii"):
        raise RepositoryError("candidate manifest does not match the exact reviewed materialization")
    _verify_paths(workspace, after)
    checked = []
    for path, expected in after.items():
        actual = _read_candidate_bytes(workspace, path)
        if actual != expected.encode("utf-8"):
            raise RepositoryError("candidate bytes differ from the reviewed materialization")
        checked.append({"path": path, "bytes": len(actual), "sha256": manifest["file_sha256"][path],
                        "state": "reviewed_replacement" if path in manifest["changed_paths"] else "selected_baseline"})
    if (await _head(repo) != review["commit"] or _candidate_anchor(target) != binding
            or workspace.identity() != workspace_identity):
        raise RepositoryError("source or candidate identity changed during verification")
    report = {"commit": review["commit"], "bundle_sha256": fingerprint, "selected_files": checked,
              "candidate_anchor": binding, "unselected_source": "not_inspected", "authorizes_execution": False}
    return report, workspace, workspace_identity


async def check_candidate(repo, artifact, dest, fingerprint):
    """Reverify a materialized copy, without writing, revealing text, or granting execution."""
    report, _, _ = await _checked_candidate(repo, artifact, dest, fingerprint)
    return report


def _merge_line_replacements(base, left, right):
    """Merge exact positional replacements, not inferred hunks or shifts."""
    original, first, second = map(_lf_lines, (base, left, right))
    if len(original) != len(first) or len(original) != len(second):
        raise RepositoryError("line composition requires unchanged line counts")

    def ending(line):
        return "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""

    merged = []
    for before, a, b in zip(original, first, second, strict=True):
        if ending(a) != ending(before) or ending(b) != ending(before):
            raise RepositoryError("line composition requires unchanged line endings")
        if a != before and b != before:
            raise RepositoryError("both reviews replace the same baseline line")
        merged.append(a if a != before else b)
    text = "".join(merged)
    if len(text.encode("utf-8")) > MAX_FILE:
        raise RepositoryError("combined file exceeds the per-file size limit")
    return text


async def compose_reviews(repo, candidate, primary, primary_sha256, secondary, secondary_sha256,
                          candidate_anchor, destination, *, line_merge=()):
    """Compose reviewed replacements without writing either input."""
    if (not isinstance(line_merge, (tuple, list)) or len(line_merge) > 64
            or any(not isinstance(path, str) or not _valid_path(path) for path in line_merge)
            or len(set(line_merge)) != len(line_merge)):
        raise ValueError("select distinct exact shared source paths for line composition")
    overlap = set(line_merge)
    if any(type(pin) is not str or not _SHA256.fullmatch(pin)
           for pin in (primary_sha256, secondary_sha256, candidate_anchor)):
        raise ValueError("exact review fingerprints and a candidate anchor are required")
    selected = _destination(repo, candidate)
    first, second = (_destination(repo, item) for item in (primary, secondary))
    target = _destination(repo, destination)
    if any(item.is_relative_to(selected) for item in (first, second, target)):
        raise ValueError("keep review inputs and output outside the existing candidate")
    _private_dir(target.parent)
    if os.path.lexists(target):
        raise ValueError("combined review destination must be new")
    if _candidate_anchor(selected) != candidate_anchor:
        raise RepositoryError("candidate anchor changed; review the current materialization")
    left, left_after = await _verified_content(repo, first, primary_sha256, require_private=True)
    right, right_after = await _verified_content(repo, second, secondary_sha256, require_private=True)
    if left["commit"] != right["commit"]:
        raise RepositoryError("the two reviews must share the exact source commit")
    left_changed, right_changed = ({item["path"] for item in review["changes"]} for review in (left, right))
    common = left_changed & right_changed
    if common and not overlap:
        raise RepositoryError("reviews modify the same path; select exact shared paths for line composition")
    if common != overlap:
        raise RepositoryError("line composition selection must match all shared changed paths")
    paths = tuple(sorted(set(left_after) | set(right_after)))
    before = await _committed(repo, left["commit"], paths, check_clean=True)
    for review in (left, right):
        if any(_digest(before[path]) != digest for path, digest in review["baseline"].items()):
            raise RepositoryError("a reviewed source baseline changed")
    # An unchanged path in the other review never overwrites a reviewed edit.
    after = before | {path: left_after[path] for path in left_changed} | {
        path: right_after[path] for path in right_changed
    }
    for path in sorted(overlap):
        after[path] = _merge_line_replacements(before[path], left_after[path], right_after[path])
    if sum(len(text.encode("utf-8")) for text in after.values()) > _MAX_TOTAL:
        raise RepositoryError("combined review exceeds the total size limit")
    composed = _bundle(left["commit"], before, after)
    raw = _encoded(composed).encode("ascii")
    if len(raw) > _MAX_BUNDLE:
        raise RepositoryError("combined review exceeds its artifact limit")
    checked, _, _ = await _check_candidate_contents(repo, selected, left, left_after, primary_sha256)
    if await _committed(repo, left["commit"], paths, check_clean=True) != before:
        raise RepositoryError("source baseline changed before publication")
    if checked["candidate_anchor"] != candidate_anchor or _candidate_anchor(selected) != candidate_anchor:
        raise RepositoryError("candidate anchor changed; review the current materialization")
    _private_publish(target, raw)
    report = {"commit": composed["commit"], "candidate_anchor": candidate_anchor,
            "input_sha256": [primary_sha256, secondary_sha256], "bundle_sha256": sha256(raw).hexdigest(),
            "changed_paths": [item["path"] for item in composed["changes"]],
            "authorizes_execution": False, "source_modified": False}
    if overlap:
        report["line_composed_paths"] = sorted(overlap)
    return report


async def preview_candidate_tests(repo, artifact, dest, fingerprint, paths, image, timeout=20):
    """Bind an exact candidate to a separate, non-executing Python test preview."""
    from .project_tests import ProjectTests

    runner = ProjectTests("/nonexistent/xenteck-preview-does-not-run-docker", "/var/run/docker.sock", image, timeout)
    checked, workspace, identity = await _checked_candidate(repo, artifact, dest, fingerprint)
    known = {row["path"]: row["sha256"] for row in checked["selected_files"]}
    if not paths or len(paths) > len(known) or not all(path in known for path in paths):
        raise RepositoryError("select only exact files from this verified candidate")
    expected = {path: known[path] for path in paths}
    manifest, snapshot, captured = await runner.snapshot(workspace, paths)
    if (manifest["workspace"] != identity or workspace.identity() != identity
            or manifest["files"] != expected
            or {path: sha256(data).hexdigest() for path, data in captured.items()} != expected):
        raise RepositoryError("verified candidate changed before test snapshot capture")
    return {"commit": checked["commit"], "bundle_sha256": fingerprint, "snapshot": snapshot,
            "image": manifest["image"], "timeout": manifest["timeout"], "runner": manifest["runner"],
            "files": manifest["files"], "authorizes_execution": False}


async def materialize(repo, artifact, dest, approval):
    """Publish an explicitly approved review in a new isolated candidate workspace."""
    target = _destination(repo, dest)
    if target.exists():
        raise ValueError("candidate destination must be new")
    review, after = await _verified_content(repo, artifact, approval)
    # The successful mkdir reserves an operator-private directory. Never overlay
    # an existing workspace or make a partially staged tree available as workspace.
    target.mkdir(mode=0o700)
    try:
        staging = target / ".building"
        staging.mkdir(mode=0o700)
        staged = Workspace(staging)
        for path, text in after.items():
            (staging / path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            await staged.write(path, text)
        _verify_paths(staged, after)
        for path, expected in after.items():
            actual = await staged.read(path)
            if actual != expected:
                raise RepositoryError("candidate bytes changed during staging")
        manifest = _materialized_manifest(review, after, approval)
        await Workspace(target).write("candidate.json", _encoded(manifest))
        # Both names are within our newly reserved directory. Publishing the tree
        # is one rename. This is not a durability or source-checkout apply claim.
        staging.rename(target / "workspace")
        return manifest | {"workspace": str(target / "workspace")}
    except BaseException:
        shutil.rmtree(target)
        raise



async def apply(repo, dest, path, approval):
    """Apply one exact reviewed replacement; never modify the Git index or HEAD."""
    review = await propose(repo, dest)
    if review["proposal_sha256"] != approval:
        raise RepositoryError("approval does not match the current proposal")
    if len(review["changes"]) != 1 or review["changes"][0]["path"] != path:
        raise RepositoryError("apply requires exactly one changed, explicitly selected file")
    selected = review["changes"][0]
    workspace = Workspace(_destination(repo, dest) / "workspace")
    content = await workspace.read(path)
    if _digest(content) != selected["after"]:
        raise RepositoryError("candidate changed since the approved preview")
    await repo._verify_checkout()
    if await _head(repo) != review["commit"]:
        raise RepositoryError("source HEAD changed since the approved preview")
    original = repo._blob_id(await repo._git("ls-tree", "-z", review["commit"], "--", path), path, True)
    indexed = repo._blob_id(await repo._git("ls-files", "--stage", "-z", "--", path), path, False)
    if original != indexed:
        raise RepositoryError("source index changed since the approved preview")
    written = await repo.workspace.replace_if_digest(path, selected["before"], content)
    return written | {"commit": review["commit"], "proposal_sha256": approval, "after": selected["after"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="Trusted local Git source checkout")
    parser.add_argument("--destination", help="Separate task or candidate path (not needed for verify-bundle)")
    parser.add_argument("--git", default=shutil.which("git"))
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("prepare")
    init.add_argument("--commit", required=True)
    init.add_argument("paths", nargs="+")
    commands.add_parser("propose")
    export = commands.add_parser("bundle")
    export.add_argument("artifact")
    patch = commands.add_parser("import-patch", help="Convert an exact private Git text patch to a private review")
    patch.add_argument("patch")
    patch.add_argument("--expect", required=True, metavar="PATCH_SHA256")
    patch.add_argument("--commit", required=True)
    patch.add_argument("paths", nargs="+")
    verify = commands.add_parser("verify-bundle")
    verify.add_argument("artifact")
    verify.add_argument("--expect", required=True, metavar="BUNDLE_SHA256")
    check = commands.add_parser("check-candidate", help="Reverify exact candidate bytes without rendering source")
    check.add_argument("artifact")
    check.add_argument("--expect", required=True, metavar="BUNDLE_SHA256")
    compose = commands.add_parser("compose-reviews", help="Combine two compatible exact reviews into a new private bundle")
    compose.add_argument("artifact")
    compose.add_argument("--expect", required=True, metavar="PRIMARY_SHA256")
    compose.add_argument("--candidate", required=True)
    compose.add_argument("--candidate-anchor", required=True)
    compose.add_argument("--additional", required=True)
    compose.add_argument("--additional-sha256", required=True)
    compose.add_argument("--line-merge", action="append", default=[], metavar="PATH",
                         help="Explicit shared changed path with disjoint positional line replacements")
    test_preview = commands.add_parser("candidate-test-preview", help="Bind verified candidate files to a test preview")
    test_preview.add_argument("artifact")
    test_preview.add_argument("--expect", required=True, metavar="BUNDLE_SHA256")
    test_preview.add_argument("--image", required=True)
    test_preview.add_argument("--timeout", type=float, default=20)
    test_preview.add_argument("paths", nargs="+")
    material = commands.add_parser("materialize", help="Publish an approved review in a new candidate folder")
    material.add_argument("artifact")
    material.add_argument("--approve", required=True, metavar="BUNDLE_SHA256")
    git_bundle = commands.add_parser("export-git-bundle", help="Export disconnected Git history for selected reviewed files")
    git_bundle.add_argument("artifact")
    git_bundle.add_argument("--expect", required=True, metavar="REVIEW_SHA256")
    apply_parser = commands.add_parser("apply")
    apply_parser.add_argument("--approve", required=True, metavar="PROPOSAL_SHA256")
    apply_parser.add_argument("path")
    args = parser.parse_args(argv)
    if args.command != "verify-bundle" and not args.destination:
        parser.error("--destination is required for this command")
    if not args.git:
        parser.error("Git executable is unavailable")
    try:
        repo = Repository(Workspace(args.source), args.git)
        if args.command == "prepare":
            action = prepare(repo, args.destination, args.commit, args.paths)
        elif args.command == "bundle":
            action = export_bundle(repo, args.destination, args.artifact)
        elif args.command == "import-patch":
            from .patch_import import import_patch
            action = import_patch(repo, args.patch, args.destination, args.commit, args.expect, args.paths)
        elif args.command == "verify-bundle":
            action = verify_bundle(repo, args.artifact, args.expect)
        elif args.command == "check-candidate":
            action = check_candidate(repo, args.artifact, args.destination, args.expect)
        elif args.command == "compose-reviews":
            action = compose_reviews(repo, args.candidate, args.artifact, args.expect, args.additional,
                                     args.additional_sha256, args.candidate_anchor, args.destination,
                                     line_merge=args.line_merge)
        elif args.command == "candidate-test-preview":
            action = preview_candidate_tests(repo, args.artifact, args.destination, args.expect,
                                             args.paths, args.image, args.timeout)
        elif args.command == "materialize":
            action = materialize(repo, args.artifact, args.destination, args.approve)
        elif args.command == "export-git-bundle":
            from .review_git_bundle import export_git_bundle
            action = export_git_bundle(repo, args.artifact, args.destination, args.expect)
        elif args.command == "apply":
            action = apply(repo, args.destination, args.path, args.approve)
        else:
            action = propose(repo, args.destination)
        result = asyncio.run(action)
    except OSError:
        parser.exit(2, "Could not access the source, task copy, or review artifact. Check the paths and use a new output destination.\n")
    except (ValueError, RepositoryError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
