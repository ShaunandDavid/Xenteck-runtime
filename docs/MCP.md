# Scoped MCP transports

The runtime includes an operator-configured stdio client and server, and a separate read-only Streamable HTTP endpoint for loopback integrations. HTTP mode requires its own operator token and uses the official SDK for initialize/list/call. Write tools are not registered. Calls validate the bounded string schema and use timeouts. Reopening a local HTTP call negotiates a fresh session; it does not blindly replay mutations.

Set a strong random `XENTECK_MCP_TOKEN` in the launch environment and use:

```bash
uv run --locked --extra mcp --extra api python -m xenteck.mcp_http --workspace /path/to/dedicated/read-only-fixture
```

It binds to `127.0.0.1:8877` and accepts only a bearer-authenticated connection. The included HTTP client accepts only an explicit literal loopback URL ending in `/mcp`, does not follow redirects or use environment proxies, and only calls `read_text`. Do not expose or proxy this endpoint publicly. The bearer token is intentionally not forwarded into any tool, workspace file, browser or default logs.

This verifies local connectivity and scope, not remote OAuth, arbitrary manifests, resource/prompt handling, marketplace connectors or a model-owned external tool registry.
