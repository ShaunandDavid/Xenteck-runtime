# Scoped MCP transports

The runtime includes an operator-configured stdio client and server, and a separate read-only Streamable HTTP endpoint for loopback integrations. HTTP mode requires its own operator token and uses the official SDK for initialize/list/call. Write tools are not registered. Calls validate the bounded string schema and use timeouts. Reopening a local HTTP call negotiates a fresh session; it does not blindly replay mutations.

Set a strong random `XENTECK_MCP_TOKEN` in the launch environment and use:

```bash
uv run --locked --extra mcp --extra api python -m xenteck.mcp_http --workspace /path/to/dedicated/read-only-fixture
```

It binds to `127.0.0.1:8877` and accepts only a bearer-authenticated connection. The included HTTP client accepts only an explicit literal loopback URL ending in `/mcp`, does not follow redirects or use environment proxies, and only calls `read_text`. Do not expose or proxy this endpoint publicly. The bearer token is intentionally not forwarded into any tool, workspace file, browser or default logs.

This verifies local connectivity and scope, not remote OAuth, arbitrary manifests, marketplace connectors or a model-owned external tool registry.

## Enrolled resources and reusable text templates

The local server can publish a curated workspace catalog in addition to its original read tool. For a catalog-only server, select `--references-only`; that removes arbitrary-path `read_text` while preserving the enrolled resources and templates. Use trusted config files outside the agent workspace. A catalog example:

```json
{
  "resources": {"manual": "manual.md"},
  "prompts": {"compare": {"path": "comparison.md", "parameters": ["part"]}}
}
```

For example, `comparison.md` can contain `Compare the ${part} fixture with the approved drawing.` The renderer does plain string substitution only. It does not evaluate expressions, read other files, run tools, or treat the result as a system instruction. The same `--catalog /path/to/catalog.json --references-only` launch options work with stdio and the authenticated loopback HTTP server.

A separate local, operator-written peer registry can enroll exactly the resource and template names a consumer may request. Example `peers.json`:

```json
{
  "shop": {
    "executable": "/absolute/path/to/venv/bin/python",
    "argv": ["-m", "xenteck.mcp_local", "--workspace", "/path/to/references",
             "--catalog", "/path/to/private/catalog.json", "--references-only"],
    "resources": ["manual"],
    "prompts": ["compare"]
  }
}
```

```bash
uv run --locked --extra mcp python -m xenteck.mcp_reference --registry /path/to/private/peers.json --peer shop discover
uv run --locked --extra mcp python -m xenteck.mcp_reference --registry /path/to/private/peers.json --peer shop read manual
uv run --locked --extra mcp python -m xenteck.mcp_reference --registry /path/to/private/peers.json --peer shop prompt compare '{"part":"housing"}'
```

A consumer can only request enrolled names, even if a server advertises more. References are bounded UTF-8 and return provenance plus an `untrusted` marker; the client never interprets them as execution or approval. Programmatic `HttpReadPeer.reference()` performs the same bounded requests over explicitly configured authenticated loopback HTTP. This is a trusted local registry, not a marketplace, executable discovery service, OAuth provider or integration with an existing private brain.

### Enrolled reference discovery on paginated peers

The operator discovery client checks up to eight pages each for enrolled
resources and prompts over its existing configured stdio or authenticated
loopback transport. It may stop early once it finds all enrolled names in a
namespace. An enrolled name is absent only after the corresponding listing
ends; a malformed or repeated cursor, page limit, or request failure prevents
partial results. Peer-supplied cursors remain internal. Unenrolled names,
general tool discovery and access grants are not part of this operation.


### Review an enrolled stdio tool without invoking it

In an operator-owned registry with mode `0600` inside a private directory,
add a `"tools": {"read_text": null}` field to an existing trusted peer entry.
For the disposable local workspace server, omit `--references-only` so it
advertises `read_text`. This command launches only the explicitly configured
local peer; never use a program obtained from a model, project or peer listing.

```bash
uv run --offline --locked --no-sync python -m xenteck.mcp_reference \
  --registry /path/to/private/peers.json --peer shop tool-preview read_text
```

Preview shows that tool's bounded string input fields and a SHA-256 pin.
Copy the pin into the same tool's value and use `tool-verify read_text` to
check the exact advertised schema before using a separate approved workflow.
Preview reports `not_pinned`, `match`, or `changed`. Verify refuses an
unpinned, missing, duplicated or changed tool, and refuses an incomplete
listing. It walks at most eight pages to detect duplicated names even after
the first match. Registry edits and approvals are never automatic.

The pin is SHA-256 of compact sorted-key ASCII JSON with `version: 1`, the
exact `tool` name and the advertised `inputSchema`. It covers schema titles
and descriptions without printing them. The result does not describe the
peer's implementation or output schema and cannot grant execution authority.
Only initialize and tool listing are performed: no tool, resource or prompt
is invoked. The SDK may parse a response before the review checks its page
limits, so this is not a sandbox for running untrusted local peers.


### Use a separately approved read with a reviewed input schema

The existing operator-side SDK clients `LocalPeer` and `HttpReadPeer` accept
`expected_input_schema_sha256=PIN` for `read_text`. Supply a digest from a
separate review of the same peer's advertised input schema. For example, with
an already configured and approved stdio `peer`:

```python
result = await peer.call(
    "read_text", {"path": "manual.md"}, expected_input_schema_sha256=pin
)
```

The allowlist still applies. The client snapshots the supplied path, finishes
bounded same-session discovery, requires exactly one matching name, and checks
the pin and supported input bounds before issuing one request. Drift,
duplicates, incomplete listings and invalid arguments issue no tool call.
The server still enforces workspace confinement. An omitted pin retains the
existing read path with bounded exact-name discovery; no pin is inferred or
saved. A matching pin does not certify a peer's implementation or authorize
any new scope or tool, and the review CLI never invokes a tool.

### Reopen a synthetic shared-brain handoff

`brain-fixture` lets an operator exercise a two-client handoff through
an actual [MCP resource read](https://modelcontextprotocol.io/specification/2025-11-25/server/resources).
The bundled stdio peer is fixed to one synthetic project and room,
with two known revisions; it advertises no tools or prompts and does
not read workspace files or a live shared brain.

```sh
uv run --locked --extra mcp xenteck brain-fixture preview \
  --project fixture-lantern --room fixture-handoff --revision 1

# Use the exact request_sha256 from preview.
uv run --locked --extra mcp xenteck brain-fixture read \
  --project fixture-lantern --room fixture-handoff --revision 1 --expect "$reviewed_sha"
```

The offline preview binds the one resource, transport, requested
revision and expected snapshot digest. An explicit read starts the
bundled local peer in a separate process and checks the returned URI
and closed snapshot again. It shows only synthetic aggregate counts,
the reported revision and provenance digests. Revision 2 represents a
second separately reviewed state; a revision 1 pin cannot read it.

This is deterministic fixture evidence, not live progress or a signed
decision. There is no configurable peer command or endpoint, external
credential, subscription, write, tool call or approval route.
