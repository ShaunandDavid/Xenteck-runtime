"""Validate the declared Compose deployment images without a network or Docker."""
import argparse
import json
from pathlib import Path
import re
import sys

_ROOT = Path(__file__).resolve().parents[1] / "infra" / "compose"
_NAMES = {"node": "24-bookworm-slim", "python": "3.12-slim-bookworm", "nginx": "stable-alpine"}
_PLATFORMS = ("linux/amd64", "linux/arm64")
_DIGEST = re.compile(r"sha256:[a-f0-9]{64}", re.ASCII)
_MAX_INPUT = 16_384


def _read(root, name):
    with (root / name).open("rb") as stream:
        raw = stream.read(_MAX_INPUT + 1)
    if not raw or len(raw) > _MAX_INPUT:
        raise ValueError("Compose deployment configuration exceeds the supported size")
    return raw.decode("utf-8")


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key in Compose image lock")
        out[key] = value
    return out


def _shape(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError("unexpected Compose image lock fields")


def _digest(value):
    if not isinstance(value, str) or not _DIGEST.fullmatch(value) or value == "sha256:" + "0" * 64:
        raise ValueError("invalid Compose image digest")


def locked_images(root=_ROOT):
    lock = json.loads(_read(root, "image-lock.json"), object_pairs_hook=_pairs)
    _shape(lock, ("version", "sources"))
    if type(lock["version"]) is not int or lock["version"] != 1:
        raise ValueError("unknown Compose image lock version")
    sources = lock["sources"]
    _shape(sources, _NAMES)
    refs = {}
    for name, tag in _NAMES.items():
        source = sources[name]
        _shape(source, ("tag", "index", "platforms"))
        if source["tag"] != tag:
            raise ValueError("unexpected Docker Official Image tag")
        _digest(source["index"])
        _shape(source["platforms"], _PLATFORMS)
        for record in source["platforms"].values():
            _shape(record, ("manifest", "config", "layers"))
            _digest(record["manifest"])
            _digest(record["config"])
            layers = record["layers"]
            if not isinstance(layers, list) or not 1 <= len(layers) <= 20:
                raise ValueError("invalid Compose image layer list")
            for layer in layers:
                _digest(layer)
        refs[name] = f"docker.io/library/{name}:{tag}@{source['index']}"

    # The Dockerfile convention is intentionally closed: no untracked base
    # stage, ARG substitution, platform override, or mutable reference.
    stages = [line.split() for line in _read(root, "Dockerfile").splitlines()
              if re.match(r"^\s*FROM(?:\s|$)", line, re.I)]
    expected = [["FROM", refs[name], "AS", stage] for name, stage in (
        ("node", "console"), ("python", "builder"), ("python", "runtime"))]
    if stages != expected:
        raise ValueError("Dockerfile base stages do not match the checked-in image lock")
    compose = _read(root, "compose.yaml")
    # This checks the fixed declaration only; the smoke run independently
    # verifies Docker's actual gateway image, not a home-grown YAML parser.
    declarations = re.findall(r"(?m)^[ \t]+image:[ \t]*([^\r\n]*)$", compose)
    if [value.strip() for value in declarations] != ["xenteck-runtime:local", refs["nginx"]]:
        raise ValueError("Compose service images do not match the checked-in image lock")
    return refs, sources


def platform_pins(platform, root=_ROOT):
    if platform not in _PLATFORMS:
        raise ValueError("Compose test supports linux/amd64 and linux/arm64")
    refs, sources = locked_images(root)
    return [(name, refs[name]) for name in _NAMES]


def _image_ids(source, platform):
    row = source["platforms"][platform]
    # The classic store exposes a config ID; containerd can expose the
    # index or manifest descriptor. These IDs are not interchangeable.
    return {source["index"], row["manifest"], row["config"]}


def verify_observation(platform, role, observation, root=_ROOT):
    _, sources = locked_images(root)
    source = sources[role]
    _shape(observation, ("id", "os", "arch", "layers"))
    os_name, arch = platform.split("/")
    record = source["platforms"][platform]
    if (type(observation["id"]) is not str or observation["id"] not in _image_ids(source, platform)
            or observation["os"] != os_name or observation["arch"] != arch
            or observation["layers"] != record["layers"]):
        raise ValueError("observed Docker image does not match the selected platform and layers")


def verify_gateway(platform, identity, root=_ROOT):
    _, sources = locked_images(root)
    if identity not in _image_ids(sources["nginx"], platform):
        raise ValueError("gateway is not using the pinned platform image")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=_PLATFORMS, required=True)
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--verify-image", choices=_NAMES)
    operation.add_argument("--verify-gateway", metavar="OBSERVED_DOCKER_ID")
    args = parser.parse_args(argv)
    try:
        if args.verify_image:
            raw = sys.stdin.buffer.read(_MAX_INPUT + 1)
            if len(raw) > _MAX_INPUT:
                raise ValueError("Docker image projection exceeds the size bound")
            verify_observation(args.platform, args.verify_image, json.loads(raw, object_pairs_hook=_pairs))
            return 0
        if args.verify_gateway:
            verify_gateway(args.platform, args.verify_gateway)
            return 0
        rows = platform_pins(args.platform)
    except (OSError, ValueError, RecursionError):
        parser.exit(2, "Compose image lock or deployment declarations could not be verified.\n")
    for row in rows:
        print(" ".join(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
