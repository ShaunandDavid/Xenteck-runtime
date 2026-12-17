# Internet for the light room's terminal, through the allow-list gateway

**Status: built on a branch, NOT LANDED, by Grandpa's word.** On 2026-12-17 at
9:56 AM Eastern he said: "hold off on internet for now or if its a pain in the
butt job maybe wire it up just dont ship" (decision
`runtime_light_room_internet_word_20261217`; run plan v8 item 18). This lives
on the branch `opus/light-gateway` with a draft pull request titled
"NOT SHIPPED: ...". It is not on `claude/runtime-build`. Landing it needs a new
word from Grandpa.

## What it is

Without this setting nothing changes: the light room's containers run with
`--network=none`, byte for byte as before, and the shell's scope stays
`shell:run`.

With it, the operator opts in with `--shell-gateway FILE` (only with
`--shell-image`; the solid room keeps its gateway in its room settings):

- The containers a task starts join an **internal Docker network** the operator
  made. An internal network has no route out of this machine.
- The **allow-list gateway** (`src/xenteck/gateway.py`, the solid room's,
  unchanged) listens on that network's own bridge address on this machine:
  per-task key, listed host names only, port 443, public addresses only, every
  request a `network` event in the task's ledger, refused while the governance
  hold is in effect, the task's key revoked and every tunnel of it closed when
  the task's run ends. There is no second gateway.
- Each container gets its task's proxy URL (`https_proxy`, `http_proxy`, their
  capital forms, and `no_proxy` for loopback) through an `--env-file` in the
  container's private client folder, never on a command line.
- `deps.install` never joins the network (it installs from the operator's
  wheelhouse with no index, as before).
- The shell's scope becomes `shell:gateway`, which is **not**
  workspace-internal (`policy.py`), so an open seat asks the operator before
  each command that runs. Reading and stopping a job ask nothing, as before.
- Before the first container joins the network, the runtime checks it: it must
  be a bridge network marked internal with one IPv4 bridge address; then one
  probe container on the network tries every TCP port this machine listens on
  for that address (wildcard listeners and ones on the bridge address), except
  the gateway's own. If any answers, the shell refuses to run and names the
  ports.

## Setting it up (Linux, Docker running on this machine)

1. Make the network, once, with a fixed bridge name so the firewall rule can
   name it:

   ```
   docker network create --internal -o com.docker.network.bridge.name=xtgw0 xenteck-gateway
   ```

2. Close this machine to that network except the gateway's port (pick a free
   port, here 3128), as root:

   ```
   iptables -I INPUT -i xtgw0 -j REJECT
   iptables -I INPUT -i xtgw0 -p tcp --dport 3128 -j ACCEPT
   ```

   Without this rule, any service on this machine that listens on every
   address (SSH, a database, the runtime's own API) is reachable from the
   containers; the runtime's probe finds those and refuses to run.

3. The private settings file, outside the workspace, mode 600:

   ```
   {"network": "xenteck-gateway", "port": 3128, "allow": ["pypi.org", "files.pythonhosted.org"]}
   ```

4. Start the seat with `--shell-image ... --shell-gateway /path/to/that/file`.

## What it does not promise

- It does not look inside the TLS tunnel: a listed host can be sent anything
  the seat's programs write. Listing a host is the operator's choice each time.
- The probe checks TCP listeners of this machine at the moment of the check,
  not UDP and not services started later; the firewall rule above is what
  holds for those.
- Docker Desktop and rootless Docker put the bridge in a separate virtual
  machine or namespace: the gateway cannot listen there and the shell refuses.
  Unverified on any machine but a hosted CI runner.
- No claim of absolute security.

## Evidence

`tests/test_light_gateway.py`: settings, network and listener checks, the
container's command line with and without the setting, the scope and the
working brief, and the CLI option run everywhere (Fixture-tested); the real
pass line runs in the CI sandbox job against real Docker, an internal network
and the firewall rule above (see TEST_MATRIX "Light room gateway").
