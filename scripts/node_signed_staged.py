"""Build and run only a signed, fixed staged Node fixture on disposable Docker."""
import argparse
import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import time_ns

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import node_backend_enrollment as backend
from scripts import node_joint_binding as joint
from scripts import node_staged_execution as staged
from scripts import node_staging_rehearsal as fixed
from xenteck.engine import Engine
from xenteck.human_review import Enrollment, HumanReview, ReviewDenied, VerifiedActor, _canonical
from xenteck.ledger import Conflict, Ledger, LIVE_REVIEW_SCOPE
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.node_candidate import _verify_archive
from xenteck.node_run_review import _bytes, _read, inspect_review, prepare_review
from xenteck.policy import Broker, ToolSpec
from xenteck.private_artifact import publish
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace

_TOOL = "fixture.signed_staged_node"
_SCOPE = "fixture:signed-staged-node"
_NS = 1_000_000_000


@dataclass(frozen=True)
class _Inputs:
    archive: Path
    review_file: Path
    review_pin: str
    context: Path
    image: str
    endpoint: str


def _digest(value):
    return sha256(_bytes(value)).hexdigest()


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _observe(inputs, identity):
    checked = inspect_review(inputs.archive, inputs.review_file, inputs.review_pin)
    reviewed = checked["review"]
    expected_files = [
        {"path": name, "role": "test" if name == fixed._TEST else "source",
         "bytes": len(data), "sha256": sha256(data).hexdigest()}
        for name, data in sorted(fixed._BYTES.items())
    ]
    _require(checked["files"] == expected_files, "review no longer matches the fixed ESM fixture")
    expected_context = staged._worker_files() | {"staged/" + name: data for name, data in fixed._BYTES.items()}
    pins = {name: sha256(data).hexdigest() for name, data in sorted(expected_context.items())}
    staged._verify_context(inputs.context, pins)
    workspace_pin = sha256(identity.encode("utf-8")).hexdigest()
    _require(reviewed["candidate"]["workspace_sha256"] == workspace_pin, "candidate workspace changed")
    policy = backend._policy_digest()
    backend._inspect_image(inputs.image, inputs.endpoint)
    return {"archive_sha256": reviewed["candidate"]["archive_sha256"],
            "snapshot_sha256": reviewed["candidate"]["snapshot_sha256"],
            "review_sha256": checked["review_sha256"], "context_sha256": _digest(pins),
            "image_id": inputs.image, "workspace_sha256": workspace_pin,
            "backend_policy_sha256": policy, "endpoint_sha256": inputs.endpoint}


def _verify_start_events(raw, image, begin, launch, completed, end):
    _require(begin <= launch < completed <= end, "invalid Node observation time bounds")
    _require(len(raw) <= 64 * 1024, "Node start observation exceeded its evidence limit")
    starts = []
    for line in raw.splitlines():
        event = json.loads(line)
        actor = event.get("Actor", {})
        attrs = actor.get("Attributes", {})
        when = event.get("timeNano")
        _require(event.get("Type") == "container" and event.get("Action") == "start"
                 and type(when) is int and attrs.get("image") == image
                 and re.fullmatch(r"xenteck-node-test-[0-9a-f]{32}", attrs.get("name", "")) is not None,
                 "unexpected start event for the exact staged image")
        if begin <= when <= end:
            starts.append(when)
    _require(len(starts) == 1 and launch <= starts[0] <= completed,
             "expected exactly one observed start after approval and none on replay")
    return len(starts)


async def _consume(private, workspace, inputs, begin):
    identity = workspace.identity()
    arguments = _observe(inputs, identity)
    receipt = private / "execution.json"
    run_bounds = []

    async def execute(**submitted):
        _require(submitted == arguments and _observe(inputs, workspace.identity()) == arguments,
                 "approved staged image or inputs changed before use")
        _require(not run_bounds and not receipt.exists(), "refusing duplicate fixed fixture execution")
        run_bounds.append(time_ns())
        result = await staged.worker._run(inputs.image, inputs.endpoint, "baseline")
        run_bounds.append(time_ns())
        _require(result == backend._SCENARIOS["baseline"], "unexpected isolated Node fixture result")
        publish(receipt, _bytes({"approved_proposal_sha256": sha256(_canonical({"name": _TOOL, "arguments": arguments})).hexdigest(),
                                "image_id": inputs.image, "context_sha256": arguments["context_sha256"],
                                "result": result}))
        return result

    spec = ToolSpec(_TOOL, "Run the committed synthetic Node fixture", {k: 71 for k in arguments},
                    _SCOPE, "ask", execute, timeout=45)
    providers = ProviderRegistry({"fixture": ScriptedProvider({
        0: (ModelEvent("tool", call=ToolCall(_TOOL, arguments)), ModelEvent("done")),
        1: (ModelEvent("text", "Fixed test completed."), ModelEvent("done")),
    })})
    db = private / "run.sqlite"
    ledger = Ledger(db)
    queue = State(ledger)
    task = ledger.create("Run the fixed generated Node test", scopes=(_SCOPE, LIVE_REVIEW_SCOPE), workspace=identity)
    queue.schedule(task, 0)
    engine = Engine(ledger, providers, Broker([spec]), workspace=identity)
    _require((await once(queue, engine))["outcome"] == "WAITING_OPERATOR", "expected a pending review")
    operation = next(e["payload"]["operation"] for e in ledger.events(task) if e["kind"] == "tool_pending")
    joint._reject(lambda: ledger.approve(task, operation, "allow", "fixture"), Conflict, "fresh signed human")
    _require(await once(queue, engine) == {"job": None} and not run_bounds and not receipt.exists(),
             "worker attempted preapproval execution")

    key = Ed25519PrivateKey.generate()
    actor = VerifiedActor("telegram", "synthetic-staged-reviewer", interactive_human=True)
    enrollment = Enrollment(actor.channel, actor.subject, identity, key.public_key().public_bytes_raw())
    review = HumanReview(ledger, [enrollment], ttl=30)
    challenge, proposal = review.issue(actor, task, operation)
    exact = {"name": _TOOL, "arguments": arguments}
    proposal_pin = sha256(_canonical(exact)).hexdigest()
    _require(proposal == exact and challenge.proposal_sha256 == proposal_pin, "review omitted exact execution inputs")
    for field, value in (("image_id", "sha256:" + "0" * 64), ("context_sha256", "0" * 64)):
        wrong = {"name": _TOOL, "arguments": arguments | {field: value}}
        forged = replace(challenge, proposal_sha256=sha256(_canonical(wrong)).hexdigest())
        joint._reject(lambda: review.submit(actor, challenge.nonce, "allow", key.sign(forged.signable("allow"))),
                      ReviewDenied, "invalid human signature")
    _require(ledger.decision(task, operation) == "pending" and not run_bounds and not receipt.exists(),
             "changed signature affected the pending execution")

    signature = key.sign(challenge.signable("allow"))
    _require(review.submit(actor, challenge.nonce, "allow", signature)["decision"] == "allow",
             "failed to approve exact staged fixture")
    _require(not run_bounds and not receipt.exists(), "signing approval executed the fixture")
    reopened = Ledger(db)
    reopened_queue = State(reopened)
    restarted = Engine(reopened, providers, Broker([spec]), workspace=identity)
    _require((await once(reopened_queue, restarted))["outcome"] == "DONE" and len(run_bounds) == 2,
             "reopened worker did not finish exactly one run")
    replay = HumanReview(reopened, [enrollment], ttl=30)
    joint._reject(lambda: replay.submit(actor, challenge.nonce, "allow", signature),
                  ReviewDenied, "expired, consumed")
    _require(await once(reopened_queue, restarted) == {"job": None} and len(run_bounds) == 2,
             "replay attempted a second execution")
    stored = _read(receipt)
    recorded = json.loads(stored)
    _require(recorded == {"approved_proposal_sha256": proposal_pin, "image_id": inputs.image,
                          "context_sha256": arguments["context_sha256"], "result": backend._SCENARIOS["baseline"]},
             "durable result does not match the exact approved inputs")
    durable = Ledger(db)
    audit = durable.events(task)
    results = [event["payload"] for event in audit if event["kind"] == "tool_result"]
    _require(durable.get(task)["state"] == "COMPLETE"
             and sum(event["kind"] == "approval" for event in audit) == 1 and len(results) == 1
             and results[0]["operation"] == operation and results[0]["name"] == _TOOL
             and results[0]["status"] == "ok" and json.loads(results[0]["content"]) == recorded["result"],
             "expected one durable approval and matching successful tool result")

    end = time_ns()
    staged.worker._unchanged(inputs.endpoint)
    raw = staged.worker.local_docker(
        "events", "--since", str(begin // _NS), "--until", str(end // _NS + 1),
        "--filter", "type=container", "--filter", "event=start", "--filter", "image=" + inputs.image,
        "--format", "{{json .}}", timeout=8)
    staged.worker._unchanged(inputs.endpoint)
    observed = _verify_start_events(raw, inputs.image, begin, *run_bounds, end)
    return {"schema_version": 1, "mode": "fixed_signed_staged_node_in_networkless_docker",
            "image_id": inputs.image, "context_sha256": arguments["context_sha256"],
            "archive_sha256": arguments["archive_sha256"], "snapshot_sha256": arguments["snapshot_sha256"],
            "proposal_sha256": proposal_pin, "receipt_sha256": sha256(stored).hexdigest(),
            "observed_container_starts": observed, "unauthorized_or_replayed_starts": 0,
            "worker_reopened": True, "result": recorded["result"],
            "operator_execution_enabled": False, "live_authentication_tested": False}


def rehearse():
    begin = time_ns()
    endpoint = staged.worker.socket_identity(staged.worker.SOCKET)
    with TemporaryDirectory(prefix="xenteck-node-signed-staged-") as temp:
        root = Path(temp).resolve()
        private = root / "private"
        private.mkdir(mode=0o700)
        (root / "docker").mkdir(mode=0o700)
        archive, review_file = private / "candidate.zip", private / "review.json"
        workspace = root / "workspace"
        candidate = joint._make_candidate(workspace, archive)
        preview = asyncio.run(staged.snapshot(Workspace(workspace), [fixed._SOURCE], [fixed._TEST]))
        pin = candidate["archive_sha256"]
        _require(_verify_archive(archive, preview) == pin, "fixed staged archive did not independently verify")
        context = root / "build"
        hashes = staged._build_context(context, archive, preview, pin, "baseline")
        image = staged._build_image(root, context, hashes, endpoint, "baseline")
        backend._inspect_image(image, endpoint)
        review = prepare_review(archive, pin, candidate["snapshot_sha256"], review_file)
        inputs = _Inputs(archive, review_file, review["review_sha256"], context, image, endpoint)
        return asyncio.run(_consume(private, Workspace(workspace), inputs, begin))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        print(json.dumps(rehearse(), sort_keys=True))
    except (Conflict, OSError, TimeoutError, ValueError, ReviewDenied) as exc:
        parser.exit(2, f"Fixed signed staged Node fixture did not verify: {exc}\n")


if __name__ == "__main__":
    main()
