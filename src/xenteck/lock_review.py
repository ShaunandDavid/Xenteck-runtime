"""Compare declared runtime pins to a bounded local wheel-only pylock.toml."""
import argparse
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
import json
import re
import tomllib

from .dependency_inventory import _FULL_SHA, _MANIFEST, _NAME, _VERSION, _name, _project
from .workspace import Workspace

_LOCK = "pylock.toml"
_TOP = {"lock-version", "created-by", "packages", "requires-python", "environments",
        "extras", "dependency-groups", "default-groups", "tool"}
_PACKAGE = {"name", "version", "wheels", "marker", "requires-python", "tool", "dependencies"}
_WHEEL = {"name", "url", "path", "size", "hashes", "upload-time"}
_MAX_PACKAGES = 128
_MAX_WHEELS = 256
_HASH_LENGTHS = {"sha256": 64, "sha384": 96, "sha512": 128}


class StaleLockReview(ValueError):
    pass


def _valid_text(value, limit=512):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def _optional_text(table, *fields):
    return all(field not in table or _valid_text(table[field]) for field in fields)


def _invalid():
    return ValueError("pylock.toml is outside the supported wheel-only metadata subset")


def _wheel_count(records):
    if not isinstance(records, list) or not 1 <= len(records) <= 32:
        raise _invalid()
    hashes = 0
    for wheel in records:
        if not isinstance(wheel, dict) or not wheel.keys() <= _WHEEL:
            raise _invalid()
        locators = wheel.keys() & {"url", "path"}
        if len(locators) != 1 or not _optional_text(wheel, "name", "url", "path"):
            raise _invalid()
        if "name" in wheel and (not wheel["name"].endswith(".whl") or re.search(r"[/\\]", wheel["name"])):
            raise _invalid()
        if "size" in wheel and (type(wheel["size"]) is not int or not 0 <= wheel["size"] < 2**63):
            raise _invalid()
        if "upload-time" in wheel and (not isinstance(wheel["upload-time"], datetime)
                                       or wheel["upload-time"].utcoffset() is None):
            raise _invalid()
        declarations = wheel.get("hashes")
        if (not isinstance(declarations, dict) or not 1 <= len(declarations) <= 8
                or any(algo not in _HASH_LENGTHS or not isinstance(value, str)
                       or len(value) != _HASH_LENGTHS[algo] or not re.fullmatch(r"[0-9a-f]+", value)
                       for algo, value in declarations.items())):
            raise _invalid()
        hashes += "sha256" in declarations
    return hashes


def _validated_lock(text):
    try:
        doc = tomllib.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("invalid pylock TOML") from None
    if (not doc.keys() <= _TOP or doc.get("lock-version") != "1.0"
            or not _valid_text(doc.get("created-by"), 128) or not _optional_text(doc, "requires-python")
            or ("tool" in doc and not isinstance(doc["tool"], dict))):
        raise _invalid()
    for field in ("environments", "extras", "dependency-groups", "default-groups"):
        if field in doc and (not isinstance(doc[field], list) or len(doc[field]) > 32
                             or any(not _valid_text(value) for value in doc[field])):
            raise _invalid()
    records = doc.get("packages")
    if not isinstance(records, list) or len(records) > _MAX_PACKAGES:
        raise _invalid()
    packages = {}
    wheel_count = 0
    for package in records:
        if (not isinstance(package, dict) or not package.keys() <= _PACKAGE
                or not _optional_text(package, "marker", "requires-python")
                or ("tool" in package and not isinstance(package["tool"], dict))):
            raise _invalid()
        name, version = package.get("name"), package.get("version")
        if (not isinstance(name, str) or not re.fullmatch(_NAME, name) or _name(name) in packages
                or not isinstance(version, str) or not re.fullmatch(_VERSION, version)):
            raise _invalid()
        dependencies = package.get("dependencies", [])
        # Dependency edges are never traversed: just recognize the supported table shape.
        if not isinstance(dependencies, list) or len(dependencies) > 128 or any(
            not isinstance(item, dict) or not item or not item.keys() <= {"name", "version"}
            or not isinstance(item.get("name"), str) or not re.fullmatch(_NAME, item["name"])
            or ("version" in item and (not isinstance(item["version"], str)
                                       or not re.fullmatch(_VERSION, item["version"])))
            for item in dependencies
        ):
            raise _invalid()
        wheels = package.get("wheels")
        declared = _wheel_count(wheels)
        wheel_count += len(wheels)
        if wheel_count > _MAX_WHEELS:
            raise _invalid()
        packages[_name(name)] = {
            "version": version, "wheel_count": len(wheels), "wheels_declaring_sha256": declared,
            "record_has_conditions": "marker" in package or "requires-python" in package,
        }
    conditional = any(doc.get(k) for k in
                      ("environments", "requires-python", "extras", "dependency-groups", "default-groups"))
    return doc, packages, conditional


def select_exact_wheel(text, package, version, filename):
    """Return only the exact selected artifact's SHA-256 and optional byte length."""
    doc, packages, conditional = _validated_lock(text)
    record = packages.get(package)
    if conditional or not record or record["record_has_conditions"] or record["version"] != version:
        raise ValueError("no unconditional exact lock record for this wheel selection")
    source = next(item for item in doc["packages"] if _name(item["name"]) == package)
    candidates = [wheel for wheel in source["wheels"]
                  if wheel.get("name", "").casefold() == filename.casefold()]
    if (len(candidates) != 1 or candidates[0].get("name") != filename
            or "sha256" not in candidates[0]["hashes"]):
        raise ValueError("select one explicitly named wheel with a unique lock SHA-256")
    return candidates[0]["hashes"]["sha256"], candidates[0].get("size")


def _capture(workspace):
    try:
        if workspace.root.resolve(strict=True) != workspace.root:
            raise ValueError()
        before = workspace.identity()
        pair = (workspace.read_text(_MANIFEST), workspace.read_text(_LOCK))
        again = (workspace.read_text(_MANIFEST), workspace.read_text(_LOCK))
        if (pair != again or before != workspace.identity()
                or workspace.root.resolve(strict=True) != workspace.root):
            raise ValueError()
    except (OSError, ValueError, RuntimeError):
        raise ValueError("cannot read a stable confined pyproject.toml and pylock.toml pair") from None
    return pair


def compare(workspace, expect_manifest=None, expect_lock=None):
    pins = (expect_manifest, expect_lock)
    if not (pins == (None, None) or all(isinstance(x, str) and _FULL_SHA.fullmatch(x) for x in pins)):
        raise ValueError("provide both exact lowercase SHA-256 values, or neither")
    manifest, lock = _capture(workspace)
    manifest_sha, lock_sha = (sha256(text.encode("utf-8")).hexdigest() for text in (manifest, lock))
    if expect_manifest is not None and (not compare_digest(expect_manifest, manifest_sha)
                                        or not compare_digest(expect_lock, lock_sha)):
        raise StaleLockReview("manifest or lock bytes changed; review the new pair")
    project = _project(manifest, manifest_sha)
    _, packages, conditional = _validated_lock(lock)
    runtime = next((group["declarations"] for group in project["groups"] if group["section"] == "runtime"), None)
    declared = {}
    for item in runtime or ():
        if item["kind"] != "exact_pin":
            continue
        name, version = item["name"], item["version"]
        if name in declared and declared[name] != version:
            raise ValueError("runtime exact pins for the same package are ambiguous")
        declared[name] = version

    rows, counts = [], {status: 0 for status in ("same_literal", "different_literal", "absent_record",
                                                 "unclassified_lock_record")}
    for name in sorted(declared.keys() | packages.keys()):
        row = {"name": name}
        if name in packages:
            data = packages[name]
            row["lock_version"] = data["version"]
            row |= {k: v for k, v in data.items() if k != "version"}
        if name in declared:
            row["declared_pin"] = declared[name]
            status = ("absent_record" if name not in packages else
                      "same_literal" if declared[name] == row["lock_version"] else "different_literal")
        else:
            status = "unclassified_lock_record"
        row["comparison"] = status
        counts[status] += 1
        rows.append(row)
    return {
        "mode": "offline_python_lock_comparison", "manifest_sha256": manifest_sha, "lock_sha256": lock_sha,
        "installable": False, "artifact_hashes_verified": False, "applicability_evaluated": False,
        "transitive_relationships_verified": False, "lock_has_scope_conditions": conditional,
        "manifest_notices": project["notices"], "runtime_inventory_known": runtime is not None,
        "runtime_declarations_not_compared": sum(item["kind"] != "exact_pin" for item in runtime or ()),
        "locked_records": len(packages), "declared_exact_runtime_names": len(declared),
        "counts": counts, "packages": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck dependency-lock-review", description=__doc__)
    parser.add_argument("--workspace", required=True, help="Existing workspace containing both root files")
    parser.add_argument("--expect-manifest", metavar="SHA256")
    parser.add_argument("--expect-lock", metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
    except (OSError, ValueError):
        parser.exit(2, "select an existing real workspace directory\n")
    try:
        result = compare(workspace, args.expect_manifest, args.expect_lock)
    except StaleLockReview as exc:
        parser.exit(3, f"{exc}\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
