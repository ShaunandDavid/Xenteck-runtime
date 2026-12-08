"""Read bounded static Python dependency declarations, not an installer or resolver."""
import argparse
from hashlib import sha256
from hmac import compare_digest
import json
import re
import tomllib

from .workspace import Workspace

_MANIFEST = "pyproject.toml"
_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?"
_DISTRIBUTION = re.compile(rf"({_NAME})(?=$|[ \t\[<>=!~;@])")
_EXTRAS = re.compile(rf"\[\s*({_NAME}(?:\s*,\s*{_NAME})*)\s*\]")
# Deliberate subset: ordinary numerical versions and conventional public suffixes.
# Do not return local/arbitrary labels (which can carry private source details).
_RELEASE = r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,7}"
_VERSION = _RELEASE + r"(?:(?:a|b|rc)[0-9]{1,6})?(?:\.post[0-9]{1,6})?(?:\.dev[0-9]{1,6})?"
_CONSTRAINT = re.compile(rf"(==|!=|~=|<=|>=|<|>)\s*({_VERSION})(\.\*)?")
_FULL_SHA = re.compile(r"[0-9a-f]{64}")
_MAX_DECLARATIONS = 128
_MAX_GROUPS = 32


class StaleManifest(ValueError):
    pass


def _name(value):
    return re.sub(r"[-_.]+", "-", value).lower()


def _item(value):
    if isinstance(value, dict) and set(value) == {"include-group"}:
        group = value["include-group"]
        if isinstance(group, str) and re.fullmatch(_NAME, group):
            return {"kind": "group_include"}
        raise ValueError("invalid dependency group include")
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        raise ValueError("invalid dependency declaration")
    text = value.strip(" \t")
    match = _DISTRIBUTION.match(text)
    if not match or any(ch in text for ch in "\r\n\0"):
        return {"kind": "unsupported"}
    item = {"name": _name(match[0])}
    rest = text[match.end():].lstrip(" \t")
    if rest.startswith("["):
        extra = _EXTRAS.match(rest)
        if not extra:
            return {"kind": "unsupported"}
        extras = sorted({_name(name.strip()) for name in extra[1].split(",")})
        if len(extras) > 8:
            return {**item, "kind": "unsupported"}
        item["extras"] = extras
        rest = rest[extra.end():].strip(" \t")
    if rest.startswith("@"):
        return {**item, "kind": "direct_reference" if rest[1:].strip() else "unsupported"}
    if ";" in rest:
        constraint, marker = rest.split(";", 1)
        candidate = _item(match[0] + " " + constraint)
        if marker.strip() and candidate["kind"] in {"exact_pin", "constrained", "unpinned"}:
            return {**item, "kind": "conditional"}
        return {**item, "kind": "unsupported"}
    if not rest:
        return {**item, "kind": "unpinned"}
    chunks = rest.split(",")
    parsed = [_CONSTRAINT.fullmatch(part.strip(" \t")) for part in chunks]
    if len(chunks) > 8 or not all(parsed):
        return {**item, "kind": "unsupported"}
    if any((wildcard and (op not in {"==", "!="} or not re.fullmatch(_RELEASE, version)))
           or (op == "~=" and not re.match(r"[0-9]+\.[0-9]", version))
           for op, version, wildcard in (part.groups() for part in parsed)):
        return {**item, "kind": "unsupported"}
    op, version, wildcard = parsed[0].groups()
    if len(parsed) == 1 and op == "==" and wildcard is None:
        return {**item, "kind": "exact_pin", "version": version}
    return {**item, "kind": "constrained"}


def _groups(doc):
    groups, notices = [], set()
    count = 0

    def add(group, kind, selection, *, allow_includes=False):
        nonlocal count
        if not isinstance(selection, list):
            raise ValueError("dependency sections must contain bounded declaration lists")
        count += len(selection)
        if count > _MAX_DECLARATIONS:
            raise ValueError("too many dependency declarations")
        if not allow_includes and any(isinstance(item, dict) for item in selection):
            raise ValueError("group includes are only supported as metadata in dependency groups")
        items = [_item(item) for item in selection]
        groups.append({"section": kind, "group": group, "declarations": items})

    def named(kind, selections, **kwargs):
        if not isinstance(selections, dict) or len(selections) > _MAX_GROUPS:
            raise ValueError("invalid or oversized dependency group table")
        canonical = {}
        for name, selection in selections.items():
            if not re.fullmatch(_NAME, name) or _name(name) in canonical:
                raise ValueError("invalid or aliased dependency group name")
            canonical[_name(name)] = selection
        for name, selection in sorted(canonical.items()):
            add(name, kind, selection, **kwargs)

    project = doc.get("project")
    if project is None:
        notices.add("no_static_project_table")
    elif not isinstance(project, dict):
        raise ValueError("invalid static project table")
    else:
        dynamic = project.get("dynamic", [])
        if (not isinstance(dynamic, list) or len(dynamic) > 32
                or any(not isinstance(key, str) for key in dynamic)):
            raise ValueError("invalid dynamic project field list")
        for field, kind in (("dependencies", "runtime"), ("optional-dependencies", "optional")):
            if field in dynamic:
                if field in project:
                    raise ValueError("dependency table cannot be both static and dynamic")
                notices.add("dynamic_" + kind)
            elif kind == "runtime":
                add(None, kind, project.get(field, []))
            else:
                named(kind, project.get(field, {}))

    if "dependency-groups" in doc:
        named("dependency_group", doc["dependency-groups"], allow_includes=True)
    build = doc.get("build-system")
    if build is None:
        notices.add("build_requirements_unspecified")
    elif not isinstance(build, dict) or "requires" not in build:
        raise ValueError("invalid build requirement table")
    else:
        add(None, "build", build["requires"])
    tool = doc.get("tool", {})
    if isinstance(tool, dict) and "poetry" in tool:
        notices.add("poetry_configuration_not_examined")
    uv = tool.get("uv", {}) if isinstance(tool, dict) else {}
    if isinstance(uv, dict) and any(key in uv for key in ("sources", "index", "workspace", "dev-dependencies",
                                                        "override-dependencies", "constraint-dependencies")):
        notices.add("uv_resolution_settings_not_examined")
    return groups, notices


def _project(text, digest):
    try:
        doc = tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError):
        raise ValueError("invalid pyproject TOML") from None
    groups, notices = _groups(doc)
    pins, versions, blockers = [], {}, set()
    for group in groups:
        for item in group["declarations"]:
            kind = item["kind"]
            if kind == "exact_pin":
                entry = {k: v for k, v in group.items() if k != "declarations"} | item
                pins.append(entry)
                versions.setdefault(item["name"], set()).add(item["version"])
            elif kind not in {"unpinned", "constrained"}:
                notices.add(kind + "_not_resolved")
            if kind != "exact_pin":
                blockers.add(kind)
    return {
        "mode": "offline_python_dependency_inventory",
        "manifest": _MANIFEST, "manifest_sha256": digest,
        "coverage": "partial" if notices else "static_declarations_only",
        "notices": sorted(notices), "groups": groups,
        "lock_preview": {
            "status": "preview_only", "installable": False,
            "artifact_hashes_verified": False, "resolves_transitive_dependencies": False,
            "declared_exact_pins": pins,
            "multiple_declared_versions": sorted(name for name, values in versions.items() if len(values) > 1),
            "non_exact_kinds": sorted(blockers),
        },
    }


def inventory(workspace, expect=None):
    if expect is not None and not _FULL_SHA.fullmatch(expect):
        raise ValueError("provide one exact lowercase SHA-256")
    try:
        if workspace.root.resolve(strict=True) != workspace.root:
            raise ValueError()
        identity = workspace.identity()
        text = workspace.read_text(_MANIFEST)
        if workspace.root.resolve(strict=True) != workspace.root or workspace.identity() != identity:
            raise ValueError()
    except (OSError, ValueError, RuntimeError):
        raise ValueError("cannot read a confined regular pyproject.toml from the selected workspace") from None
    digest = sha256(text.encode("utf-8")).hexdigest()
    if expect is not None and not compare_digest(expect, digest):
        raise StaleManifest("pyproject.toml changed; preview the new bytes")
    return _project(text, digest)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck dependency-inventory", description=__doc__)
    parser.add_argument("--workspace", required=True, help="Select the existing root containing pyproject.toml")
    parser.add_argument("--expect", metavar="SHA256", help="Require the exact previously observed manifest bytes")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace(args.workspace)
    except (OSError, ValueError):
        parser.exit(2, "select an existing real workspace directory\n")
    try:
        result = inventory(workspace, args.expect)
    except StaleManifest as exc:
        parser.exit(3, f"{exc}\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
