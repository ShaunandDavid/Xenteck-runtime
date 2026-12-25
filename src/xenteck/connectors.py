"""Operator CLI for named, opt-in search and read-only MCP/OpenAPI connectors."""
import argparse
import asyncio
from importlib.util import find_spec
import json
import logging
import os
from pathlib import Path
import re
import stat

from . import governed_surface
from .governance import GovernanceHeld
from . import openapi_connector as openapi
from . import railway_fixture, railway_logs, vercel_fixture
from .private_artifact import publish
from .search import FixtureSearch, SearchUnavailable, SearxngSearch, search

_NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")
_MCP_ENDPOINT = re.compile(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/mcp")
_TOKEN_ENV = re.compile(r"XENTECK_MCP_[A-Z][A-Z0-9_]{0,39}")
_LIMIT = 8192
_INVENTORY_ENTRIES = 256
_EXTRA = {"fixture-search": (), "searxng": ("httpx",), "mcp-reference": ("httpx", "mcp"), "openapi-read": ("httpx",),
          "vercel-fixture": ("httpx",), "railway-fixture": ("httpx",)}


_DEPLOYMENT_FIXTURES = {"vercel-fixture": (vercel_fixture, "GET"), "railway-fixture": (railway_fixture, "POST")}


class ConnectorUnavailable(RuntimeError):
    pass


def profile(body):
    if not isinstance(body, dict) or type(body.get("version")) is not int or body["version"] != 1:
        raise ValueError("invalid connector profile version")
    kind = body.get("kind")
    keys = {"version", "kind"}
    if isinstance(kind, str) and kind in _DEPLOYMENT_FIXTURES:
        _DEPLOYMENT_FIXTURES[kind][0].validate(body)
        return body
    if kind == "fixture-search" and set(body) == keys:
        return body
    if kind == "searxng" and set(body) == keys | {"origin"} and isinstance(body["origin"], str):
        SearxngSearch(body["origin"])
        return body
    if kind == "openapi-read" and set(body) == keys | {"origin", "operation", "catalog_sha256", "route"}:
        if body["catalog_sha256"] is None or body["route"] is None:
            raise ValueError("OpenAPI binding is missing")
        openapi.binding(body["origin"], body["operation"], body["catalog_sha256"], body["route"])
        return body
    if kind == "mcp-reference" and set(body) == keys | {"endpoint", "resources", "prompts", "credential_env"}:
        endpoint = body["endpoint"]
        match = _MCP_ENDPOINT.fullmatch(endpoint) if isinstance(endpoint, str) else None
        if not match or int(match[1]) > 65535:
            raise ValueError("use a literal loopback MCP endpoint, e.g. http://127.0.0.1:8877/mcp")
        credential = body["credential_env"]
        if not isinstance(credential, str) or not _TOKEN_ENV.fullmatch(credential):
            raise ValueError("choose a credential variable name beginning with XENTECK_MCP_")
        for field in ("resources", "prompts"):
            values = body[field]
            if (not isinstance(values, list) or len(values) > 16
                    or any(not isinstance(v, str) or not _NAME.fullmatch(v) for v in values)
                    or len(values) != len(set(values))):
                raise ValueError("configure unique lowercase MCP reference names")
        if not body["resources"] and not body["prompts"]:
            raise ValueError("enroll at least one MCP resource or prompt")
        return body
    raise ValueError("invalid connector configuration")


def _store(location, *, create=False):
    folder = Path(location).expanduser()
    if create:
        try:
            folder.mkdir(mode=0o700)
        except FileExistsError:
            pass
    info = folder.lstat()
    if not (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077):
        raise ValueError("choose a private connector directory owned by your operating-system account")
    return folder


def _path(root, name, *, create=False):
    if not _NAME.fullmatch(name):
        raise ValueError("choose a lowercase connector name (letters, digits, underscore or hyphen)")
    return _store(root, create=create) / f"{name}.json"


def _private_profile_file(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and not info.st_mode & 0o077 and info.st_size <= _LIMIT)


def _read_profile(fd, *, expected=None):
    with os.fdopen(fd, "rb") as file:
        before = os.fstat(file.fileno())
        if not _private_profile_file(before) or (expected is not None and not os.path.samestat(expected, before)):
            raise ValueError("invalid private connector file")
        data = file.read(_LIMIT + 1)
        # Reading may update atime, which does not affect the profile.
        after = os.fstat(file.fileno())
        if _revision(after) != _revision(before) or not _private_profile_file(after):
            raise ValueError("connector file changed while reading")
    if len(data) > _LIMIT:
        raise ValueError("connector file exceeds its byte limit")
    try:
        return profile(openapi._read_json(data))
    except (ValueError, RecursionError):
        raise ValueError("invalid stored connector profile") from None


def _revision(info):
    return info.st_mtime_ns, info.st_ctime_ns, info.st_size


def _read(root, name):
    path = _path(root, name)
    return _read_profile(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK))


def _inventory_row(directory, pinned_fds, name):
    try:
        # O_PATH inspects a single entry without opening a pipe, device, or link
        # for I/O. The kernel's descriptor path reopens only that pinned inode.
        entry = os.open(f"{name}.json", os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
        try:
            expected = os.fstat(entry)
            if not _private_profile_file(expected):
                raise ValueError("invalid private connector file")
            body = _read_profile(os.open(str(entry), os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY,
                                         dir_fd=pinned_fds), expected=expected)
        finally:
            os.close(entry)
    except (OSError, ValueError):
        return {"name": name, "state": "invalid"}
    return {"name": name, "kind": body["kind"], "state": "valid"}


def _inventory(location):
    result = {"profiles": [], "complete": True, "contacted": False, "store_exists": False}
    if not hasattr(os, "O_PATH"):
        raise ValueError("connector inventory requires Linux or WSL2")
    try:
        directory = os.open(Path(location).expanduser(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return result
    try:
        before = os.fstat(directory)
        if before.st_uid != os.getuid() or before.st_mode & 0o077:
            raise ValueError("choose a private connector directory owned by your operating-system account")
        result["store_exists"] = True
        names = []
        with os.scandir(directory) as scan:
            for count, entry in enumerate(scan):
                if count >= _INVENTORY_ENTRIES:
                    return {**result, "complete": False, "reason": "entry_limit",
                            "entry_limit": _INVENTORY_ENTRIES}
                if entry.name.endswith(".json") and _NAME.fullmatch(entry.name[:-5]):
                    names.append(entry.name[:-5])
        if names:
            try:
                pinned_fds = os.open("/proc/self/fd", os.O_RDONLY | os.O_DIRECTORY)
            except OSError:
                raise ValueError("connector inventory requires the local Linux descriptor filesystem") from None
            try:
                result["profiles"] = [_inventory_row(directory, pinned_fds, name) for name in sorted(names)]
            finally:
                os.close(pinned_fds)
        after = os.fstat(directory)
        if _revision(after) != _revision(before) or after.st_mode & 0o077 or after.st_uid != os.getuid():
            return {**result, "profiles": [], "complete": False, "reason": "store_changed"}
        return result
    finally:
        os.close(directory)


def _status(name, body):
    kind = body["kind"]
    result = {"name": name, "kind": kind, "state": "configured", "contacted": False}
    missing = [module for module in _EXTRA[kind] if find_spec(module) is None]
    if missing:
        result.update(state="missing_dependencies", missing=missing)
    if kind == "openapi-read":
        result.update(operation=body["operation"], catalog_sha256=body["catalog_sha256"],
                      route=body["route"], method="GET")
    if kind in _DEPLOYMENT_FIXTURES:
        fixture, method = _DEPLOYMENT_FIXTURES[kind]
        result.update(profile_sha256=fixture.fingerprint(body), simulated=True,
                      operation="deployment_observe", method=method)
    if kind == "mcp-reference":
        result["allowed"] = {key: sorted(body[key]) for key in ("resources", "prompts")}
        result["credential_env"] = body["credential_env"]
        if not os.environ.get(result["credential_env"]) and not missing:
            result["state"] = "credential_required"
        elif not missing:
            from .mcp_http import _validate_token
            try:
                _validate_token(os.environ[result["credential_env"]])
            except ValueError:
                result["state"] = "invalid_credential"
    return result


async def _mcp(body, args):
    from .mcp_http import HttpReadPeer
    from .mcp_reference import ReferencePolicy, validate_request

    policy = ReferencePolicy(frozenset(body["resources"]), frozenset(body["prompts"]))
    operation = "discover" if args.action == "check" else args.action
    name = getattr(args, "reference", None)
    arguments = json.loads(args.arguments) if operation == "prompt" else None
    try:
        validate_request(policy, operation, name, arguments)
    except PermissionError:
        raise ValueError("MCP reference is not enrolled for this profile") from None
    peer = HttpReadPeer(body["endpoint"], os.environ[body["credential_env"]])
    # SDK diagnostics can contain peer-controlled response data. Keep the CLI
    # failure actionable without dumping upstream payloads or tracebacks.
    level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        result = await peer.reference(policy, operation, name, arguments)
    except Exception:
        raise ConnectorUnavailable("MCP request failed; check the local service and its separate credential") from None
    finally:
        logging.disable(level)
    if operation == "discover":
        missing = {key: sorted(set(body[key]) - set(result[key])) for key in ("resources", "prompts")}
        return {"state": "incomplete" if any(missing.values()) else "ready",
                "contacted": True, "available": result, "missing": missing}
    return result


async def _operate(body, args):
    kind = body["kind"]
    if args.action in {"railway-log-preview", "railway-logs"}:
        if kind != "railway-fixture":
            raise ValueError("choose a named simulated Railway connector")
        if args.action == "railway-log-preview":
            return railway_logs.preview(body, args.after, args.limit)
        return await railway_logs.observe(body, args.after, args.limit, args.expect)
    if kind in _DEPLOYMENT_FIXTURES:
        if args.action != "deployment-observe":
            raise ValueError("use deployment-observe with the exact reviewed fixture profile digest")
        return await _DEPLOYMENT_FIXTURES[kind][0].observe(body, args.expect)
    if args.action == "deployment-observe":
        raise ValueError("choose a named deployment fixture connector profile")
    if kind == "openapi-read":
        if args.action != "openapi-get":
            raise ValueError("use openapi-get with the reviewed catalog and explicit query")
        reviewed = openapi.catalog(args.catalog, body["origin"], body["operation"], expected=body["catalog_sha256"])
        if reviewed["route"] != body["route"]:
            raise ValueError("catalog route does not match enrolled operation")
        return await openapi.fetch(reviewed, openapi.arguments(args.arguments, reviewed))
    if args.action == "openapi-get":
        raise ValueError("choose an openapi-read connector profile")
    if kind == "mcp-reference":
        if args.action == "search" or (args.action == "check" and args.query is not None):
            raise ValueError("MCP profiles accept check, read or prompt, not a search query")
        return await _mcp(body, args)
    if args.action not in {"search", "check"}:
        raise ValueError("search profiles do not provide MCP references")
    query = args.query
    if args.action == "check" and query is None:
        if kind == "searxng":
            raise ValueError("pass --query explicitly to send a test query to your search service")
        query = "python"
    adapter = FixtureSearch() if kind == "fixture-search" else SearxngSearch(body["origin"])
    result = await search(adapter, query, limit=getattr(args, "limit", 1))
    if args.action == "check":
        return {"state": "ready", "contacted": kind != "fixture-search", "hits": len(result["results"])}
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck connectors", description=__doc__)
    governed_surface.add_options(cli)
    cli.add_argument("--store", default="~/.xenteck-connectors", help="Private operator directory outside task workspaces")
    sub = cli.add_subparsers(dest="action", required=True)
    enroll = sub.add_parser("enroll", help="Save a new named profile, without contacting a service")
    enroll.add_argument("name")
    variants = enroll.add_subparsers(dest="kind", required=True)
    variants.add_parser("fixture-search")
    variants.add_parser("searxng").add_argument("origin")
    mcp = variants.add_parser("mcp-reference")
    mcp.add_argument("endpoint")
    mcp.add_argument("--credential-env", default="XENTECK_MCP_TOKEN", help="Variable name only, never the token value")
    mcp.add_argument("--resource", action="append", default=[])
    mcp.add_argument("--prompt", action="append", default=[])
    local = variants.add_parser("openapi-read")
    local.add_argument("origin")
    local.add_argument("operation")
    local.add_argument("catalog")
    local.add_argument("--expect", required=True, help="Reviewed catalog SHA-256")
    vercel = variants.add_parser("vercel-fixture", help="Enroll one simulated Vercel deployment")
    vercel.add_argument("origin")
    vercel.add_argument("--team", required=True)
    vercel.add_argument("--project", required=True)
    vercel.add_argument("--deployment", required=True)
    railway = variants.add_parser("railway-fixture", help="Enroll one simulated Railway deployment")
    railway.add_argument("origin")
    for field in ("project", "service", "environment", "deployment"):
        railway.add_argument("--" + field, required=True)
    deployment_observe = sub.add_parser("deployment-observe", help="Observe one exactly reviewed local deployment fixture")
    deployment_observe.add_argument("name")
    deployment_observe.add_argument("--expect", required=True, help="Exact profile SHA-256 from offline status")
    for action, help_text in (
        ("railway-log-preview", "Preview one synthetic Railway log page without HTTP"),
        ("railway-logs", "Inspect one exactly reviewed synthetic Railway log page"),
    ):
        page = sub.add_parser(action, help=help_text)
        page.add_argument("name")
        page.add_argument("--after", type=int, required=True)
        page.add_argument("--limit", type=int, required=True)
        if action == "railway-logs":
            page.add_argument("--expect", required=True, help="Exact request SHA-256 from offline preview")
    preview = sub.add_parser("openapi-preview", help="Validate catalog and show one operation without HTTP")
    preview.add_argument("origin")
    preview.add_argument("operation")
    preview.add_argument("catalog")
    get = sub.add_parser("openapi-get", help="Call one locally enrolled GET with explicit query JSON")
    get.add_argument("name")
    get.add_argument("catalog")
    get.add_argument("arguments", nargs="?", default="{}")
    export = sub.add_parser("export-profile", help="Write one private, credential-free transfer bundle offline")
    export.add_argument("name")
    export.add_argument("bundle", help="Absolute new .xtconnector.json path")
    review = sub.add_parser("review-profile", help="Review one transfer bundle and its digest offline")
    review.add_argument("bundle")
    restore = sub.add_parser("import-profile", help="Install one exactly reviewed profile under a new local name")
    restore.add_argument("name")
    restore.add_argument("bundle")
    restore.add_argument("--expect", required=True, help="Exact reviewed bundle SHA-256")
    sub.add_parser("list", help="List and validate saved profiles offline")
    sub.add_parser("status", help="Validate a saved profile without making a request").add_argument("name")
    probe = sub.add_parser("check", help="Explicitly verify a profile against its provider")
    probe.add_argument("name")
    probe.add_argument("--query")
    lookup = sub.add_parser("search")
    lookup.add_argument("name")
    lookup.add_argument("query")
    lookup.add_argument("--limit", type=int, default=5)
    read = sub.add_parser("read")
    read.add_argument("name")
    read.add_argument("reference")
    prompt = sub.add_parser("prompt")
    prompt.add_argument("name")
    prompt.add_argument("reference")
    prompt.add_argument("arguments")
    args = cli.parse_args(argv)
    try:
        if args.action in {"export-profile", "review-profile", "import-profile"}:
            from .connector_transfer import export_profile, import_profile, review_profile
            if args.action == "export-profile":
                output = export_profile(args.store, args.name, args.bundle)
            elif args.action == "review-profile":
                output = review_profile(args.bundle)
            else:
                output = import_profile(args.store, args.name, args.bundle, args.expect)
        elif args.action == "list":
            output = _inventory(args.store)
        elif args.action == "openapi-preview":
            output = openapi.catalog(args.catalog, args.origin, args.operation)
        elif args.action == "enroll":
            body = {"version": 1, "kind": args.kind}
            if args.kind == "searxng":
                body["origin"] = args.origin
            elif args.kind == "openapi-read":
                checked = openapi.catalog(args.catalog, args.origin, args.operation, expected=args.expect)
                body.update({key: checked[key] for key in ("origin", "operation", "catalog_sha256", "route")})
            elif args.kind == "vercel-fixture":
                body.update(origin=args.origin, team=args.team, project=args.project, deployment=args.deployment)
            elif args.kind == "railway-fixture":
                body.update(origin=args.origin, project=args.project, service=args.service,
                            environment=args.environment, deployment=args.deployment)
            elif args.kind == "mcp-reference":
                body.update(endpoint=args.endpoint, resources=args.resource, prompts=args.prompt,
                            credential_env=args.credential_env)
            profile(body)
            path = _path(args.store, args.name, create=True)
            try:
                publish(path, json.dumps(body, sort_keys=True).encode() + b"\n")
            except FileExistsError:
                raise ValueError("connector already exists; use a new name") from None
            output = _status(args.name, body)
        else:
            body = _read(args.store, args.name)
            output = _status(args.name, body)
            if args.action != "status":
                if output["state"] != "configured":
                    print(json.dumps(output))
                    return 2
                gate = (None if args.action == "railway-log-preview"
                        else governed_surface.selected_gate(args.governance_config))

                async def operate(fence):
                    if fence is not None:
                        fence.check()
                    return await _operate(body, args)

                output = {"name": args.name, **asyncio.run(governed_surface.run(gate, "connector", operate))}
    except (ValueError, SearchUnavailable, ConnectorUnavailable, openapi.OpenAPIUnavailable, GovernanceHeld) as exc:
        cli.exit(2, f"{exc}\n")
    except RecursionError:
        cli.exit(2, "Invalid nested input.\n")
    except OSError:
        cli.exit(2, "Connector profile or catalog not found, or private storage is not accessible.\n")
    print(json.dumps(output, ensure_ascii=True))
    if args.action == "list":
        return 0 if output["complete"] else 2
    return 2 if output.get("state") == "incomplete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
