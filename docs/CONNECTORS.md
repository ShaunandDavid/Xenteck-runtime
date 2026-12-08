# Set up a connector

Run this from the checkout using `uv`. The connector CLI is operator-only and does not need the task database. Enroll once, then use the profile name from any project. Enrollment and status never contact the provider. The CLI does not start, install or sign in to services.

## Try it offline

```sh
uv run --locked xenteck connectors enroll manuals fixture-search
uv run --locked xenteck connectors list
uv run --locked xenteck connectors status manuals
uv run --locked xenteck connectors check manuals
uv run --locked xenteck connectors search manuals "playwright browsers"
```

These are sample citations, not internet search. The profile files live in `~/.xenteck-connectors`. Use `connectors --store DIR` before the subcommand to pick another operator-controlled private directory. Keep it outside the project, task workspaces and Git. Enrollment will not replace an existing name; use a different name or remove the old file from private storage yourself.

## Use your own local search service

Start your own trusted SearXNG instance and enable JSON results as described in [the SearXNG Search API documentation](https://docs.searxng.org/dev/search_api.html). XenTeck accepts a literal loopback HTTP origin with a port. It has no fallback or generic page fetch.

```sh
uv run --locked --extra search xenteck connectors enroll local-search searxng http://127.0.0.1:8080
uv run --locked --extra search xenteck connectors status local-search
uv run --locked --extra search xenteck connectors check local-search --query "python unittest"
uv run --locked --extra search xenteck connectors search local-search "python unittest" --limit 3
```

A check sends the query you explicitly supply. The search service may forward it to its upstream engines, so do not include secrets. A valid response with no sources still means the connection works; sources are reported separately and their pages are not fetched or verified.

## Use a curated local MCP server

Start the existing XenTeck [MCP server](MCP.md) in references-only mode with a reviewed catalog and the separate operator token injected as `XENTECK_MCP_TOKEN`. Inject the same token into the client environment without pasting it into a command, a profile or a project file. The example assumes the server catalog includes a resource named `notes`.

```sh
uv run --locked --extra mcp --extra search xenteck connectors enroll local-docs mcp-reference http://127.0.0.1:8877/mcp --resource notes
uv run --locked --extra mcp --extra search xenteck connectors status local-docs
uv run --locked --extra mcp --extra search xenteck connectors check local-docs
uv run --locked --extra mcp --extra search xenteck connectors read local-docs notes
```

Use a separate token for each peer; `--credential-env XENTECK_MCP_DOCS_TOKEN` lets a client profile read a distinct environment variable. Set the server's own `XENTECK_MCP_TOKEN` to the corresponding value through your private environment. Repeat `--resource` or `--prompt` during enrollment for exact names. With an enrolled prompt named `welcome`, for example, `xenteck connectors prompt local-docs welcome '{"name":"Sam"}'` renders its data-only template using the server's declared arguments. Returned reference text is untrusted. The MCP connection only supports curated resources and prompts at a trusted local XenTeck-compatible endpoint. It does not expose general MCP tool calls.

`status` is local configuration and optional dependency/credential validation, not a live availability check. `check` reports available and missing MCP names and exits nonzero if a configured name is absent or authorization fails. No OAuth, cloud connectors, agent network authority, deployment or vendor CLI actions are included here.

## Call one reviewed OpenAPI GET

This adapter supports a restricted [OpenAPI 3.1 JSON](https://spec.openapis.org/oas/v3.1.0.html)
catalog; it is not a general specification validator or client generator. Put a
trusted catalog in operator-controlled storage. It must declare one exact server
such as `http://127.0.0.1:8080`, with no aliases, authentication, reference
resolution, path overrides or variable expansion. Select one unique GET
`operationId`; it must use a fixed path and declare a 200 JSON response. Inline
query parameters may be bounded plain strings, integers or booleans.

```sh
uv run --locked --extra search xenteck connectors openapi-preview http://127.0.0.1:8080 listItems catalog.json
# After checking the origin, operation, route and parameters, set reviewed_sha to the reported catalog_sha256.
uv run --locked --extra search xenteck connectors enroll local-inventory openapi-read http://127.0.0.1:8080 listItems catalog.json --expect "$reviewed_sha"
uv run --locked --extra search xenteck connectors status local-inventory
uv run --locked --extra search xenteck connectors openapi-get local-inventory catalog.json '{"category":"shop tools","limit":2}'
```

Preview, enrollment and status are offline. The explicit GET checks the original
catalog bytes again; a change requires a new preview and enrollment. The
connector sends no authentication, cookies or proxy traffic, follows no
redirects and accepts only a bounded uncompressed JSON object or array. The
response remains untrusted even when it passes an optional response contract.
Use only a trusted local service with a genuinely read-only handler: HTTP method
alone cannot prove the server does not mutate state. Do not pass secrets as
arguments or place them in a catalog. This command is not available to models,
remote API clients, or scheduled tasks.

## Find your enrolled profiles offline

On Linux and WSL2, `xenteck connectors list` shows the names, types and local
validity of profiles in the selected private store. It sends no requests and
does not resolve credentials or check optional dependencies. Invalid local
profiles are listed by name without config or error details, so a corrupt one
does not obscure the others. Run `status NAME` for one profile's setup and
`check NAME` only when you intend to contact its provider. Treat profile names
as private operator metadata.

A missing store reports `store_exists: false` without creating anything. The
inventory reads one private directory, rejects unsafe entries and never
traverses subdirectories. It scans at most 256 entries, including unrelated
files; exceeding that limit or observing a directory change yields no partial
rows, `complete: false`, and exit code 2. Choose a smaller private store or
retry after changes stop. The result is not a filesystem snapshot or a service
health report.

For curated MCP peers that paginate their catalogs, `check NAME` looks on
later pages for enrolled names. If the listing cannot finish within the
supported limits, the check fails rather than reporting names missing from an
incomplete listing. It still does not read resources or render prompts.

### Validate a reviewed GET response

To check returned data, add an inline `schema` to the operation's
`responses["200"].content["application/json"]`. The supported subset is a
flat object with `additionalProperties: false`, one to sixteen properties
(with the same plain name rules as query fields) and optional `required`
names. A property is a string (0–256 characters), integer
(-1,000,000–1,000,000), or boolean. Use `minLength`/`maxLength` or
`minimum`/`maximum` to narrow those bounds. Alternatively use
`type: "array"`, with the object as `items` and an explicit `maxItems`
from 1 to 64. Nested objects, references, formats, unions, and coercion are
not supported. Unsupported declared schemas fail at offline review.

The preview shows the normalized `response_contract`; review and enroll the
catalog's exact bytes as usual. A matching response reports
`response_validated: true`. Mismatches return an error without displaying
any response data. Existing schema-free catalogs still work and report
`response_validated: false`. Shape validation is not a claim of accuracy,
provenance or authority.


For trusted stdio peers, the separate [tool contract review](MCP.md#review-an-enrolled-stdio-tool-without-invoking-it)
previews one explicitly enrolled tool's advertised input schema and rechecks
its pin without issuing a tool call. It does not change connector profiles or
add an HTTP review command. Existing SDK
read clients can [check an independently reviewed schema pin before a permitted read](MCP.md#use-a-separately-approved-read-with-a-reviewed-input-schema).

## Transfer a reviewed local profile

On Linux or WSL2, move the configuration for one profile across private
stores without copying credentials or contacting a provider. Choose an
absolute, new `.xtconnector.json` path inside an operator-owned 0700
directory outside the active stores, workspaces, and Git.

```sh
xenteck connectors --store /private/old export-profile local-docs /private/transfer/docs.xtconnector.json
xenteck connectors review-profile /private/transfer/docs.xtconnector.json
# After independently reviewing the configuration, paste its exact bundle_sha256.
xenteck connectors --store /private/new import-profile local-docs /private/transfer/docs.xtconnector.json --expect REVIEWED_SHA256
```

Transport the file privately and keep it owned by your local account with
mode 0600. It contains local configuration (origin, selected resource or
operation, and any credential environment variable **name**), not token
values. Review and import are offline. Import requires the exact reviewed
digest and cannot replace an existing profile; use `status` separately.
An OpenAPI import retains the catalog fingerprint, not the catalog file;
the existing GET still requires exact matching catalog bytes. An imported
profile grants no agent, network, or credential access on its own.
A digest proves byte equality, not that a peer or its handler is trusted.

## Build and try a connector locally

The [author example](../examples/mcp_connector/catalog_peer.py) is a small
dependency-free Python MCP server that sends newline-delimited JSON-RPC over
stdio, following the [MCP stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
and [initialization lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle).
It serves two virtual manuals entirely from constants. It never opens a
requested file, starts another process, or uses a network service. You can
read and adapt the boundary between discovery and the one allowed handler
without changing XenTeck's core.

From the trusted checkout on Linux/WSL2, the separate
[exercise runner](../examples/mcp_connector/exercise.py) uses XenTeck's locked
optional MCP client and existing contract checks against that fixed example:

```sh
uv run --locked --extra mcp python examples/mcp_connector/exercise.py review
# Inspect the displayed input fields and paste the reviewed input_schema_sha256:
reviewed_sha='PASTE_REVIEWED_DIGEST'
uv run --locked --extra mcp python examples/mcp_connector/exercise.py read starter.txt --expect "$reviewed_sha"
# Negative control: the revised server advertises a different length bound.
uv run --locked --extra mcp python examples/mcp_connector/exercise.py --revision revised read starter.txt --expect "$reviewed_sha"
```

The first command only lists the tool. The second explicitly selects a
virtual manual and checks the reviewed digest again in the same session before
calling it. The third exits 2 and returns no tool data. When adapting an
example, keep the handler limited to your intended data and put the caller's
allowlist and reviewed digest in the operator's configuration, not in server
advertisements. A schema digest describes the input shape; it does not prove
what a handler does or give it authority.

The runner selects only committed fixture code, starts it with a cleared
environment and a fresh temporary working directory, and keeps the tool off
the model, API and scheduler. It is a contributor exercise, **not** an OS
sandbox, generic installer or runner for untrusted connectors. Don't replace
the fixture with downloaded code or give it live credentials.

## Observe one simulated Vercel deployment

Use the bundled read-only fixture, not a Vercel account. In one terminal
from the checkout:

```sh
python -m scripts.vercel_fixture_service --port 8879 --state READY
```

In a second terminal, enroll its synthetic team, project and deployment.
Use the `search` optional dependency for the existing HTTP transport.

```sh
xenteck connectors --store "$private/profiles" enroll storefront vercel-fixture \
  http://127.0.0.1:8879 --team team_fixture_alpha \
  --project prj_fixture_store --deployment dpl_fixture_revone
xenteck connectors --store "$private/profiles" status storefront
xenteck connectors --store "$private/profiles" deployment-observe storefront --expect "$REVIEWED_PROFILE_SHA256"
```

Enrollment, inventory, status and profile transfer do not connect to the
fixture. Take the expected `profile_sha256` from offline status after
reviewing the selection. The only network action is the explicit observe
command: one anonymous literal-loopback GET to one fixed deployment ID
with the enrolled team query. It borrows Vercel's [deployment lookup URL
shape](https://vercel.com/docs/rest-api/deployments/get-a-deployment-by-id-or-url)
and a small state/target vocabulary. The mock also supplies synthetic
team and project IDs to verify response correlation. This is **not** the
authenticated Vercel API or validation of its full response schema.

The result omits deployment URLs, build logs, errors, account identifiers
and response bodies. A reported state such as `ready` says nothing about
whether an app is reachable. Redirects, proxies, tokens, public hosts,
unrecognized scopes and mutations are refused. No live Vercel access,
provisioning or connector tools are enabled.

### Observe an exact simulated Railway deployment

This private operator fixture borrows the deployment-by-ID query shape from
[Railway's deployment guide](https://docs.railway.com/integrations/api/manage-deployments).
The fixture also returns synthetic service, project and environment IDs so
the client can check scope. It does not claim compatibility with the full
hosted schema, and it cannot contact Railway or use an account token.

Run the bundled peer in a separate local terminal:

```bash
uv run --locked python -m scripts.railway_fixture_service --port 8881
```

Then use a private connector store:

```bash
store="$(mktemp -d)"
rail=(uv run --locked xenteck connectors --store "$store")
"${rail[@]}" enroll rail-demo railway-fixture http://127.0.0.1:8881 \
  --project prj_fixture_store --service svc_fixture_checkout \
  --environment env_fixture_review --deployment dpl_fixture_revone
"${rail[@]}" status rail-demo
# Set pin to the exact profile_sha256 from offline status.
"${rail[@]}" deployment-observe rail-demo --expect "$pin"
```

Enrollment, inventory, status and transfer do not send requests. Observation
pins the exact POST route, query and synthetic profile. It sends one read-only
GraphQL operation with only the selected deployment ID, and accepts a
bounded anonymous JSON reply. It checks all four returned scope IDs. A
GraphQL error refuses the whole reply even if HTTP is 200 and data is
present, consistent with [Railway's error conventions](https://docs.railway.com/integrations/api).
The returned state is a simulation, not an application probe. The
peer accepts `--state CRASHED` or `--graphql-error` for failure rehearsal.
No mutation, pagination, log, deployment URL or credential fields are
reported or followed.

### Read one reviewed page of simulated Railway logs

Use the same local peer and enrolled simulated profile. Start at cursor
0 and choose a limit from 1 to 8:

```sh
"${rail[@]}" railway-log-preview rail-demo --after 0 --limit 2
"${rail[@]}" railway-logs rail-demo --after 0 --limit 2 --expect "$LOG_REQUEST_SHA256"
```

The preview is offline. Use its `request_sha256` for the exact deployment,
cursor and limit. The read sends one anonymous GraphQL POST to the
enrolled loopback peer and requires a matching project, service,
environment, deployment and contiguous event sequence. Only sequence,
level and a fixed event code are shown. Raw diagnostic messages and
partial error details are never returned.

If the reply has `next_after`, preview that cursor separately and review
the new pin before reading it. There is no automatic paging or retry.
The peer's `--state CRASHED` mode produces synthetic exit and restart
events, and `--graphql-error` rehearses refusal. This is a bundled mock
contract, not Railway's hosted logs API. It never contacts Railway,
uses credentials, or changes deployments.
