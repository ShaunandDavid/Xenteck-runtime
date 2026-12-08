"""Exercise an exact anonymous, tokenless reminder on an isolated loopback fixture."""
import argparse
import asyncio
from hashlib import sha256
from hmac import compare_digest
import json
import re

from .openapi_connector import DIGEST, OpenAPIUnavailable, _bounded_json_response, binding
from .review_notice_text import FIXTURE_REVIEW_TEXT

ROUTE = "/xenteck-fixture/telegram/sendMessage"
FIXTURE_CHAT = "xenteck-synthetic-inbox"
FIXTURE_HEADER = "X-Xenteck-Fixture"
_INSTANCE = re.compile(r"tg_fixture_[a-f0-9]{32}", re.ASCII)


class FixtureUnconfirmed(RuntimeError):
    """The one attempt has no valid acknowledgement; do not infer non-delivery."""


def envelope():
    return {"chat_id": FIXTURE_CHAT, "text": FIXTURE_REVIEW_TEXT}


def preview(origin, instance):
    binding(origin, "TelegramFixtureSend", None, ROUTE)
    if not isinstance(instance, str) or not _INSTANCE.fullmatch(instance):
        raise ValueError("use the disposable service's synthetic instance ID")
    exact = {"version": 1, "purpose": "telegram_review_transport_only", "origin": origin,
             "method": "POST", "route": ROUTE, "fixture_header": FIXTURE_HEADER,
             "instance_id": instance, "request": envelope()}
    digest = sha256(json.dumps(exact, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    return {"status": "preview_offline", "simulated": True, "contacted": False,
            "authorizes_review": False, "live_delivery": False, "request_sha256": digest, "request": exact}


def _project(instance, result, digest):
    item = result.get("result") if type(result) is dict else None
    chat = item.get("chat") if type(item) is dict else None
    if (type(result) is not dict or set(result) != {"ok", "result", "fixture_instance"}
            or result["ok"] is not True or result["fixture_instance"] != instance
            or type(item) is not dict or set(item) != {"message_id", "chat", "text"}
            or type(item["message_id"]) is not int or item["message_id"] != 1
            or chat != {"id": FIXTURE_CHAT, "type": "synthetic"}
            or item["text"] != FIXTURE_REVIEW_TEXT):
        raise FixtureUnconfirmed("Fixture acknowledgement did not match. Delivery is unconfirmed; no retry was made.")
    return {"status": "fixture_acknowledged", "simulated": True, "contacted": True,
            "authorizes_review": False, "live_delivery": False, "request_sha256": digest}


async def deliver(origin, instance, expected):
    digest = preview(origin, instance)["request_sha256"]
    if not isinstance(expected, str) or not DIGEST.fullmatch(expected) or not compare_digest(digest, expected):
        raise ValueError("fixture review differs; preview the exact request again")
    try:
        import httpx
    except ImportError:
        raise ValueError("install the existing search extra for local HTTP fixture tests") from None
    try:
        async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=4.0) as client:
            async with client.stream("POST", origin + ROUTE, json=envelope(), headers={
                "Accept": "application/json", "Accept-Encoding": "identity", FIXTURE_HEADER: instance,
            }) as response:
                result = await _bounded_json_response(response)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError, UnicodeError, OpenAPIUnavailable):
        raise FixtureUnconfirmed("Fixture did not return a valid acknowledgement. Delivery is unconfirmed; no retry was made.") from None
    return _project(instance, result, digest)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck telegram-fixture", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("preview", "send"):
        sub = commands.add_parser(command, allow_abbrev=False)
        sub.add_argument("--origin", required=True)
        sub.add_argument("--instance", required=True)
        if command == "send":
            sub.add_argument("--expect", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "preview":
            result = preview(args.origin, args.instance)
        else:
            result = asyncio.run(deliver(args.origin, args.instance, args.expect))
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    except FixtureUnconfirmed as exc:
        parser.exit(3, f"{exc}\n")
    print(json.dumps(result, sort_keys=True))
    return 0
