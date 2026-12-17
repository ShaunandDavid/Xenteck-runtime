# Hosted seats

A hosted seat is a seat whose model is reached over HTTPS with a key, instead of a model server on
this machine's loopback. It is an operator opt-in: with no hosted profile and no `--hosted` flag the
runtime seats only a local model server, exactly as before.

Grandpa's word (2026-12-17, 11:55 AM Eastern): "I have apis and api money, can you make it so we
can add more api?" The pinned rules are H1 to H8 of the run plan (version 9).

**Status of this guide.** Built: plan v9 item 19 (the keyed OpenAI-compatible connection), item 20
(the spend caps and what you see) and item 21 (the Anthropic Messages protocol). Still to come: item
22 (the `hosted check` command, the full guide and sample profiles). Every real provider is **Unverified**: no Opie has called one, and none will; the first
real call to each is Grandpa's, by his own hand.

## What leaves the lab

A hosted seat sends the task's instructions, the files the seat reads and its tool results to the
provider in the profile. That is data leaving the lab, by the operator's choice, each time the
operator passes `--hosted`. The task's record names the provider and model before the first call
(a `hosted_seat` event), `xenteck status` and the web API show it as `"seat": {"seat": "HOSTED",
...}`, and the seat's own brief tells the model where it runs.

## The key file (yours to make, on your own machine)

One JSON object of key names to keys, for example `{"openai-main": "..."}`. Make it yourself; no
Opie types, reads back, prints, stores or asks for a key.

- A plain file (not a link) owned by your own account, readable by nobody else (`chmod 600`).
- Outside every workspace. Default path `~/.config/xenteck/hosted-keys.json`; another path with
  `--hosted-keys FILE`.
- The runtime reads the one key the profile names, at start, and keeps it in that process only. It
  goes into the request's Authorization header to the profile's host and nowhere else: not on a
  command line, not in an environment, not in the ledger, a log, an error, the brief, the room or
  the repository. A reply that contains the key is refused, so it cannot reach the record.

## The profile

A JSON file of yours, outside the workspace, not writable by others, with exactly these fields:

```json
{"label": "openai-main",
 "endpoint": "https://api.example.com/v1/chat/completions",
 "protocol": "openai",
 "model": "the-provider-model-name",
 "key_name": "openai-main",
 "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}
```

- `endpoint`: `https://`, the provider's DNS name (no address, no `localhost`), default port 443, a
  plain path, no query. Plain http is refused.
- `protocol`: `openai` (the OpenAI-compatible chat completions request, key as a bearer token) or
  `anthropic` (Anthropic's Messages API, key in `x-api-key`; see "The Anthropic protocol" below).
- `key_name`: the name of the key in your key file.
- `caps`: tokens per task and per day, whole numbers; per task no more than per day. Required: a
  profile without them is refused.

## Using it

```
xenteck --workspace DIR --hosted-profile PROFILE.json --hosted start --open-seat "..."
```

`--hosted` is needed every time; without it a hosted profile is refused. `--hosted` cannot be used
with `--local-model`, `--model-port` or `--model-protocol` (those are for the local server);
`--model-context` and `--model-seconds` apply to either. The terminal UI and the web API take the
same options.

## Spend caps

Every hosted call's token counts come from the provider's own reply (its usage block) and are kept
in the task's record. Before each model call of a hosted task the runtime checks:

- **The task's cap.** Prompt plus output tokens of all its calls so far, against `tokens_per_task`
  (or the cap you raised for that task).
- **The day's cap.** Prompt plus output tokens of every task seated on this provider label since
  midnight UTC, against `tokens_per_day`.
- **Unreported usage.** If the provider's last answer reported no token counts, the cap cannot be
  kept, so the task stops too.

At a cap the task stops in the state `CAP_REACHED` before anything more is sent, and the record says
which cap, how much was used and the limit. It never runs on silently. One call can pass a cap by its
own size; the next one does not start. To let it go on:

```
xenteck --workspace DIR raise-cap TASK_ID TOKENS      # the task's own cap, above what it has used
xenteck --workspace DIR --hosted-profile PROFILE.json --hosted resume TASK_ID
```

For the day's cap, raise `tokens_per_day` in the profile, or wait for the next UTC day, then resume.
`raise-cap` sends nothing; like `approve`, it goes through the hold's admission check, and it takes the task's worker lock.

## What you see

`xenteck status` and the web API's task view show the seat (`"seat"`: provider label, model, host
and the caps in force), the usage the provider reported (`"usage"`) and, for a stopped task, the cap
it reached (`"cap_reached"`). The task history shows the usage per task. The console's task view shows
the hosted seat, its caps, the usage and a TOKEN CAP REACHED notice.

## Where the bench calls, and what is refused

Exactly the profile's host, on port 443, with TLS verified for that name, after every address the
name resolves to is checked to be public (the web fetch rule). Refused, each before the request is
sent: plain http; a server whose certificate is not for the named host; a name that resolves to a
private, loopback or other non-public address; a missing key; a missing `--hosted`. A redirect is
refused and never followed. A hold stops a hosted call like any other: nothing is sent while held,
and a hold that lands during a call closes the connection.

## Unverified

- Every real provider and model. Whether a given provider accepts this exact request (for example
  `max_tokens` rather than a newer field name) is for item 22's check and Grandpa's first call.
- Providers behind an HTTP proxy: the bench connects directly; a machine that can only reach the
  internet through a proxy cannot use a hosted seat yet.

## The Anthropic protocol (plan v9 item 21)

A profile with `"protocol": "anthropic"` speaks Anthropic's Messages API. Same profile fields, same
key file, same `--hosted` flag, same transport rules as above (it is the same code); only the
request and reply differ:

```json
{"label": "anthropic-main",
 "endpoint": "https://api.example.com/v1/messages",
 "protocol": "anthropic",
 "model": "the-provider-model-name",
 "key_name": "anthropic-main",
 "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}
```

(`api.example.com` is a placeholder; the sample profiles with the providers' real hosts are item 22's.)

- The key goes in the `x-api-key` header, with `anthropic-version: 2026-10-21`, the value Anthropic's
  documentation showed when this was written (read 2026-12-17; docs/DECISIONS.md names the pages).
- The seat's brief is sent as `system`; the task, the model's turns and the tool results as `user`
  and `assistant` turns; each tool as `name`, `description` and `input_schema`; each call the model
  makes (`tool_use`) is answered by a `tool_result` in the next turn.
- Token counts are the provider's own: `input_tokens`, plus `cache_creation_input_tokens` and
  `cache_read_input_tokens` when it reports them, on the prompt side; `output_tokens` on the other.
- A reply the provider stopped short is never used: `max_tokens` (its output limit),
  `model_context_window_exceeded`, `refusal` (the model declined) and `pause_turn` each end the task
  with a sentence naming the reason; its tool calls do not run, and its token counts are still
  recorded.
- Not sent: `temperature`, `top_p`, `top_k`, `thinking`, `tool_choice`, streaming.
- Unverified: any real Anthropic model or key; whether the pinned `anthropic-version` is the one
  your account should use; the provider's error replies (the runtime records only the HTTP status,
  never the provider's text).
