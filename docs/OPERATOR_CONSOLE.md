# Loopback operator console

The React/Vite console serves from the runtime itself. It is not hosted or deployed and should not be port-forwarded or exposed publicly. It requires an operator token for task/workflow data and actions, keeps the token in the current tab's memory, and does not store it in cookies, URLs or browser storage. Closing, reloading, or locking the console clears the token from the app. Static assets contain no secrets or user state and only load same-origin resources.

From the repository on a local development system:

```bash
(cd web && npm ci --ignore-scripts && npm run build)
uv sync --locked --all-extras
scratch="$(mktemp -d)"
mkdir -p "$scratch/work" "$scratch/workflow-workers"
printf 'fixture input\n' > "$scratch/work/input.txt"
export XENTECK_OPERATOR_TOKEN="$(uv run --locked python -c 'import secrets; print(secrets.token_urlsafe(48))')"
uv run --locked --extra api python -m xenteck.api \
  --db "$scratch/state.sqlite" --workspace "$scratch/work" \
  --workflow-root "$scratch/workflow-workers" --workflow-profiles examples/workflow-profiles.json \
  --console-dir web/dist
```

Open the console on the same machine at `http://127.0.0.1:8765/console/`. In the console, open a task or workflow, run a bounded step, review any proposed operation and explicitly approve or deny it. The operation fingerprint is bound to the exact task and input. Inspect the persisted audit history separately from the model's summary.

Browser CI covers a desktop task and the mobile-width workflow controls. Android device pairing, a production private proxy and multi-operator permissions are not established by this local fixture.

## Rehearse the two-file approval path

From a working development checkout, build the console, then use the existing Playwright setup:

```sh
cd web
npm run build
npx playwright test tests/review.spec.js
```

This starts a disposable loopback-only test service, not a provider profile in your live runtime. It starts a known pricing task, confirms the exact pending patch, locks the console, closes that browser context, and unlocks in a fresh phone-sized Chromium context. The operator approves each exact patch separately and resumes. An independent test witness reads both actual fixture files and the persisted audit: neither edit happened before approval, both final files match, unrelated files stayed unchanged, and exactly one completion was recorded. CI publishes that witness under `fixture-browser-review`.

The browser is emulated. A desktop Chromium run does not establish physical Android-to-Windows, private routing, or cellular access. This fixture does not open a remote listener or simulate an API/server restart.
