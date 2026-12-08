"""Observe one exact synthetic shared-brain handoff through read-only MCP stdio."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import os
import sys

from .openapi_connector import DIGEST, _read_json

PROJECT = "fixture-lantern"
ROOM = "fixture-handoff"
RESOURCE = "brain-handoff"
URI = "xenteck-reference://workspace/" + RESOURCE
COUNTS = ("ready", "awaiting_review", "completed", "blocked")
_REVISIONS = {1: (2, 1, 0, 1), 2: (1, 1, 2, 0)}
_MAX_BYTES = 1024


class HandoffUnavailable(ValueError):
    pass


def snapshot(project, room, revision):
    if project != PROJECT or room != ROOM or type(revision) is not int or revision not in _REVISIONS:
        raise ValueError("select the synthetic fixture project and room at revision 1 or 2")
    return {"version": 1, "kind": "synthetic_handoff_counts", "project": project, "room": room, "revision": revision,
            "counts": dict(zip(COUNTS, _REVISIONS[revision], strict=True)), "total": 4}


def _encoded(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def review(project, room, revision):
    known = snapshot(project, room, revision)
    exact = {"version": 1, "purpose": "synthetic_brain_handoff_read", "transport": "stdio",
             "operation": "resources/read", "resource": URI, "project": project, "room": room,
             "revision": revision, "expected_snapshot_sha256": sha256(_encoded(known)).hexdigest()}
    return {"status": "preview_offline", "simulated": True, "contacted": False, "authorizes_review": False,
            "request_sha256": sha256(_encoded(exact)).hexdigest(), "selection": exact}


def _result(preview, reply):
    try:
        if (type(reply) is not dict or set(reply) != {"source", "text", "untrusted"}
                or reply["source"] != URI or reply["untrusted"] is not True or type(reply["text"]) is not str):
            raise ValueError
        data = reply["text"].encode("utf-8")
        if len(data) > _MAX_BYTES:
            raise ValueError
        report = _read_json(data)
        if (type(report) is not dict
                or set(report) != {"version", "kind", "project", "room", "revision", "counts", "total"}
                or type(report["counts"]) is not dict or set(report["counts"]) != set(COUNTS)
                or type(report["total"]) is not int or type(report["revision"]) is not int
                or type(report["version"]) is not int
                or any(type(count) is not int or not 0 <= count <= 4 for count in report["counts"].values())
                or report["total"] != sum(report["counts"].values())):
            raise ValueError
        digest = sha256(_encoded(report)).hexdigest()
        if not compare_digest(digest, preview["selection"]["expected_snapshot_sha256"]):
            raise ValueError
    except (ValueError, UnicodeError, RecursionError):
        raise HandoffUnavailable("Synthetic handoff did not match the exact reviewed snapshot.") from None
    return {"status": "fixture_snapshot_observed", "simulated": True, "contacted": True, "untrusted": True,
            "authorizes_review": False, "live_brain_connected": False, "request_sha256": preview["request_sha256"],
            "snapshot_sha256": digest, "source": URI, "snapshot": report}


async def _read_resource(revision):
    try:
        from .mcp_reference import LocalReferences, ReferencePolicy, reference_request
    except ImportError:
        raise ValueError("install the existing MCP extra to read the synthetic handoff") from None
    policy = ReferencePolicy(resources=frozenset({RESOURCE}))
    peer = LocalReferences(sys.executable, ("-I", "-m", "xenteck.brain_fixture_peer", str(revision)), policy)
    try:
        with open(os.devnull, "w", encoding="utf-8") as discarded:
            return await peer._request(lambda session: reference_request(session, policy, "read", RESOURCE),
                                       errlog=discarded)
    except (OSError, ValueError, TimeoutError, ExceptionGroup):
        raise HandoffUnavailable("Synthetic MCP handoff was unavailable or returned an invalid resource.") from None


async def observe(project, room, revision, expected):
    plan = review(project, room, revision)
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected) or not compare_digest(expected, plan["request_sha256"]):
        raise ValueError("synthetic handoff review differs; preview the exact selection again")
    return _result(plan, await _read_resource(revision))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck brain-fixture", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "read"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("--project", required=True)
        sub.add_argument("--room", required=True)
        sub.add_argument("--revision", required=True, type=int)
        if command == "read":
            sub.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        selected = (args.project, args.room, args.revision)
        result = review(*selected) if args.command == "preview" else asyncio.run(observe(*selected, args.expect))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0
