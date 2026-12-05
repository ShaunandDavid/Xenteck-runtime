"""Qualify and recheck a private identity for the fixed synthetic Node Docker worker."""
import argparse
from hashlib import sha256
from hmac import compare_digest
import json
from pathlib import Path
import re
from time import time

from scripts import qualify_node_tests as worker
from xenteck import js_parser_image as docker_bridge
from xenteck.node_candidate import _digest
from xenteck.node_run_review import _bytes, _path, _read
from xenteck.private_artifact import publish

_PURPOSE = "node_test_backend_fixed_synthetic_only"
_TTL = 900
_IMAGE = re.compile(r"sha256:[0-9a-f]{64}")
_HOST_PINS = {
    "qualification_runner": "9c1db3911fa74ec1b5d9d5c87434e4bbde1609e0e3b5f3d2e4282f4661b03d9d",
    "local_docker_bridge": "bf0ab4fa30a5e2774fb525ebfee6c3049a5b2eb72adfac51779caf8c08cfc514",
}
_SCENARIOS = {
    "baseline": {"tests": 3, "passed": 3, "failed": 0, "exit_code": 0},
    "regression": {"tests": 3, "passed": 2, "failed": 1, "exit_code": 1},
}


def _policy_digest():
    # Bind the actual pinned host implementation as well as the container
    # inputs. A change requires explicit review rather than silently upgrading.
    sources = {
        "qualification_runner": Path(worker.__file__),
        "local_docker_bridge": Path(docker_bridge.__file__),
    }
    if {name: sha256(path.read_bytes()).hexdigest() for name, path in sources.items()} != _HOST_PINS:
        raise ValueError("fixed Node backend host sources have changed")
    if {name: sha256((worker._ROOT / name).read_bytes()).hexdigest()
            for name in worker._INPUTS} != worker._INPUTS:
        raise ValueError("fixed Node backend container inputs have changed")
    return sha256(_bytes({"policy_version": 1, "host_pins": _HOST_PINS,
                          "base_digest": worker.BASE, "container_pins": worker._INPUTS,
                          "entrypoint": worker._ENTRY, "fixture_controls": _SCENARIOS})).hexdigest()


def _record(image, endpoint, policy, observed):
    return {"schema_version": 1, "purpose": _PURPOSE, "image_id": image,
            "socket_sha256": endpoint, "policy_sha256": policy, "observed_unix": observed,
            "expires_unix": observed + _TTL, "fixed_scenarios": _SCENARIOS,
            "operator_execution_enabled": False}


def _image(value):
    return isinstance(value, str) and _IMAGE.fullmatch(value) is not None


def _inspect_image(image, endpoint):
    if not _image(image):
        raise ValueError("expected an immutable local Node fixture image ID")
    worker._unchanged(endpoint)
    observed = worker._one(worker.local_docker("image", "inspect", image, timeout=6))
    if (observed.get("Id") != image or observed.get("Os") != "linux"
            or not worker._config_matches(observed.get("Config", {}), worker._ENV)):
        raise ValueError("local Node fixture image no longer matches the verified configuration")
    worker._unchanged(endpoint)


def _public(status, record, raw):
    return {"status": status, "purpose": record["purpose"], "image_id": record["image_id"],
            "policy_sha256": record["policy_sha256"], "enrollment_sha256": sha256(raw).hexdigest(),
            "fixed_scenarios": record["fixed_scenarios"], "operator_execution_enabled": False}


def enroll(output, *, clock=time):
    target = _path(output)
    if target.is_relative_to(Path(worker.__file__).resolve().parent.parent) or target.exists() or target.is_symlink():
        raise ValueError("choose a new private enrollment path outside the trusted checkout")
    policy = _policy_digest()
    endpoint = worker.socket_identity(worker.SOCKET)
    evidence = worker.qualify()
    if (evidence.get("mode") != "networkless_docker_node_test_fixture"
            or evidence.get("base_digest") != worker.BASE or evidence.get("input_sha256") != worker._INPUTS
            or _bytes(evidence.get("scenarios")) != _bytes(_SCENARIOS)):
        raise ValueError("fixed Node fixture did not qualify both scenarios")
    image = evidence.get("image_id")
    _inspect_image(image, endpoint)
    if _policy_digest() != policy:
        raise ValueError("fixed Node backend policy changed during qualification")
    observed = int(clock())
    record = _record(image, endpoint, policy, observed)
    raw = _bytes(record)
    publish(target, raw)
    if _read(target) != raw:
        raise ValueError("private enrollment changed during publication")
    return _public("fixture_backend_enrolled", record, raw)


def verify(enrollment, expected_sha, *, clock=time):
    if not _digest(expected_sha):
        raise ValueError("provide the independently recorded lowercase enrollment SHA-256")
    raw = _read(enrollment)
    if not compare_digest(sha256(raw).hexdigest(), expected_sha):
        raise ValueError("private enrollment digest changed")
    try:
        record = json.loads(raw.decode("ascii"))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("invalid private Node fixture enrollment") from exc
    if not isinstance(record, dict) or record.get("purpose") != _PURPOSE:
        raise ValueError("enrollment is not for the fixed synthetic Node fixture")
    image, observed, endpoint = (record.get(key) for key in ("image_id", "observed_unix", "socket_sha256"))
    if not _image(image) or not _digest(endpoint) or type(observed) is not int:
        raise ValueError("invalid enrollment image, time or endpoint")
    now = int(clock())
    if not 0 <= observed <= now < observed + _TTL:
        raise ValueError("fixed Node fixture enrollment is not current")
    policy = _policy_digest()
    if _bytes(_record(image, endpoint, policy, observed)) != raw:
        raise ValueError("fixed Node fixture enrollment does not match current policy")
    _inspect_image(image, endpoint)
    return _public("fixture_backend_verified", record, raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="verb", required=True)
    commands.add_parser("enroll").add_argument("--output", required=True)
    check = commands.add_parser("verify")
    check.add_argument("--enrollment", required=True)
    check.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        result = enroll(args.output) if args.verb == "enroll" else verify(args.enrollment, args.expect)
    except OSError:
        parser.exit(2, "Node fixture enrollment needs a trusted local Docker endpoint and private file.\n")
    except TimeoutError:
        parser.exit(2, "Node fixture enrollment qualification timed out.\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
