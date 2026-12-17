# The solid room

Status: **built through A10 (2026-12-17), on one machine**. This note fixes
the rules the solid room is built to, the order it was built in, and how each
part is labelled; each part has its own tests and its own status label in
`docs/TEST_MATRIX.md`. Built and landed through green hosted CI: the room
channel (A2), the solid shell (A3), the solid files (A4), the solid
scoreboard (A5, 16 of 16), Git and dependencies on the room (A6), the
allow-list gateway (A7), the browser (A8), MCP peers and skills (A9), and the
room lifecycle with the host guide (A10); each has its section below. They are
Integration-tested on one machine (a second ordinary account behind a real
sshd); two real machines are Unverified until a room machine is rented. A seat
tool that runs a program or touches a file and has no room version refuses in
the solid room (P5).

Ruling: `runtime_solid_room_ruling_20261216` (2026-12-16), recorded with
Grandpa's words in [DECISIONS.md](DECISIONS.md#the-solid-room-one-runtime-two-rooms-2026-12-16).
Work order: the run plan, version 7, items A1 to A10.

## One runtime, two rooms

The seat is one runtime: one engine, one broker, one ledger, one governance
hold, one set of tools. What changes is the room the seat's programs run in.

- **Light room** (the default). The seat's shell runs
  in a throwaway Docker container on the operator's machine: no network,
  read-only root, every capability dropped, the task's workspace mounted in.
  The seat's other tools run on the operator's machine itself, each behind
  its own wall: the file tools inside the engine process, confined to the
  workspace; git in a clone with configuration, hooks and transports off
  (`src/xenteck/seat_git.py`); the browser as a headless Chromium with no
  network of its own (`src/xenteck/seat_browser.py`); MCP peers as host
  programs the operator listed (`src/xenteck/seat_mcp.py`).
  See [SANDBOX.md](SANDBOX.md) and the seat scoreboard
  ([SEAT_SCOREBOARD.md](SEAT_SCOREBOARD.md)). Nothing here weakens it.
- **Solid room** (`--seat-room FILE`). A whole separate Linux machine is the room.
  The seat gets an ordinary user account, a full shell and real tools on it.
  The engine, broker, ledger, hold store and signing keys stay on the
  operator's machine, the **bench**, which the room cannot reach.

The solid room is not a fork of this runtime and not a fork of any other
agent runtime. It is a second backend behind the same tools.

## The picture

```
  BENCH (the operator's machine)                 ROOM (a separate Linux machine)
  ------------------------------                 -------------------------------
  model calls                                    an ordinary user account (not root)
  engine, broker, approvals                      the task's workspace folder
  ledger, memory                                 the seat's programs:
  governance hold store and keys    --- SSH --->   shell, file tools, git,
  allow-list gateway (A7)           <-- data ---   dependency installs,
                                                    browser, local MCP peers
                                                 no outbound network except
                                                 through the bench's gateway
```

The arrow from the bench is the only way in: the system OpenSSH client with a
pinned host key. What comes back is data (command output, file contents,
bundles), never something the bench runs.

## The room channel (A2)

`src/xenteck/room_channel.py` is the only way the bench reaches the room.

- **Settings.** `RoomSettings`: host, port, account, known-hosts file and
  identity file, read from the operator's private JSON file. Root is refused;
  a loopback host is refused unless the settings mark a test room; the key
  files must be the operator's own plain files, the identity readable by no
  one else.
- **Transport.** Every call is one run of `/usr/bin/ssh` with
  `ssh_rehearsal.pinned_options` plus no forwarding of any kind, no local
  command, no terminal and keep-alives. On the room it runs one Python
  program (`HELPER`) under `/usr/bin/python3 -I -S`, sent on standard input
  with each call. The bench reads one JSON line back and runs nothing the room
  sends.
- **Who the room is.** Before the first command, `check()` asks the room for
  its account and boot id and refuses root, the bench's own account on the
  bench's own machine, and the bench's own machine unless it is a test room.
- **Jobs.** A command runs under a supervisor on the room: `bash -c` in its own
  process group, a fixed environment, the room's workspace folder as working
  directory. The supervisor is the subreaper of everything the job starts and,
  when the job ends, times out or is stopped, kills every process of the job:
  its group, its session and every descendant, including ones that called
  `setsid` or were orphaned. Ending the main command ends its background
  children too, as the light room's container does. The room enforces the
  timeout itself. Standard input, output read from an offset (at most 8 MiB of
  unread output is kept on the room; what is dropped is counted as a gap and
  reaches the bench's `Capture` as omitted bytes), stop and forget are each
  their own call.
- **Files.** One file of at most 8 MiB to or from the room's workspace, by a
  relative path of plain names, never following a symbolic link; a path that
  is a link or a folder is refused.
- **Refusals.** A wrong host key, an unpinned host and a refused client key
  each raise `RoomRefused` with their own sentence before anything runs.
- **The room's word.** What the room says about itself (its account, its boot
  id, a job's status) is the room account's word. It protects against a
  misconfigured bench, not against a room account turned against the channel:
  a room machine must keep that account's login shell `/bin/sh` (which reads
  no startup file for a command), its authorized keys outside its home, and
  `PermitUserRC no` and `PermitUserEnvironment no` in sshd (A10's host guide;
  `scripts/test_room.sh` does all of this for the test room).

Tested by `tests/test_room_channel.py`. The test room for it (and for later
parts) is made by `sudo bash scripts/test_room.sh up DIR BENCH_USER`: a second
ordinary account, `xtroom`, behind its own sshd on loopback, keys pinned, its
side of the keys under `/etc/xenteck-test-room` owned by root.

## The solid shell (A3)

- **One setting picks the room (P1).** `--seat-room FILE` (shared by the CLI,
  the terminal and the web API through `add_seat_options`) names the operator's
  private room settings file. With it, the seat's shell is the solid shell;
  `--shell-image`, `--shell-runtime` and `--seat-packages` belong to the light
  room and are refused alongside it. Without it, nothing changes. The settings
  file and both key files must sit outside the workspace.
- **The same tools (P9).** `shell.run`, `shell.start`, `shell.output`,
  `shell.input` and `shell.stop` keep the light shell's names, fields, limits,
  risks and time limits; jobs belong to their task, at most four at a time, and
  all are stopped when the task's run ends. Only the descriptions and the scope
  differ.
- **Never on the bench, no fallback (P4, P5).** Every other tool that runs a
  program or touches a file keeps its name and fields, says in its description
  that it is not available in the solid room yet, and refuses every call with
  the error `NoSolidRoomVersionYet`: skills, checkpoints, MCP peers and the
  Python use tool. (The file tools and `file.find` did too until A4, Git, the
  forge and `deps.install` until A6, and the browser until A8; see "The solid
  files", "The solid Git tools" and "The browser on the room".)
  `plan.update`, memory, `web.fetch` and `web.search` stay on the bench (they
  neither run a program nor touch a file); subagents use the same refusing
  catalog as their parent.
- **Asking.** The light shell's commands have no network, which is why an open
  seat runs them without asking. A room settings file may say
  `"network": "closed"`: the operator states that the room account has no
  outbound network beyond its own loopback, and before the room is used
  `check()` has the room send one UDP datagram to a documentation address
  nobody routes; only a refusal by the room's own firewall (EPERM or EACCES)
  counts as closed, and anything else refuses the room. Such a room's shell has
  scope `shell:room-closed`, which an open seat runs without asking. A room
  that makes no claim has scope `shell:room`, so every command and every input
  asks. (A run that stops to ask ends the task's background jobs, as in the
  light room's standard seat.) With no gateway configured, "closed" means
  nothing out at all; with one, it means nothing out except through the
  gateway (A7, below).
- **The hold reaches the room (P8).** A hold that lands while the seat works
  cancels the call as before; the call's job on the room is stopped with every
  process it started before the call returns, and the task's background jobs
  are stopped when its run ends. When the room does not confirm a stop, the
  call raises `RoomUnconfirmed` (outcome unknown), so the lease stays unverified
  for signed review, as for an unconfirmed container. Just before a command or
  input is sent, the hold is checked again.
- **The test room** (`scripts/test_room.sh`) closes the room account's network
  with an owner-match firewall rule (`DROP` for everything but loopback) and
  writes `XENTECK_TEST_ROOM_NETWORK=closed`.

## The solid files (A4)

- **The same tools, the same rules, by construction (P9).** In the solid room
  `file.read`, `file.search`, `file.diff`, `file.patch`, `file.write`,
  `file.move`, `file.delete` (B4), `file.list`, `file.grep`, `file.rank`, `file.rank_language`, `file.line`,
  `file.page`, `python.symbols`, `python.imports` and `file.find` keep the light
  room's names, descriptions, fields, scopes and risks
  (`src/xenteck/solid_files.py`). They act on the room's workspace folder as
  the room's account. Each call sends the light room's own file code
  (`workspace.py` and the standard-library-only modules it uses, plus
  `seat_find.py`, about 43 KB, compressed) to the room helper's `files`
  operation, which loads it from memory under the room's
  `/usr/bin/python3 -I -S`, builds the light room's `Workspace` on the room's
  workspace folder and runs the tool's own handler there. So the room refuses
  exactly what the light room refuses (parent and absolute paths, NUL, links,
  hard-linked files, `.env`, `.git`, `.ssh`, `.aws`, `.codex`, read-only
  prefixes), with the same limits, and the light room's edit check runs on what
  was written. Nothing is installed or cached on the room. The room's Python
  must be 3.11 or newer (the edit check reads TOML); an older one says so and
  runs nothing.
- **Never on the bench, no fallback (P4, P5).** When the room is not
  configured, not reachable or refused, the tool fails and nothing is read or
  written anywhere; a file that exists only in the bench's workspace is not
  found.
- **The room's answer is data.** The bench parses one JSON line and runs
  nothing it sends. A tool's own refusal comes back as the light room's
  built-in exception class (`ValueError`, `FileNotFoundError` and the others
  listed in `RAISED`), so the record shows the same error code in both rooms;
  any other class name becomes `RoomError`, so a room can never raise the
  engine's own hold or cancellation exceptions on the bench.
- **The hold (P8).** The hold is checked just before each call is sent. A write
  (`file.write`, `file.patch`, `file.move`, `file.delete`) whose call was sent but whose answer never came
  may have landed: it raises `RoomUnconfirmed` (outcome unknown), so the engine
  keeps its lease unverified for signed review.
- **Time.** Each tool's time limit is the light one plus 30 seconds for the SSH
  round trip to another machine; a reply is at most 1 MiB.
- **Tests.** `tests/test_solid_files.py` (the wiring without a room, the
  helper's `files` operation on this account, and the seat against the test
  room) and `tests/test_file_wall.py`, whose `BothRoomsFileWall` works the same
  25 hostile paths against the light room and against the solid room (planted
  on the room machine, with a separate planted copy on the bench that no call
  may reach) and prints this item's pass line. The acceptance check's file part
  now reads in the room too.

## The solid scoreboard (A5)

`docs/SEAT_SCOREBOARD_SOLID.md`, generated by `python tests/seat_acceptance.py
--solid --write` against a test room, and checked by
`tests/test_seat_acceptance.py` (`SolidScoreboard`) in the CI test job's room
step against a second account and a real sshd on the runner. The sixteen
probes are the light board's own; every seat is built as `--seat-room` builds
it, each row in its own folder on the room (removed afterwards), and a row that
looks at the workspace reads the room's (`Rig.text`, `Rig.plant`). Row 1's wall
part in the solid room is "the room's own ordinary account, not the bench's,
with the room's network closed" instead of the container's launch flags; row
2 asks the room account itself, over the room channel, to run python3, node,
bash and pwsh by name under the room's PATH, and passes only when all four
printed the answer each computed (plan v8 item 17; until then it read the host
guide's Layout C and passed on a room with no pwsh). A language the room
cannot run makes row 2 PARTIAL and is named.
Rows whose tools have no room version yet (`ROOM_PENDING`) are PARTIAL with
that reason, never PASS; the list is empty since A10, and row 11 left it with A9 and passes only when the MCP
peer answered as the room's account. Rows 8 and 9 pass since A6
landed: each solid row's room workspace is seeded from the bench's checkout
first (`Rig.enter`), as the operator does, and the operator's wheelhouse is
offered in both rooms. Row 10 passes in the solid room only when the browser
started on the room as the room's account (A8). The light scoreboard is
unchanged.

## The allow-list gateway (A7)

`src/xenteck/gateway.py`: the only way the room's programs reach the network
(P7), the rule taken from Codex: nothing goes out unless the operator switches
it on, and then only to the hosts listed.

- **Settings.** The room's settings file may carry
  `"gateway": {"listen": "BENCH-IP", "port": 3128, "allow": ["pypi.org",
  "*.pythonhosted.org"]}`. `listen` is one IP address of the bench that the
  room can reach (port 0 picks a free port); `allow` lists host names, exactly,
  or `*.` and a name for the names under it (not the name itself); an empty
  list allows nothing. A gateway needs `"network": "closed"` (otherwise the
  room's programs could go around it), and a gateway on the bench's loopback is
  only for a test room.
- **What it serves.** An HTTPS `CONNECT` proxy on the bench, standard library
  only. A request must carry a live key of one task; must be `CONNECT` (405
  otherwise); must not come after a governance hold that the task's grant
  predates; must name a listed host name (an IP address is refused) on port
  443. The bench resolves the name once and every address must be public, by
  the same rule as `web.fetch` (no loopback, private, link-local, metadata,
  multicast, reserved or unspecified address; an IPv4-mapped address is judged
  by its IPv4 form); the tunnel goes to that checked address.
- **The record.** Every request, allowed or refused, is a `network` event in
  the ledger of the task whose key came with it, and an allowed tunnel's end
  is one more, with the bytes each way. An allowed request is recorded before
  its tunnel opens; if it cannot be recorded it is refused. A request without
  a live key cannot be tied to one task: it is recorded, marked not
  attributed, on each task that holds a key at that moment (one task tree per
  room, P6), or counted on the gateway when none does. The model's view of the
  task ignores these events.
- **Keys.** The solid shell starts every job of a task with that task's
  gateway URL in `https_proxy` and `http_proxy` (the room's own loopback left
  out in `no_proxy`); the URL travels to the room on standard input, never on a
  command line. When the task's run ends (finished, held, cancelled, waiting),
  its key is revoked and every tunnel of it is closed, before its jobs are
  stopped. A job started outside a task gets no proxy, so no network.
- **Asking.** A room with a gateway keeps the closed room's scope: an open seat
  runs its commands without asking, and they may reach the listed hosts. The
  operator's list is the switch (the decision is recorded in
  [DECISIONS.md](DECISIONS.md#the-allow-list-gateway-2026-12-17-run-plan-v7-a7)).
- **The brief.** The solid shell's room line names the gateway and up to six
  of the listed hosts.
- **What it does not do.** It does not look inside the tunnel: listing a host
  lets the room's programs send that host anything. It does not keep a room
  machine from going around it; that is the room's firewall, written in
  [SEAT_HOST.md](SEAT_HOST.md#the-solid-rooms-network) and Unverified until a
  real room exists. On the one-machine test room, the room account's loopback
  is open, so a room program could reach a server on the bench's loopback
  directly; a real room is another machine.

Tested by `tests/test_gateway.py` (TEST_MATRIX, "The allow-list gateway").

## The solid Git tools (A6, part 1)

- **The same tools, the same rules, by construction (P9).** In the solid room
  `git.tracked`, `git.history`, `git.inspect`, `git.worktree`, `git.commit` and
  `forge.pull_request` keep the light room's names, descriptions, fields,
  scopes and risks (`src/xenteck/solid_git.py`). Git runs on the room, as the
  room's account, with the room's own Git at `/usr/bin/git`, in the room's
  workspace (P3). As with the files, each call sends the light room's own code
  (the file modules plus `repository.py`, `seat_git.py` and `local_paths.py`,
  standard library only) to the room helper's `files` operation, which builds
  the light room's `Repository` and `SeatGit` there. So the room keeps the light
  room's Git rules: Git metadata must be ordinary local files, the checkout's
  configuration must pass the read tools' allowlist (a clone whose hooks,
  filters or external `.git` were tampered with is refused), and Git runs with
  no system or global configuration, hooks off, no credential helper and no
  transport but local files.
- **Seeding goes as data.** The room's workspace starts empty. `solid_git.seed`
  (an operator step, not a seat tool; its command is A10's `room seed`) checks
  the operator's checkout with the light room's rules, has the bench's trusted
  Git write the current branch as one Git bundle (at most 8 MiB, the channel's
  file limit), puts it in the room's empty workspace, and the room's own Git
  checks it out there and removes the bundle. Only the operator's trusted Git
  runs on the bench, on the operator's own checkout.
- **The forge stays on the bench; the seat branch comes back as data.** The
  forge stands in for GitHub, whose keys would live on the bench, so it stays
  there. `forge.pull_request` asks the room for the seat branch and its base as
  one Git bundle (`git.export`, read only on the room, at most 8 MiB). The bench
  accepts it only if it holds exactly those two refs, with the seat branch at
  the commit the room named; opens it into a private staging repository inside
  the forge folder; checks every object there with `git fsck --strict` (Git
  before 2.46 does not check objects fetched from a bundle); then fetches the
  two refs into the forge with `fetch.fsckObjects`, without forcing and
  atomically (both refs move or neither does), and records the request as the
  light room does. Nothing in a bundle runs.
- **Never on the bench, no fallback (P4, P5).** When the room is not
  configured, not reachable or refused, a Git tool fails and nothing changes on
  the bench; a room without `/usr/bin/git` says so and runs nothing.
- **The hold (P8).** The hold is checked just before each call is sent, and
  again before a pull request changes the forge. `git.worktree` and
  `git.commit` change the room: a call sent whose answer never came raises
  `RoomUnconfirmed` (outcome unknown), so the engine keeps its lease for signed
  review. A room's refusal comes back as the light room's class (the built-in
  ones and `RepositoryError`); any other class becomes `RoomError`.
- **Time.** The light time limits plus 30 seconds; seeding and the export get
  180 seconds.
- **Tests.** `tests/test_solid_git.py`: the wiring without a room, the forge's
  intake of hostile bundles (another commit, an extra or missing ref, a bad base
  name, bytes that are not a bundle, a corrupt object, a rewrite of the forge's
  history: each refused, the forge unchanged), the helper's Git on this account,
  and the seat against the test room, which prints this item's pass line.

## Dependencies on the room (A6, part 2)

- **A room job's Python cache.** As the light container sends Python's bytecode
  cache to its own `/tmp`, every room job sends it to the job's own folder on
  the room (`PYTHONPYCACHEPREFIX`), removed with the job; a same-size edit in
  the same second then never runs stale code. Before this, solid scoreboard row
  7 could go PARTIAL on a fast runner.
- **The light tool's contract (P9).** With `--seat-room` and `--seat-packages
  DIR`, `deps.install` keeps the light tool's name, description, field, scope
  and risk: a package named in the operator's `DIR/allow.txt` (read with the
  light room's own rules), from the wheels in that private folder on the bench,
  into the workspace's `.seat-packages/python`, with no package index and no
  network. Every later `shell.run` and background job on the room finds it
  (the room job's `PYTHONPATH`, as the light container's).
- **The wheelhouse stays on the bench; its wheels go as data.** For each
  install every plain `*.whl` file of the operator's own in the folder (at most
  64 wheels and 32 MiB; the light room mounts the same whole folder read-only)
  is put in a fresh `.xenteck-wheels-...` folder in the room's workspace, the
  light room's own `pip install --no-index --find-links ... --target
  .seat-packages/python --upgrade NAME` runs there as a room job, and the
  folder is removed when pip ends (a pip killed at its time limit can leave it).
  A link or a file not the operator's own in the wheelhouse stops the install
  before anything is sent. The room needs `python3 -m pip` (Ubuntu's
  `python3-pip`; the host guide, A10, installs it).
- **Never on the bench.** A name not on the list, or not a package name, is
  refused before the room is asked. A room that cannot be reached changes
  nothing.
- **The hold (P8).** The hold is checked before the first wheel is sent and
  again before pip starts. A wheel whose upload got no answer raises
  `RoomUnconfirmed` (outcome unknown); pip runs as a room job, stopped with
  every process it started, as `shell.run` is.
- **Time.** The light limit plus 30 seconds for sending the wheels.
- **Tests.** `tests/test_solid_deps.py`: the wiring without a room and the seat
  against the test room (network closed), which prints this part's pass line.

## The browser on the room (A8)

`src/xenteck/solid_browser.py`: `browser.open` with Chromium running on the
room machine, never on the bench (P3, P4).

- **The same tool (P9).** The light room's `SeatBrowser` with one thing
  changed, where the browser process runs: same name, fields, scope
  (`web:browse`), risk (`ask`: the operator approves every page and sees its
  exact URL, open seat or not), description and result. The time limit is the
  light one plus 30 seconds for the SSH round trips.
- **Where it runs.** With `--seat-room`, `--seat-browser PATH` names the
  browser's absolute path on the room; the bench never looks for it there or
  starts it. Each start is one SSH connection running the room helper's
  `browser` operation as the room's account: the helper starts Chromium in a
  session of its own with the light room's own switches and a new private
  profile in `/tmp` (a short path: Chromium's singleton socket lives there and
  a socket path is at most 107 bytes), stays its parent and subreaper, and
  relays the browser's DevTools pipe over the connection: the bench's commands
  as they are, the browser's replies in frames. Its error output stays on the
  room; only the index of a known startup failure comes back, so the bench
  names a failed start with the light room's own sentences (and the light
  room's second start after a silent one).
- **The page's traffic is decided on the bench, as in the light room.** The
  browser has no network of its own (every host name resolves to nothing, all
  traffic goes to a proxy that does not exist, no WebRTC UDP around it), so
  every request the page makes is paused and handed to the runtime on the
  bench, which fetches a GET on the approved page's own origin itself, from the
  address checked before the browser started, and refuses and lists everything
  else. The room's network can stay closed: the browser needs none, and it does
  not use the task's gateway (that is for the seat's shell).
- **Ending it (P8).** The browser is a job on the room. When a page ends
  (read, refused, failed, timed out, cancelled or held), the bench closes its
  side; the room kills the browser and every process it started (its group,
  its session and every descendant while the helper lives) and removes its
  profile; then the bench has the room confirm with the job's stop that no
  process of it is left, and removes the job's folder (the job's `forget` also
  removes a profile the helper did not get to). If the room does not confirm
  it, the call raises `RoomUnconfirmed` (outcome unknown) and the engine keeps
  the lease for signed review. The hold is checked just before each start is
  sent and before every request the runtime fetches for the page. The room
  ends a browser by itself after the tool's time limit, and when the bench's
  side closes (a lost connection closes it too), so a bench that goes away
  leaves nothing running there.
- **What it does not change.** The light browser (`SeatBrowser`, the same code
  path, only split into overridable steps); the gateway; what the hold
  promises.
- **Not promised.** If the room helper itself is killed outright (only the
  room's own account or the kernel can), the job's stop finds the browser's
  processes by its group and session, not ones that left both: the same as a
  shell job whose supervisor died. A room's Chromium sandbox is the room's
  business; the room account is never root.

Tested by `tests/test_solid_browser.py` (TEST_MATRIX, "The browser on the
room").

## MCP peers and skills on the room (A9)

`src/xenteck/solid_mcp.py` and `src/xenteck/solid_skills.py`: the seat's local
MCP peers run on the room machine, never on the bench, and the project's skills
are read in the room's workspace (P3, P4). Solid scoreboard row 11.

- **The same tools (P9).** Every `mcp.<peer>.<tool>` keeps the light room's
  name, operator description, fields, scope (`mcp:<peer>`), risk (the operator
  approves each call unless the file marks the tool `allow`), input-schema pin
  and result; `skill.list` and `skill.load` keep theirs. The time limits are
  the light ones plus 30 seconds for the SSH round trips. Subagents and the
  reviewer never get MCP scopes, as in the light room.
- **Where a peer runs.** With `--seat-room`, the `--seat-mcp` file (still on
  the bench, private, outside the workspace) names each peer's command,
  arguments and working folder (default `/`) as paths on the room; the bench
  checks only their shape. Each call is one SSH connection running the room
  helper's `peer` operation as the room's account: the helper starts the peer
  in a session of its own with the minimal environment the MCP SDK gives a
  local peer, its error output on `/dev/null`, stays its parent and subreaper,
  and relays its standard input and output over the connection in the
  browser's frames. The bench speaks MCP over that relay with the SDK's own
  client session, and the light room's own contract code
  (`mcp_local.approved_call`) checks the arguments, bounds the listing, checks
  the pin and checks the hold again just before the call is sent.
- **The seat cannot rewrite the peer.** A light-room peer runs on the bench
  with the operator's trust, so its files must sit outside the workspace the
  seat can write. A room peer runs as the room's account, the same account as
  the seat's shell, so the room refuses to start one whose command, working
  folder or any argument naming an existing path that account could change:
  the path itself, a file's folder (a sibling module could be planted there),
  or any folder on the way, as written or through links (a folder such as
  `/tmp` counts only when its sticky bit does not protect the entry). In
  practice the peer lives in a folder owned by root or another account.
  `python -m xenteck.seat_mcp inspect FILE PEER TOOL --seat-room ROOM.json`
  lists a room peer's tool and pin the same way, calling nothing.
- **Ending it (P8).** The peer is a job on the room, for one call. When the
  call ends (answered, refused, failed, timed out, cancelled or held), the
  bench closes its side, the room kills the peer and every process it started,
  and the bench has the room confirm with the job's stop that none is left;
  otherwise the call raises `RoomUnconfirmed` (outcome unknown) and the engine
  keeps the lease for signed review. The room ends a peer by itself after its
  time limit plus 30 seconds.
- **Skills on two machines.** The project's `skills/` folder is in the
  workspace, which is the room's: `skill.list` and `skill.load` read it there
  with the light room's own skill code (`local_skills.py`, `seat_skills.py`,
  standard library only) sent to the room helper's `files` operation, as the
  file tools are. The operator's private skills (`--seat-skills`) stay on the
  bench, read there by the same code. The listing is the project's skills
  first, then the operator's, with the light room's collisions. A skill that
  is only in the bench's checkout is not the seat's and is not listed.
- **Network.** A peer gets no network from the bench: the room's own rules
  apply to it (P7). The task's gateway is for the seat's shell.
- **Not promised.** Only built-in exception classes cross back from the room
  for skills (as for the file tools); a room's refusal of a peer reaches the
  ledger as `RoomError` with no peer text. If the room helper itself is killed
  outright, the job's stop finds the peer's processes by its group and session,
  as for the browser.

Tested by `tests/test_solid_mcp.py` (TEST_MATRIX, "MCP peers and skills on
the room").

## Room lifecycle and the host guide (A10)

`src/xenteck/room_admin.py` (`xenteck room check|seed|fetch|reset`) and
`docs/SEAT_HOST.md`, "Layout C: solid room on a rented machine".

- **`room check`** reaches the room as the seat does (pinned host key, the
  bench's key only), then reports what the seat needs: an ordinary account,
  not root and not the bench's own; another machine than the bench unless the
  settings mark a test room; the network as the settings say (a room said to
  be closed must prove it); Python 3.11 or newer at `/usr/bin/python3`; Git at
  `/usr/bin/git`; bash; at least 1 GiB free; a usable workspace folder. Node
  and PowerShell are reported, not required. Exit 0 only when every required
  line holds. It changes nothing on the room.
- **`room seed`** makes the room's empty workspace a checkout of the bench
  checkout's branch (`solid_git.seed`: one Git bundle, checked out by the
  room's own Git). It refuses before sending anything when the room's
  workspace is not empty, and a seed the room refuses takes back the bundle it
  was sent.
- **`room fetch`** brings the room's workspace back as data: the room packs
  its regular files and folders into a gzip tar, leaving out `.git` anywhere,
  links and special files (at most 8 MiB compressed); the bench unpacks it
  into a NEW private folder, refusing any member that is not a plain file or
  folder with a plain relative name, bounded in count and size, with the tar
  "data" filter on top. Nothing in it runs on the bench. Git work comes back
  through the seat's pull request (the forge's checked bundle), not here.
- **`room reset`** empties the room's workspace between tasks (links removed,
  never followed) and refuses while any job of the seat still runs there.
- **These are the operator's own commands**, like the other standalone
  operator commands: they do not take the hold (Grandpa did not approve a hold
  on operator commands).
- **The host guide** gives the exact commands for a fresh Ubuntu machine: the
  four languages, Google Chrome, an ordinary room account with the bench's key
  only, SSH limited to keys with no forwarding for that account, the network
  rule (P7, nftables), pinning the host key read on the machine itself, the
  settings file, and the per-task seed / run / fetch / reset. The cost of a
  rented machine is named there, never incurred.

Tested by `tests/test_room_admin.py` (TEST_MATRIX, "Room lifecycle").

## The rules (P1 to P10)

These are pinned. Reopening any of them needs Grandpa.

1. **One setting picks the room.** With no setting, the light room, exactly as
   today.
2. **Key-pinned SSH, nothing else.** The bench reaches the room with the
   system OpenSSH client and the strict option set already used by
   `src/xenteck/ssh_rehearsal.py`: an empty config (`-F /dev/null`), the pinned
   ed25519 host key in its own known-hosts file and no global one, the named
   identity file only, no agent, no password or keyboard or host-based login,
   no proxy, no agent or X11 forwarding, no connection sharing, batch mode,
   a short connect timeout. Room host, port, user, known-hosts file and
   identity file are operator settings kept outside any workspace.
3. **Everything that runs a program or touches a file runs on the room.**
   Shell, file tools, git, dependency installs, the browser and local MCP
   peers. Model calls, the ledger, memory, approvals and the hold stay on the
   bench.
4. **Never on the bench.** The seat's shell and file tools never run directly
   on the machine the engine runs on. There is no "host" mode. If the room is
   not configured or not reachable, the seat refuses. In tests only, the room
   may be a different OS account on the same machine reached through a real
   sshd, and it is then marked as a test room.
5. **No fallback.** A seat tool that has no room version yet refuses in the
   solid room with a clear message. It never falls back to the bench and never
   falls back to the light room.
6. **An ordinary account, one task tree.** The room account is an ordinary
   user, not root. One task tree per room at a time in this version; child
   agents share their parent's room, each in its own folder.
7. **No network by default.** The room's shell has no outbound network except
   through the bench's allow-list gateway, and by default nothing is allowed.
   This is the network rule taken from Codex.
8. **The hold reaches the room unchanged.** After a hold commits, nothing of
   the seat runs on the room, and the same task resumes after signed
   clearance. Leases, generations and signatures work as today. The solid room
   changes where programs run, not what the hold promises.
9. **One seat.** Same tool names, same schemas, same limits and same ledger
   events in both rooms, so the scoreboard, the brief and the model see one
   seat.
10. **Honest labels.** Loopback SSH to a second account on a CI runner is
    Integration-tested on one machine. Two real machines stay Unverified until
    Grandpa rents one. There is no claim of absolute security (see below).

## What the solid room promises, and what it does not

Promised, once built and tested:

- The seat's programs run under the room account on the room, never under the
  bench account (P3, P4). Each tool part has a test that checks this.
- A wrong or missing host key, a wrong client key, or a room that is not
  configured stops the work before anything runs (P2, P4).
- A tool without a room version refuses instead of running elsewhere (P5).
- A hold stops the seat on the room and nothing of it runs there until signed
  clearance (P8).
- The room reaches the network only through the gateway, which records every
  allowed and refused request (P7). That the room machine itself cannot get
  around the gateway is enforced by its firewall, which is written in the host
  guide and stays Unverified until a real rented machine exists.

Not promised:

- **Absolute isolation.** A program that breaks the room machine's kernel owns
  the room. That is why the bench is a different machine and rooms are
  disposable: the room holds no keys, no ledger and no hold store.
- **Anything about two real machines** until Grandpa rents one. Until then the
  room is a second account on one machine, which shows the protocol and the
  refusals but not the separation of two machines.
- **The bench's own safety.** The bench runs the engine and talks to the model
  as today; the solid room does not change what the bench trusts.

## How it will be labelled

| Part (run plan item) | Label it can reach in this lab | What it needs for more |
| --- | --- | --- |
| This note (A1) | Implemented (docs) | |
| Room channel (A2) | Integration-tested (real sshd and a second account on one machine; see TEST_MATRIX) | a second machine |
| Solid shell (A3) | Integration-tested (real sshd and a second account with its network closed, on one machine; see TEST_MATRIX) | a second machine |
| Solid files (A4) | Integration-tested (real sshd and a second account on one machine; see TEST_MATRIX) | a second machine; a room whose Python is older than 3.11 refuses |
| Solid scoreboard in hosted CI (A5) | Integration-tested (one machine): 16 of 16 PASS; see SEAT_SCOREBOARD_SOLID.md | a second machine |
| Git on the room (A6, part 1) | Integration-tested (real sshd and a second account on one machine; see TEST_MATRIX) | a second machine |
| Dependencies on the room (A6, part 2) | Integration-tested (real sshd and a second account with its network closed, on one machine; see TEST_MATRIX) | a second machine |
| Browser on the room (A8) | Integration-tested (real sshd, a second account with its network closed and real headless Chromium, on one machine; see TEST_MATRIX) | a second machine |
| MCP peers and skills (A9) | Integration-tested (real sshd and a second account with its network closed, on one machine; see TEST_MATRIX) | a second machine |
| Allow-list gateway (A7) | Integration-tested (real proxy, real refusals in the ledger) | firewall on a real room: Unverified |
| Room lifecycle and host guide (A10) | Integration-tested commands (real sshd and a second account on one machine; see TEST_MATRIX); host guide Unverified | a rented machine |
| Two-machine drill | Unverified | Grandpa's rental |

A row of `docs/SEAT_SCOREBOARD_SOLID.md` is PASS only when its tools ran on
the room. A row whose tools have no room version yet is PARTIAL and says why;
it is never counted as passing because the light room passes it.

## Build order

From the run plan, version 7. Each item writes its pass line and test first,
extends what exists, and lands through green hosted CI.

1. A1: this note, a DECISIONS entry, a README pointer.
2. A2: the room channel (run a command on the room: input, streamed and
   capped output, exit status, timeout, long jobs, stopping a job's whole
   process group, bounded file put and get).
3. A3: solid shell (`shell.run`, `shell.start` and the rest) on the room
   channel, with the same contracts, caps and leases as the light shell.
4. A4: solid files, and one permanent hostile-path test run against both rooms.
5. A5: the solid scoreboard in hosted CI, against a second account and a real
   sshd on the runner.
6. A6 to A9: git and dependencies, the allow-list gateway, the browser and
   local MCP peers on the room.
7. A10: room check, seed, fetch and reset, and a host guide section for a
   fresh rented Ubuntu machine. Costs are named there, never incurred.

## Waiting on Grandpa

Renting the room machine (money), and with it the two-machine drill. Nothing
in this note rents, buys or reaches outside the lab.
