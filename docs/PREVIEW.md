# Inspect a local web preview from the terminal

Run the app you want to inspect on a trusted local loopback port. From this repository:

```bash
cd web
npm ci --ignore-scripts
npx playwright install --only-shell chromium
npm run preview:inspect -- http://127.0.0.1:3000/
```

Use `--wait-for "Preview ready"` when the app renders useful content after initial page load, and optionally `--timeout 8000` to set the inspection deadline in milliseconds. The output reports the HTTP status, page title, headings, a bounded rendered-text excerpt, and a few captured errors, including same-origin HTTP errors. It takes no credentials. Inspection alone does not click, submit, or write to a page. The explicit local interaction mode below also takes no credentials or public URLs.

The tool starts a fresh [Playwright Chromium headless browser](https://playwright.dev/docs/browsers). Requests the command handles are relayed only as GETs to the explicit literal loopback origin, without browser cookies or redirects. Service workers, WebSockets, downloads and navigation to other URLs are excluded from this inspection flow. It has no general browsing or arbitrary script interface. Use only trusted local previews: request routing and browser configuration are not OS-level containment for hostile pages. Reported page content and errors are untrusted data and may contain private text.

The operator command is separate from XenTeck's own browser console test suite, and is not enabled as an autonomous agent or MCP tool. CI checks the actual command against a dynamic local app and a separate local service that must receive no traffic.

## Save a private screenshot

Choose an existing operator-owned directory with mode 0700 that is separate
from the selected tool workspace. Use a new absolute filename ending in
`.png` and pass the workspace explicitly. For example:

```sh
npm run preview:inspect -- http://127.0.0.1:3000/ --wait-for "Preview ready" \
  --screenshot /home/operator/private-captures/preview.png \
  --workspace /home/operator/workspace --width 900 --height 650
```

The fresh browser captures just the visible viewport at one device pixel per
CSS pixel. Defaults are 900×650, with a maximum of 1280×900 and 4 MiB. It publishes
a mode 0600 PNG only after a successful capture and never overwrites a file.
The existing report adds dimensions, byte count and SHA-256, alongside the
observed origin and path without the query. These identify the recorded bytes,
not a verified browser identity or an authentic record of server behavior.
Pixels can contain private information just as easily as the report text.
Keep the PNG out of agent mounts, public artifacts, and shared storage.

## Activate one button in a disposable preview

For a trusted local page you control, explicitly name one native
`<button type="button">` outside any form and one different visible text cue
that the page should reveal. For example, run a disposable fixture that opens
a review panel without fetching anything:

```sh
npm run preview:inspect -- http://127.0.0.1:3000/ \
  --click-button "Show review" --expect-visible "Review opened"
```

The button must be one exact visible accessible-name match and the cue must
not already be visible. A fixed DOM activation is attempted once, not a general
Playwright script or a user gesture. The report is successful only when one
exact cue is observed. It does not prove why the cue appeared. A screenshot is
still optional and only published after a successful check.

From the interaction baseline through browser shutdown the relay refuses all
new browser requests, even GETs to the preview. Navigation, new windows, file
choosers, downloads, dialogs and WebSocket attempts reject the observation.
There is no typing, arbitrary selector, form submission or persistent session.
This deliberately only supports local UI changes that need no new network I/O.
Do not use against untrusted pages or applications with real side effects; this
is not an OS sandbox or a production browser automation API.
