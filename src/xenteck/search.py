"""Operator-only source search with a replaceable provider and cited results."""
import argparse
import asyncio
from dataclasses import dataclass, asdict
from html.parser import HTMLParser
import ipaddress
import json
import re
from typing import Protocol
from urllib.parse import urlsplit


class SearchUnavailable(RuntimeError):
    """Search did not complete; no fallback to another endpoint."""


@dataclass(frozen=True)
class Result:
    url: str
    title: str
    snippet: str = ""


class SearchProvider(Protocol):
    name: str

    async def lookup(self, query: str) -> list[Result]: ...


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, text):
        self.parts.append(text)


def _plain(value, cap):
    if not isinstance(value, str):
        return ""
    parser = _Text()
    try:
        parser.feed(value[:4000])
        parser.close()
    except (ValueError, AssertionError):
        return ""
    return " ".join("".join(c if c.isprintable() else " " for c in "".join(parser.parts)).split())[:cap]


def _source_url(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 650
            or any(not c.isascii() or not c.isprintable() or c.isspace() for c in value)
            or "\\" in value or any(c in value for c in '<>{}"')):
        return None
    try:
        url = urlsplit(value)
        if (url.scheme not in {"http", "https"} or not url.hostname or "@" in url.netloc
                or url.port not in {None, 80, 443}):
            return None
        host = url.hostname.rstrip(".")
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host):
                return None
            if host.endswith((".localhost", ".local", ".internal", ".test", ".invalid", ".onion", ".home", ".lan")):
                return None
        return value
    except ValueError:
        return None


def _query(value, limit):
    if (not isinstance(value, str) or any(not c.isprintable() for c in value)
            or not 1 <= len(value.strip()) <= 256 or len(value.encode("utf-8")) > 1024):
        raise ValueError("query must have 1–256 printable characters")
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("choose 1–8 search results")
    return value.strip()


async def search(provider: SearchProvider, query: str, *, limit: int = 5):
    query = _query(query, limit)
    hits = []
    seen = set()
    for result in (await provider.lookup(query))[:64]:
        url = _source_url(result.url)
        title = _plain(result.title, 140)
        if url is None or not title or url in seen:
            continue
        seen.add(url)
        citation = f"S{len(hits) + 1}"
        hits.append({"source": citation, **asdict(Result(url, title, _plain(result.snippet, 260)))})
        if len(hits) >= limit:
            break
    return {"provider": provider.name, "untrusted": True, "results": hits}


class FixtureSearch:
    name = "fixture"
    _records = (
        ("git patch workspace", Result("https://git-scm.com/docs/git-diff", "Git diff manual", "Fixture result for diff and review.")),
        ("playwright browser chromium", Result("https://playwright.dev/docs/browsers", "Playwright browsers", "Fixture result for running a local browser.")),
        ("python unittest tests", Result("https://docs.python.org/3/library/unittest.html", "Python unittest", "Fixture result for regression testing.")),
    )

    async def lookup(self, query):
        terms = set(re.findall(r"[a-z0-9]+", query.casefold()))
        return [record for names, record in self._records if terms.intersection(names.split())]


class SearxngSearch:
    name = "searxng"
    _max_body = 262_144

    def __init__(self, base, *, timeout=4.0, _transport=None):
        # A configured literal loopback origin only; no arbitrary targets, query
        # fields, credentials, proxy inheritance, redirects, or follow-up URLs.
        match = re.fullmatch(r"http://(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/?", base)
        if not match or int(match[2]) > 65535:
            raise ValueError("use a literal loopback search origin with a port (for example http://127.0.0.1:8080)")
        if not 0.05 <= timeout <= 10:
            raise ValueError("invalid search timeout")
        self.endpoint = base.rstrip("/") + "/search"
        self.timeout = timeout
        self._transport = _transport

    async def up(self):
        """True when the service answers at its own health address. Nothing is searched for, so nothing leaves
        this machine."""
        try:
            import httpx
        except ImportError:
            raise SearchUnavailable("install the optional search extra") from None
        try:
            async with asyncio.timeout(self.timeout):
                async with httpx.AsyncClient(timeout=self.timeout, trust_env=False, follow_redirects=False,
                                             transport=self._transport) as client:
                    return (await client.get(self.endpoint.removesuffix("/search") + "/healthz")).status_code == 200
        except (TimeoutError, httpx.HTTPError):
            return False

    async def lookup(self, query):
        try:
            import httpx
        except ImportError:
            raise SearchUnavailable("install the optional search extra") from None
        body = bytearray()
        try:
            async with asyncio.timeout(self.timeout):
                async with httpx.AsyncClient(timeout=self.timeout, trust_env=False, follow_redirects=False,
                                             transport=self._transport) as client:
                    async with client.stream("GET", self.endpoint, params={"q": query, "format": "json"},
                                             headers={"Accept": "application/json",
                                                      "Accept-Encoding": "identity"}) as response:
                        if response.status_code != 200:
                            raise SearchUnavailable(f"local search returned HTTP {response.status_code}; check JSON support")
                        if response.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                            raise SearchUnavailable("local search did not return JSON")
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise SearchUnavailable("local search returned unsupported content encoding")
                        async for part in response.aiter_raw(chunk_size=8192):
                            body.extend(part)
                            if len(body) > self._max_body:
                                raise SearchUnavailable("local search response exceeded its byte limit")
        except (TimeoutError, httpx.TimeoutException):
            raise SearchUnavailable("local search timed out") from None
        except httpx.HTTPError:
            raise SearchUnavailable("could not reach the configured local search service") from None

        try:
            values = json.loads(body)["results"]
            if not isinstance(values, list):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError):
            raise SearchUnavailable("local search returned a malformed result") from None
        return [Result(r.get("url"), r.get("title"), r.get("content", "")) for r in values[:64]
                if isinstance(r, dict)]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    provider = parser.add_mutually_exclusive_group(required=True)
    provider.add_argument("--fixture", action="store_true", help="Search static examples without a network")
    provider.add_argument("--searxng", metavar="LOOPBACK_ORIGIN", help="Use your configured local SearXNG instance")
    parser.add_argument("--limit", default=5, type=int)
    parser.add_argument("query")
    args = parser.parse_args(argv)
    try:
        adapter = FixtureSearch() if args.fixture else SearxngSearch(args.searxng)
        output = asyncio.run(search(adapter, args.query, limit=args.limit))
    except (SearchUnavailable, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(output, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
