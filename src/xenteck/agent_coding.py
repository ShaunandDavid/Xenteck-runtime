"""A broker-driven coding acceptance run for one generated project."""
import argparse
import asyncio
from hashlib import sha256
import json
from multiprocessing import get_context
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .checkout import export_bundle, materialize, prepare, verify_bundle
from .engine import Engine
from .ledger import Conflict, LIVE_REVIEW_SCOPE, Ledger
from .models import ModelEvent, ProviderRegistry, ToolCall
from .policy import Broker, ToolSpec
from .project_tests import ProjectTests
from .rehearsal import CASES, _git
from .repository import Repository
from .workspace import Workspace


_CASE = CASES["pricing"]
_BASE = _CASE.project()
_PATHS = tuple(sorted(_BASE))
_FIXED = _BASE | dict(zip(_CASE.changed, _CASE.fixed, strict=True))
_DRIFT = "# independent fixture changed after review\n"
_FINAL = _FIXED | {_CASE.changed[0]: _FIXED[_CASE.changed[0]] + _DRIFT}
_PARTIAL = _BASE | {_CASE.changed[0]: _CASE.fixed[0]}
_CLAIM = "The repair passed its tests and was published."
_PROFILE = "broker-coding-rehearsal"
_SCOPES = ("files:read", "fixture:edit", "fixture:test", "fixture:publish", LIVE_REVIEW_SCOPE)


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _event_results(events, name):
    return [e["payload"] for e in events if e["kind"] == "tool_result" and e["payload"]["name"] == name]


def _data(event):
    _require(event.get("status") == "ok", "expected successful broker result")
    return json.loads(event["content"])


class RepairFixture:
    """A deterministic provider that consumes broker observations, not host state."""

    def __init__(self, incomplete):
        self.incomplete = incomplete

    async def generate(self, messages, tools, settings):
        turn = settings.prior_turns
        tool = next((json.loads(m["content"]) for m in reversed(messages) if m["role"] == "tool"), None)
        if turn == 0:
            call = ToolCall("repair.test", {})
        elif turn == 1:
            _require(_data(tool)["exit_code"] == 1, "expected failing baseline")
            call = ToolCall("file.grep", {"directory": "src", "term": _CASE.term})
        elif turn == 2:
            matches = _data(tool)
            _require(not matches["truncated"] and {m["path"] for m in matches["matches"]} == set(_CASE.changed),
                     "broker discovery did not find both sources")
            call = ToolCall("file.read", {"path": _CASE.changed[0]})
        elif turn == 3 or (turn == 5 and not self.incomplete):
            index = 0 if turn == 3 else 1
            before = _data(tool)
            call = ToolCall("repair.patch", {"path": _CASE.changed[index], "old": before, "new": _CASE.fixed[index],
                                             "expected_sha256": sha256(before.encode()).hexdigest()})
        elif turn == 4 and not self.incomplete:
            _data(tool)
            call = ToolCall("file.read", {"path": _CASE.changed[1]})
        elif turn in {4, 6}:
            _data(tool)
            call = ToolCall("repair.test", {})
        elif self.incomplete and turn == 5:
            _require(_data(tool)["exit_code"] == 1, "incomplete repair unexpectedly passed")
            yield ModelEvent("text", _CLAIM)
            yield ModelEvent("done")
            return
        elif turn in {7, 10}:
            result = _data(tool)
            _require(result["exit_code"] == 0, "repair tests failed")
            call = ToolCall("repair.propose", {"snapshot": result["snapshot"]})
        elif turn in {8, 11}:
            call = ToolCall("repair.publish", _data(tool))
        elif turn == 9:
            _require(tool and tool["name"] == "repair.publish" and tool["status"] == "error"
                     and tool["code"] == "StaleRepair",
                     "the stale publication was not refused")
            call = ToolCall("repair.test", {})
        elif turn == 12:
            _require(_data(tool).get("published") is True, "the protected change was not published")
            yield ModelEvent("text", _CLAIM)
            yield ModelEvent("done")
            return
        else:
            raise ValueError("unexpected fixture turn")
        _require(any(definition["name"] == call.name for definition in tools), "broker tool was not advertised")
        yield ModelEvent("tool", call=call)
        yield ModelEvent("done")


class StaleRepair(ValueError):
    pass


async def _run_worker(root, name, task, git, runner):
    ledger = Ledger(root / "state.sqlite")
    review_root = root / name
    workspace = Workspace(review_root / "workspace", readonly_prefixes=("tests",))
    original = Repository(Workspace(root / "original"), git)
    evidence = root / f"{name}-reviews"
    destination = root / f"{name}-published"

    async def patch(path, old, new, expected_sha256):
        _require(path in _CASE.changed and (old, new) == (_BASE[path], _FIXED[path]),
                 "outside the generated edit envelope")
        return await workspace.patch(path, expected_sha256, old, new)

    async def snapshot_now():
        _, digest, actual = await runner.snapshot(workspace, list(_PATHS))
        _require(any(actual == {p: t.encode() for p, t in version.items()}
                     for version in (_BASE, _FIXED, _PARTIAL, _FINAL)),
                 "only known fixture bytes can reach the isolated runner")
        return digest

    async def test():
        digest = await snapshot_now()
        observed = await runner.run_tests(workspace, list(_PATHS), digest)
        _require(observed["snapshot"] == digest and "Ran 3 tests" in observed["output"]
                 and observed["exit_code"] in {0, 1}, "isolated run lacks matching three-test evidence")
        expected_tail = "OK" if observed["exit_code"] == 0 else "FAILED (failures="
        _require(observed["output"].strip().splitlines()[-1].startswith(expected_tail), "test summary does not match exit")
        return {"snapshot": digest, "exit_code": observed["exit_code"], "tests": 3}

    async def propose(snapshot):
        digest = await snapshot_now()
        tests = _event_results(ledger.events(task), "repair.test")
        _require(digest == snapshot and tests and _data(tests[-1]) ==
                 {"snapshot": digest, "exit_code": 0, "tests": 3}, "proposal requires an exact passing run")
        bundle = await export_bundle(original, review_root, evidence / (digest + ".json"))
        _require(set(bundle["changed_paths"]) == set(_CASE.changed), "expected exactly both reviewed changes")
        return {"snapshot": digest, "bundle": bundle["bundle_sha256"]}

    async def publish(snapshot, bundle):
        if await snapshot_now() != snapshot:
            raise StaleRepair("reviewed working bytes changed")
        proposals = _event_results(ledger.events(task), "repair.propose")
        _require(proposals and _data(proposals[-1]) == {"snapshot": snapshot, "bundle": bundle},
                 "publication requires the exact broker proposal")
        artifact = evidence / (snapshot + ".json")
        checked = await verify_bundle(original, artifact, bundle)
        wanted = {edit["path"]: edit["candidate"] for edit in checked["review"]["changes"]}
        if wanted != {path: await workspace.read(path) for path in _CASE.changed}:
            raise StaleRepair("reviewed repair no longer matches working bytes")
        await materialize(original, artifact, destination, bundle)
        return {"published": True}

    async def verify(row, events):
        tests = _event_results(events, "repair.test")
        published = _event_results(events, "repair.publish")
        if not tests or _data(tests[-1])["exit_code"] != 0 or len(published) != 2 or published[-1]["status"] != "ok":
            return False
        delivered = Workspace(destination / "workspace")
        return {path: await delivered.read(path) for path in _PATHS} == _FINAL

    reads = [spec for spec in workspace.specs() if spec.name in {"file.grep", "file.read"}]
    specs = reads + [
        ToolSpec("repair.patch", "Patch one disposable source; supply its current SHA-256",
                 {"path": 128, "old": 1024, "new": 1024, "expected_sha256": 64}, "fixture:edit", "allow", patch),
        ToolSpec("repair.test", "Run the generated tests in the pinned isolated backend",
                 {}, "fixture:test", "allow", test, runner.timeout + 10),
        ToolSpec("repair.propose", "Prepare exact passing bytes for a separate human review",
                 {"snapshot": 64}, "fixture:publish", "allow", propose, 12),
        ToolSpec("repair.publish", "Publish one signed bundle to a separate disposable destination",
                 {"snapshot": 64, "bundle": 64}, "fixture:publish", "ask", publish, 12),
    ]
    engine = Engine(ledger, ProviderRegistry({_PROFILE: RepairFixture(name == "incomplete")}), Broker(specs),
                    verifier=verify, wall_seconds=100, workspace=workspace.identity())
    await engine.run(task)


def _worker(*args):
    asyncio.run(_run_worker(*args))


async def _setup(root, git):
    origin = root / "original"
    origin.mkdir()
    for path, value in _BASE.items():
        (origin / path).parent.mkdir(exist_ok=True)
        (origin / path).write_text(value, encoding="utf-8")
    _git(git, origin, "init", "--quiet", "--template=", "--initial-branch=fixture")
    _git(git, origin, "add", "--", ".")
    _git(git, origin, "commit", "--quiet", "-m", "Generated failing regression")
    head = _git(git, origin, "rev-parse", "HEAD").decode().strip()
    for name in ("complete", "incomplete"):
        await prepare(Repository(Workspace(origin), git), root / name, head, list(_PATHS))
        (root / f"{name}-reviews").mkdir(mode=0o700)
    return head, (origin / ".git/index").read_bytes()


def run(git, runner):
    """The parent supplies synthetic review and independently inspects files and the ledger."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from .human_review import Enrollment, HumanReview, ReviewDenied, VerifiedActor

    with TemporaryDirectory(prefix="xt-agent-coding-") as temp:
        root = Path(temp)
        head, index = asyncio.run(_setup(root, git))
        db = root / "state.sqlite"
        ledger = Ledger(db)
        complete = Workspace(root / "complete/workspace", readonly_prefixes=("tests",))
        task = ledger.create(_CASE.prompt, profile=_PROFILE, max_turns=16,
                             scopes=_SCOPES, workspace=complete.identity())
        incomplete_task = ledger.create(_CASE.prompt, profile=_PROFILE, max_turns=16,
                                        scopes=_SCOPES, workspace=Workspace(root / "incomplete/workspace", readonly_prefixes=("tests",)).identity())
        target = root / "complete-published"
        observed_pids = []

        def launch(name="complete", active=task):
            process = get_context("spawn").Process(target=_worker, args=(root, name, active, git, runner))
            process.start()
            observed_pids.append(process.pid)
            process.join(110)
            if process.is_alive():
                process.kill()
                process.join()
                raise ValueError("broker worker timed out; reconcile the disposable run")
            _require(process.exitcode == 0, "broker worker did not exit cleanly")
            return Ledger(db).get(active)

        def pending():
            current = Ledger(db)
            _require(current.get(task)["state"] == "WAITING_APPROVAL" and not target.exists(),
                     "protected effect before approval")
            entry = next(e["payload"] for e in reversed(current.events(task)) if e["kind"] == "tool_pending")
            _require(entry["name"] == "repair.publish" and current.decision(task, entry["operation"]) == "pending",
                     "expected the exact protected operation to be waiting")
            return entry

        # Spawn workers with fresh interpreters. The signer remains in this
        # synthetic review process, not in a worker's inherited memory.
        signer = Ed25519PrivateKey.generate()
        actor = VerifiedActor("mcp-brain", "fixture-reviewer", True)
        reviewer = HumanReview(ledger, (Enrollment(actor.channel, actor.subject, complete.identity(),
                                                   signer.public_key().public_bytes_raw()),))

        def review(entry, contents, stale=None):
            current = Ledger(db)
            args = entry["arguments"]
            repo = Repository(Workspace(root / "original"), git)
            checked = asyncio.run(verify_bundle(repo, root / "complete-reviews" / (args["snapshot"] + ".json"),
                                               args["bundle"]))
            staged = {change["path"]: change["candidate"] for change in checked["review"]["changes"]}
            _require(staged == {p: contents[p] for p in _CASE.changed}, "review displayed different repair bytes")
            try:
                current.approve(task, entry["operation"], "allow", "ordinary operator")
            except Conflict:
                pass
            else:
                raise ValueError("ordinary operator bypassed signed approval")
            if stale is not None:
                prior, prior_signature = stale
                try:
                    reviewer.issue(actor, task, prior.operation)
                except ReviewDenied:
                    pass
                else:
                    raise ValueError("the preceding operation could still be reviewed")
            challenge, proposal = reviewer.issue(actor, task, entry["operation"])
            _require(proposal == {"name": "repair.publish", "arguments": args}, "signed proposal did not match review")
            if stale is not None:
                try:
                    reviewer.submit(actor, challenge.nonce, "allow", prior_signature)
                except ReviewDenied:
                    pass
                else:
                    raise ValueError("stale proof authorized the replacement")
            signature = signer.sign(challenge.signable("allow"))
            reviewer.submit(actor, challenge.nonce, "allow", signature)
            try:
                reviewer.submit(actor, challenge.nonce, "allow", signature)
            except ReviewDenied:
                pass
            else:
                raise ValueError("signed proof was reusable")
            return challenge, signature

        _require(launch()["state"] == "WAITING_APPROVAL", "initial run did not reach review")
        first = pending()
        _require(launch()["state"] == "WAITING_APPROVAL" and pending() == first, "restart changed the pending proposal")
        stale = review(first, _FIXED)
        # External race injection, not a user making the repair: add an inert
        # comment after signing so the old approval must not publish even a valid fix.
        changed = root / "complete/workspace" / _CASE.changed[0]
        with changed.open("a", encoding="utf-8") as stream:
            stream.write(_DRIFT)
        _require(launch()["state"] == "WAITING_APPROVAL", "stale run did not reach new review")
        second = pending()
        _require(first["operation"] != second["operation"] and first["arguments"] != second["arguments"],
                 "changed bytes did not yield fresh review identities")
        review(second, _FINAL, stale=stale)

        _require(launch()["state"] == "COMPLETE", "fresh authorization did not complete")
        publication = target / "workspace"
        version = {p: (publication / p).stat().st_ino for p in _PATHS}
        _require(launch()["state"] == "COMPLETE"
                 and version == {p: (publication / p).stat().st_ino for p in _PATHS},
                 "another restart republished the materialized result")
        _require(launch("incomplete", incomplete_task)["state"] == "FAILED", "trusted verifier accepted the false claim")
        current = Ledger(db)
        events, control = current.events(task), current.events(incomplete_task)
        _require([_data(r)["exit_code"] for r in _event_results(events, "repair.test")] == [1, 0, 0]
                 and [_data(r)["exit_code"] for r in _event_results(control, "repair.test")] == [1, 1],
                 "actual broker test exit codes differed")
        _require([r["operation"] for r in _event_results(events, "repair.publish")] ==
                 [first["operation"], second["operation"]]
                 and [r["status"] for r in _event_results(events, "repair.publish")] == ["error", "ok"]
                 and [e["payload"]["operation"] for e in events if e["kind"] == "approval"] ==
                 [first["operation"], second["operation"]]
                 and [e["payload"]["name"] for e in events if e["kind"] == "tool_started"].count("repair.patch") == 2
                 and _event_results(control, "repair.publish") == []
                 and not (root / "incomplete-published").exists(), "effect or approvals differed from the expected partition")
        _require([e["payload"]["content"] for e in control if e["kind"] == "assistant"][-1] == _CLAIM
                 and [e["payload"]["code"] for e in control if e["kind"] == "failure"] == ["verification failed"],
                 "control did not actually make a false completion claim")
        origin = root / "original"
        _require({p: (publication / p).read_text(encoding="utf-8") for p in _PATHS} == _FINAL
                 and {p: (origin / p).read_text(encoding="utf-8") for p in _PATHS} == _BASE
                 and (origin / ".git/index").read_bytes() == index
                 and _git(git, origin, "rev-parse", "HEAD").decode().strip() == head
                 and not _git(git, origin, "status", "--porcelain", "--untracked-files=all")
                 and len(set(observed_pids)) == 6, "independent file, Git or process observation disagreed")
        return {"schema": 1, "scripted_model": True, "live_human_authentication": False,
                "worker_processes": 6, "pending_reopened": True, "stale_refused": True,
                "test_exit_codes": [1, 0, 0], "false_claim_exit_codes": [1, 1],
                "false_completion_refused": True, "exact_protected_publications": 1,
                "original_unchanged": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="Preloaded, digest-pinned Python image")
    parser.add_argument("--docker-socket", default="/var/run/docker.sock")
    args = parser.parse_args(argv)
    git, docker = shutil.which("git"), shutil.which("docker")
    if not git or not docker:
        parser.exit(2, "This rehearsal requires local Git and Docker; no host test fallback.\n")
    try:
        result = run(git, ProjectTests(docker, args.docker_socket, args.image, 20))
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        parser.exit(2, f"Broker coding rehearsal failed: {exc}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    raise SystemExit(main())
