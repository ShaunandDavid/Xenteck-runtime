# Moving the seat to a rented GPU host

The seat can run on this laptop or on a rented Ubuntu machine with a GPU,
and switching is a matter of flags. Nothing here rents anything: renting a
machine is a founder spending decision.

Status: the tunnel path is **Fixture-tested** (the real CLI drove an open
seat against a fake model server on another loopback port). Running on a
real rented host is **Unverified**.

## The flags

The CLI (`xenteck`), terminal UI (`python -m xenteck.tui`) and web API
(`python -m xenteck.api`) accept the same seat flags:

| Flag | What it does |
| --- | --- |
| `--local-model LABEL` | Run new tasks on an installed Ollama model, such as `qwen3:32b` |
| `--model-port PORT` | Loopback port where Ollama answers (default 11434); point it at an SSH tunnel |
| `--model-context TOKENS` | Cap the model's context window (4,096 to 131,072) to fit this host's memory; budgets shrink to fit and a request that would not fit fails with the reason instead of being silently cut |
| `--model-seconds N` | Time allowed for one model call, 1 to 3,600 s (default 10, or 300 with an open budget); a reasoning model on a CPU-only host needs minutes |
| `--seat-budget open` | Large context, output and tool-result budgets and a 300 s model call |
| `--wall-seconds N` | Whole-run limit, up to 86,400 (default 30, or 3,600 with an open budget) |
| `--shell-image NAME@sha256:...` | Offer `shell.run`, plus background jobs (`shell.start`, `shell.output`, `shell.stop`): Bash in disposable networkless containers of this pulled image |
| `--shell-seconds N` | Per-command shell limit, up to 3,600 (default 120); also the limit for each background job |
| `--seat-review` | Second-opinion review: a fresh read-only reviewer on the same model must pass an open seat's finished work before it is accepted (extra model turns) |
| `--web-fetch` | Offer `web.fetch`: one public `https://` page as text; every fetch waits for your approval with the exact URL shown (needs the `search` extra) |
| `--checkpoint-dir DIR` | Keep workspace checkpoints in this private folder outside the workspace: each open-seat task saves its start, the seat gets `checkpoint.save`, `checkpoint.list` and `checkpoint.restore`, and `xenteck checkpoints TASK` / `xenteck rewind TASK [N]` let you roll a task's workspace back |
| `--seat-mcp FILE` | Offer the MCP peer tools listed in this private operator file outside the workspace (see below); each call needs approval unless the file marks the tool `allow` |

Start a task with `start --open-seat` on the CLI, or `"open_seat": true` in
`POST /tasks`, to let it work inside its workspace without per-action
approval. Every process that runs a task (start, resume, worker, web, TUI)
must pass the same budget flags, because budgets are launch settings.
The same goes for `--seat-review`: a task started with it and resumed
without it fails ("seat review is not configured in this runtime") instead
of skipping its review.

The runtime only ever talks to Ollama on `127.0.0.1`. Do not expose Ollama's
port on the public internet; use one of the two layouts below.

## Layout A: everything on the rented host (recommended)

The model, the runtime and the workspace sit on one machine. This also gives
the seat Docker, which the shell tool will need.

```bash
# Ubuntu 24.04 with an NVIDIA GPU and driver (most GPU images ship the driver)
sudo apt-get update && sudo apt-get install -y git docker.io python3-pip
sudo usermod -aG docker "$USER"   # log out and back in afterwards
# Install Ollama from https://ollama.com/download/linux (read the script before running it)
python3 -m pip install --user 'uv==0.13.9'
git clone https://github.com/ShaunandDavid/Xenteck-runtime.git && cd Xenteck-runtime
git checkout claude/runtime-build
uv sync --locked --all-extras
PYTHONPATH=src uv run --locked python -m unittest discover -s tests -p 'test_seat_*.py' -v
ollama pull MODEL_LABEL
mkdir -p ~/seat-work ~/seat-state
docker pull python:3.12-slim   # or any image with the project's toolchain
SHELL_IMAGE="$(docker image inspect --format '{{index .RepoDigests 0}}' python:3.12-slim)"
uv run --locked xenteck --db ~/seat-state/ledger.sqlite --workspace ~/seat-work \
  --local-model MODEL_LABEL --seat-budget open --shell-image "$SHELL_IMAGE" \
  start --open-seat "Your task"
```

## Layout B: runtime here, model on the rented host

Keep the ledger and workspace on this machine and borrow only the GPU.

```bash
# On the rented host: install Ollama and pull the model; leave it on 127.0.0.1:11434
ollama pull MODEL_LABEL
# On this machine: forward a local port to the host's Ollama and keep it open
ssh -N -L 11500:127.0.0.1:11434 USER@RENTED_HOST
# In another terminal on this machine
xenteck --db STATE --workspace WORK --local-model MODEL_LABEL --model-port 11500 \
  --seat-budget open start --open-seat "Your task"
```

To flip back to a model on this machine, drop `--model-port`. To hand a
running task to a different model, stop it between runs and use
`xenteck reseat TASK PROFILE`.

## The shell

`shell.run` runs one Bash command per call in a fresh container: the
workspace is mounted read-write at `/workspace`, `.git` is read-only,
`.env`, `.ssh`, `.aws` and `.codex` at the workspace root are hidden (nested
copies are not), there is no network, and
the container runs as the runtime's own user. The runtime refuses to start
the shell as root, so create an ordinary user on the rented box. Commands
cannot install packages from the internet; bake the toolchain into the image.
An open seat allows 1,000 model turns by default (`--max-turns`, up to
10,000). Pass the same `--shell-image` to `resume` and `worker`: a task resumed
without it has no `shell.run`, and a queued shell call is denied.

## Before the first rented run

- Pick the model during tryouts; this guide does not choose one.
- Each model has its own maximum context. The open budget asks Ollama for
  about 109k tokens of context and 16k of output; a model with a smaller
  window is limited by Ollama.
- Keep secrets and production credentials off the rented host.

## Seat MCP peers

`--seat-mcp FILE` names a JSON file the operator writes, outside the
workspace and writable only by its owner:

```json
{"version": 1, "peers": {"notes": {
  "command": "/opt/peers/venv/bin/python",
  "args": ["-m", "notes_server"],
  "timeout": 8,
  "tools": {"lookup": {
    "description": "Look up a term in the team notes",
    "arguments": {"term": 64},
    "pin": "<sha256 from inspect>",
    "risk": "ask"}}}}}
```

The seat sees `mcp.notes.lookup` with only this description and these
string arguments (each with its maximum length). Get the pin, without calling
anything, with `python -m xenteck.seat_mcp inspect FILE notes lookup`, read
the schema it prints, and copy its `input_schema_sha256`. If the peer later
advertises a different schema, lists the tool twice or drops it, the call is
refused before it is sent. `risk` is `ask` by default (every call waits for
operator approval, even in an open seat); `allow` lets the seat call it
freely. The file must be yours and writable only by you; the command must be
owned by you or root and not world-writable. If the interpreter belongs to
another account (a shared tool cache), point `command` at a two-line wrapper
you own: `#!/bin/sh` then `exec /path/to/python "$@"`. `cwd` defaults to the
file's folder; `env` is not accepted. Every
process that runs the task must pass the same `--seat-mcp`.

## Checkpoints and rewind

With `--checkpoint-dir DIR`, every open-seat task saves checkpoint 0
("start") before its first turn, and the seat can save named checkpoints and
restore any of them. You can list a task's checkpoints with
`xenteck ... checkpoints TASK` and put its workspace back with
`xenteck ... rewind TASK [N]` (N defaults to 0, the start). A rewind is
refused while a worker is running the task, and is allowed during a hold, as
your own recovery step. Rewinding puts files back; it does not change what the
seat remembers of its turns, so tell it what you rewound if you resume it.
Checkpoints cover visible files and links; `.git`, `.env`, `.env.*`, `.aws`,
`.ssh` and `.codex` are never saved or touched. Limits: 20,000 entries,
256 MB per checkpoint, 64 MB per file, 200 checkpoints per task; a workspace
over the limit fails the task before its first turn rather than running
without a start checkpoint.

## Small and CPU-only hosts

The open budget asks the model host for a window of about 109k tokens, which
needs far more memory than a small machine has (Ollama answers with an
out-of-memory error). Cap it with `--model-context`. On a 6 GB, CPU-only WSL
box, `qwen3:4b` fits at 16,384 tokens; 32,768 does not. The runtime then
shrinks the history, tool-result and output budgets to fit the window after
the offered tool schemas, and checks every request before sending it: a
request that would not fit fails as `provider failed: ProviderLimit: request
needs about N tokens, over the W-token model window`, because Ollama would
otherwise cut the prompt silently and could drop the system prompt or tools.

A reasoning model on a CPU writes thousands of tokens per turn: measured on
2026-12-11, one `qwen3:4b` turn took 359 s (39 s reading a 1,649-token prompt,
285 s writing 1,791 tokens at about 6 tokens/s), past the open budget's 300 s
call limit. This build of `qwen3:4b` reasons even with thinking turned off.
Raise the call limit with `--model-seconds` and the run limit with
`--wall-seconds`, for example:

```
xenteck --db STATE --workspace WORK --local-model qwen3:4b --seat-budget open \
  --model-context 16384 --model-seconds 1200 --wall-seconds 10800 start --open-seat "..."
```

## Layout C: solid room on a rented machine

Status: **Unverified.** No real room machine has been set up from these steps
yet; renting one is Grandpa's decision, and nothing here rents anything. The
same steps on one machine (a second account behind a real sshd, network
closed: `scripts/test_room.sh`) are Integration-tested, and so are the four
`xenteck room` commands below (TEST_MATRIX, "Room lifecycle").

In the solid room (`docs/SOLID_ROOM.md`) the seat's shell, file, Git, install,
browser and MCP tools run on a separate Linux machine, the room, as an
ordinary account; the engine, ledger, hold store, keys and model stay on your
machine, the bench. The bench reaches the room over SSH with a pinned host key
and its own key only.

**What it costs (named, not incurred).** A rented machine is billed by its
provider for as long as it exists (often by the hour or month), plus any
traffic, snapshots or extra disk the provider charges for. The provider's own
price list is the only source for the amount. Nothing in this guide creates,
resizes or pays for anything; Grandpa rents the machine.

**The room machine.** A fresh Ubuntu LTS server (24.04 or newer: the room's
`/usr/bin/python3` must be 3.11 or newer), with at least 2 GB of memory and
10 GB of free disk. Use it for nothing else: rooms are disposable, and a
program that breaks the room's kernel owns the room. Put no keys, ledgers or
hold stores on it.

1. On the bench, make the bench's own key for the room (it never leaves the
   bench) and keep the room's files together, outside any workspace:

   ```
   install -d -m 700 ~/.xenteck/room
   ssh-keygen -q -t ed25519 -N '' -C xenteck-bench -f ~/.xenteck/room/client
   cat ~/.xenteck/room/client.pub
   ```

2. On the room machine, as root (the provider's console or your own admin
   login), install what the seat uses: Python with pip, Git, Bash, Node and
   PowerShell (the seat's four languages), Google Chrome for `browser.open`,
   and nftables for the network rule below:

   ```
   apt-get update
   apt-get install -y --no-install-recommends openssh-server python3 python3-pip git bash \
     nodejs ca-certificates wget nftables
   . /etc/os-release
   wget -q "https://packages.microsoft.com/config/ubuntu/$VERSION_ID/packages-microsoft-prod.deb" -O /tmp/ms.deb
   dpkg -i /tmp/ms.deb && apt-get update && apt-get install -y --no-install-recommends powershell
   wget -q https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -O /tmp/chrome.deb
   apt-get install -y /tmp/chrome.deb
   ```

   Ubuntu's own `chromium` package is a snap; a snap browser on the room is
   Unverified. The room's languages and browser come only from this step.
   The solid scoreboard's row 2 asks the room account itself to run
   `python3`, `node`, `bash` and `pwsh` by name on its PATH and names any it
   cannot; `xenteck room check` reports `node` and `pwsh` as optional.

3. Still as root, make the room account: an ordinary account (never root),
   no password, the bench's public key only:

   ```
   useradd --create-home --shell /bin/bash seatroom
   usermod -p '*' seatroom
   install -d -m 700 -o seatroom -g seatroom /home/seatroom/.ssh
   printf '%s\n' 'ssh-ed25519 AAAA...the line client.pub printed... xenteck-bench' \
     > /home/seatroom/.ssh/authorized_keys
   chown seatroom:seatroom /home/seatroom/.ssh/authorized_keys
   chmod 600 /home/seatroom/.ssh/authorized_keys
   ```

4. Still as root, let SSH accept keys only, and give the room account no
   forwarding, tunnels or terminal:

   ```
   cat > /etc/ssh/sshd_config.d/10-xenteck-room.conf <<'SSHD'
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   Match User seatroom
       AllowTcpForwarding no
       AllowStreamLocalForwarding no
       AllowAgentForwarding no
       X11Forwarding no
       PermitTunnel no
       PermitTTY no
       PermitUserRC no
   SSHD
   sshd -t && systemctl reload ssh
   ```

5. Close the room account's network (P7): follow "The solid room's network"
   below with `ROOM_USER` set to `seatroom`. The bench's room check refuses a
   room whose settings say `"network": "closed"` until that holds.

6. Read the room's host key on the room machine itself (the provider's console,
   not over the network you are about to trust), and pin it on the bench:

   ```
   cat /etc/ssh/ssh_host_ed25519_key.pub          # on the room machine
   printf '%s %s\n' ROOM_IP 'ssh-ed25519 AAAA...that key...' > ~/.xenteck/room/known-host   # on the bench
   ```

   Use `[ROOM_IP]:PORT` instead of `ROOM_IP` if SSH listens on a port other
   than 22.

7. On the bench, write the room's settings file (private, outside any
   workspace):

   ```
   cat > ~/.xenteck/room/room.json <<JSON
   {"host": "ROOM_IP", "port": 22, "user": "seatroom",
    "known_hosts": "$HOME/.xenteck/room/known-host", "identity": "$HOME/.xenteck/room/client",
    "network": "closed", "workspace": "workspace"}
   JSON
   chmod 600 ~/.xenteck/room/room.json
   ```

   Add `"gateway": {...}` as shown in "The solid room's network" to let the
   seat's shell reach listed hosts.

8. On the bench, check the room. Every required line must say `ok`; the
   command exits 0 only then:

   ```
   xenteck room check --seat-room ~/.xenteck/room/room.json
   ```

**Each task.** Seed the room's empty workspace with your checkout's branch
(sent as a Git bundle, checked out by the room's Git), run the seat with
`--seat-room`, bring the workspace back as data into a new folder if you want
it (no `.git`, links or special files; Git work comes back through the seat's
pull request), and empty the room for the next task:

```
xenteck room seed  --seat-room ~/.xenteck/room/room.json --workspace ~/work/project
xenteck --db ~/.xenteck/state.sqlite --workspace ~/work/project --seat-room ~/.xenteck/room/room.json \
  --git-read --seat-budget open start --open-seat "..."
xenteck room fetch --seat-room ~/.xenteck/room/room.json --into ~/.xenteck/fetched/task-1
xenteck room reset --seat-room ~/.xenteck/room/room.json
```

`room reset` refuses while a job of the seat still runs on the room.

**MCP peers on the room.** With `--seat-room`, the `--seat-mcp` file names
each peer's command, arguments and `cwd` (default `/`) as paths on the room.
The room refuses a peer its own account could change, so install peers as
root, for example under `/opt/xenteck-peers` (owned by root, not writable by
others), and get each pin with
`python -m xenteck.seat_mcp inspect FILE PEER TOOL --seat-room ~/.xenteck/room/room.json`.
A room's `python3` has no MCP SDK unless you install one there for the peer.

**Browser on the room.** Pass `--seat-browser /usr/bin/google-chrome` (the path
on the room) with `--seat-room`.

## The solid room's network

Status: **Unverified.** Nothing here has run on a real room machine yet;
renting one is Grandpa's decision. The one-machine test room
(`scripts/test_room.sh`) closes its account's network the same way with an
iptables owner match, and that is Integration-tested (TEST_MATRIX, "The
allow-list gateway"). The rest of the room's setup is "Layout C" above.

In the solid room the seat's programs reach the network only through the
bench's allow-list gateway (`docs/SOLID_ROOM.md`, "The allow-list gateway").
The room's settings file names it:

```
"network": "closed",
"gateway": {"listen": "BENCH_IP", "port": 3128, "allow": ["pypi.org", "*.pythonhosted.org"]}
```

`BENCH_IP` is an address of the bench that the room machine can reach (a
private network or VPN between the two is best). On the room machine, as
root, let the room account (`ROOM_USER`) send only loopback traffic, replies on
connections made to it (its SSH sessions), and new connections to the
gateway; drop everything else it sends, on IPv4 and IPv6:

```
cat > /etc/nftables.d/xenteck-room.nft <<'NFT'
table inet xenteck_room {
  chain out {
    type filter hook output priority 0; policy accept;
    meta skuid "ROOM_USER" oif "lo" accept
    meta skuid "ROOM_USER" ct state established,related accept
    meta skuid "ROOM_USER" ip daddr BENCH_IP tcp dport 3128 accept
    meta skuid "ROOM_USER" drop
  }
}
NFT
nft -f /etc/nftables.d/xenteck-room.nft
```

Include the file from `/etc/nftables.conf` and enable the `nftables` service
so it survives a reboot. Before every use the bench's room check sends one UDP
datagram from the room account to a documentation address; only a refusal by
this firewall counts as closed, so a room without it is refused.

On the bench, accept connections to the gateway's port only from the room
machine's address. The gateway refuses any request without a live task key
and records it, but it should not be reachable from anywhere else.

What this does not cover: what a program sends to a host the operator listed
(the gateway sees only the host name and port); a room program that breaks the
room machine's kernel (it owns the room; rooms are disposable and hold no
keys, ledger or hold store).
