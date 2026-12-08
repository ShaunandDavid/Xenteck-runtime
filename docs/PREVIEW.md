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

## Review one static link and its destination

For a trusted disposable app you control, review both exact HTML documents
beforehand and record their SHA-256 digests from those reviewed bytes. Name the
exact rendered link text and supply both absolute URLs and both document pins:

```sh
npm run preview:inspect -- http://127.0.0.1:3000/start \
  --follow-link "Details" --destination http://127.0.0.1:3000/details \
  --source-sha256 "$REVIEWED_START_SHA" --destination-sha256 "$REVIEWED_DETAILS_SHA"
```

Use canonical, query-free paths on the same literal loopback origin. The
command makes one anonymous GET for the source, then checks one visible native
anchor against the exact destination before fetching it. The destination GET
still occurs if its returned bytes fail their pin; no browser report is
published in that case. Redirects, attachments, base tags, refresh directives,
embedded frames and ambiguous anchors are refused.

Chromium renders only the two verified HTML bodies with JavaScript disabled
and without relaying any browser request to the app. It never clicks the
anchor, sends a referrer or cookie, or depends on event handlers or client
routing. The report contains both paths and hashes and the bounded destination
title, which is still private untrusted text. The command is separate from
button activation, screenshot, cue and table modes. This is not a network
sandbox or a way to test real application actions: only use routes on a
trusted disposable app whose GETs you know are safe.

## Save one reviewed local artifact

On Linux, choose a trusted disposable page you control with one visible
native `<a href="/artifact" download>Save report</a>`. Review the exact
HTML and expected artifact bytes and record both SHA-256 values beforehand.
Use a new `.bin` filename in an existing operator-owned 0700 directory
separate from the workspace:

```sh
npm run preview:inspect -- http://127.0.0.1:3000/start \
  --download-link "Save report" --destination http://127.0.0.1:3000/artifact \
  --source-sha256 "$REVIEWED_PAGE_SHA" --destination-sha256 "$REVIEWED_ARTIFACT_SHA" \
  --workspace /home/operator/workspace --artifact /home/operator/private/report.bin
```

Both URLs must be canonical, query-free paths on the same literal
loopback origin. Chromium checks the reviewed document with scripts
disabled and does not click the link. After closing its page context,
the runtime makes one separate anonymous GET for only the selected
artifact. The response must be an unencoded HTTP 200
`application/octet-stream` attachment, nonempty and at most 4 MiB.
The command ignores any supported server-supplied filename and never
interprets, extracts, or executes the received bytes. Header, deadline and
exact byte checks happen before publication. Redirects are not followed;
an artifact digest mismatch still means the reviewed GET already happened.

The command writes a private mode 0600 file without replacing anything.
It reports the origin, selected paths, hashes and byte count, not the
local filename or body. These bind the result to selected bytes, not a
trusted server identity. This is a separate operator-only mode, not a
general download manager, browser sandbox or autonomous agent tool.

## Extract exact fields from reviewed HTML

For a trusted local route whose GET you know is safe, review the original
HTML response bytes and pin their SHA-256. Choose one to eight literal
IDs of visible text-only elements, in output order:

```sh
npm run preview:inspect -- http://127.0.0.1:3000/build   --extract-fields build-version,build-status --source-sha256 "$REVIEWED_HTML_SHA"
```

One anonymous GET retrieves at most 256 KiB of UTF-8 HTML. After it
matches the pin, Chromium renders those exact bytes with scripts
disabled and with no browser request relayed to the app. Browser
headers and the server's cookies are not forwarded. The command
returns only the selected IDs, their rendered text (up to 256 UTF-8
bytes each), the document path, and its SHA-256. Missing, duplicate,
hidden, nested, form, empty, or oversized fields refuse the entire
result. No redirects, frames, download, screenshot, click, or arbitrary
selector. The initial GET still occurs if the response fails review.

This mode is separate from dynamic table extraction. It cannot extract
values that require scripts to execute. Returned text remains private
untrusted data. The browser protections are not an OS sandbox or
authorization to use arbitrary external sites.
