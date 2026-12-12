"""Read-only Streamable HTTP MCP on loopback. No remote credential broker."""
import asyncio
from dataclasses import dataclass, field
import hmac
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import McpError
from starlette.responses import PlainTextResponse

from .governed_surface import check_connector, peer_enrollment_field, peer_operation
from .mcp_local import approved_call, checked_call_input, create_server
from .mcp_reference import reference_request, validate_request


def _validate_token(token):
    if not isinstance(token,str) or not token.isascii() or not 32<=len(token)<=256 or not token.isprintable() or " " in token:
        raise ValueError("configure a separate random MCP token of at least 32 characters")


class OperatorBearer:
    def __init__(self,app,token):
        self.app=app
        self.expected=("Bearer "+token).encode()

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            await self.app(scope,receive,send)
            return
        matches=[value for name,value in scope["headers"] if name==b"authorization"]
        if len(matches)!=1 or not hmac.compare_digest(matches[0],self.expected):
            await PlainTextResponse("MCP operator authentication required",status_code=401,
                                    headers={"www-authenticate":"Bearer","cache-control":"no-store"})(scope,receive,send)
            return
        async def reply(message):
            if message["type"]=="http.response.start":
                message["headers"]=[*message["headers"],(b"cache-control",b"no-store")]
            await send(message)
        await self.app(scope,receive,reply)


def create_http_app(workspace,token,*,port=8877,catalog=None,allow_path_tool=True):
    _validate_token(token)
    if type(port) is not int or not 1<=port<=65535:
        raise ValueError("invalid local MCP port")
    settings=TransportSecuritySettings(allowed_hosts=[f"127.0.0.1:{port}",f"localhost:{port}"],
                                       allowed_origins=[f"http://127.0.0.1:{port}",f"http://localhost:{port}"])
    server=create_server(workspace,catalog=catalog,allow_path_tool=allow_path_tool,host="127.0.0.1",port=port,stateless_http=True,json_response=True,
                         streamable_http_path="/mcp",transport_security=settings,max_request_body_size=16_384)
    app=server.streamable_http_app()
    app.add_middleware(OperatorBearer,token=token)
    return app


@dataclass(frozen=True)
class HttpReadPeer:
    endpoint: str
    token: str = field(repr=False)
    timeout: float = 8.0
    _enrollment: tuple | None = peer_enrollment_field()

    def __post_init__(self):
        _validate_token(self.token)
        url=urlsplit(self.endpoint)
        if (not 0<self.timeout<=30 or url.scheme!="http" or url.username or url.password
            or url.hostname!="127.0.0.1" or url.port is None or url.path!="/mcp"
            or url.query or url.fragment or url.netloc!=f"127.0.0.1:{url.port}"):
            raise ValueError("MCP endpoint must be a literal loopback /mcp URL")

    @peer_operation
    async def call(self, name, arguments, *, expected_input_schema_sha256=None, transport=None):
        if name!="read_text":
            raise PermissionError("HTTP peer only permits read_text")
        arguments = checked_call_input(name, arguments, expected_input_schema_sha256)
        failure,result=None,None
        async with asyncio.timeout(self.timeout):
            async with httpx.AsyncClient(trust_env=False,follow_redirects=False,transport=transport,
                                         headers={"authorization":"Bearer "+self.token}) as client:
                check_connector()
                async with streamable_http_client(self.endpoint,http_client=client,
                                                  terminate_on_close=False) as (read,write,_):
                    async with ClientSession(read,write) as session:
                        failure, result = await approved_call(session, name, arguments,
                                                              expected_input_schema_sha256=expected_input_schema_sha256)
        if failure:
            raise ValueError(failure)
        return result

    @peer_operation
    async def reference(self, policy, operation, name=None, arguments=None, *, transport=None):
        validate_request(policy, operation, name, arguments)
        error, result = None, None
        async with asyncio.timeout(self.timeout):
            async with httpx.AsyncClient(trust_env=False, follow_redirects=False, transport=transport,
                                         headers={"authorization": "Bearer " + self.token}) as client:
                check_connector()
                async with streamable_http_client(self.endpoint, http_client=client,
                                                  terminate_on_close=False) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        try:
                            result = await reference_request(session, policy, operation, name, arguments)
                        except (McpError, OSError, ValueError):
                            error = "peer reference request failed"
        if error:
            raise ValueError(error)
        return result


def main():
    import argparse
    import os
    import uvicorn

    cli=argparse.ArgumentParser(description="Run the local read-only MCP HTTP endpoint")
    cli.add_argument("--workspace",required=True)
    cli.add_argument("--port",type=int,default=8877)
    cli.add_argument("--catalog",help="Approved read-only resource and template catalog")
    cli.add_argument("--references-only",action="store_true")
    args=cli.parse_args()
    app=create_http_app(args.workspace,os.environ.get("XENTECK_MCP_TOKEN"),port=args.port,catalog=args.catalog,allow_path_tool=not args.references_only)
    uvicorn.run(app,host="127.0.0.1",port=args.port,access_log=False,proxy_headers=False)


if __name__=="__main__":
    main()
