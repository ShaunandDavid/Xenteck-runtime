# Hosted seats

A hosted seat is a seat whose model is reached over HTTPS with a key, instead of a model server on
this machine's loopback. It is an operator opt-in: with no hosted profile and no `--hosted` flag the
runtime seats only a local model server, exactly as before.

Grandpa's word (2026-12-17, 11:55 AM Eastern): "I have apis and api money, can you make it so we
can add more api?" The pinned rules are H1 to H8 of the run plan (version 9).

**Status of this guide.** Built: plan v9 item 19 (the keyed OpenAI-compatible connection), item 20
(the spend caps and what you see), item 21 (the Anthropic Messages protocol) and item 22 (`xenteck
hosted check` and this guide). Every real provider is **Unverified**: no Opie has called one, and none
will. The first real call to each is yours, by your own hand, with `xenteck hosted check` (below).

**The easy way in is docs/TRYOUT.md:** one command, a chat window, and an APIs screen to paste keys into.

## Your first hosted seat, step by step

1. Make the key file yourself (next section). Never paste a key into a chat with any Opie.
2. Write a profile for the provider (see "The profile" and the samples at the end).
3. Run `xenteck hosted check PROFILE.json`. It sends two small requests and prints whether the model
   answered, whether it can use a tool, and the usage the provider reported. It never prints the key.
4. Run a task with `--hosted-profile PROFILE.json --hosted`.

## What leaves the lab

A hosted seat sends the task's instructions, the files the seat reads and its tool results to the
provider in the profile. That is data leaving the lab, by the operator's choice, each time the
operator passes `--hosted`. The task's record names the provider and model before the first call
(a `hosted_seat` event), `xenteck status` and the web API show it as `"seat": {"seat": "HOSTED",
...}`, and the seat's own brief tells the model where it runs.

## The key file (yours to make, on your own machine)

One JSON object of key names to keys, for example `{"openai-main": "..."}`. Make it yourself; no
Opie types, reads back, prints, stores or asks for a key. On Linux or WSL:

```
mkdir -p ~/.config/xenteck
chmod 700 ~/.config/xenteck
nano ~/.config/xenteck/hosted-keys.json      # type {"openai-main": "your key here"} and save
chmod 600 ~/.config/xenteck/hosted-keys.json
```

Several keys go in the same object, one name each (`{"openai-main": "...", "anthropic-main":
"..."}`); each profile names the one it uses.

- A plain file (not a link) owned by your own account, readable by nobody else (`chmod 600`).
- Outside every workspace. Default path `~/.config/xenteck/hosted-keys.json`; another path with
  `--hosted-keys FILE`.
- The runtime reads the one key the profile names, at start, and keeps it in that process only. It
  goes into the request's Authorization header to the profile's host and nowhere else: not on a
  command line, not in an environment, not in the ledger, a log, an error, the brief, the room or
  the repository. A reply that contains the key is refused, so it cannot reach the record.

`xenteck hosted key NAME` does the same without an editor: it asks for the key with nothing shown and saves it
with the right permissions.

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

## When the provider is in trouble

A provider that turns a request away before working on it (HTTP 429, 503, 529) is asked again up to
four times inside the same call, after the pause it names or the runtime's own. A 429 that means "out
of credit" is a refusal, not a busy provider, and is not asked again.

When that does not help, or the call broke in any other way, a task outside a conversation stops in
the state `PROVIDER_STOPPED`. It is not failed and nothing is lost: its files and history stay, and

```
xenteck --workspace DIR --hosted-profile PROFILE.json --hosted resume TASK_ID
```

asks the model again. (In a conversation the turn ends with the reason and your next message goes on.)

| `kind` | What happened | `may_be_billed` |
| --- | --- | --- |
| `busy` | it stayed busy after five tries | false |
| `refused` | it refused the request: the key (401, 403), no credit (402), no such model (404), a request it does not accept (400); fix the key file or the profile, or `reseat`, then resume | false |
| `unreached` | nothing was sent: no such host, no connection, no TLS | false |
| `broke` | an error after it took the request (408, 5xx, an error inside a 200), a lost connection, no answer in time, a reply that cannot be read | true |

The runtime never sends a `broke` call again by itself, because it may already have been billed. Your
`resume` does ask again, and the provider may bill that as a second call. The queue leaves a stopped
task to you, and a subagent stopped this way is not asked again in the same run.

The record (a `hosted_provider_stopped` event, `"provider_stopped"` in the status) holds the kind, the
HTTP status, the runtime's own sentence and a short `code`: the provider's error code with only its
letters and digits kept (`overloadederror`), or the runtime's word for what broke (`connection`,
`timeout`, `unreadable`). It never holds the provider's text.

What still ends a task as `FAILED`: the runtime's own refusals (an address that is not public, a wrong
certificate, a redirect, a reply that contains the key), a reply cut short at the model's output limit
or by a content filter, and a request too big for the model's window.

Read on 2026-12-25: OpenRouter's "API Error Handling and Debugging"
(openrouter.ai/docs/api_reference/errors-and-debugging), Anthropic's "Claude API errors"
(platform.claude.com/docs/en/api/errors) and OpenAI's "Error codes"
(developers.openai.com/api/docs/guides/error-codes; a summary of the page, not its own text). None of
the three says whether a failed call is billed, so "may be billed" is this runtime's cautious reading.

## Replies as they are written

In a conversation the runtime asks for each reply as it is written (`"stream": true`), and the window shows the
text while it comes. Every other hosted task still asks for its replies whole. The pieces only feed the
window: nothing is done or recorded from one. When the reply is finished it is put back together into the
form the provider would have sent whole, and from there every check, count, cap and record is the same.

- **Stop costs less.** OpenRouter's page says that closing a streamed call stops the model's work and the
  billing at the providers it lists as supported, and that a call that was not streamed goes on and is
  billed in full. The runtime closes the connection at **Stop** either way.
- What you had seen of a reply that was stopped or broke off stays in the conversation, marked as cut.
  The model is not shown that part again.
- A stopped reply's tokens are not counted in the caps, as before: the counts come with a reply's last piece.
- A reply that ends without its last piece is a reply that broke off: named, and not asked for again.
- A provider that answers whole although it was asked to stream is read as before.

Read on 2026-12-25: OpenRouter's "API Streaming" (openrouter.ai/docs/api_reference/streaming), Anthropic's
"Streaming messages" (platform.claude.com/docs/en/build-with-claude/streaming) and OpenAI's "Chat
Completions streaming events", "Streaming API responses" and "Responses streaming events"
(developers.openai.com; the last three partly as summaries). xAI's streaming page could not be opened.

## What you see

`xenteck status` and the web API's task view show the seat (`"seat"`: provider label, model, host
and the caps in force), the usage the provider reported (`"usage"`, with the running cost when the
provider reports one) and, for a stopped task, the cap it reached (`"cap_reached"`) or the provider's
trouble (`"provider_stopped"`). The task history shows the usage per task. The console's task view
shows the hosted seat, its caps, the usage and cost, and a TOKEN CAP REACHED or PROVIDER STOPPED notice.

## Checking a provider: `xenteck hosted check`

```
xenteck hosted check ~/.config/xenteck/openai-main.json [--hosted-keys FILE] [--seconds 60]
```

It reads the profile and the key file and sends TWO small requests to the profile's host under the
same rules as a hosted seat. The first asks the model to call one harmless tool of the check's own,
`check_lookup`; the second gives back what that tool said, a code word made up for this run. Nothing
from any workspace is sent, and each reply may be at most 4,096 tokens, which leaves room for a model
that thinks before it writes. It prints:

- `The model answered: ...` with the first words of the answer,
- one line about the tool, and
- `Usage the provider reported: N prompt tokens, M output tokens`, both requests together, or that it
  reported none (a hosted task on that provider would then stop at once, since its caps need the
  counts).

The line about the tool is one of these:

- `A tool call works: ...`: the model called the tool and its answer holds the code word.
- `No tool call: ...`: it answered in words instead, called something else, or the provider refused a
  request with a tool in it. A model like that can talk but cannot do a job in the seat.
- `Half a tool call: ...`: it called the tool, and then did not use what the tool gave back.

One run is one try: a model that can use tools may still miss once, so the check says when to run it
again. A provider that refuses the first request outright (HTTP 400, 404 or 422) is asked for a plain
answer instead of the second request, to tell a model without tools from one that is not there.

With a key the provider refuses it says `The provider refused the key named NAME ... (HTTP 401)`
and prints neither the key nor the provider's error text. A profile or key file the runtime cannot
use stops it before anything is sent. Exit status: 0 the model answered and used the tool, 1 it did
not or a request failed, 2 not started. A request that may already have been billed is never sent
again. The check's few tokens are billed by the provider and are not counted against any cap here.

**Tool names.** A hosted model sees each tool under a plain name of at most 64 characters: `shell.run`
arrives as `shell_run`. Two tools that would arrive under one name are refused when the runtime starts,
naming both, and again before any request.

Read on 2026-12-25 for the check: OpenRouter's "Tool calling"
(openrouter.ai/docs/guides/features/tool-calling), which wants `tools` in every request, the one with
the tool's answer included; Anthropic's "Define tools" and "Handling stop reasons"
(platform.claude.com/docs/en/agents-and-tools/tool-use/define-tools and
platform.claude.com/docs/en/api/handling-stop-reasons, the second not to its end), which advises
against any text of ours after a tool's answer. Neither page says what a provider answers for a model
without tools.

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

(`api.example.com` is a placeholder; the sample profiles with the providers' real hosts are below.)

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
- Not sent: `temperature`, `top_p`, `top_k`, `thinking`, `tool_choice`; `stream` only in a conversation.
- Unverified: any real Anthropic model or key; whether the pinned `anthropic-version` is the one
  your account should use; the provider's error replies (the runtime records only the HTTP status and
  the short error code, never the provider's text).

## Sample profiles

Each is **Unverified** until your own `hosted check` passes. Put the model name your account uses in
`model`; the names below are placeholders. Save each as its own file, for example
`~/.config/xenteck/openai-main.json`, not writable by others.

### OpenAI (protocol `openai`)

Read on 2026-12-17: the OpenAI API reference page "Create chat completion"
(developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/), which
gives `POST https://api.openai.com/v1/chat/completions` with `Authorization: Bearer` and
`tools`/`tool_calls`/`usage` in the shape this runtime speaks.

```json
{"label": "openai-main",
 "endpoint": "https://api.openai.com/v1/chat/completions",
 "protocol": "openai",
 "model": "YOUR-OPENAI-MODEL",
 "key_name": "openai-main",
 "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}
```

**Known risk, not tested:** the same page marks the request field `max_tokens` as deprecated in favor
of `max_completion_tokens` and says it does not work with OpenAI's reasoning (o-series) models. This
runtime sends `max_tokens`. If your check is refused with HTTP 400 on such a model, that is the
likely cause; tell an Opie and it can be changed with your word.

### OpenRouter (protocol `openai`, every maker's models on one key)

Read on 2026-12-25, as copies about seven weeks old: OpenRouter's "API Reference" overview
(openrouter.ai/docs/api_reference/overview) and part of "Create a chat completion"
(openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request). They give `POST
https://openrouter.ai/api/v1/chat/completions` with `Authorization: Bearer`, and token counts and
`cost` in the reply. The second page calls `max_tokens` deprecated in favor of
`max_completion_tokens`; this runtime sends `max_tokens`.

```json
{"label": "openrouter",
 "endpoint": "https://openrouter.ai/api/v1/chat/completions",
 "protocol": "openai",
 "model": "MAKER/MODEL-NAME",
 "key_name": "openrouter",
 "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}
```

A model's name starts with its maker's. The page says a field a model does not support is ignored, so a
model without tools may simply answer in words, which is what the check looks for. In the chat window
another model of the same provider is one pick away; for a task by command, give it a profile of its own
with the same `key_name`. **Unverified** with `hosted check`; in Grandpa's chat window a free model there
has answered (docs/TEST_MATRIX.md, "The tryout version").

### Anthropic (protocol `anthropic`, plan v9 item 21)

Read on 2026-12-17: the Claude API reference page "Create a Message"
(platform.claude.com/docs/en/api/http/messages/create), which gives `POST
https://api.anthropic.com/v1/messages`. The `anthropic` protocol is item 21's (the section above).

```json
{"label": "anthropic-main",
 "endpoint": "https://api.anthropic.com/v1/messages",
 "protocol": "anthropic",
 "model": "YOUR-CLAUDE-MODEL",
 "key_name": "anthropic-main",
 "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}
```

### Others

No other provider's documentation was read for this guide (xAI's documentation could not be loaded
on 2026-12-17), so there is no sample for it. An OpenAI-compatible provider is a profile with its own
https chat completions endpoint and `"protocol": "openai"`; read its documentation first and run the
check.
