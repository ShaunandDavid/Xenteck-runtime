# Set up a connector

Run this from the checkout using `uv`. The connector CLI is operator-only and does not need the task database. Enroll once, then use the profile name from any project. Enrollment and status never contact the provider. The CLI does not start, install or sign in to services.

## Try it offline

```sh
uv run --locked xenteck connectors enroll manuals fixture-search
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
