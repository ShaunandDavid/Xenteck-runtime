"""Observe one simulated Railway deployment via a fixed anonymous loopback query."""
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import re

from .openapi_connector import DIGEST, OpenAPIUnavailable, _bounded_json_response, binding

ROUTE = "/graphql/v2"
OPERATION = "XenTeckFixtureDeployment"
QUERY = ("query XenTeckFixtureDeployment($id: String!) { "
         "deployment(id: $id) { id projectId serviceId environmentId status } }")
STATES = frozenset(("INITIALIZING", "BUILDING", "DEPLOYING", "SUCCESS", "FAILED", "CRASHED",
                    "REMOVED", "SLEEPING", "SKIPPED", "WAITING", "QUEUED"))
_SCOPE = {"project": "prj", "service": "svc", "environment": "env", "deployment": "dpl"}
_FIELDS = {"version", "kind", "origin", *_SCOPE}


def validate(body):
    if (type(body) is not dict or set(body) != _FIELDS or type(body["version"]) is not int
            or body["version"] != 1 or body["kind"] != "railway-fixture"):
        raise ValueError("invalid closed Railway fixture profile")
    for field, prefix in _SCOPE.items():
        if type(body[field]) is not str or not re.fullmatch(prefix + r"_fixture_[a-z0-9]{2,32}", body[field]):
            raise ValueError("use synthetic Railway project, service, environment and deployment IDs")
    binding(body["origin"], OPERATION, None, ROUTE)


def fingerprint(body):
    validate(body)
    # Bind the query itself as well as the stored destination and scope.
    return sha256(json.dumps({"profile": body, "method": "POST", "route": ROUTE, "operation": OPERATION, "query": QUERY},
                             sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def envelope(deployment):
    return {"operationName": OPERATION, "query": QUERY, "variables": {"id": deployment}}


def project_response(body, result, pin):
    if type(result) is not dict or ("errors" in result and result["errors"] != []):
        raise OpenAPIUnavailable("local Railway GraphQL query returned errors or an invalid envelope")
    data = result.get("data")
    item = data.get("deployment") if type(data) is dict else None
    if (type(item) is not dict or item.get("id") != body["deployment"]
            or item.get("projectId") != body["project"] or item.get("serviceId") != body["service"]
            or item.get("environmentId") != body["environment"]):
        raise OpenAPIUnavailable("local Railway result did not correlate the exact deployment scope")
    status = item.get("status")
    if type(status) is not str or status not in STATES:
        raise OpenAPIUnavailable("local Railway result returned an unsupported deployment status")
    return {"provider": "railway", "simulated": True, "contacted": True, "untrusted": True,
            "profile_sha256": pin, "deployment_state": status.lower(), "reachability": "not_checked",
            "authorizes_mutation": False}


async def observe(body, expected):
    pin = fingerprint(body)
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected) or not compare_digest(expected, pin):
        raise ValueError("Railway fixture review changed; check its current offline status")
    import httpx
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4.0) as client:
            async with client.stream("POST", body["origin"] + ROUTE, json=envelope(body["deployment"]),
                                     headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as response:
                result = await _bounded_json_response(response)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError, UnicodeError):
        raise OpenAPIUnavailable("local Railway query failed or returned malformed JSON") from None
    return project_response(body, result, pin)
