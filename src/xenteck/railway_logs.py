"""One exact, explicitly reviewed page of synthetic Railway deployment events."""
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json

from . import railway_fixture
from .openapi_connector import DIGEST, OpenAPIUnavailable, _bounded_json_response

OPERATION = "XenTeckFixtureLogPage"
# Deliberately a mock contract; this is not a hosted Railway GraphQL query.
QUERY = ("query XenTeckFixtureLogPage($id: String!, $after: Int!, $limit: Int!) { "
         "fixtureDeploymentLogs(id: $id, after: $after, limit: $limit) { "
         "id projectId serviceId environmentId after hasMore entries { sequence level code message } } }")
_CODES = {
    "build_started": "info", "artifact_ready": "info", "health_waiting": "warning",
    "deployment_ready": "info", "process_exited": "error", "restart_queued": "warning",
}
_MAX_SEQUENCE = 10_000
_MAX_LIMIT = 8


def request(deployment, after, limit):
    if type(after) is not int or type(limit) is not int or not 0 <= after <= _MAX_SEQUENCE or not 1 <= limit <= _MAX_LIMIT:
        raise ValueError("select a cursor from 0 to 10000 and a limit from 1 to 8")
    return {"operationName": OPERATION, "query": QUERY,
            "variables": {"id": deployment, "after": after, "limit": limit}}


def preview(body, after, limit):
    profile = railway_fixture.fingerprint(body)
    envelope = request(body["deployment"], after, limit)
    material = {"profile": profile, "method": "POST", "route": railway_fixture.ROUTE,
                "request": envelope, "projection": _CODES}
    pin = sha256(json.dumps(material, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {"provider": "railway", "simulated": True, "contacted": False, "after": after, "limit": limit,
            "request_sha256": pin, "authorizes_mutation": False}


def project(body, reply, reviewed):
    def invalid():
        return OpenAPIUnavailable("local log page did not match the exact synthetic deployment, cursor, or event schema")
    if type(reply) is not dict or not {"data"} <= reply.keys() <= {"data", "errors"} or reply.get("errors", []) != []:
        raise OpenAPIUnavailable("local log query returned errors or an invalid envelope")
    data = reply["data"]
    if type(data) is not dict or data.keys() != {"fixtureDeploymentLogs"}:
        raise invalid()
    page = data["fixtureDeploymentLogs"]
    identifiers = {"id": body["deployment"], "projectId": body["project"], "serviceId": body["service"],
                   "environmentId": body["environment"]}
    if (type(page) is not dict or page.keys() != identifiers.keys() | {"after", "hasMore", "entries"}
            or any(page[key] != value for key, value in identifiers.items())
            or type(page["after"]) is not int or page["after"] != reviewed["after"]
            or type(page["hasMore"]) is not bool or type(page["entries"]) is not list
            or len(page["entries"]) > reviewed["limit"]
            or (page["hasMore"] and len(page["entries"]) != reviewed["limit"])):
        raise invalid()
    rows = []
    for expected, row in enumerate(page["entries"], reviewed["after"] + 1):
        if (type(row) is not dict or row.keys() != {"sequence", "level", "code", "message"}
                or type(row["sequence"]) is not int or row["sequence"] != expected or expected > _MAX_SEQUENCE
                or type(row["code"]) is not str or row["code"] not in _CODES or row["level"] != _CODES[row["code"]]
                or type(row["message"]) is not str or len(row["message"].encode("utf-8")) > 256):
            raise invalid()
        rows.append({key: row[key] for key in ("sequence", "level", "code")})
    if page["hasMore"] and rows[-1]["sequence"] == _MAX_SEQUENCE:
        raise invalid()
    return reviewed | {"contacted": True, "untrusted": True, "events": rows,
                       "next_after": rows[-1]["sequence"] if page["hasMore"] else None}


async def observe(body, after, limit, expected):
    reviewed = preview(body, after, limit)
    if type(expected) is not str or not DIGEST.fullmatch(expected) or not compare_digest(
            expected, reviewed["request_sha256"]):
        raise ValueError("Railway log review changed; preview the exact deployment and page again")
    import httpx
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4.0) as client:
            async with client.stream("POST", body["origin"] + railway_fixture.ROUTE,
                                     json=request(body["deployment"], after, limit),
                                     headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as response:
                raw = await _bounded_json_response(response)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError, UnicodeError):
        raise OpenAPIUnavailable("local log query failed or returned malformed JSON") from None
    return project(body, raw, reviewed)
