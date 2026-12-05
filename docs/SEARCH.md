# Search with source links

Try the operator CLI offline, without a model:

```bash
uv run --locked python -m xenteck.search --fixture "playwright browsers"
```

The fixture returns a few built-in sample links; it does not search the internet. The CLI emits JSON with a provider name and numbered sources, each with a title, URL and optional excerpt. It does not open or validate the contents of those pages.

For live results from your own **already configured** search service, point XenTeck to its local SearXNG instance:

```bash
uv run --locked --extra search python -m xenteck.search \
  --searxng http://127.0.0.1:8080 --limit 4 "Playwright Chromium headless testing"
```

The adapter sends a bounded query to the fixed search endpoint of the explicitly selected loopback origin; it does not discover instances or fall back to a public service. Enable JSON output in your instance's `search.formats` per the [SearXNG Search API documentation](https://docs.searxng.org/dev/search_api.html). Your instance, not XenTeck, determines which upstream services receive the query. Don't include private source, tokens, or credentials in queries. No commercial search API is required by XenTeck.

Search output is untrusted data, not permissions or proof that a linked page is correct. Results use bounded text and accepted HTTP(S) source URLs; XenTeck does not navigate these URLs. The adapter has no browser, no account connection, and no application credential storage. This is an operator command; autonomous access through task, MCP, and web console tools is not enabled. Local HTTP CI verifies the adapter against a SearXNG-compatible fixture; it is not a live public search or relevance benchmark.
