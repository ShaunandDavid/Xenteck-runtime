"""Inspect and select reviewed data-only extension catalogs."""
import argparse
import json
from pathlib import Path
import re
import tomllib

from .extensions import CatalogPin, LABEL, load_extensions, read_manifest

_FILENAME = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}\.toml"


def select(path, profile, *, workspace_root=None):
    path = Path(path)
    manifest = tomllib.loads(read_manifest(path, workspace_root=workspace_root, limit=16384).decode("utf-8"))
    if set(manifest) != {"version", "profiles"} or type(manifest["version"]) is not int or manifest["version"] != 1:
        raise ValueError("expected extension registry version 1")
    profiles = manifest["profiles"]
    if not isinstance(profiles, dict) or not 1 <= len(profiles) <= 16:
        raise ValueError("extension registry must declare 1–16 profiles")
    for name, entry in profiles.items():
        if (not re.fullmatch(LABEL, name) or name == "direct" or not isinstance(entry, dict)
                or set(entry) != {"catalog", "revision", "sha256"}):
            raise ValueError("invalid extension profile")
        filename, revision, digest = entry["catalog"], entry["revision"], entry["sha256"]
        if (not isinstance(filename, str) or not re.fullmatch(_FILENAME, filename)
                or type(revision) is not int or not 1 <= revision <= 1_000_000
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("invalid extension profile pin")
    if profile not in profiles:
        raise ValueError("extension profile was not enrolled")
    entry = profiles[profile]
    return load_extensions(path.parent / entry["catalog"], workspace_root=workspace_root,
                           pin=CatalogPin(profile, entry["revision"], entry["sha256"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fingerprint").add_argument("catalog")
    enrolled = commands.add_parser("check")
    enrolled.add_argument("registry")
    enrolled.add_argument("profile")
    args = parser.parse_args(argv)
    try:
        registry = load_extensions(args.catalog) if args.command == "fingerprint" else select(args.registry, args.profile)
        result = registry.pin.metadata() | {"skills": sorted(registry.skills),
                                           "notices": sorted(notice.name for notice in registry.notices)}
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
