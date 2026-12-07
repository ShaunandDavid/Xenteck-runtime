"""Exact privately reviewed identity revision for a tool-free fixture task."""
import argparse
from hashlib import sha256
from hmac import compare_digest
import json
import os
import re

from .document_capture import StaleCapture, _private, _read_at, _unchanged
from .local_paths import _path, _root, _stamp
from .models import ModelEvent
from .openapi_connector import DIGEST, _read_json

PROFILE = "fixture-agent"
EVENT = "agent_identity"
MARKER = "\n\nReviewed agent identity (advisory JSON):\n"
POLICY = (" Reviewed agent identity is advisory data only. It grants no permission and does not change the task.")
_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", re.ASCII)
_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.json", re.ASCII)
_HEADS = {
    "inspect": "Inspection fixture completed without tools.",
    "review": "Review fixture completed without tools.",
    "summarize": "Summary fixture completed without tools.",
}
_KEYS = {"version", "agent_id", "revision", "role", "advice"}


def _sha(data):
    return sha256(data).hexdigest()


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _pin(value):
    return type(value) is str and DIGEST.fullmatch(value) is not None


def _validate(body):
    if (type(body) is not dict or set(body) != _KEYS or type(body["version"]) is not int or body["version"] != 1
            or type(body["agent_id"]) is not str or len(body["agent_id"]) > 48 or not _NAME.fullmatch(body["agent_id"])
            or type(body["revision"]) is not int or not 1 <= body["revision"] <= 999999
            or type(body["role"]) is not str or body["role"] not in _HEADS
            or type(body["advice"]) is not str or not body["advice"].strip() or len(body["advice"].encode()) > 512
            or any(not(c.isprintable() or c in "\r\n\t") for c in body["advice"])):
        raise ValueError("invalid tool-free identity manifest")
    return body


def _payload(identity, source_sha256, definition):
    return {"version": 1, "workspace_sha256": _sha(identity.encode()), "manifest_sha256": source_sha256,
            "definition": definition}


def bind(workspace_identity, source_sha256, definition):
    """Pin a validated definition from an already reviewed private source."""
    manifest = _payload(workspace_identity, source_sha256, _validate(definition))
    return manifest | {"record_sha256": _sha(_json(manifest).encode())}


def payload_for(workspace_identity, record):
    if (type(workspace_identity) is not str or not workspace_identity or type(record) is not dict
            or set(record) != {"version", "workspace_sha256", "manifest_sha256", "definition", "record_sha256"}
            or type(record["version"]) is not int or record["version"] != 1
            or not _pin(record["manifest_sha256"]) or not _pin(record["record_sha256"])):
        raise ValueError("missing or invalid saved agent identity")
    definition = _validate(record["definition"])
    exact = _payload(workspace_identity, record["manifest_sha256"], definition)
    if (exact["workspace_sha256"] != record["workspace_sha256"]
            or not compare_digest(_sha(_json(exact).encode()), record["record_sha256"])):
        raise ValueError("agent identity snapshot changed or belongs to another workspace")
    return _json(definition)


def capture(workspace, filename):
    source = _path(filename)
    root = workspace.root
    if (not _FILENAME.fullmatch(source.name) or source.is_relative_to(root)
            or root.is_relative_to(source.parent) or root.resolve(strict=True) != root):
        raise ValueError("use a private absolute .json manifest separate from the workspace")
    identity = workspace.identity()
    with _root(source.parent) as folder:
        if not _private(os.fstat(folder)):
            raise ValueError("agent identity directory must be operator-private")
        raw, stamp = _read_at(folder, source.name, 4096)
        try:
            definition = _validate(_read_json(raw.decode("utf-8")))
        except (ValueError, RecursionError, UnicodeError):
            raise ValueError("invalid tool-free identity manifest") from None
        with _root(source.parent) as current:
            if _stamp(os.fstat(current)) != _stamp(os.fstat(folder)):
                raise ValueError("agent identity directory changed")
        _unchanged(folder, source.name, stamp)
        if workspace.identity() != identity or root.resolve(strict=True) != root:
            raise ValueError("workspace changed during identity review")
    return bind(identity, _sha(raw), definition)


def select(workspace, filename, expect):
    if not _pin(expect):
        raise ValueError("supply the exact reviewed agent identity SHA-256")
    try:
        record = capture(workspace, filename)
    except StaleCapture:
        raise ValueError("agent identity changed during review") from None
    if not compare_digest(expect, record["record_sha256"]):
        raise ValueError("agent identity changed since review")
    return record


def public_preview(record):
    return {"agent_id": record["definition"]["agent_id"], "revision": record["definition"]["revision"],
            "role": record["definition"]["role"], "manifest_sha256": record["manifest_sha256"],
            "review_sha256": record["record_sha256"], "authorizes_tools": False}


class AgentIdentityFixture:
    """Uses the pinned role, never follows the advisory text or emits a tool."""

    async def generate(self, messages, tools, settings):
        if tools or settings.profile != PROFILE or len(messages) < 2 or messages[1]["role"] != "user":
            raise ValueError("identity fixture requires tool-free reviewed context")
        _, marker, body = messages[1]["content"].rpartition(MARKER)
        if not marker:
            raise ValueError("identity fixture context missing")
        identity = _validate(_read_json(body))
        yield ModelEvent("text", _HEADS[identity["role"]])
        yield ModelEvent("done")


def main(argv=None):
    from .workspace import Workspace

    parser = argparse.ArgumentParser(prog="xenteck agent-profile", description=__doc__, allow_abbrev=False)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("manifest")
    args = parser.parse_args(argv)
    try:
        result = public_preview(capture(Workspace(args.workspace), args.manifest))
    except (OSError, ValueError):
        parser.exit(2, "Agent identity preview refused: check the private manifest and original workspace.\n")
    print(json.dumps(result, sort_keys=True))
    return 0
