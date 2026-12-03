"""Loopback operator API. No public listener, cookies, or model-issued credentials."""
import asyncio
import hmac
import json
import os

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .cli import build_runtime, status
from .ledger import Conflict, TERMINAL
from .workspace import Workspace


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prompt: str = Field(min_length=1, max_length=4096)
    allow_file_write: bool = False
    max_turns: int = Field(default=8, ge=1, le=100)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: str = Field(pattern=r"^(allow|deny)$")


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


def create_app(db, workspace, token, model=None, allowed_hosts=("localhost", "127.0.0.1"), postgres_dsn=None):
    if not token or len(token) < 32:
        raise ValueError("configure a randomly generated operator token of 32 or more characters")
    ledger, engine = build_runtime(db, Workspace(workspace), model, postgres_dsn=postgres_dsn)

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

    app = FastAPI(dependencies=[Depends(authorize)], openapi_url=None, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    worker = asyncio.Lock()

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["cache-control"] = "no-store"
        response.headers["x-content-type-options"] = "nosniff"
        return response

    @app.get("/health")
    def health():
        return {"status": "ready"}

    @app.post("/tasks", status_code=201)
    async def start(request: Request):
        args = await body(request, Start)
        scopes = ("files:read", "files:write") if args.allow_file_write else ("files:read",)
        key = ledger.create(args.prompt, profile="local" if model else "fixture",
                            max_turns=args.max_turns, scopes=scopes, workspace=engine.workspace)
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
            except Conflict:
                if task(key)["state"] != "CANCELLED":
                    raise HTTPException(409, "task changed or already running") from None
        return status(ledger, key)

    @app.post("/tasks/{key}/approval")
    async def approval(key: str, request: Request):
        task(key)
        value = await body(request, Approval)
        try:
            ledger.approve(key, value.operation, value.decision, "local-api-operator")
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
    async def event_stream(key: str, request: Request, after: int = 0):
        task(key)
        current = request.headers.get("last-event-id", str(after))
        if not current.isascii() or not current.isdecimal() or len(current) > 11:
            raise HTTPException(422, "invalid event offset")

        async def frames():
            last = int(current)
            for _ in range(50):
                if await request.is_disconnected():
                    return
                for event in ledger.events(key, last):
                    last = event["seq"]
                    yield f"id: {last}\nevent: audit\ndata: {json.dumps(event, ensure_ascii=True)}\n\n"
                if ledger.get(key)["state"] in TERMINAL | {"WAITING_APPROVAL", "NEW"}:
                    break
                await asyncio.sleep(0.2)

        return StreamingResponse(frames(), media_type="text/event-stream")

    return app


def main():
    import argparse
    import uvicorn

    os.umask(0o077)
    cli = argparse.ArgumentParser()
    backend = cli.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db")
    backend.add_argument("--postgres", action="store_true")
    cli.add_argument("--workspace", required=True)
    cli.add_argument("--port", type=int, default=8765)
    args = cli.parse_args()
    dsn = os.environ.get("XENTECK_POSTGRES_DSN") if args.postgres else None
    if args.postgres and not dsn:
        cli.error("XENTECK_POSTGRES_DSN is required")
    uvicorn.run(create_app(args.db, args.workspace, os.environ.get("XENTECK_OPERATOR_TOKEN"), postgres_dsn=dsn),
                host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
