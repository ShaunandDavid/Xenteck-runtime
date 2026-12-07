"""Disposable Telegram-style reminder and out-of-band signing composition."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import json
import os
import re
import sys
import tempfile
from threading import Thread

from scripts.telegram_fixture_service import FixtureService
from xenteck import telegram_fixture
from xenteck.engine import Engine
from xenteck.human_review import Enrollment, HumanReview, ReviewDenied, VerifiedActor
from xenteck.ledger import Conflict, LIVE_REVIEW_SCOPE, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.review_notice import FixtureReviewInbox, FixtureReviewNotices
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace

_SUBJECT = "fixture-local-user"
_CONTENTS = "synthetic approval evidence"
_PROPOSAL = {"name": "file.write", "arguments": {"path": "outcome.txt", "text": _CONTENTS}}
_SCENARIOS = {"allow": "allow", "deny": "deny", "lost-ack": "allow"}
_HEX = re.compile(rb"[a-f0-9]+\n")

# Independent fixture process: it accepts one closed synthetic challenge, not
# arbitrary messages. The only private key is generated here and never exported.
_SIGNER = r"""
import hashlib, json, re, sys, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

def canonical(doc):
    return json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")

key = Ed25519PrivateKey.generate()
print(key.public_key().public_bytes_raw().hex(), flush=True)
raw = sys.stdin.buffer.readline(2049)
if not raw.endswith(b"\n") or len(raw) > 2048 or sys.stdin.buffer.read(1):
    raise SystemExit(2)
try:
    body = json.loads(raw)
    expected = {"name": "file.write", "arguments": {
        "path": "outcome.txt", "text": "synthetic approval evidence"}}
    fields = {"protocol", "channel", "subject", "task", "operation",
              "proposal_sha256", "nonce", "expires_at", "decision"}
    if (type(body) is not dict or set(body) != fields or canonical(body) + b"\n" != raw
            or body["protocol"] != "xenteck-human-review-v1"
            or body["channel"] != "telegram" or body["subject"] != "fixture-local-user"
            or body["decision"] not in {"allow", "deny"} or body["decision"] != sys.argv[1]
            or not all(type(body[k]) is str and re.fullmatch("[a-f0-9]{%d}" % size, body[k])
                       for k, size in (("task", 32), ("operation", 64), ("nonce", 64)))
            or type(body["expires_at"]) is not int or not 0 < body["expires_at"] - time.time() <= 120
            or body["proposal_sha256"] != hashlib.sha256(canonical(expected)).hexdigest()):
        raise ValueError
except (TypeError, ValueError, RecursionError):
    raise SystemExit(2)
print(key.sign(raw[:-1]).hex(), flush=True)
"""


class WitnessFailed(RuntimeError):
    pass


def _require(condition, message):
    if not condition:
        raise WitnessFailed(message)


def _hex(raw, count):
    if len(raw) != count * 2 + 1 or not _HEX.fullmatch(raw):
        raise WitnessFailed("fixture signer returned an unexpected record")
    return bytes.fromhex(raw.decode("ascii").strip())


@asynccontextmanager
async def _signing_process(decision):
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-c", _SIGNER, decision,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": os.defpath, "LC_ALL": "C"}, limit=4096,
    )
    try:
        yield child, _hex(await asyncio.wait_for(child.stdout.readline(), 5), 32)
    finally:
        if child.returncode is None:
            try:
                child.kill()
            except ProcessLookupError:
                pass
            await asyncio.wait_for(child.wait(), 5)


async def _sign(child, signable):
    child.stdin.write(signable + b"\n")
    await asyncio.wait_for(child.stdin.drain(), 5)
    child.stdin.close()
    output = _hex(await asyncio.wait_for(child.stdout.readline(), 5), 64)
    _require(await asyncio.wait_for(child.wait(), 5) == 0 and not await child.stdout.read(),
             "fixture signer did not complete exactly once")
    return output


async def _remind(drop, check):
    with FixtureService(drop_reply=drop) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            plan = telegram_fixture.preview(server.origin, server.instance)
            check()
            try:
                observed = await telegram_fixture.deliver(server.origin, server.instance, plan["request_sha256"])
            except telegram_fixture.FixtureUnconfirmed:
                _require(drop, "unexpected unconfirmed fixture reminder")
                status = "unconfirmed_no_retry"
            else:
                _require(not drop and observed["status"] == "fixture_acknowledged"
                         and observed["authorizes_review"] is False and observed["live_delivery"] is False,
                         "unexpected fixture reminder acknowledgement")
                status = "fixture_acknowledged"
            with server.lock:
                _require(server.accepted, "loopback fixture did not observe the reminder")
            return status
        finally:
            await asyncio.to_thread(server.shutdown)
            thread.join(timeout=2)


async def rehearse(scenario):
    if scenario not in _SCENARIOS:
        raise ValueError("choose one fixed synthetic scenario")
    decision = _SCENARIOS[scenario]
    with tempfile.TemporaryDirectory(prefix="xenteck-telegram-review-") as scratch:
        root = Path(scratch).resolve()
        work = root / "work"
        work.mkdir(mode=0o700)
        workspace = Workspace(work)
        identity = workspace.identity()
        db = root / "ledger.sqlite"
        ledger = Ledger(db)
        state = State(ledger)
        target = work / "outcome.txt"
        providers = ProviderRegistry({"fixture": ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall(_PROPOSAL["name"], _PROPOSAL["arguments"])), ModelEvent("done")),
            1: (ModelEvent("text", "Done"), ModelEvent("done")),
        })})
        engine = Engine(ledger, providers, Broker(workspace.specs()), workspace=identity)
        task = ledger.create("synthetic reviewed fixture", scopes=("files:write", LIVE_REVIEW_SCOPE),
                             workspace=identity)
        state.schedule(task, 0)
        _require((await once(state, engine))["outcome"] == "WAITING_OPERATOR", "fixture did not pause")
        row, events = ledger.get(task), ledger.events(task)
        pending, = [event["payload"] for event in events if event["kind"] == "tool_pending"]
        operation = pending["operation"]
        actor = VerifiedActor("telegram", _SUBJECT, True)
        async with _signing_process(decision) as (signer, key):
            review = HumanReview(ledger, [Enrollment("telegram", _SUBJECT, identity, key)])
            notices = FixtureReviewNotices(review, FixtureReviewInbox("telegram"), workspace=identity)
            selected = notices.prepare(task, operation)

            def verify_pending():
                check = notices.prepare(task, operation)
                _require((check.revision, check.deadline) == (selected.revision, selected.deadline),
                         "exact pending review changed before transport")

            status = await _remind(scenario == "lost-ack", verify_pending)
            _require(ledger.get(task) == row and ledger.events(task) == events and not review._pending
                     and ledger.decision(task, operation) == "pending"
                     and await once(state, engine) == {"job": None} and not target.exists(),
                     "notification changed approval or execution state")
            try:
                ledger.approve(task, operation, "allow", "telegram:" + _SUBJECT)
            except Conflict:
                pass
            else:
                raise WitnessFailed("local label bypassed the signed review requirement")
            challenge, proposal = review.issue(actor, task, operation)
            _require(proposal == _PROPOSAL, "fixture proposal differs")
            signature = await _sign(signer, challenge.signable(decision))
            wrong = signature[:-1] + bytes([signature[-1] ^ 1])
            try:
                review.submit(actor, challenge.nonce, decision, wrong)
            except ReviewDenied:
                _require(ledger.decision(task, operation) == "pending" and not target.exists(),
                         "invalid proof altered the task")
            else:
                raise WitnessFailed("invalid signature was accepted")
            review.submit(actor, challenge.nonce, decision, signature)
            try:
                review.submit(actor, challenge.nonce, decision, signature)
            except ReviewDenied:
                pass
            else:
                raise WitnessFailed("one-use proof could be replayed")
        # Resume with independently reopened SQLite and a new engine.
        readback = Ledger(db)
        queue = State(readback)
        reopened_engine = Engine(readback, providers, Broker(workspace.specs()), workspace=identity)
        _require(readback.decision(task, operation) == decision, "signed decision was not durable")
        await once(queue, reopened_engine)
        _require(await once(queue, reopened_engine) == {"job": None}, "fixture resumed more than once")
        evidence = readback.events(task)
        decisions = [event for event in evidence if event["kind"] == "approval"]
        applies = sum(event["kind"] == "tool_result" and event["payload"].get("name") == "file.write"
                      and event["payload"].get("status") == "ok" for event in evidence)
        _require(len(decisions) == 1 and decisions[0]["payload"]["decision"] == decision,
                 "unexpected approval event count")
        if decision == "allow":
            _require(applies == 1 and target.read_text() == _CONTENTS, "approved fixture effect differs")
        else:
            _require(applies == 0 and not target.exists(), "denied fixture wrote to the workspace")
        return {"scenario": scenario, "simulated": True, "live_delivery": False, "reminder": status,
                "reminder_authorized": False, "signed_decision": decision, "verified_effect_count": applies,
                "replay_refused": True, "invalid_signature_refused": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--scenario", choices=_SCENARIOS, default="allow")
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(rehearse(args.scenario))
    except (OSError, RuntimeError, ValueError, TimeoutError):
        parser.exit(2, "Synthetic review rehearsal could not verify its exact outcomes.\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
