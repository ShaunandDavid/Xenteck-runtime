# Local signed inbox

The inbox is disabled by default. Set a separate random `XENTECK_WEBHOOK_SECRET` in the loopback API launch environment to enable `POST /webhooks/inbox/`. Do not publish the port or share the webhook key with agents. Event senders can submit a bounded receipt, not a prompt, task, workflow plan, tool call or command. An authenticated operator may inspect receipts at `GET /hook-events`; a receipt does not trigger execution.

Headers are `X-Xenteck-Delivery` (16–64 characters, letters/digits/underscore/hyphen), `X-Xenteck-Timestamp` (Unix seconds, within five minutes), and `X-Xenteck-Signature` (lowercase `sha256=<hex>`). The MAC covers `xenteck:v1\n<TIMESTAMP>\n<DELIVERY>\n` followed by the exact body bytes, using HMAC-SHA256. Payload is one JSON field `event`, accepted values `operator.signal`, `task.ready`, and `fixture.completed`. Maximum body is 4 KiB. Duplicate delivery IDs are rejected across process restarts.

The database records delivery ID, event type and receive time, not the body or signing material. Run versioned PostgreSQL migrations before enabling it with that backend. TLS termination, remote sender enrollment, retention controls and automatic task dispatch are outside this loopback fixture.
