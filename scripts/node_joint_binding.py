"""Match a fixed generated Node review to independently qualified backend evidence."""
import argparse
import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
from hmac import compare_digest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from scripts import node_backend_enrollment as backend
from scripts import node_staging_rehearsal as fixture
from xenteck.node_candidate import _digest, _stage
from xenteck.node_run_review import _bytes, _read, inspect_review, prepare_review
from xenteck.node_tests import SnapshotMismatch, snapshot
from xenteck.private_artifact import publish
from xenteck.workspace import Workspace


@dataclass(frozen=True)
class _Anchors:
    archive: Path
    review: Path
    review_pin: str
    enrollment: Path
    enrollment_pin: str


def _match(anchors, *, clock=time):
    checked = inspect_review(anchors.archive, anchors.review, anchors.review_pin, clock=clock)
    review = checked["review"]
    expected = [
        {"path": name, "role": "test" if name == fixture._TEST else "source",
         "bytes": len(data), "sha256": sha256(data).hexdigest()}
        for name, data in sorted(fixture._BYTES.items())
    ]
    if checked["files"] != expected:
        raise ValueError("review does not describe the fixed synthetic candidate")
    qualified = backend.verify(anchors.enrollment, anchors.enrollment_pin, clock=clock)
    if (qualified["purpose"] != backend._PURPOSE or qualified["operator_execution_enabled"] is not False
            or review["policy"]["base_image_digest"] != backend.worker.BASE):
        raise ValueError("backend qualification scope does not match this fixed Node rehearsal")
    return {
        "schema_version": 1, "scope": "fixed_node_binding_review_only",
        "candidate": review["candidate"],
        "review_sha256": checked["review_sha256"],
        "backend": {key: qualified[key] for key in
                    ("purpose", "enrollment_sha256", "image_id", "policy_sha256")},
        "authorization": "not_granted",
        "candidate_executed": False,
        "operator_execution_enabled": False,
    }


def _recheck(path, expected, anchors, *, clock=time):
    if not _digest(expected):
        raise ValueError("provide the exact joint binding checksum")
    raw = _read(path)
    if not compare_digest(sha256(raw).hexdigest(), expected):
        raise SnapshotMismatch("joint binding checksum changed")
    if _bytes(_match(anchors, clock=clock)) != raw:
        raise ValueError("joint binding does not match independently observed review and backend")
    return expected


def _make_candidate(root, archive):
    root.mkdir()
    for name, data in fixture._BYTES.items():
        target = root / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)

    async def stage():
        selection = Workspace(root), [fixture._SOURCE], [fixture._TEST]
        preview = await snapshot(*selection)
        return await _stage(*selection, preview["snapshot_sha256"], archive)

    return asyncio.run(stage())


def _reject(call, error, text):
    try:
        call()
    except error as exc:
        if text in str(exc):
            return True
        raise
    raise ValueError("a mismatched joint binding was accepted")


def rehearse(enrollment, enrollment_pin, *, clock=time):
    with TemporaryDirectory(prefix="xenteck-node-joint-") as tmp:
        root = Path(tmp).resolve()
        private = root / "private"
        private.mkdir(mode=0o700)
        archive, review_file, binding = (private / n for n in ("candidate.zip", "review.json", "binding.json"))
        candidate = _make_candidate(root / "fixture", archive)
        review = prepare_review(archive, candidate["archive_sha256"], candidate["snapshot_sha256"],
                                review_file, clock=clock)
        anchors = _Anchors(archive, review_file, review["review_sha256"], Path(enrollment), enrollment_pin)
        observed = _match(anchors, clock=clock)
        raw = _bytes(observed)
        binding_pin = sha256(raw).hexdigest()
        publish(binding, raw)
        _recheck(binding, binding_pin, anchors, clock=clock)

        relocated = private / "relocated.zip"
        _make_candidate(root / "relocated", relocated)
        controls = {
            "relocated_candidate_refused": _reject(
                lambda: _match(replace(anchors, archive=relocated), clock=clock),
                SnapshotMismatch, "candidate archive does not match"),
            "review_digest_refused": _reject(
                lambda: _match(replace(anchors, review_pin="0" * 64), clock=clock),
                SnapshotMismatch, "run review digest changed"),
            "expired_review_refused": _reject(
                lambda: _match(anchors, clock=lambda: review["review"]["expires_unix"]),
                SnapshotMismatch, "run review is not current"),
            "enrollment_digest_refused": _reject(
                lambda: _match(replace(anchors, enrollment_pin="0" * 64), clock=clock),
                ValueError, "private enrollment digest changed"),
        }

        original = _read(anchors.enrollment)
        if sha256(original).hexdigest() != enrollment_pin:
            raise SnapshotMismatch("enrollment changed after joint verification")
        source = json.loads(original)
        for field, value, rejection in (
            ("purpose", "unrelated_fixture", "not for the fixed synthetic Node fixture"),
            ("policy_sha256", "0" * 64, "does not match current policy"),
        ):
            altered = private / (field + ".json")
            payload = _bytes(source | {field: value})
            publish(altered, payload)
            other = replace(anchors, enrollment=altered, enrollment_pin=sha256(payload).hexdigest())
            controls[field + "_refused"] = _reject(lambda: _match(other, clock=clock), ValueError, rejection)

        forged = _bytes(observed | {"authorization": "granted"})
        forged_path = private / "forged-binding.json"
        publish(forged_path, forged)
        controls["forged_binding_refused"] = _reject(
            lambda: _recheck(forged_path, sha256(forged).hexdigest(), anchors, clock=clock),
            ValueError, "does not match independently observed")
        return observed | {"binding_sha256": binding_pin, "checks": controls}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enrollment", required=True, help="Existing private fixed-fixture backend record")
    parser.add_argument("--expect", required=True, help="Independently recorded enrollment SHA-256")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(rehearse(args.enrollment, args.expect), sort_keys=True))
    except OSError:
        parser.exit(2, "Fixed joint binding needs a trusted local Docker endpoint and private files.\n")
    except ValueError as exc:
        parser.exit(2, f"Fixed Node joint binding did not verify: {exc}\n")


if __name__ == "__main__":
    main()
