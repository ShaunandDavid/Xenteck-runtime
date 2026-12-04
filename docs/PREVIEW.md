# Inspect a local web preview from the terminal

Run the app you want to inspect on a trusted local loopback port. From this repository:

```bash
cd web
npm ci --ignore-scripts
npx playwright install --only-shell chromium
npm run preview:inspect -- http://127.0.0.1:3000/
```

Use `--wait-for "Preview ready"` when the app renders useful content after initial page load, and optionally `--timeout 8000` to set the inspection deadline in milliseconds. The output reports the HTTP status, page title, headings, a bounded rendered-text excerpt, and a few captured errors, including same-origin HTTP errors. It takes no credentials. Nothing is posted, clicked, tested against a public URL, or written to a page.

The tool starts a fresh [Playwright Chromium headless browser](https://playwright.dev/docs/browsers). Requests the command handles are relayed only as GETs to the explicit literal loopback origin, without browser cookies or redirects. Service workers, WebSockets, downloads and navigation to other URLs are excluded from this inspection flow. It intentionally omits screenshots and a general browsing or arbitrary script interface. Use only trusted local previews: request routing and browser configuration are not OS-level containment for hostile pages. Reported page content and errors are untrusted data and may contain private text.

The operator command is separate from XenTeck's own browser console test suite, and is not enabled as an autonomous agent or MCP tool. CI checks the actual command against a dynamic local app and a separate local service that must receive no traffic.
