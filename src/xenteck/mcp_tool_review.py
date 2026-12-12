"""Read-only contract review for one exact tool on an operator-enrolled peer."""
from hashlib import sha256
import hmac
import json
import os
import re

from mcp.types import PaginatedRequestParams

from .governed_surface import check_connector, connector_operation
from .document_capture import _private, _read_at, _stable_root, _unchanged
from .local_paths import _path, _root
from .openapi_connector import _read_json

_NAME = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
_FIELD = re.compile(r"[a-zA-Z_][a-zA-Z0-9_-]{0,47}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_PAGES = 8
_PAGE_BYTES = 32_768
_PAGE_ROWS = 128
_CURSOR_BYTES = 512
_SCHEMA_TEXT = frozenset({"title", "description"})


def private_registry(path):
    path = _path(os.path.abspath(path))
    with _root(path.parent) as root:
        if not _private(os.fstat(root)):
            raise ValueError("tool review registry must be in a private directory")
        raw, stamp = _read_at(root, path.name, 16_384)
        with _root(path.parent) as fresh:
            _stable_root(root, fresh)
            _unchanged(fresh, path.name, stamp)
    return _read_json(raw)


def input_schema_pin(value):
    return type(value) is str and _DIGEST.fullmatch(value) is not None


def enrollment(value):
    if (type(value) is not dict or len(value) > 16
            or any(type(name) is not str or not _NAME.fullmatch(name) or
                   (pin is not None and not input_schema_pin(pin)) for name, pin in value.items())):
        raise ValueError("invalid enrolled MCP tool name or input schema pin")
    return tuple(sorted(value.items()))


def _safe_schema_text(schema):
    return all(type(schema[key]) is str and len(schema[key].encode("utf-8")) <= 512
               for key in _SCHEMA_TEXT.intersection(schema))


def input_contract(name, schema):
    if (type(schema) is not dict or schema.get("type") != "object"
            or set(schema) - ({"type", "properties", "required", "additionalProperties"} | _SCHEMA_TEXT)
            or not _safe_schema_text(schema)):
        raise ValueError("unsupported peer tool input schema")
    properties = schema.get("properties")
    required = schema.get("required", [])
    additional = schema.get("additionalProperties", True)
    if (type(properties) is not dict or len(properties) > 16 or type(additional) is not bool
            or type(required) is not list or len(required) > len(properties)
            or any(type(key) is not str or key not in properties for key in required)
            or len(set(required)) != len(required)):
        raise ValueError("unsupported peer tool input fields")
    fields = []
    for key, prop in sorted(properties.items()):
        if (type(key) is not str or not _FIELD.fullmatch(key) or type(prop) is not dict or prop.get("type") != "string"
                or set(prop) - ({"type", "minLength", "maxLength"} | _SCHEMA_TEXT)
                or not _safe_schema_text(prop)):
            raise ValueError("unsupported peer tool input field")
        limits = {k: prop[k] for k in ("minLength", "maxLength") if k in prop}
        if (any(type(v) is not int or not 0 <= v <= 4096 for v in limits.values())
                or limits.get("minLength", 0) > limits.get("maxLength", 4096)):
            raise ValueError("invalid peer tool input length declaration")
        fields.append({"name": key, "type": "string", "required": key in required, **limits})
    encoded = json.dumps({"version": 1, "tool": name, "inputSchema": schema}, sort_keys=True,
                         ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return {"fields": fields, "additional_properties": additional}, sha256(encoded).hexdigest()


@connector_operation
async def select_listed_tool(session, name):
    """Return one exact advertisement only after a complete bounded listing."""
    check_connector()
    await session.initialize()
    found, cursor, seen = None, None, set()
    for _ in range(_PAGES):
        check_connector()
        page = (await session.list_tools() if cursor is None else
                await session.list_tools(params=PaginatedRequestParams(cursor=cursor)))
        if len(page.tools) > _PAGE_ROWS or len(page.model_dump_json().encode("utf-8")) > _PAGE_BYTES:
            raise ValueError("peer tool listing exceeds limit")
        for row in page.tools:
            if row.name != name:
                continue
            if found is not None:
                raise ValueError("enrolled tool name appears more than once")
            found = row
        cursor = page.nextCursor
        if cursor is None:
            break
        if (type(cursor) is not str or not cursor or len(cursor.encode("utf-8")) > _CURSOR_BYTES
                or any(ord(c) < 32 or ord(c) == 127 for c in cursor) or cursor in seen):
            raise ValueError("invalid peer tool pagination cursor")
        seen.add(cursor)
    else:
        raise ValueError("peer tool listing did not terminate within the page limit")
    if found is None:
        raise ValueError("enrolled tool not found")
    return found


async def inspect_tool(session, name, pin, *, verify):
    """Initialize and list only. Never select a handler or issue a tools/call."""
    found = await select_listed_tool(session, name)
    contract, digest = input_contract(name, found.inputSchema)
    matched = pin is not None and hmac.compare_digest(pin, digest)
    if verify and not matched:
        raise ValueError("enrolled input schema pin changed")
    return {"version": 1, "tool": name, "input_schema": contract, "input_schema_sha256": digest,
            "pin_status": "match" if matched else "changed" if pin is not None else "not_pinned",
            "untrusted": True, "execution_authorized": False}
