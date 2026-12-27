"""Local operator interface; the operating-system account is the trust boundary."""
import argparse
import asyncio
from contextlib import nullcontext
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path

from .agent_context import AgentIdentityFixture, PROFILE as AGENT_PROFILE
from .acceptance import CHECK as ACCEPTANCE_CHECK, NOT_CHECKED, RESULT as ACCEPTANCE_RESULT
from .engine import Engine, awaiting_review, exclusively
from .ledger import LIVE_REVIEW_SCOPE, Conflict, Ledger
from . import model_usage
from .models import (
    MAX_WALL_SECONDS, OPEN_SEAT_LIMITS, OPEN_SEAT_WALL_SECONDS, ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall,
)
from .hosted import DEFAULT_KEYS as DEFAULT_HOSTED_KEYS
from .ollama import OllamaProvider
from .policy import MORE, RUN, Broker, more_spec
from .workspace import Workspace
from .state import State
from .skill_context import PROFILE as SKILL_PROFILE


def demo_provider():
    return ScriptedProvider({
        0: (ModelEvent("tool", call=ToolCall("file.read", {"path": "input.txt"})), ModelEvent("done")),
        1: (ModelEvent("tool", call=ToolCall("file.write", {"path": "result.txt", "text": "fixture complete\n"})), ModelEvent("done")),
        2: (ModelEvent("tool", call=ToolCall("file.read", {"path": "result.txt"})), ModelEvent("done")),
        3: (ModelEvent("text", "Fixture requested a scoped write and checked the result."), ModelEvent("done")),
    })


async def verify_demo(row, events):
    results = [event["payload"] for event in events if event["kind"] == "tool_result"]
    return (len(results) == 3
            and [r.get("name") for r in results] == ["file.read", "file.write", "file.read"]
            and all(r.get("status") == "ok" for r in results)
            and json.loads(results[1]["content"]).get("path") == "result.txt"
            and results[2]["content"] == json.dumps("fixture complete\n"))



def build_runtime(db, workspace, model=None, *, postgres_dsn=None, migrate=False,
                  git_executable=None, python_uses_directory=None, profile_limits=None, governance=None,
                  seat_budget="standard", wall_seconds=None, model_port=None, shell_image=None,
                  shell_seconds=None, seat_review=False, seat_mcp=None, checkpoint_dir=None,
                  web_fetch=False, model_context=None, model_seconds=None, seat_forge=None,
                  seat_packages=None, model_protocol="ollama", seat_skills=None, seat_search=None,
                  seat_browser=None, shell_runtime=None, seat_room=None, hosted_profile=None, hosted_keys=None,
                  hosted=False, hosted_network=None, shell_gateway=None, tryout=False, shell_home=None, shell_tmp=None,
                  own_skills=None, connectors=None, preferences=None, picture_maker=None,
                  hosted_seat=None, seat_github=None, github_network=None, github_account=None):
    # Validate explicit local tool enrollment before opening or creating state.
    if governance is not None and workspace is not None and governance.path.is_relative_to(workspace.root.resolve()):
        raise ValueError("governance state must be outside the tool workspace")
    use_spec = None
    if python_uses_directory is not None:
        from .python_use_tool import selected_use_spec
        use_spec = selected_use_spec(workspace, python_uses_directory)
    if postgres_dsn:
        from .postgres import PostgresLedger
        ledger = PostgresLedger(postgres_dsn, migrate=migrate)
    else:
        path = Path(db).resolve()
        if governance is not None and path == governance.path:
            raise ValueError("governance and task ledger require separate databases")
        if workspace is not None and path.is_relative_to(workspace.root.resolve()):
            raise ValueError("state database must sit outside the tool workspace")
        path.parent.mkdir(parents=True, exist_ok=True)
        ledger = Ledger(path)
    configured = {"fixture": demo_provider(), AGENT_PROFILE: AgentIdentityFixture(), SKILL_PROFILE: ScriptedProvider({
        0: (ModelEvent("text", "The fixture processed the reviewed skill reference without running tools."),
            ModelEvent("done")),
    })}
    if seat_budget not in {"standard", "open"}:
        raise ValueError("unknown seat budget")
    if wall_seconds is not None and (type(wall_seconds) is not int or not 1 <= wall_seconds <= MAX_WALL_SECONDS):
        raise ValueError(f"wall seconds must be 1 to {MAX_WALL_SECONDS}")
    if model_protocol not in {"ollama", "openai"}:
        raise ValueError("the model protocol is ollama or openai")
    if model_protocol != "ollama" and not model:
        raise ValueError("--model-protocol needs a local model")
    if model_port is not None and not model:
        raise ValueError("--model-port needs --local-model")
    # Hosted seats (docs/HOSTED_SEATS.md, plan v9 H1 to H5): only with a profile AND the explicit
    # flag, every time; never beside a local model. Nothing is read or contacted before these pass.
    if hosted not in {True, False}:
        raise ValueError("--hosted is a yes or no")
    # hosted_seat: the tryout starter's own connected APIs (connections.py), handed over in process; there is
    # no command-line option for it.
    if hosted_seat is not None and (not hosted or hosted_profile is not None):
        raise ValueError("connected APIs need the hosted seat, without a profile of its own")
    if hosted and hosted_profile is None and hosted_seat is None:
        raise ValueError("--hosted needs --hosted-profile")
    if hosted_profile is not None and not hosted:
        raise ValueError("a hosted profile sends the task's instructions, the files it reads and its tool results "
                         "to that provider: pass --hosted to turn it on for this command")
    if hosted_keys is not None and hosted_profile is None and seat_github is None:
        raise ValueError("--hosted-keys needs --hosted-profile and --hosted, or --seat-github")
    # github_account: the tryout starter's own GitHub account (seat_github.Account), handed over in process and
    # connected in the chat window; there is no command-line option for it.
    if seat_github is not None and github_account is not None:
        raise ValueError("--seat-github and the chat window's GitHub account are one or the other")
    if seat_github is not None or github_account is not None:
        from importlib.util import find_spec
        if workspace is None:
            raise ValueError("--seat-github needs a workspace")
        if seat_room is not None:
            raise ValueError("--seat-github has no solid-room version yet")
        if find_spec("httpx") is None:
            raise ValueError("--seat-github needs httpx (install the 'search' extra)")
        git_for_github = git_executable or shutil.which("git")
        if git_for_github is None:
            raise ValueError("--seat-github needs Git on this machine")
    if hosted and model:
        raise ValueError("choose a local model (--local-model) or a hosted seat (--hosted), not both")
    seat = "hosted" if hosted else "local"
    if model_context is not None and not (model or hosted):
        raise ValueError("--model-context needs --local-model or --hosted")
    if model_seconds is not None:
        from .models import MAX_MODEL_SECONDS
        if not (model or hosted):
            raise ValueError("--model-seconds needs --local-model or --hosted")
        if type(model_seconds) is not int or not 1 <= model_seconds <= MAX_MODEL_SECONDS:
            raise ValueError(f"model seconds must be 1 to {MAX_MODEL_SECONDS}")
    if seat_review and workspace is None:
        raise ValueError("--seat-review needs a workspace")
    mcp = None
    if seat_mcp is not None:
        if workspace is None:
            raise ValueError("--seat-mcp needs a workspace")
        from .seat_mcp import SeatMcp, load as load_seat_mcp
        if seat_room is None:
            mcp = SeatMcp(load_seat_mcp(seat_mcp, workspace.root))
        else:
            # The solid room: the peers' paths are on the room, which starts them (A9); the
            # peers are served with the room's channel below.
            room_peers = load_seat_mcp(seat_mcp, workspace.root, room=True)
    web = None
    if web_fetch:
        from importlib.util import find_spec
        if find_spec("httpx") is None:
            raise ValueError("--web-fetch needs httpx (install the 'search' extra)")
        from .seat_web import WebFetch
        web = WebFetch()
    finder = None
    if seat_search is not None:
        from importlib.util import find_spec
        if find_spec("httpx") is None:
            raise ValueError("--seat-search needs httpx (install the 'search' extra)")
        from .seat_search import SeatSearch
        finder = SeatSearch(seat_search)
    browser = None
    if seat_browser is not None:
        from importlib.util import find_spec
        if find_spec("httpx") is None:
            raise ValueError("--seat-browser needs httpx (install the 'search' extra)")
        if seat_room is not None:
            # The solid room: the path is the browser's on the room, which starts it (A8); the
            # browser is built with the room's channel below.
            from .solid_browser import room_browser_path
            room_browser_path(seat_browser)
        elif not (os.path.isabs(seat_browser) and os.path.isfile(seat_browser) and os.access(seat_browser, os.X_OK)):
            raise ValueError("--seat-browser needs the absolute path of an executable Chromium or Chrome")
        else:
            from .seat_browser import SeatBrowser
            browser = SeatBrowser(seat_browser)
    checkpoints = None
    if checkpoint_dir is not None:
        if workspace is None:
            raise ValueError("--checkpoint-dir needs a workspace")
        from .seat_checkpoints import Checkpoints
        checkpoints = Checkpoints(checkpoint_dir, workspace)
    shell = None
    if seat_room is not None:
        # P1: one setting picks the room. The solid room's shell runs on another machine over
        # key-pinned SSH; the light room's container options do not apply to it.
        if workspace is None:
            raise ValueError("the solid room needs a workspace")
        if shell_image is not None or shell_runtime is not None or shell_gateway is not None:
            raise ValueError("--seat-room picks the solid room; --shell-image, --shell-runtime and "
                             "--shell-gateway belong to the light room (the room's gateway is in its settings)")
        from .room_channel import RoomChannel, RoomSettings
        from .shell_tool import DEFAULT_SECONDS, OUTPUT_BYTES
        from .solid_shell import SolidShell
        settings = RoomSettings.load(Path(seat_room).absolute())
        inside = workspace.root.resolve()
        for path in (Path(seat_room).absolute(), settings.known_hosts, settings.identity):
            if path.resolve().is_relative_to(inside):
                raise ValueError("the room's settings and keys must sit outside the workspace")
        gateway = None
        if settings.gateway is not None:
            # P7: the room's programs reach the network only through this allow-list gateway on
            # the bench, and every request it allows or refuses is recorded in the task's ledger.
            from .gateway import Gateway
            gateway = Gateway(settings.gateway, ledger.network, governance=governance)
        # deps.install: the operator's wheelhouse stays here; its wheels travel to the room as data (A6).
        shell = SolidShell(RoomChannel(settings), seconds=DEFAULT_SECONDS if shell_seconds is None else shell_seconds,
                           output_bytes=OUTPUT_BYTES if seat_budget == "open" else 1_024, gateway=gateway,
                           packages=seat_packages, workspace=workspace)
        if seat_browser is not None:
            from .solid_browser import SolidBrowser
            browser = SolidBrowser(shell.channel, seat_browser)
        if seat_mcp is not None:
            from .solid_mcp import SolidMcp
            mcp = SolidMcp(shell.channel, room_peers)
    elif shell_image is not None:
        if workspace is None:
            raise ValueError("the seat shell needs a workspace")
        from .shell_tool import DEFAULT_SECONDS, OUTPUT_BYTES, ShellTool
        # The standard budget keeps only the first 2 KB of a result, so keep the shell's
        # head-and-tail summary inside it; the open budget shows the full 48 KB.
        light_gateway = None
        if shell_gateway is not None:
            # Off unless the operator names a gateway file (plan v11 item 34): the light room's containers reach
            # HTTPS only through the allow-list gateway on an internal Docker network.
            from .light_gateway import LightGateway, LightGatewaySettings
            if Path(shell_gateway).absolute().resolve().is_relative_to(workspace.root.resolve()):
                raise ValueError("the gateway's settings file must sit outside the workspace")
            light_gateway = LightGateway(LightGatewaySettings.load(Path(shell_gateway).absolute()), ledger.network,
                                         governance=governance)
        shell = ShellTool(workspace, shell_image, docker=shutil.which("docker"),
                          seconds=DEFAULT_SECONDS if shell_seconds is None else shell_seconds,
                          output_bytes=OUTPUT_BYTES if seat_budget == "open" else 1_024, packages=seat_packages,
                          runtime=shell_runtime, gateway=light_gateway, home=shell_home, whole=tryout, tmp=shell_tmp)
    elif shell_gateway is not None:
        raise ValueError("--shell-gateway needs --shell-image")
    elif shell_runtime is not None:
        raise ValueError("--shell-runtime needs --shell-image")
    elif shell_seconds is not None:
        raise ValueError("--shell-seconds needs --shell-image")
    elif seat_packages is not None:
        raise ValueError("--seat-packages needs --shell-image")
    if model or hosted:
        timing = ({"timeout": model_seconds} if model_seconds is not None else
                  {"timeout": 300} if seat_budget == "open" else {})
        if hosted_seat is not None:
            configured[seat] = hosted_seat
        elif hosted:
            from . import hosted as hosted_module
            # The profile and the key file sit outside the workspace and the state (H2, H3).
            outside = (workspace.root if workspace is not None else None,)
            configured[seat] = hosted_module.provider(
                hosted_profile, hosted_module.DEFAULT_KEYS if hosted_keys is None else hosted_keys, inside=outside,
                network=hosted_network, context_tokens=model_context, **timing)
        else:
            if model_protocol == "openai":
                from .openai_compat import DEFAULT_PORT as default_port, OpenAICompatProvider as provider
            else:
                provider, default_port = OllamaProvider, 11434
            configured[seat] = provider(model, port=default_port if model_port is None else model_port,
                                        context_tokens=model_context, **timing)
        if seat_budget == "open":
            profile_limits = dict(profile_limits or {}) | {seat: OPEN_SEAT_LIMITS}
        if model_seconds is not None:
            from dataclasses import replace
            from .models import ProfileLimits
            profile_limits = dict(profile_limits or {})
            profile_limits[seat] = replace(profile_limits.get(seat, ProfileLimits()),
                                           provider_seconds=model_seconds)
    if wall_seconds is None:
        wall_seconds = OPEN_SEAT_WALL_SECONDS if seat_budget == "open" else 30

    async def verify(row, events):
        # General output is accepted on nonempty text, which checks nothing: the record says
        # "not checked" unless the task carries the operator's own acceptance check.
        return await verify_demo(row, events) if row["profile"] == "fixture" else NOT_CHECKED

    specs = workspace.specs() if workspace else []
    if workspace is not None:
        from .seat_plan import spec as plan_spec
        from .seat_find import spec as find_spec
        from .seat_memory import SeatMemory
        from .seat_skills import SeatSkills
        specs.append(plan_spec())
        specs.append(find_spec(workspace))
        specs.extend(SeatMemory(ledger, workspace.identity()).specs())
        written = None
        if own_skills is not None:
            from .own_skills import OwnSkills
            if seat_skills is not None or not tryout:
                raise ValueError("skills the models write are the chat window's, in place of --seat-skills")
            written = OwnSkills(own_skills)
            specs.append(written.spec())
        skills = (SeatSkills(workspace, seat_skills) if written is None else
                  SeatSkills(workspace, str(written.kept), only=frozenset({"global"})))
        specs.extend(skills.specs())
    elif seat_skills is not None:
        raise ValueError("--seat-skills needs a workspace")
    if shell is not None:
        specs.append(shell.spec())
        specs.extend(shell.job_specs())
        if shell.packages is not None:
            specs.append(shell.deps_spec())
    if use_spec is not None:
        specs.append(use_spec)
    if mcp is not None:
        specs.extend(mcp.specs())
    if checkpoints is not None:
        specs.extend(checkpoints.specs())
    if web is not None:
        specs.append(web.spec())
    if finder is not None:
        specs.append(finder.spec())
    if browser is not None:
        specs.append(browser.spec())
    seat_git = None
    if git_executable:
        if workspace is None:
            raise ValueError("Git read access requires an explicit workspace")
        from .repository import Repository
        from .seat_git import SeatGit
        seat_git = SeatGit(workspace, git_executable, forge=seat_forge)
        specs.extend(Repository(workspace, git_executable).specs())
        specs.extend(seat_git.specs())
    elif seat_forge is not None:
        raise ValueError("a seat forge needs trusted Git and a workspace")
    github = None
    if seat_github is not None:
        # The seat's own GitHub account (plan v11 item 42): the settings and the key file sit outside the
        # workspace, and the token stays in this process.
        from . import hosted as key_file, seat_github as github_seat
        from .seat_git import COMMIT, SeatGit
        settings = github_seat.load(seat_github, inside=(workspace.root,))
        token = key_file.read_key(key_file.DEFAULT_KEYS if hosted_keys is None else hosted_keys,
                                  settings.key_name, inside=(workspace.root,))
        if seat_git is None and shell is None:  # no terminal to commit in
            specs.extend(spec for spec in SeatGit(workspace, git_for_github).specs() if spec.name == COMMIT)
        github = github_seat.SeatGitHub(seat_git or SeatGit(workspace, git_for_github), settings, token,
                                        terminal=shell is not None, checkout=seat_git is not None, **(
                                            {} if github_network is None else {"network": github_network}))
        specs.extend(github.specs())
    if seat_room is not None:
        from .solid_files import TOOLS as ROOM_FILE_TOOLS, SolidFiles
        from .solid_shell import refuse_outside_room
        # The file tools act on the room's workspace with the light room's own code (A4).
        specs = SolidFiles(shell.channel, workspace.readonly_prefixes).serve(specs)
        room_git = frozenset()
        if seat_git is not None:
            # Git runs on the room with the light room's own Git code; the forge stays here (A6).
            from .solid_git import SERVED as room_git, SolidGit
            specs = SolidGit(shell.channel, seat_git, workspace.readonly_prefixes).serve(specs)
        # The project's skills are read in the room's workspace; the operator's stay here (A9).
        from .solid_skills import TOOLS as ROOM_SKILL_TOOLS, SolidSkills
        specs = SolidSkills(shell.channel, skills, workspace.readonly_prefixes).serve(specs)
        keep = {spec.name for spec in (shell.spec(), *shell.job_specs(), *(
            [shell.deps_spec()] if shell.packages is not None else []))} | ROOM_FILE_TOOLS | room_git | {
            spec.name for spec in specs if spec.scope in SOLID_ROOM_BENCH_SCOPES} | ROOM_SKILL_TOOLS
        if browser is not None:
            keep.add(browser.spec().name)  # Chromium runs on the room (A8)
        if mcp is not None:
            keep |= {spec.name for spec in mcp.specs()}  # each peer runs on the room (A9)
        specs = refuse_outside_room(specs, keep)
    if model_context is not None:
        # Fit the byte budgets to the operator's window: the tool schemas travel outside the
        # history, so reserve them (plus subagents and framing) before giving history room.
        from .models import ProfileLimits, fitted_limits
        reserved = len(json.dumps([spec.schema() for spec in specs]).encode("utf-8")) + 4_096
        profile_limits = dict(profile_limits or {})
        profile_limits[seat] = fitted_limits(profile_limits.get(seat, ProfileLimits()), model_context, reserved)
    free = tryout_scopes(tryout)
    if tryout:
        specs = tryout_words(specs)
    if hasattr(hosted_seat, "reserve"):
        # A model on the operator's own computer has a small window: its seat is told what the tools take.
        hosted_seat.reserve(len(json.dumps([spec.schema() for spec in specs]).encode("utf-8")) + 4_096)
    engine = Engine(ledger, ProviderRegistry(configured, profile_limits=profile_limits), Broker(specs, free=free),
                    verifier=verify, workspace=workspace.identity() if workspace else "", governance=governance,
                    wall_seconds=wall_seconds)
    if workspace is not None:
        from .seat_agents import SeatAgents
        agents = SeatAgents(engine)
        for spec in agents.specs():
            engine.broker.specs[spec.name] = spec
        engine.releases.append(agents.release)  # background subagents stop when their parent's run ends
        engine.review = bool(seat_review)
        if written is not None:
            written.engine, engine.own_skills = engine, written
        if preferences is not None:
            if not tryout:
                raise ValueError("the operator's preferences are the chat window's")
            engine.preferences = preferences
        if tryout and postgres_dsn is None:
            from .pictures import Pictures
            engine.pictures = Pictures(Path(db).absolute().parent / "pictures", workspace, browser, engine)
            look = engine.pictures.spec()
            engine.broker.specs[look.name] = look
            if picture_maker is not None:
                picture_maker.join(engine)
        if free and RUN in engine.broker.specs:
            engine.broker.specs[MORE] = more_spec(engine.broker)  # what the short shelf leaves out, on request
    if shell is not None:
        engine.releases.append(shell.release)
    if workspace is not None:
        from .seat_brief import room_line
        engine.room = room_line(shell)
    if mcp is not None:
        mcp.engine = engine
        engine.mcp_scopes = mcp.scopes()
    for outside in (web, finder, browser, github):
        if outside is not None:
            outside.engine = engine
    if github_account is not None:
        from .seat_git import SeatGit
        github_account.join(engine, seat_git or SeatGit(workspace, git_for_github), checkout=seat_git is not None)
    if hosted:
        from .hosted import one_name_each
        one_name_each(engine.broker.specs)  # a clash is refused here, not in the middle of a task
    if connectors is not None:
        if not tryout:
            raise ValueError("connected apps are the chat window's")
        connectors.join(engine)
    if checkpoints is not None:
        checkpoints.ledger = ledger
        engine.starts.append(checkpoints.start)
        engine.checkpoints = checkpoints
    return ledger, engine


def tryout_scopes(tryout):
    """The scopes an open seat uses without asking in tryout mode (tryout.py), none otherwise."""
    if tryout is not True and tryout is not False:
        raise ValueError("tryout mode is a yes or no")
    from .tryout import FREE
    return FREE if tryout else frozenset()


def tryout_words(specs):
    """The look-ups' descriptions without "the operator approves each", which tryout mode makes untrue."""
    from dataclasses import replace
    return [replace(spec, description=re.sub(r"the operator approves each (\w+) and sees (?:its|the) exact \w+",
                                             r"no approval needed, every \1 is recorded", spec.description))
            for spec in specs]


def new_task_profile(engine, model):
    """The profile a new model task gets: the hosted seat when --hosted chose one, the local model
    when --local-model did, otherwise the fixture."""
    from .hosted import PROFILE as HOSTED
    return HOSTED if HOSTED in engine.providers.profiles else "local" if model else "fixture"


# Seat tools that neither run a program nor touch a file: they stay on the bench in the solid
# room (docs/SOLID_ROOM.md, P3). Every other tool without a room version refuses there (P5).
SOLID_ROOM_BENCH_SCOPES = frozenset({"seat:plan", "seat:memory", "web:fetch", "web:search"})


def add_seat_options(parser):
    """Seat flags shared by the CLI, terminal UI and web API, so a host flip is the same everywhere."""
    parser.add_argument("--seat-budget", choices=("standard", "open"), default="standard",
                        help="'open' gives the local model large context, output and tool-result budgets; "
                             "every process that runs the task must pass the same value")
    parser.add_argument("--wall-seconds", type=int,
                        help=f"Whole-run time limit, 1 to {MAX_WALL_SECONDS} (default 30, or 3600 with an open budget)")
    parser.add_argument("--model-port", type=int,
                        help="Loopback port of the Ollama server (default 11434). Point it at an SSH tunnel "
                             "to use a model on a rented GPU host")
    parser.add_argument("--model-protocol", choices=("ollama", "openai"), default="ollama",
                        help="How to talk to the local model server: Ollama's own API (default, port 11434) or the "
                             "OpenAI-compatible /v1/chat/completions that llama.cpp, vLLM and LM Studio serve "
                             "(default port 8080); loopback only, no API key")
    parser.add_argument("--model-context", type=int, metavar="TOKENS",
                        help="Cap the local model's context window (4096 to 131072 tokens) to fit this host's "
                             "memory; budgets shrink to fit and an oversized request fails instead of being cut")
    parser.add_argument("--model-seconds", type=int, metavar="N",
                        help="Time allowed for one local model call, 1 to 3600 seconds (default 10, or 300 with an "
                             "open budget); raise it for a reasoning model on a slow CPU-only host")
    parser.add_argument("--shell-image",
                        help="Offer shell.run: Bash in a networkless container of this preloaded, pinned image "
                             "(name@sha256:..., or the sha256:... id of an image built from infra/seat), with the "
                             "workspace mounted read-write")
    parser.add_argument("--shell-seconds", type=int, help="Per-command shell limit in seconds (default 120)")
    parser.add_argument("--shell-gateway", metavar="FILE",
                        help="Let the light room's containers reach HTTPS only "
                             "through the allow-list gateway, on the internal Docker network named in this "
                             "private settings file outside the workspace (network, port, allow); every request "
                             "is recorded and every command asks first. See docs/LIGHT_GATEWAY.md")
    parser.add_argument("--seat-room", metavar="FILE",
                        help="The solid room: run the seat's shell on a separate Linux machine over key-pinned SSH, "
                             "as described in this private settings file outside the workspace (host, port, "
                             "user, known_hosts, identity). Seat tools with no room version yet refuse there. "
                             "Without it, the light room (--shell-image) is used. See docs/SOLID_ROOM.md")
    parser.add_argument("--shell-runtime", choices=("runsc",),
                        help="Run the seat's containers under gVisor (runsc must be registered with Docker): its own "
                             "kernel stands between the seat's code and this host's")
    parser.add_argument("--seat-review", action="store_true",
                        help="Second-opinion review: before an open seat's finished work is accepted, a fresh "
                             "read-only reviewer on the same model must pass it (costs extra model turns)")
    parser.add_argument("--seat-mcp", metavar="FILE",
                        help="Offer the operator-approved MCP peer tools listed in this private file outside "
                             "the workspace; each call needs approval unless the file marks the tool 'allow'")
    parser.add_argument("--web-fetch", action="store_true",
                        help="Offer web.fetch: one public https:// page as text, each fetch approved by you "
                             "with its exact URL shown (needs the 'search' extra)")
    parser.add_argument("--seat-search", metavar="ORIGIN",
                        help="Offer web.search through your own SearXNG at this literal loopback origin "
                             "(http://127.0.0.1:PORT, JSON output on), each query approved by you with its exact "
                             "text shown (needs the 'search' extra)")
    parser.add_argument("--seat-browser", metavar="PATH",
                        help="Offer browser.open: one public https:// page in a headless Chromium at this absolute "
                             "path, each page approved by you; the browser has no network of its own and every "
                             "request it makes is fetched or refused, and listed, by the runtime (needs the "
                             "'search' extra; not as root). With --seat-room, PATH is the browser on the room "
                             "machine, which runs it as the room's account")
    parser.add_argument("--checkpoint-dir", metavar="DIR",
                        help="Save workspace checkpoints in this private folder outside the workspace: each "
                             "open-seat task saves its start, the seat may save and restore, and "
                             "'xenteck rewind' puts a task's workspace back")
    parser.add_argument("--seat-packages", metavar="DIR",
                        help="Offer deps.install: Python packages named in DIR/allow.txt, installed from the wheels "
                             "in that private folder outside the workspace (no network, no package index); in the "
                             "solid room the wheels are sent to the room for each install")
    parser.add_argument("--seat-skills", metavar="DIR",
                        help="Skills you installed for the seat: a private folder outside the workspace with one "
                             "folder per skill holding a SKILL.md; the seat lists and reads them as reference text "
                             "(the project's own skills/ folder is always offered)")
    parser.add_argument("--hosted-profile", metavar="FILE",
                        help="A hosted seat: the model is reached over HTTPS with a key, as this operator profile "
                             "outside the workspace describes (label, https endpoint, protocol, model, key name, "
                             "caps). Needs --hosted every time. See docs/HOSTED_SEATS.md")
    parser.add_argument("--hosted-keys", metavar="FILE",
                        help="Your private key file (JSON of key names to keys, readable only by you, outside the "
                             f"workspace; default {DEFAULT_HOSTED_KEYS}). The key is read here and sent only to the "
                             "profile's host")
    parser.add_argument("--hosted", action="store_true",
                        help="Yes, use the hosted profile for this command: the task's instructions, the files the "
                             "seat reads and its tool results are sent to that provider. Without it a hosted profile "
                             "is refused")
    parser.add_argument("--seat-github", metavar="FILE",
                        help="A separate GitHub account for the seat: your settings file outside the workspace (account, "
                             "key_name), its token in your private key file. The seat clones, pushes its own "
                             "branches and opens pull requests there; merging, making public and creating always ask. "
                             "See docs/SEAT_GITHUB.md")
    parser.add_argument("--seat-forge", metavar="DIR",
                        help="A private folder outside the workspace that stands in for GitHub: the seat's "
                             "forge.pull_request pushes its seat branch into a bare repository there and records "
                             "the request (needs trusted Git)")


def seat_options(args):
    return {"seat_budget": args.seat_budget, "wall_seconds": args.wall_seconds, "model_port": args.model_port,
            "shell_image": args.shell_image, "shell_seconds": args.shell_seconds, "shell_runtime": args.shell_runtime, "seat_review": args.seat_review,
            "seat_mcp": args.seat_mcp, "checkpoint_dir": args.checkpoint_dir, "web_fetch": args.web_fetch,
            "model_context": args.model_context, "model_seconds": args.model_seconds, "seat_forge": args.seat_forge,
            "seat_packages": args.seat_packages, "model_protocol": args.model_protocol,
            "seat_skills": args.seat_skills, "seat_search": args.seat_search, "seat_browser": args.seat_browser,
            "seat_room": args.seat_room, "hosted_profile": args.hosted_profile, "hosted_keys": args.hosted_keys,
            "hosted": args.hosted, "shell_gateway": args.shell_gateway, "seat_github": args.seat_github}


def open_seat_scopes(engine):
    """Scopes an open seat adds: workspace writes, the seat marker, self-summaries and, when
    configured, the plan, the shell, subagents and messages between seats, memory, its own Git
    branch, the local forge, its own GitHub account, second-opinion review and MCP peers (whose calls still need
    approval unless the operator file marks a tool 'allow')."""
    from .policy import OPEN_SEAT
    from . import (connected_apps, seat_agents, seat_browser, seat_checkpoints, seat_git, seat_github, seat_memory,
                   seat_plan, seat_review, seat_search, seat_skills, seat_summary, seat_web, shell_tool)
    return ("files:write", OPEN_SEAT, seat_summary.SCOPE) + tuple(
        module.SCOPE for module in (seat_plan, seat_agents, seat_checkpoints, seat_web, seat_memory,
                                    seat_git, seat_skills, seat_search, seat_browser)
        if module.NAME in engine.broker.specs
    ) + (
        # The seat's GitHub, connected now or later in the chat window: its everyday work, what always stops for
        # the operator there, and committing in its clones.
        ((seat_github.SCOPE, seat_github.GATE_SCOPE) + (
            () if seat_git.NAME in engine.broker.specs else (seat_git.SCOPE,)))
        if seat_github.NAME in engine.broker.specs or engine.github is not None else ()) + (
        # The light shell's scope (shell:run) or the solid room's (shell:room, which always asks).
        (engine.broker.specs[shell_tool.NAME].scope,) if shell_tool.NAME in engine.broker.specs else ()) + (
        (seat_agents.MESSAGE_SCOPE,) if seat_agents.MESSAGE in engine.broker.specs else ()) + (
        (seat_git.FORGE_SCOPE,) if seat_git.PULL in engine.broker.specs else ()) + (
        (shell_tool.DEPS_SCOPE,) if shell_tool.DEPS in engine.broker.specs else ()) + (
        (seat_review.SCOPE,) if getattr(engine, "review", False) else ()) + (
        # The operator's connected apps, connected now or later in the chat window.
        (connected_apps.SCOPE,) if engine.connectors is not None else ()) + (
        # Making pictures: the tool is there only while the operator has a picture model picked.
        ("picture:make",) if engine.picture_maker is not None else ()) + tuple(getattr(engine, "mcp_scopes", ()))


def require_task_workspace(ledger, task_id, workspace):
    """Keep task commands within the selected workspace, including unbound tasks."""
    try:
        bound = ledger.get(task_id)["workspace"]
    except KeyError:
        bound = None
    if bound != workspace:
        raise Conflict("task is not available in the selected workspace")


def status(ledger, task_id):
    row = ledger.get(task_id)
    result = {key: row[key] for key in ("id", "state", "turns", "profile")}
    events = ledger.events(task_id)
    if row["state"] == "WAITING_APPROVAL":
        call = next(event["payload"] for event in reversed(events) if event["kind"] == "tool_pending")
        decision = ledger.decision(task_id,call["operation"])
        if decision == "pending":
            result["approval"] = call
        else:
            result["approval_state"] = decision
    waiting = awaiting_review(row, events)
    if waiting is not None:
        result["awaiting_review"] = waiting
    if row["state"] == "FAILED":
        result["failure"] = next((event["payload"]["code"] for event in reversed(events)
                                  if event["kind"] == "failure"), "")
    if row["state"] == "COMPLETE":
        result["answer"] = next(event["payload"]["content"] for event in reversed(events) if event["kind"] == "assistant")
    if any(event["kind"] == ACCEPTANCE_CHECK for event in events):
        # Only a task that carries the operator's check reports how it went.
        result["acceptance"] = next((event["payload"]["result"] for event in reversed(events)
                                     if event["kind"] == ACCEPTANCE_RESULT), "not yet run")
    usage = model_usage.totals(events)
    if usage is not None:
        # Only a task that called its model reports the calls' time and token counts.
        result["usage"] = usage
    from . import hosted
    seat = hosted.seat_view(events)
    if seat is not None:
        # A hosted seat's task says which provider and model it is sent to and its caps (H5, H6).
        result["seat"] = seat
    if row["state"] == hosted.CAPPED:
        result["cap_reached"] = next((dict(event["payload"]) for event in reversed(events)
                                      if event["kind"] == hosted.CAP_EVENT), {})
    if row["state"] == hosted.STOPPED:
        # The provider was in trouble; resume asks the model again (hosted.trouble says what happened).
        result["provider_stopped"] = next((dict(event["payload"]) for event in reversed(events)
                                           if event["kind"] == hosted.STOP_EVENT), {})
    return result


def run_recurrence(args, workspace, governance=None):
    from .recurring import Recurrence, open_postgres_state, open_private_state, poll_selected, work_once
    if workspace is None or args.local_model or args.git_read:
        raise ValueError("recurring needs an explicit workspace without model or Git options")
    action = args.recurring_action
    if action == "create" and not args.approve_fixture:
        raise ValueError("explicit approval of this fixed fixture is required")

    def execute(state):
        if governance is not None and (governance.path.is_relative_to(workspace.root.resolve())
                                       or (args.db and Path(args.db).resolve() == governance.path)):
            raise ValueError("governance requires separate state outside the workspace")
        repeat = Recurrence(state, workspace.identity(), governance=governance)
        if action == "create":
            return repeat.add(args.starts, args.stops, args.interval, approve_fixture=args.approve_fixture)
        if action == "inspect":
            return repeat.inspect(args.schedule_id)
        if action == "tick":
            return repeat.tick(args.schedule_id)
        if action == "work-once":
            return asyncio.run(work_once(repeat.state, repeat.workspace, governance))
        if action == "poll":
            def check():
                if workspace.identity() != repeat.workspace:
                    raise Conflict("recurrence workspace changed while polling")
            return asyncio.run(poll_selected(repeat, args.schedule_id, run_seconds=args.run_seconds,
                                             interval=args.poll_seconds, checked_workspace=check))
        return repeat.change(args.schedule_id, action)

    if args.postgres:
        dsn = os.environ.get("XENTECK_POSTGRES_DSN")
        if not dsn:
            raise ValueError("XENTECK_POSTGRES_DSN is required")
        try:
            import psycopg
        except ImportError:
            raise ValueError("install the PostgreSQL extra for recurring schedules") from None
        try:
            return execute(open_postgres_state(dsn))
        except psycopg.Error:
            raise ValueError("local PostgreSQL state is unavailable or invalid") from None
    return execute(open_private_state(args.db, workspace.root))


def main(argv=None):
    os.umask(0o077)
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "governance-control":
        from .governance_control import main as governance_main
        return governance_main(argv[1:])
    if argv and argv[0] == "bash-job":
        from .bash_job import main as bash_job_main
        return bash_job_main(argv[1:])
    if argv and argv[0] == "workspace-profile":
        from .workspace_profile import main as profile_main
        return profile_main(argv[1:])
    if argv and argv[0] == "tryout":
        from .tryout import main as tryout_main
        return tryout_main(argv[1:])
    if argv and argv[0] == "hosted":
        from .hosted import main as hosted_main
        return hosted_main(argv[1:])
    if argv and argv[0] == "plugins":
        from .plugin_store import main as plugins_main
        return plugins_main(argv[1:])
    if argv and argv[0] == "skills":
        from .local_skills import main as skills_main
        return skills_main(argv[1:])
    if argv and argv[0] == "compose-status":
        from .compose_status import main as compose_main
        return compose_main(argv[1:])
    if argv and argv[0] == "connectors":
        from .connectors import main as connectors_main
        return connectors_main(argv[1:])
    if argv and argv[0] == "media":
        from .media import main as media_main
        return media_main(argv[1:])
    if argv and argv[0] == "task-handoff":
        from .task_handoff import main as handoff_main
        return handoff_main(argv[1:])
    if argv and argv[0] == "doctor":
        from .startup_doctor import main as doctor_main
        return doctor_main(argv[1:])
    if argv and argv[0] == "host-preflight":
        from .host_preflight import main as host_main
        return host_main(argv[1:])
    if argv and argv[0] == "source":
        from .source_cli import main as source_main
        return source_main(argv[1:])
    if argv and argv[0] == "ci-log-diagnose":
        from .ci_log import main as ci_log_main
        return ci_log_main(argv[1:])
    if argv and argv[0] == "document-capture":
        from .document_capture import main as document_main
        return document_main(argv[1:])
    if argv and argv[0] == "first-run":
        from .first_run import main as first_run_main
        return first_run_main(argv[1:])
    if argv and argv[0] == "release-evidence":
        from .release_evidence import main as evidence_main
        return evidence_main(argv[1:])
    if argv and argv[0] == "github-fixture":
        from .github_fixture import main as fixture_main
        return fixture_main(argv[1:])
    if argv and argv[0] == "agent-profile":
        from .agent_context import main as agent_main
        return agent_main(argv[1:])
    if argv and argv[0] == "brain-fixture":
        from .brain_fixture import main as brain_main
        return brain_main(argv[1:])
    if argv and argv[0] == "telegram-fixture":
        from .telegram_fixture import main as telegram_main
        return telegram_main(argv[1:])
    if argv and argv[0] == "git-bundle-receive":
        from .git_bundle_receive import main as receive_main
        return receive_main(argv[1:])
    if argv and argv[0] == "git-rehearsal":
        from .git_rehearsal import main as rehearsal_main
        return rehearsal_main(argv[1:])
    if argv and argv[0] == "dependency-wheel-check":
        from .wheel_check import main as wheel_check_main
        return wheel_check_main(argv[1:])
    if argv and argv[0] == "dependency-lock-review":
        from .lock_review import main as lock_review_main
        return lock_review_main(argv[1:])
    if argv and argv[0] == "dependency-inventory":
        from .dependency_inventory import main as dependency_inventory_main
        return dependency_inventory_main(argv[1:])
    if argv and argv[0] == "npm-lock-review":
        from .npm_lock_review import main as npm_lock_review_main
        return npm_lock_review_main(argv[1:])
    if argv and argv[0] == "npm-rehearsal":
        from .npm_rehearsal import main as npm_rehearsal_main
        return npm_rehearsal_main(argv[1:])
    if argv and argv[0] == "dependency-rehearsal":
        from .dependency_rehearsal import main as dependency_rehearsal_main
        return dependency_rehearsal_main(argv[1:])
    if argv and argv[0] == "ssh-rehearsal":
        from .ssh_rehearsal import main as ssh_main
        return ssh_main(argv[1:])
    if argv and argv[0] == "zipapp-rehearsal":
        from .zipapp_rehearsal import main as zipapp_main
        return zipapp_main(argv[1:])
    if argv and argv[0] == "node-tests":
        from .node_tests import main as node_tests_main
        return node_tests_main(argv[1:])
    if argv and argv[0] == "powershell-job":
        from .powershell_job import main as powershell_job_main
        return powershell_job_main(argv[1:])
    if argv and argv[0] == "powershell-rehearsal":
        from .powershell_rehearsal import main as powershell_main
        return powershell_main(argv[1:])
    if argv and argv[0] == "project-tests":
        from .project_tests import main as project_tests_main
        return project_tests_main(argv[1:])
    if argv and argv[0] == "room":
        from .room_admin import main as room_main
        return room_main(argv[1:])
    if argv and argv[0] == "evidence":
        from .evidence import main as evidence_main
        return evidence_main(argv[1:])
    if argv and argv[0] == "sqlite-checkpoint":
        from .sqlite_checkpoint import main as sqlite_checkpoint_main
        return sqlite_checkpoint_main(argv[1:])
    if argv and argv[0] == "task-audit":
        from .audit_cli import main as audit_main
        return audit_main(argv[1:])
    if argv and argv[0] == "queue-recovery":
        from .queue_recovery import main as queue_recovery_main
        return queue_recovery_main(argv[1:])
    if argv and argv[0] == "pending-review":
        from .pending_review import main as pending_main
        return pending_main(argv[1:])
    if argv and argv[0] == "workflow-handoff":
        from .workflow_handoff import main as handoff_main
        return handoff_main(argv[1:])
    if argv and argv[0] == "workflow-progress":
        from .workflow_progress import main as workflow_progress_main
        return workflow_progress_main(argv[1:])
    if argv and argv[0] == "workflow-intake":
        from .workflow_intake import main as workflow_intake_main
        return workflow_intake_main(argv[1:])
    if argv and argv[0] == "workflow-preview":
        from .workflow_preview import main as workflow_preview_main
        return workflow_preview_main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="xenteck", epilog="See also: agent-profile, bash-job, brain-fixture, ci-log-diagnose, compose-status, connectors, dependency-inventory, dependency-lock-review, dependency-rehearsal, dependency-wheel-check, doctor, document-capture, evidence, first-run, governance-control, git-bundle-receive, git-rehearsal, github-fixture, host-preflight, media, node-tests, npm-lock-review, npm-rehearsal, pending-review, plugins, powershell-job, powershell-rehearsal, project-tests, queue-recovery, release-evidence, room, skills, source, sqlite-checkpoint, ssh-rehearsal, task-audit, task-handoff, telegram-fixture, workflow-handoff, workflow-intake, workflow-preview, workflow-progress, workspace-profile, zipapp-rehearsal.")
    backend = parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db")
    backend.add_argument("--postgres", action="store_true", help="Read PostgreSQL DSN from the operator environment")
    location = parser.add_mutually_exclusive_group()
    location.add_argument("--workspace")
    location.add_argument("--workspace-profile", metavar="ABS_FILE",
                          help="Select a pinned private workspace for existing tasks")
    parser.add_argument("--git-read", action="store_true",
                        help="Opt into scoped read-only Git for an explicitly trusted checkout")
    parser.add_argument("--python-uses-directory", metavar="DIRECTORY",
                        help="Opt into parse-only Python use lookup for one visible workspace directory")
    parser.add_argument("--governance-config", metavar="ABS_FILE",
                        help="Select the trusted private hold coordinator; fail closed if unavailable")
    parser.add_argument("--local-model", help="Use only an operator-selected, already installed Ollama model")
    add_seat_options(parser)
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start")
    start.add_argument("prompt")
    start.add_argument("--allow-file-write", action="store_true")
    start.add_argument("--open-seat", action="store_true",
                       help="Let the seat read and write inside the bound workspace without per-action approval")
    start.add_argument("--require-live-review", action="store_true",
                       help="Require signed human proof for approval-gated actions")
    start.add_argument("--memory-scope", help="Explicitly allow relevant memory from one private scope")
    start.add_argument("--project-guidance", metavar="DIRECTORY", help="Select reviewed AGENTS.md context")
    start.add_argument("--guidance-sha256", help="Exact fingerprint from 'xenteck source guidance'")
    start.add_argument("--skill", metavar="SCOPE:NAME", help="Attach one reviewed Markdown skill to a simulation")
    start.add_argument("--skill-sha256", help="Exact review fingerprint from 'xenteck skills'")
    start.add_argument("--global-skill-root", help="Explicit private root for a global skill")
    start.add_argument("--agent-manifest", metavar="ABS_FILE", help="Use one reviewed private tool-free identity")
    start.add_argument("--agent-sha256", help="Exact review fingerprint from 'xenteck agent-profile'")
    start.add_argument("--queue-only", action="store_true")
    start.add_argument("--check-command", metavar="COMMAND",
                       help="Acceptance check: a command that must exit 0 in the seat's shell when the seat "
                            "says it is done (needs --shell-image or a solid room)")
    start.add_argument("--check-file", metavar="PATH", action="append", default=[],
                       help="Acceptance check: a workspace file that must exist and be readable (repeatable)")
    start.add_argument("--check-text", metavar=("PATH", "TEXT"), nargs=2, action="append", default=[],
                       help="Acceptance check: a workspace file that must hold exactly this text (repeatable)")
    start.add_argument("--max-turns", type=int,
                       help="Model round trips allowed, 1 to 10000 (default 8, or 1000 on an open seat)")
    for cmd in ("resume", "status", "events", "cancel", "checkpoints"):
        sub.add_parser(cmd).add_argument("task_id")
    rewind = sub.add_parser("rewind", help="Put a task's workspace back to one of its checkpoints "
                                           "(needs --checkpoint-dir; refused while a worker runs it)")
    rewind.add_argument("task_id")
    rewind.add_argument("checkpoint", type=int, nargs="?", default=0, help="Checkpoint number (default 0, the start)")
    reseat = sub.add_parser("reseat", help="Hand an unfinished task to another registered model between runs")
    reseat.add_argument("task_id")
    reseat.add_argument("profile", help="A registered profile, such as 'local' or 'fixture'")
    capped = sub.add_parser("raise-cap", help="Let a hosted task that stopped at its own token cap go on, up to "
                                              "TOKENS tokens in all (then run 'resume' with --hosted)")
    capped.add_argument("task_id")
    capped.add_argument("tokens", type=int)
    approval = sub.add_parser("approve")
    approval.add_argument("task_id")
    approval.add_argument("operation")
    approval.add_argument("decision", choices=("allow", "deny"))
    sub.add_parser("migrate")
    sub.add_parser("vector-init")
    for vector_cmd in ("vector-attach", "vector-recall"):
        vector_parser = sub.add_parser(vector_cmd)
        vector_parser.add_argument("scope")
        if vector_cmd == "vector-attach":
            vector_parser.add_argument("memory_id")
        vector_parser.add_argument("profile")
        vector_parser.add_argument("vector", help="JSON array of numbers; synthetic or operator supplied")
    sub.add_parser("list").add_argument(
        "--all-workspaces", action="store_true", help="Explicit database-wide task metadata inventory")
    add = sub.add_parser("remember")
    add.add_argument("scope")
    add.add_argument("source")
    add.add_argument("content")
    add.add_argument("--ttl-seconds", type=float)
    find = sub.add_parser("recall")
    find.add_argument("scope")
    find.add_argument("term", default="", nargs="?")
    rm = sub.add_parser("forget")
    rm.add_argument("scope")
    rm.add_argument("key")
    inventory = sub.add_parser("memory-list", help="List private note metadata, without note content")
    export = sub.add_parser("memory-export", help="Write an operator-only scope snapshot to a new private file")
    for admin in (inventory, export):
        admin.add_argument("scope")
        admin.add_argument("--unbound", action="store_true", help="Select only notes without a workspace")
    inventory.add_argument("--after", default="")
    inventory.add_argument("--limit", type=int, default=50)
    export.add_argument("destination")
    plan = sub.add_parser("schedule")
    plan.add_argument("task_id")
    plan.add_argument("due", type=float, help="Unix epoch seconds")
    repeat = sub.add_parser("recurring", help="Manage an explicitly approved local fixture schedule")
    recurring = repeat.add_subparsers(dest="recurring_action", required=True)
    create = recurring.add_parser("create")
    create.add_argument("starts", type=int, help="First slot in Unix epoch seconds")
    create.add_argument("stops", type=int, help="Exclusive expiry in Unix epoch seconds")
    create.add_argument("interval", type=int, help="Interval in seconds")
    create.add_argument("--approve-fixture", action="store_true")
    for action in ("inspect", "tick", "pause", "resume", "cancel"):
        recurring.add_parser(action).add_argument("schedule_id")
    recurring.add_parser("work-once", help="Process one due fixed fixture for this workspace")
    poll = recurring.add_parser("poll", help="Run only one already-approved fixture recurrence for a bounded window")
    poll.add_argument("schedule_id")
    poll.add_argument("--run-seconds", type=int, required=True)
    poll.add_argument("--poll-seconds", type=float, default=1.0)
    sub.add_parser("worker-once")
    sub.add_parser("worker-run").add_argument("--poll-seconds", type=float, default=1.0)
    sub.add_parser("jobs")
    sub.add_parser("backup").add_argument("destination")
    args = parser.parse_args(argv)
    try:
        if args.workspace_profile is not None:
            if args.git_read:
                raise ValueError("Git requires an explicit --workspace, not a workspace profile")
            if args.command not in {"status", "events", "resume", "approve", "cancel", "reseat", "list"}:
                raise ValueError("workspace profiles only select existing task commands")
            from .workspace_profile import load
            workspace = load(args.workspace_profile)
        else:
            workspace = Workspace(args.workspace) if args.workspace else None
        if args.command == "list" and args.all_workspaces and workspace is not None:
            raise ValueError("choose either --workspace or --all-workspaces")
        if args.python_uses_directory is not None and args.command not in {"start", "resume", "worker-once", "worker-run"}:
            raise ValueError("Python use lookup is available only for starting or running workspace tasks")
        skill = None
        if args.command == "start" and any(
                arg is not None for arg in (args.skill, args.skill_sha256, args.global_skill_root)):
            if workspace is None or args.skill is None or args.skill_sha256 is None:
                raise ValueError("reviewed skill requires a workspace, qualified ID and review SHA-256")
            if (args.local_model is not None or args.hosted
                    or args.allow_file_write or args.require_live_review or args.git_read
                    or args.python_uses_directory is not None
                    or args.memory_scope is not None or args.project_guidance is not None
                    or args.guidance_sha256 is not None):
                raise ValueError("reviewed skill tasks are scope-free simulations with no other reference sources")
            if args.global_skill_root is not None and not args.skill.startswith("global:"):
                raise ValueError("the private global root is only used for a global skill")
            from .skill_context import select
            try:
                skill = select(args.workspace, workspace.identity(), args.skill, args.skill_sha256,
                               args.global_skill_root)
            except OSError:
                raise ValueError("skill root or document is missing, linked, or unavailable") from None
        identity = None
        if args.command == "start" and (args.agent_manifest is not None or args.agent_sha256 is not None):
            if workspace is None or args.agent_manifest is None or args.agent_sha256 is None:
                raise ValueError("reviewed agent identity requires a workspace, private manifest and review SHA-256")
            if (args.local_model is not None or args.hosted or args.allow_file_write or args.require_live_review
                    or args.git_read
                    or args.python_uses_directory is not None or args.memory_scope is not None
                    or args.project_guidance is not None or args.guidance_sha256 is not None or skill is not None):
                raise ValueError("reviewed agent identity tasks are tool-free standalone simulations")
            from .agent_context import select
            try:
                identity = select(workspace, args.agent_manifest, args.agent_sha256)
            except OSError:
                raise ValueError("private agent identity manifest is unavailable") from None
        from .governed_surface import selected_gate
        governance = selected_gate(args.governance_config, outside=workspace.root if workspace else None)
        def admission():
            return governance.admission() if governance is not None else nullcontext()

        if args.command == "recurring":
            print(json.dumps(run_recurrence(args, workspace, governance), ensure_ascii=True))
            return 0
        dsn = os.environ.get("XENTECK_POSTGRES_DSN") if args.postgres else None
        if args.postgres and not dsn:
            raise ValueError("XENTECK_POSTGRES_DSN is required")
        if args.command in {"memory-list", "memory-export"} and (workspace is None) == (not args.unbound):
            raise ValueError("choose an explicit --workspace or --unbound, not both")
        if args.command == "migrate" and not dsn:
            raise ValueError("migrate requires --postgres")
        trusted_git = shutil.which("git") if args.git_read else None
        if args.git_read and (not workspace or not trusted_git):
            raise ValueError("--git-read requires trusted Git and an explicit workspace")
        ledger, engine = build_runtime(args.db, workspace, args.local_model, postgres_dsn=dsn,
                                       migrate=args.command == "migrate", git_executable=trusted_git,
                                       python_uses_directory=args.python_uses_directory, governance=governance,
                                       **seat_options(args))
        if args.command in {"status", "events", "resume", "approve", "cancel", "reseat", "raise-cap"}:
            require_task_workspace(ledger, args.task_id, engine.workspace)
        if governance is not None and (args.command in {"resume", "worker-once", "worker-run"}
                                       or (args.command == "start" and not args.queue_only)):
            # Auto-recover (Grandpa's ruling of 2026-12-16), once, before this process takes work.
            from .governed_surface import recover_on_start
            recover_on_start(governance)
        if args.command == "migrate":
            result = {"schema": "ready"}
        elif args.command.startswith("vector-"):
            from time import time
            from .vector_memory import VectorMemory
            vectors = VectorMemory(ledger, install=args.command == "vector-init")
            if args.command == "vector-init":
                result = {"vectors": "ready"}
            elif args.command == "vector-attach":
                result = {"attached": vectors.attach(args.scope, args.memory_id, args.profile,
                                                     json.loads(args.vector), workspace=engine.workspace)}
            else:
                result = vectors.nearest(args.scope, args.profile, json.loads(args.vector),
                                         now=time(), workspace=engine.workspace)
        elif args.command == "list":
            result = ledger.list(None if args.all_workspaces else engine.workspace)
        elif args.command in {"remember", "recall", "forget", "memory-list", "memory-export", "schedule", "worker-once", "worker-run", "jobs", "backup"}:
            state = State(ledger)
            if args.command == "remember":
                result = {"id": state.remember(args.scope, args.source, args.content, args.ttl_seconds,
                                               workspace=engine.workspace)}
            elif args.command == "recall":
                result = state.search(args.scope, args.term, workspace=engine.workspace)
            elif args.command == "forget":
                result = {"deleted": state.forget(args.scope, args.key, workspace=engine.workspace)}
            elif args.command == "memory-list":
                result = state.inventory(args.scope, workspace=engine.workspace, after=args.after, limit=args.limit)
            elif args.command == "memory-export":
                from .memory_admin import export_notes
                result = export_notes(state, args.scope, args.destination,
                                      workspace_root=workspace.root if workspace else None,
                                      workspace_id=engine.workspace)
            elif args.command == "schedule":
                with admission():
                    result = {"job": state.schedule(args.task_id, args.due, workspace=engine.workspace)}
            elif args.command == "jobs":
                result = state.jobs(engine.workspace)
            elif args.command == "backup":
                if workspace and Path(args.destination).resolve().is_relative_to(workspace.root.resolve()):
                    raise ValueError("backup must sit outside the tool workspace")
                result = {"backup": state.backup(args.destination)}
            else:
                from .worker import once, serve
                if args.command == "worker-run":
                    asyncio.run(serve(state, engine, interval=args.poll_seconds,
                                      emit=lambda event: print(json.dumps(event), flush=True)))
                    return 0
                result = asyncio.run(once(state, engine))
        elif args.command == "start":
            scopes = ["files:read"] if workspace else []
            if args.memory_scope is not None:
                from .reference_context import grant
                scopes.append(grant(args.memory_scope))
            if trusted_git:
                scopes.append("git:read")
            if args.python_uses_directory is not None:
                from .python_use_tool import NAME
                scopes.append(engine.broker.specs[NAME].scope)
            if args.allow_file_write and workspace:
                scopes.append("files:write")
            if args.open_seat:
                if workspace is None or args.require_live_review or skill is not None or identity is not None:
                    raise ValueError("an open seat needs a workspace and excludes live review, skills and identities")
                scopes.extend(item for item in open_seat_scopes(engine) if item not in scopes)
            if args.require_live_review:
                scopes.append(LIVE_REVIEW_SCOPE)
            guidance = None
            if args.project_guidance is not None or args.guidance_sha256 is not None:
                if workspace is None or args.project_guidance is None or args.guidance_sha256 is None:
                    raise ValueError("project guidance requires a workspace, directory and reviewed fingerprint")
                from .project_guidance import resolve
                guidance = resolve(workspace, args.project_guidance)
                if args.guidance_sha256 != guidance["sha256"]:
                    raise ValueError("project guidance changed; preview and review it again")
            profile = (AGENT_PROFILE if identity is not None else SKILL_PROFILE if skill is not None else
                       new_task_profile(engine, args.local_model))
            check = None
            if args.check_command is not None or args.check_file or args.check_text:
                if args.check_command is not None and "shell.run" not in engine.broker.specs:
                    raise ValueError("--check-command needs the seat's shell (--shell-image or a solid room)")
                if (args.check_file or args.check_text) and "file.read" not in engine.broker.specs:
                    raise ValueError("--check-file and --check-text need a workspace")
                check = {}
                if args.check_command is not None:
                    check["command"] = args.check_command
                if args.check_file or args.check_text:
                    check["files"] = ([{"path": path} for path in args.check_file]
                                      + [{"path": path, "text": text} for path, text in args.check_text])
            with admission() as generation:
                from .ledger import DEFAULT_TURNS, OPEN_SEAT_TURNS
                turns = args.max_turns or (OPEN_SEAT_TURNS if args.open_seat else DEFAULT_TURNS)
                task_id = ledger.create(args.prompt, profile=profile, max_turns=turns,
                                        scopes=() if (skill is not None or identity is not None) else scopes,
                                        workspace=engine.workspace, guidance=guidance, skill_reference=skill,
                                        agent_identity=identity, check=check)
            if not args.queue_only:
                asyncio.run(engine.run(task_id, generation=generation))
            result = status(ledger, task_id)
        elif args.command == "events":
            result = ledger.events(args.task_id)
        elif args.command in {"checkpoints", "rewind"}:
            store = getattr(engine, "checkpoints", None)
            if store is None:
                raise ValueError(f"{args.command} needs --checkpoint-dir")
            require_task_workspace(ledger, args.task_id, engine.workspace)
            if args.command == "checkpoints":
                result = {"task": args.task_id, "checkpoints": store.listing(args.task_id)}
            else:
                guard = getattr(ledger, "worker_lock", None)
                # The operator's own recovery step, like editing files by hand: allowed during a
                # hold, never while a worker runs the task.
                with (guard(args.task_id) if guard else exclusively(ledger.path, args.task_id)):
                    result = asyncio.run(store.restore(args.task_id, args.checkpoint))
        else:
            if args.command == "resume":
                asyncio.run(engine.run(args.task_id))
            elif args.command == "approve":
                with admission():
                    ledger.approve(args.task_id, args.operation, args.decision, f"uid:{os.getuid()}")
            elif args.command == "cancel":
                ledger.cancel(args.task_id)
            elif args.command == "reseat":
                engine.reseat(args.task_id, args.profile)
            elif args.command == "raise-cap":
                from .hosted import raise_cap
                guard = getattr(ledger, "worker_lock", None)
                # The operator's authority over spend, like an approval: refused during a hold, and
                # never while a worker runs the task.
                with admission(), (guard(args.task_id) if guard else exclusively(ledger.path, args.task_id)):
                    raise_cap(ledger, args.task_id, args.tokens, f"uid:{os.getuid()}")
            result = status(ledger, args.task_id)
        print(json.dumps(result, ensure_ascii=True))
        return 1 if isinstance(result, dict) and result.get("state") == "FAILED" else 0
    except sqlite3.Error:
        parser.exit(2, "local SQLite state is unavailable or invalid\n")
    except (Conflict, KeyError, OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
