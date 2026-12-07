"""Trusted stdio peer serving exactly one synthetic handoff resource; no tools."""
import argparse

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.resources import FunctionResource
from pydantic import AnyUrl

from .brain_fixture import PROJECT, RESOURCE, ROOM, URI, _encoded, snapshot


def serve_fixture(revision):
    text = _encoded(snapshot(PROJECT, ROOM, revision)).decode("ascii")
    peer = FastMCP("XenTeck synthetic shared brain")
    peer.add_resource(FunctionResource(uri=AnyUrl(URI), name=RESOURCE, mime_type="text/plain",
                                       description="Fixed synthetic handoff counts; no live workspace", fn=lambda: text))
    return peer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("revision", type=int, choices=(1, 2))
    args = parser.parse_args(argv)
    serve_fixture(args.revision).run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
