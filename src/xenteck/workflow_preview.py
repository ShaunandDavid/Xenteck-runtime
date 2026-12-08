"""Preview a local fixture workflow plan without creating any runtime state."""
import argparse
import json

from .agent_context import PROFILE as AGENT_PROFILE
from .extensions import ExtensionRegistry, load_extensions, read_manifest
from .profiles import fixture_profile_names
from .skill_context import PROFILE as SKILL_PROFILE
from .workflow import validate
from .workflow_cli import parse_nodes


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read(path, limit, label):
    try:
        return json.loads(read_manifest(path, limit=limit), object_pairs_hook=_unique_object)
    except (OSError, ValueError, RecursionError):
        raise ValueError(f"select a bounded regular {label} JSON file without aliases or duplicate keys") from None


def _layers(nodes):
    remaining = {node.label: set(node.depends_on) for node in nodes}
    seen, layers = set(), []
    while remaining:
        layer = sorted(label for label, parents in remaining.items() if parents <= seen)
        if not layer:  # The shared validator should reject this before projection.
            raise ValueError("workflow dependency order is unavailable")
        layers.append(layer)
        seen.update(layer)
        for label in layer:
            del remaining[label]
    return layers


def preview(plan, profiles, *, parallel=2, due=None, extensions=None):
    graph = _read(plan, 64 * 1024, "workflow plan")
    definitions = _read(profiles, 256 * 1024, "fixture profile")
    names = fixture_profile_names(definitions)
    try:
        catalog = load_extensions(extensions) if extensions is not None else ExtensionRegistry()
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError("select a valid local declarative extension catalog") from None
    try:
        nodes = parse_nodes(graph, catalog)
    except TypeError:
        raise ValueError("workflow node fields or skill selection are invalid") from None
    validate(nodes, parallel, 0 if due is None else due)
    if any(node.profile not in names or node.profile in {SKILL_PROFILE, AGENT_PROFILE} for node in nodes):
        raise ValueError("workflow node must use a declared fixture profile")
    rows = [
        {"label": node.label, "profile": node.profile, "depends_on": sorted(node.depends_on),
         "declared_scopes": sorted(set(node.scopes)), "output": node.output, "max_turns": node.turns}
        for node in sorted(nodes, key=lambda item: item.label)
    ]
    return {"mode": "plan_preview", "authorizes_execution": False, "max_parallel": parallel,
            "due": due, "dependency_layers": _layers(nodes), "nodes": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck workflow-preview", description=__doc__)
    parser.add_argument("plan", help="Local workflow plan JSON")
    parser.add_argument("--profiles", required=True, help="Local simulated profile definitions")
    parser.add_argument("--extensions", help="Optional direct declarative extension catalog")
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--due", type=float)
    args = parser.parse_args(argv)
    try:
        result = preview(args.plan, args.profiles, parallel=args.parallel, due=args.due, extensions=args.extensions)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
