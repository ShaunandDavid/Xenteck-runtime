"""Exercise one-time synthetic review authority for a durable receipt only."""
import argparse
import asyncio
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import node_joint_binding as joint
from xenteck.engine import Engine
from xenteck.human_review import Enrollment, HumanReview, ReviewDenied, VerifiedActor, _canonical
from xenteck.ledger import Conflict, Ledger, LIVE_REVIEW_SCOPE
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.node_run_review import _bytes, _read, prepare_review
from xenteck.policy import Broker, ToolSpec
from xenteck.private_artifact import publish
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace

_TOOL = "fixture.node_receipt"
_SCOPE = "fixture:node-receipt"


def _must(value, detail):
    if not value:
        raise ValueError(detail)


async def _consume(private, workspace, anchors, clock_source):
    identity = workspace.identity()
    now = [int(clock_source())]

    def clock():
        return now[0]

    matched = joint._match(anchors, clock=clock)
    raw_binding = _bytes(matched)
    binding_path = private / "binding.json"
    publish(binding_path, raw_binding)
    arguments = {
        "binding_sha256": sha256(raw_binding).hexdigest(),
        "backend_policy_sha256": matched["backend"]["policy_sha256"],
        "image_id": matched["backend"]["image_id"],
        "workspace_sha256": matched["candidate"]["workspace_sha256"],
    }
    receipt = private / "receipt.json"
    calls = 0

    async def record(**submitted):
        nonlocal calls
        _must(submitted == arguments, "receipt did not match the reviewed fixture")
        joint._recheck(binding_path, submitted["binding_sha256"], anchors, clock=clock)
        calls += 1
        publish(receipt, _bytes({"purpose": "synthetic_review_receipt_only",
                                 "binding_sha256": submitted["binding_sha256"],
                                 "candidate_executed": False}))
        return {"receipt_recorded": True}

    # This broker/catalog and principal never leave the generated fixture process.
    broker = Broker([ToolSpec(_TOOL, "Record this synthetic fixture receipt only",
                             {key: 71 for key in arguments}, _SCOPE, "ask", record, timeout=20)])
    providers = ProviderRegistry({"fixture": ScriptedProvider({
        0: (ModelEvent("tool", call=ToolCall(_TOOL, arguments)), ModelEvent("done")),
        1: (ModelEvent("text", "Fixture receipt recorded."), ModelEvent("done")),
    })})
    db = private / "approval.sqlite"
    ledger = Ledger(db)
    queue = State(ledger)
    task = ledger.create("Record a generated receipt only", scopes=(_SCOPE, LIVE_REVIEW_SCOPE), workspace=identity)
    queue.schedule(task, 0)
    engine = Engine(ledger, providers, broker, workspace=identity)
    _must((await once(queue, engine))["outcome"] == "WAITING_OPERATOR", "fixture did not await review")
    operation = next(e["payload"]["operation"] for e in ledger.events(task) if e["kind"] == "tool_pending")

    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    actor = VerifiedActor("telegram", "synthetic-node-reviewer", interactive_human=True)
    enrollment = Enrollment(actor.channel, actor.subject, identity, public)
    review = HumanReview(ledger, [enrollment], ttl=30, clock=clock)
    denied = joint._reject
    checks = {
        "unsigned_binding_refused": denied(lambda: ledger.approve(task, operation, "allow", "fixture"),
                                           Conflict, "fresh signed human"),
    }
    _must(await once(queue, engine) == {"job": None} and calls == 0 and not receipt.exists(),
          "receipt appeared without a signed exact decision")

    wrong = HumanReview(ledger, [replace(enrollment, workspace=identity + ":other")], ttl=30, clock=clock)
    checks["wrong_workspace_refused"] = denied(lambda: wrong.issue(actor, task, operation), ReviewDenied,
                                                "no reviewable operation")
    challenge, proposal = review.issue(actor, task, operation)
    expected = {"name": _TOOL, "arguments": arguments}
    _must(proposal == expected and challenge.proposal_sha256 == sha256(_canonical(expected)).hexdigest(),
          "signed review did not bind the exact proposed fixture receipt")
    for field, other, label in (("binding_sha256", "0" * 64, "wrong_binding_refused"),
                                ("image_id", "sha256:" + "0" * 64, "wrong_backend_refused")):
        different = {"name": _TOOL, "arguments": arguments | {field: other}}
        forged = replace(challenge, proposal_sha256=sha256(_canonical(different)).hexdigest())
        checks[label] = denied(lambda: review.submit(actor, challenge.nonce, "allow",
                                                      key.sign(forged.signable("allow"))),
                               ReviewDenied, "invalid human signature")
    stale_sig = key.sign(challenge.signable("allow"))
    now[0] = challenge.expires_at
    checks["expired_challenge_refused"] = denied(
        lambda: review.submit(actor, challenge.nonce, "allow", stale_sig), ReviewDenied, "expired, consumed")
    _must(ledger.decision(task, operation) == "pending" and not receipt.exists(),
          "rejected challenge altered the pending fixture")

    accepted, _ = review.issue(actor, task, operation)
    signature = key.sign(accepted.signable("allow"))
    _must(review.submit(actor, accepted.nonce, "allow", signature)["decision"] == "allow",
          "fixture review did not record signed approval")
    checks["review_replay_refused"] = denied(
        lambda: review.submit(actor, accepted.nonce, "allow", signature), ReviewDenied, "expired, consumed")
    _must(calls == 0 and not receipt.exists(), "approval did not remain separate from worker consumption")

    reopened = Ledger(db)
    restarted_review = HumanReview(reopened, [enrollment], ttl=30, clock=clock)
    checks["reopened_review_replay_refused"] = denied(
        lambda: restarted_review.submit(actor, accepted.nonce, "allow", signature), ReviewDenied, "expired, consumed")
    worker = Engine(reopened, providers, broker, workspace=identity)
    _must((await once(State(reopened), worker))["outcome"] == "DONE", "reopened worker did not complete")
    _must(calls == 1 and receipt.exists(), "signed fixture follow-up did not complete")
    _must(await once(State(reopened), worker) == {"job": None} and calls == 1,
          "fixture receipt was consumed more than once")
    durable = Ledger(db)
    audit = durable.events(task)
    _must(sum(event["kind"] == "approval" for event in audit) == 1
          and sum(event["kind"] == "tool_result" for event in audit) == 1
          and durable.get(task)["state"] == "COMPLETE", "reopened ledger lacks exactly one durable result")
    stored = _read(receipt)
    _must(json.loads(stored) == {"purpose": "synthetic_review_receipt_only",
                                "binding_sha256": arguments["binding_sha256"],
                                "candidate_executed": False}, "durable receipt does not match the reviewed binding")
    checks["consumed_once_after_reopen"] = True
    return {"schema_version": 1, "mode": "synthetic_signed_node_receipt_only",
            "binding_sha256": arguments["binding_sha256"], "receipt_sha256": sha256(stored).hexdigest(),
            "receipt_count": calls, "candidate_executed": False, "operator_execution_enabled": False,
            "live_authentication_tested": False, "checks": checks}


def rehearse(enrollment, expected, *, clock=time):
    with TemporaryDirectory(prefix="xenteck-node-signed-") as tmp:
        root = Path(tmp).resolve()
        private = root / "private"
        private.mkdir(mode=0o700)
        workspace, archive, review_file = root / "workspace", private / "candidate.zip", private / "review.json"
        candidate = joint._make_candidate(workspace, archive)
        review = prepare_review(archive, candidate["archive_sha256"], candidate["snapshot_sha256"],
                                review_file, clock=clock)
        anchors = joint._Anchors(archive, review_file, review["review_sha256"], Path(enrollment), expected)
        return asyncio.run(_consume(private, Workspace(workspace), anchors, clock))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enrollment", required=True)
    parser.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(rehearse(args.enrollment, args.expect), sort_keys=True))
    except OSError:
        parser.exit(2, "Synthetic receipt rehearsal needs the trusted local Docker backend and private fixture.\n")
    except (ValueError, ReviewDenied) as exc:
        parser.exit(2, f"Synthetic Node receipt did not verify: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
