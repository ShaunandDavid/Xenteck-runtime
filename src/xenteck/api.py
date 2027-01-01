"""Loopback operator API. No public listener, cookies, or model-issued credentials."""
import asyncio
from contextlib import asynccontextmanager, nullcontext
import hmac
import ipaddress
import json
import os
import re
import stat
import sqlite3
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .ledger import DEFAULT_TURNS, OPEN_SEAT_TURNS
from .cli import add_seat_options, build_runtime, new_task_profile, open_seat_scopes, seat_options, status
from .governance import GovernanceHeld
from .ledger import Conflict, TERMINAL
from .inbox import Inbox, MAX_BODY
from .state import State
from .task_history import page as task_history_page
from .workspace import Workspace
from .workflow import Node, Workflow
from .workflow_progress import progress as workflow_progress


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prompt: str = Field(min_length=1, max_length=4096)
    allow_file_write: bool = False
    open_seat: bool = False
    max_turns: int | None = Field(default=None, ge=1, le=10_000)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: str = Field(pattern=r"^(allow|deny)$")


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    prompt: str = Field(min_length=1, max_length=4096)
    depends_on: list[str] = Field(default_factory=list, max_length=19)
    profile: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$", default="fixture")
    scopes: list[str] = Field(default_factory=lambda: ["files:read"], max_length=2)
    output: str | None = None
    turns: int = Field(default=8,ge=1,le=16)


class GraphPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    nodes: list[GraphNode] = Field(min_length=1,max_length=20)
    parallel: int = Field(default=2,ge=1,le=4)
    due: float | None = None


async def body(request, schema):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 20_000:
            raise HTTPException(413, "request exceeds limit")
    try:
        return schema.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "malformed request") from None


def create_app(db, workspace, token, model=None, allowed_hosts=("localhost", "127.0.0.1"), postgres_dsn=None, *,
               workflow_root=None, workflow_profiles=None, console=None, webhook_secret=None, governance=None,
               seat=None, chat=None):
    if not token or len(token) < 32:
        raise ValueError("configure a randomly generated operator token of 32 or more characters")
    # In tryout mode the folder is the model's own: its file tools hold back no names in it.
    tryout = bool((seat or {}).get("tryout"))
    ledger, engine = build_runtime(db, Workspace(workspace, **({"private": frozenset()} if tryout else {})), model, postgres_dsn=postgres_dsn, governance=governance,
                                   **(seat or {}))
    State(ledger)  # History includes redacted queue metadata.
    if (workflow_root is None) != (workflow_profiles is None):
        raise ValueError("configure both workflow workspaces and profiles")
    graph = Workflow(ledger, workflow_root, workflow_profiles, governance=governance) if workflow_root is not None else None
    inbox=Inbox(ledger,webhook_secret) if webhook_secret is not None else None
    static = None
    if console is not None:
        static=Path(console).resolve(strict=True)
        if not (static / "index.html").is_file():
            raise ValueError("build the console before serving it")

    def authorize(request: Request):
        presented = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(presented, ("Bearer " + token).encode()):
            raise HTTPException(401, "operator authentication required", headers={"WWW-Authenticate": "Bearer"})

    def task(key):
        try:
            row = ledger.get(key)
        except KeyError:
            raise HTTPException(404, "task not found") from None
        if row["workspace"] != engine.workspace:
            raise HTTPException(404, "task not found")
        return row

    chats = None
    if chat is not None:
        from . import chat_api
        chat = dict(chat)
        chats = chat_api.Chats(engine, ledger, Workspace(workspace), open_seat_scopes(engine), governance,
                               chat.pop("hearing", None))
        chats.projects = chat.pop("projects", None)  # projects.Projects: the rooms on this machine, where there are any

    @asynccontextmanager
    async def lifespan(_):
        if chats is not None:
            settling = asyncio.create_task(chats.pictures())  # which model makes pictures, without holding up the start
        yield
        if chats is not None:
            settling.cancel()
            await chats.close()

    app = FastAPI(dependencies=[Depends(authorize)], openapi_url=None, docs_url=None, redoc_url=None,
                  lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    worker = asyncio.Lock()
    if static is not None:
        app.mount("/console", StaticFiles(directory=static,html=True,follow_symlink=False),name="console")

    if chats is not None:
        # The page itself (three files, no secret in them) needs no token, like the console's files.
        window = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
        window.add_api_route("/", lambda: chat_api.page(""), methods=["GET"])
        window.add_api_route("/{name}", chat_api.page, methods=["GET"])
        chat_api.attach(app, chats, chat)
        app.mount("/window", window, name="chat window")
        app.mount("/show", chat_api.shown(chats), name="pages a model built")

    @app.middleware("http")
    async def private_responses(request, call_next):
        if chats is not None and chat_api.misplaced(request):
            from fastapi.responses import JSONResponse
            response = JSONResponse(status_code=404, content={"detail": "nothing here; open the window from its shortcut"})
        else:
            response = await call_next(request)
        response.headers["cache-control"] = "no-store"
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "no-referrer"
        if request.url.path.startswith("/console"):
            response.headers["content-security-policy"] = (
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        if request.url.path.startswith("/window"):
            response.headers["content-security-policy"] = chat_api.CSP
        if chats is not None and request.url.path.startswith("/show/"):
            response.headers["content-security-policy"] = chat_api.SHOWN_CSP
        return response

    @app.exception_handler(GovernanceHeld)
    async def held(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=503, content={"detail": "governance holds or fences execution"})

    def admission():
        return governance.admission() if governance is not None else nullcontext()

    @app.get("/governance")
    def governance_status():
        if governance is None:
            return {"configured": False}
        observed = governance.open_generation()
        return {"configured": True, **observed}

    @app.get("/health")
    def health():
        return {"status": "ready"}

    @app.get("/tasks")
    def list_tasks():
        return ledger.list(workspace=engine.workspace)

    @app.get("/task-history")
    def task_history(request: Request):
        permitted = {"task_prefix", "profile", "state", "created_since", "cursor", "limit"}
        pairs = request.query_params.multi_items()
        keys = {key for key, _ in pairs}
        if not keys <= permitted or len(keys) != len(pairs):
            raise HTTPException(422, "invalid or repeated history filter")
        try:
            return task_history_page(ledger, workspace=engine.workspace, secret=token.encode(),
                                     **dict(pairs))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/tasks", status_code=201)
    async def start(request: Request):
        args = await body(request, Start)
        scopes = ("files:read", "files:write") if args.allow_file_write else ("files:read",)
        if args.open_seat:
            scopes += tuple(item for item in open_seat_scopes(engine) if item not in scopes)
        with admission():
            key = ledger.create(args.prompt, profile=new_task_profile(engine, model),
                                max_turns=args.max_turns or (OPEN_SEAT_TURNS if args.open_seat else DEFAULT_TURNS),
                                scopes=scopes, workspace=engine.workspace)
        return status(ledger, key)

    @app.get("/tasks/{key}")
    def inspect(key: str):
        task(key)
        return status(ledger, key)

    @app.post("/tasks/{key}/resume")
    async def resume(key: str):
        task(key)
        if worker.locked():
            raise HTTPException(409, "another task is running")
        async with worker:
            try:
                await engine.run(key)
            except GovernanceHeld:
                raise
            except Conflict:
                if task(key)["state"] != "CANCELLED":
                    raise HTTPException(409, "task changed or already running") from None
        return status(ledger, key)

    @app.post("/tasks/{key}/approval")
    async def approval(key: str, request: Request):
        task(key)
        value = await body(request, Approval)
        try:
            with admission():
                ledger.approve(key, value.operation, value.decision, "local-api-operator")
        except GovernanceHeld:
            raise
        except Conflict:
            raise HTTPException(409, "no matching pending approval") from None
        return status(ledger, key)

    @app.post("/tasks/{key}/cancel")
    async def cancel(key: str):
        task(key)
        try:
            ledger.cancel(key)
        except Conflict:
            raise HTTPException(409, "task changed; refresh its status") from None
        return status(ledger, key)

    @app.get("/tasks/{key}/events")
    async def event_stream(key: str, request: Request):
        task(key)
        offsets = request.query_params.getlist("after")
        cursors = request.headers.getlist("last-event-id")
        if len(offsets) > 1 or len(cursors) > 1:
            raise HTTPException(422, "invalid event offset")
        for cursor in offsets + cursors:
            if not cursor.isascii() or not cursor.isdecimal() or len(cursor) > 11:
                raise HTTPException(422, "invalid event offset")
        after = int((cursors or offsets or ["0"])[0])

        async def frames():
            last = after
            for _ in range(50):
                if await request.is_disconnected():
                    return
                try:
                    observed, events, more = await asyncio.to_thread(ledger.audit_page, key, engine.workspace, last)
                except KeyError:
                    return
                for event in events:
                    last = event["seq"]
                    yield f"id: {last}\nevent: audit\ndata: {json.dumps(event, ensure_ascii=True)}\n\n"
                if not more and observed in TERMINAL | {"WAITING_APPROVAL", "NEW"}:
                    return
                if not more:
                    await asyncio.sleep(0.2)

        return StreamingResponse(frames(), media_type="text/event-stream")

    def current_graph(key):
        if graph is None:
            raise HTTPException(404,"workflows are not configured")
        try:
            return graph.inspect(key)
        except (Conflict, KeyError, OSError, ValueError):
            raise HTTPException(404,"workflow not found") from None

    def current_node(key,label):
        current=current_graph(key)
        node=next((entry for entry in current["nodes"] if entry["label"]==label),None)
        if node is None:
            raise HTTPException(404,"node not found")
        return node

    @app.get("/workflows")
    def list_workflows():
        return {"available":graph is not None,"items":graph.list() if graph is not None else []}

    @app.post("/workflows",status_code=201)
    async def create_workflow(request: Request):
        if graph is None:
            raise HTTPException(404,"workflows are not configured")
        plan=await body(request,GraphPlan)
        if governance is not None:
            governance.admit()
        try:
            return current_graph(graph.create([Node(**node.model_dump()) for node in plan.nodes],
                                              parallel=plan.parallel,due=plan.due))
        except (ValueError, TypeError):
            raise HTTPException(422,"invalid workflow plan") from None

    @app.get("/workflows/{key}")
    def inspect_workflow(key: str):
        result=current_graph(key)
        for node in result["nodes"]:
            if node["status"] in {"WAITING","COMPLETE","FAILED"}:
                node["task"]=status(ledger,node["task_id"])
        return result

    @app.get("/workflows/{key}/progress")
    def inspect_workflow_progress(key: str):
        if graph is None:
            raise HTTPException(404, "workflows are not configured")
        try:
            return workflow_progress(key, graph.root, db_path=None if postgres_dsn else ledger.path,
                                     postgres_dsn=postgres_dsn)
        except ValueError:
            raise HTTPException(404, "workflow progress not found") from None
        except (OSError, sqlite3.Error, RuntimeError):
            raise HTTPException(503, "workflow progress is unavailable") from None

    @app.post("/workflows/{key}/run")
    async def run_workflow(key: str):
        current_graph(key)
        if worker.locked():
            raise HTTPException(409,"another task is running")
        async with worker:
            return {"executed":await graph.run_once(key)}

    @app.post("/workflows/{key}/cancel")
    def cancel_workflow(key: str):
        current_graph(key)
        graph.cancel(key)
        return inspect_workflow(key)

    @app.post("/workflows/{key}/nodes/{label}/approval")
    async def approve_node(key: str,label: str,request: Request):
        node=current_node(key,label)
        value=await body(request,Approval)
        if node["status"]!="WAITING":
            raise HTTPException(409,"no waiting node")
        try:
            with admission():
                ledger.approve(node["task_id"],value.operation,value.decision,"local-api-operator")
                graph.resume(key,label)
        except GovernanceHeld:
            raise
        except Conflict:
            raise HTTPException(409,"no matching pending approval") from None
        return inspect_workflow(key)

    @app.get("/workflows/{key}/nodes/{label}/events")
    async def node_events(key: str,label: str,after: int=0):
        node=current_node(key,label)
        if not 0<=after<=10**11:
            raise HTTPException(422,"invalid event offset")
        return ledger.events(node["task_id"],after)[:200]

    @app.get("/hook-events")
    def webhook_events():
        return {"available":inbox is not None,"items":inbox.latest() if inbox is not None else []}

    if inbox is not None:
        signals=FastAPI(openapi_url=None,docs_url=None,redoc_url=None)

        @signals.post("/",status_code=202)
        async def receive_signal(request: Request):
            guarded=("x-xenteck-delivery","x-xenteck-timestamp","x-xenteck-signature")
            values=[request.headers.getlist(name) for name in guarded]
            if any(len(items)!=1 for items in values):
                raise HTTPException(401,"unauthorized delivery")
            delivery,timestamp,claimed=(items[0] for items in values)
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>MAX_BODY:
                    raise HTTPException(413,"delivery exceeds limit")
                raw.extend(chunk)
            if not inbox.authenticate(delivery,timestamp,claimed,bytes(raw)):
                raise HTTPException(401,"unauthorized delivery")
            try:
                value=json.loads(raw)
                if not isinstance(value,dict) or set(value)!={"event"} or not isinstance(value["event"],str):
                    raise ValueError("invalid event")
                inbox.accept(delivery,value["event"])
            except Conflict:
                raise HTTPException(409,"delivery already received") from None
            except (UnicodeError,ValueError):
                raise HTTPException(422,"unrecognized payload") from None
            return {"accepted":True}

        app.mount("/webhooks/inbox",signals,name="webhook-inbox")

    return app


_SERVER_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",
                          re.ASCII)


def serving(host="127.0.0.1", tls_cert=None, tls_key=None, server_names=()):
    """Where and how to serve. Loopback by default; any other address only over TLS, with the
    names clients will use. Every request still needs the operator token."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError("--host must be an IP address, such as 0.0.0.0 or a LAN address") from None
    for name in server_names:
        try:
            ipaddress.ip_address(name)
        except ValueError:
            if not _SERVER_NAME.fullmatch(name) or len(name) > 253:
                raise ValueError(f"--server-name {name!r} is not a host name or IP address") from None
    if (tls_cert is None) != (tls_key is None):
        raise ValueError("give both --tls-cert and --tls-key")
    if not address.is_loopback and tls_cert is None:
        raise ValueError("serving beyond this machine needs TLS: give --tls-cert and --tls-key")
    if not address.is_loopback and not server_names:
        raise ValueError("serving beyond this machine needs the name or address clients use: give --server-name")
    if tls_key is not None:
        meta = os.stat(tls_key, follow_symlinks=False)
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
            raise ValueError("the TLS key must be a private file (mode 600) owned by the operator")
        if not stat.S_ISREG(os.stat(tls_cert).st_mode):
            raise ValueError("the TLS certificate must be a file")
    options = {"host": str(address)} | ({"ssl_certfile": str(tls_cert), "ssl_keyfile": str(tls_key)} if tls_cert else {})
    return options, list(dict.fromkeys(["localhost", "127.0.0.1", *server_names]))


def main():
    import argparse
    import uvicorn

    os.umask(0o077)
    cli = argparse.ArgumentParser()
    backend = cli.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db")
    backend.add_argument("--postgres", action="store_true")
    cli.add_argument("--workspace", required=True)
    from .governed_surface import add_options, recover_on_start, selected_gate
    add_options(cli)
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--host", default="127.0.0.1",
                     help="Address to listen on (default 127.0.0.1). Anything else, such as 0.0.0.0 for other "
                          "machines, needs --tls-cert, --tls-key and --server-name; the operator token is always required")
    cli.add_argument("--tls-cert", help="TLS certificate (PEM) to serve HTTPS")
    cli.add_argument("--tls-key", help="Private key for --tls-cert (PEM, mode 600)")
    cli.add_argument("--server-name", action="append", default=[],
                     help="A host name or address clients use to reach this server (repeatable)")
    cli.add_argument("--console-dir")
    cli.add_argument("--workflow-root")
    cli.add_argument("--workflow-profiles")
    cli.add_argument("--allow-local-model",action="store_true")
    cli.add_argument("--local-model", help="Run new tasks on an operator-selected, already installed Ollama model")
    add_seat_options(cli)
    args = cli.parse_args()
    dsn = os.environ.get("XENTECK_POSTGRES_DSN") if args.postgres else None
    if args.postgres and not dsn:
        cli.error("XENTECK_POSTGRES_DSN is required")
    from .profiles import load_profiles
    profiles=load_profiles(args.workflow_profiles,allow_local=args.allow_local_model) if args.workflow_profiles else None
    try:
        gate = selected_gate(args.governance_config, outside=args.workspace)
        listen, names = serving(args.host, args.tls_cert, args.tls_key, args.server_name)
        recover_on_start(gate)  # auto-recover (ruling of 2026-12-16), once, before serving work
    except (GovernanceHeld, OSError, ValueError) as exc:
        cli.error(str(exc))
    uvicorn.run(create_app(args.db,args.workspace,os.environ.get("XENTECK_OPERATOR_TOKEN"),postgres_dsn=dsn,
                           console=args.console_dir,workflow_root=args.workflow_root,workflow_profiles=profiles,
                           webhook_secret=os.environ.get("XENTECK_WEBHOOK_SECRET"),governance=gate,
                           model=args.local_model,seat=seat_options(args),allowed_hosts=names),
                **listen,port=args.port,access_log=False,proxy_headers=False)


if __name__ == "__main__":
    main()
