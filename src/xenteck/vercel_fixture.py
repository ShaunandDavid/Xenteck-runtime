"""Read one exact synthetic Vercel deployment; never contact the provider."""
from hashlib import sha256
from hmac import compare_digest
import json
import re

from .openapi_connector import DIGEST, OpenAPIUnavailable, _loopback_json, binding

_FIELDS = {"version", "kind", "origin", "team", "project", "deployment"}
_KINDS = {"team": "team", "project": "prj", "deployment": "dpl"}
_STATES = {"INITIALIZING": "initializing", "QUEUED": "queued", "BUILDING": "building",
           "READY": "ready", "ERROR": "error", "CANCELED": "canceled"}


def validate(body):
    if (type(body) is not dict or set(body) != _FIELDS or type(body["version"]) is not int
            or body["version"] != 1 or body["kind"] != "vercel-fixture"):
        raise ValueError("invalid closed Vercel fixture profile")
    for field, prefix in _KINDS.items():
        if type(body[field]) is not str or not re.fullmatch(prefix + r"_fixture_[a-z0-9]{2,32}", body[field]):
            raise ValueError("use synthetic team, project and deployment identifiers ending in a fixture name")
    binding(body["origin"], "vercelFixtureDeployment", None, "/v13/deployments/" + body["deployment"])


def fingerprint(body):
    validate(body)
    return sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def project_response(body, snapshot, digest):
    if (type(snapshot) is not dict or snapshot.get("teamId") != body["team"]
            or snapshot.get("projectId") != body["project"] or snapshot.get("id") != body["deployment"]):
        raise OpenAPIUnavailable("deployment fixture did not correlate the exact selected scope")
    state, target = snapshot.get("readyState"), snapshot.get("target")
    if type(state) is not str or state not in _STATES or "target" not in snapshot or target not in (None, "production"):
        raise OpenAPIUnavailable("deployment fixture returned an unsupported state or target")
    return {"provider": "vercel", "simulated": True, "contacted": True, "untrusted": True,
            "profile_sha256": digest, "deployment_state": _STATES[state],
            "target": "production" if target == "production" else "preview",
            "reachability": "not_checked", "authorizes_mutation": False}


async def observe(body, expected):
    digest = fingerprint(body)
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected) or not compare_digest(expected, digest):
        raise ValueError("Vercel fixture profile changed; review its current offline status")
    result = await _loopback_json(body["origin"], "/v13/deployments/" + body["deployment"], {"teamId": body["team"]})
    return project_response(body, result, digest)
