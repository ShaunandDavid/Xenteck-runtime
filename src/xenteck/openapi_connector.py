"""Explicit, loopback-only JSON OpenAPI GET adapter. Never resolves references."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

ORIGIN = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})")
DIGEST = re.compile(r"[a-f0-9]{64}")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")
ROUTE = re.compile(r"/(?:[A-Za-z0-9_-]+/){0,7}[A-Za-z0-9_-]+")
SCALAR = re.compile(r"[A-Za-z0-9 _.-]{1,64}")
CATALOG_BYTES = 65_536
RESPONSE_BYTES = 32_768
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


class OpenAPIUnavailable(RuntimeError):
    pass


def _object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON key")
        value[key] = item
    return value


def _nonfinite(_):
    raise ValueError("non-finite JSON number")


def _read_json(raw):
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_nonfinite)


def binding(origin, operation, sha, route=None):
    match = ORIGIN.fullmatch(origin) if isinstance(origin, str) else None
    if not match or int(match[1]) > 65535:
        raise ValueError("configure one literal loopback HTTP origin with its port")
    if not isinstance(operation, str) or not NAME.fullmatch(operation):
        raise ValueError("choose an exact OpenAPI operationId")
    if sha is not None and (not isinstance(sha, str) or not DIGEST.fullmatch(sha)):
        raise ValueError("supply the reviewed lowercase catalog SHA-256")
    if route is not None and (not isinstance(route, str) or not _route(route)):
        raise ValueError("only a fixed, plain absolute route is supported")


def _route(route):
    return len(route) <= 128 and ROUTE.fullmatch(route) is not None


def _catalog_bytes(path):
    path = Path(path).absolute()
    if path.resolve() != path:
        raise ValueError("catalog must be a real path without aliases")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
                or meta.st_nlink != 1 or meta.st_mode & 0o022 or meta.st_size > CATALOG_BYTES):
            raise ValueError("catalog must be an operator-owned, bounded regular file")
        result = stream.read(CATALOG_BYTES + 1)
    if len(result) > CATALOG_BYTES:
        raise ValueError("catalog exceeds its byte limit")
    return result


def _no_references(value, depth=0):
    if depth > 20:
        raise ValueError("OpenAPI document is nested too deeply")
    if isinstance(value, dict):
        if value.keys() & {"$ref", "$dynamicRef", "$recursiveRef", "externalDocs", "webhooks", "callbacks"}:
            raise ValueError("references and callback features are not supported")
        for item in value.values():
            _no_references(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _no_references(item, depth + 1)


def _schema(parameter):
    if not isinstance(parameter, dict) or not parameter.keys() <= {"name", "in", "required", "schema", "description"}:
        raise ValueError("only inline scalar query parameters are supported")
    name, shape = parameter.get("name"), parameter.get("schema")
    required = parameter.get("required", False)
    if (not isinstance(name, str) or not NAME.fullmatch(name) or parameter.get("in") != "query"
            or type(required) is not bool or not isinstance(shape, dict)):
        raise ValueError("invalid scalar query parameter")
    kind = shape.get("type")
    limits = {"name": name, "type": kind, "required": required}
    if kind == "string" and shape.keys() <= {"type", "minLength", "maxLength"}:
        lo, hi = shape.get("minLength", 1), shape.get("maxLength", 64)
        if type(lo) is int and type(hi) is int and 1 <= lo <= hi <= 64:
            return limits | {"min": lo, "max": hi}
    elif kind == "integer" and shape.keys() <= {"type", "minimum", "maximum"}:
        lo, hi = shape.get("minimum", -1_000_000), shape.get("maximum", 1_000_000)
        if type(lo) is int and type(hi) is int and -1_000_000 <= lo <= hi <= 1_000_000:
            return limits | {"min": lo, "max": hi}
    elif kind == "boolean" and set(shape) == {"type"}:
        return limits
    raise ValueError("unsupported query schema or bounds")


def _response_field(value):
    if not isinstance(value, dict):
        raise ValueError("unsupported response field schema")
    kind = value.get("type")
    if kind == "string" and value.keys() <= {"type", "minLength", "maxLength"}:
        low, high = value.get("minLength", 0), value.get("maxLength", 256)
        if type(low) is type(high) is int and 0 <= low <= high <= 256:
            return {"type": kind, "minLength": low, "maxLength": high}
    elif kind == "integer" and value.keys() <= {"type", "minimum", "maximum"}:
        low, high = value.get("minimum", -1_000_000), value.get("maximum", 1_000_000)
        if type(low) is type(high) is int and -1_000_000 <= low <= high <= 1_000_000:
            return {"type": kind, "minimum": low, "maximum": high}
    elif kind == "boolean" and set(value) == {"type"}:
        return {"type": kind}
    raise ValueError("unsupported response field schema or bounds")


def _response_record(value):
    if (not isinstance(value, dict) or value.get("type") != "object"
            or not value.keys() <= {"type", "properties", "required", "additionalProperties"}
            or value.get("additionalProperties") is not False):
        raise ValueError("response schema must declare a closed flat object")
    fields = value.get("properties")
    required = value.get("required", [])
    if (not isinstance(fields, dict) or not 1 <= len(fields) <= 16
            or any(not NAME.fullmatch(name) for name in fields)
            or not isinstance(required, list) or len(required) > len(fields)
            or any(not isinstance(name, str) or name not in fields for name in required)
            or len(required) != len(set(required))):
        raise ValueError("invalid closed response object properties")
    return {"type": "object", "additionalProperties": False, "required": sorted(required),
            "properties": {name: _response_field(fields[name]) for name in sorted(fields)}}


def _response_contract(schema):
    if isinstance(schema, dict) and schema.get("type") == "array":
        limit = schema.get("maxItems")
        if set(schema) != {"type", "items", "maxItems"} or type(limit) is not int or not 1 <= limit <= 64:
            raise ValueError("response array must declare maxItems between 1 and 64")
        return {"type": "array", "maxItems": limit, "items": _response_record(schema["items"])}
    return _response_record(schema)


def _matches_record(value, contract):
    fields = contract["properties"]
    if (type(value) is not dict or not value.keys() <= fields.keys()
            or not set(contract["required"]) <= value.keys()):
        return False
    for name, item in value.items():
        spec = fields[name]
        kind = spec["type"]
        if kind == "string":
            if type(item) is not str or not spec["minLength"] <= len(item) <= spec["maxLength"]:
                return False
        elif kind == "integer":
            if type(item) is not int or not spec["minimum"] <= item <= spec["maximum"]:
                return False
        elif kind != "boolean" or type(item) is not bool:
            return False
    return True


def _matches_response(value, contract):
    if contract["type"] == "array":
        return (type(value) is list and len(value) <= contract["maxItems"]
                and all(_matches_record(record, contract["items"]) for record in value))
    return _matches_record(value, contract)


def catalog(path, origin, operation, *, expected=None):
    binding(origin, operation, expected)
    raw = _catalog_bytes(path)
    digest = sha256(raw).hexdigest()
    if expected is not None and digest != expected:
        raise ValueError("catalog changed; preview and review it again")
    try:
        data = _read_json(raw)
        _no_references(data)
    except (ValueError, RecursionError):
        raise ValueError("invalid or unsupported local OpenAPI JSON catalog") from None
    if (not isinstance(data, dict) or not isinstance(data.get("openapi"), str)
            or not re.fullmatch(r"3\.1\.[0-9]{1,2}", data["openapi"])
            or not isinstance(data.get("info"), dict)):
        raise ValueError("expected an OpenAPI 3.1 JSON catalog")
    if data.get("servers") != [{"url": origin}] or data.get("security", []) != []:
        raise ValueError("catalog must name only the exact loopback origin, without security requirements")
    paths = data.get("paths")
    if not isinstance(paths, dict) or not 1 <= len(paths) <= 64:
        raise ValueError("invalid OpenAPI paths")
    choices = [(route, entry, method, value) for route, entry in paths.items() if isinstance(entry, dict)
               for method, value in entry.items() if method in METHODS and isinstance(value, dict)
               and value.get("operationId") == operation]
    if len(choices) != 1:
        raise ValueError("operationId is missing or ambiguous")
    route, entry, method, value = choices[0]
    if (method != "get" or not _route(route) or entry.keys() & {"servers", "parameters"}
            or value.keys() & {"servers", "requestBody"} or value.get("security", []) != []):
        raise ValueError("selected operation must be a fixed, anonymous GET without overrides")
    params = value.get("parameters", [])
    if not isinstance(params, list) or len(params) > 8:
        raise ValueError("too many or invalid query parameters")
    params = [_schema(parameter) for parameter in params]
    if len({item["name"] for item in params}) != len(params):
        raise ValueError("duplicate query parameter name")
    responses = value.get("responses")
    ok = responses.get("200") if isinstance(responses, dict) else None
    content = ok.get("content") if isinstance(ok, dict) else None
    if not isinstance(content, dict) or not isinstance(content.get("application/json"), dict):
        raise ValueError("selected operation must declare a 200 application/json response")
    media = content["application/json"]
    contract = _response_contract(media["schema"]) if "schema" in media else None
    return {"origin": origin, "operation": operation, "route": route, "method": "GET",
            "catalog_sha256": digest, "parameters": params, "response_contract": contract, "contacted": False}


def arguments(raw, reviewed):
    if len(raw) > 2048:
        raise ValueError("query JSON exceeds its limit")
    try:
        values = _read_json(raw)
    except (ValueError, RecursionError):
        raise ValueError("query must be a JSON object") from None
    params = {p["name"]: p for p in reviewed["parameters"]}
    if not isinstance(values, dict) or not values.keys() <= params.keys():
        raise ValueError("unexpected query parameter")
    query = {}
    for name, spec in params.items():
        if name not in values:
            if spec["required"]:
                raise ValueError("missing required query parameter")
            continue
        value = values[name]
        kind = spec["type"]
        if kind == "string" and isinstance(value, str) and SCALAR.fullmatch(value) and spec["min"] <= len(value) <= spec["max"]:
            query[name] = value
        elif kind == "integer" and type(value) is int and spec["min"] <= value <= spec["max"]:
            query[name] = str(value)
        elif kind == "boolean" and type(value) is bool:
            query[name] = "true" if value else "false"
        else:
            raise ValueError("invalid query parameter type, characters or bounds")
    return query


async def _bounded_json_response(response):
    """Decode one bounded, uncompressed JSON reply from an already pinned local request."""
    if (response.status_code != 200
            or response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
            or response.headers.get("content-encoding", "identity").lower() != "identity"):
        raise OpenAPIUnavailable("local operation did not return an uncompressed 200 JSON response")
    buffer = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=8192):
        buffer.extend(chunk)
        if len(buffer) > RESPONSE_BYTES:
            raise OpenAPIUnavailable("local response exceeds its byte limit")
    data = _read_json(buffer)
    if not isinstance(data, (dict, list)):
        raise ValueError("not a JSON object or array")
    # A bounded walk also rejects deeply nested inputs and finite overflow before CLI serialization.
    def check(value, depth=0):
        if depth > 24:
            raise ValueError("nested response")
        if isinstance(value, (dict, list)):
            for child in (value.values() if isinstance(value, dict) else value):
                check(child, depth + 1)
    check(data)
    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return data


async def _loopback_json(origin, route, query, *, _transport=None):
    """Fixed GET transport shared by explicit operator-reviewed local adapters."""
    binding(origin, "localJson", None, route)
    import httpx
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4.0,
                                                         transport=_transport) as client:
            async with client.stream("GET", origin + route, params=query,
                                     headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as response:
                return await _bounded_json_response(response)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError, UnicodeError):
        raise OpenAPIUnavailable("local operation failed or returned malformed JSON") from None


async def fetch(reviewed, query, *, _transport=None):
    binding(reviewed["origin"], reviewed["operation"], reviewed["catalog_sha256"], reviewed["route"])
    data = await _loopback_json(reviewed["origin"], reviewed["route"], query, _transport=_transport)
    contract = reviewed.get("response_contract")
    if contract is not None and not _matches_response(data, contract):
        raise OpenAPIUnavailable("local response does not match the reviewed response contract")
    return {"contacted": True, "operation": reviewed["operation"], "catalog_sha256": reviewed["catalog_sha256"],
            "response_validated": contract is not None, "untrusted": True, "data": data}
