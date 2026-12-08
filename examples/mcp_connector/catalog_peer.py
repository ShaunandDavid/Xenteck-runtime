"""Dependency-free MCP stdio example. Serves virtual manuals, not the filesystem."""
import json
import os
import sys

PROTOCOL = "2025-11-25"
TOOL = "read_text"
MANUALS = {"starter.txt": "Fixture fitting: use the blue adapter.",
           "maintenance.txt": "Fixture maintenance: wipe with a dry cloth."}
MAX_LINE = 8192


def reply(request_id, **body):
    output = {"jsonrpc": "2.0", "id": request_id, **body}
    print(json.dumps(output, ensure_ascii=True, allow_nan=False), flush=True)


def error(request_id, code, message):
    reply(request_id, error={"code": code, "message": message})


def serve(revision):
    phase = "new"
    schema = {"type": "object", "additionalProperties": False, "required": ["path"],
              "properties": {"path": {"type": "string", "minLength": 1,
                                      "maxLength": 32 if revision == "baseline" else 48}}}
    while line := sys.stdin.buffer.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE or not line.endswith(b"\n"):
            return 2
        try:
            request = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            error(None, -32700, "Invalid fixture message")
            continue
        if (type(request) is not dict or request.get("jsonrpc") != "2.0"
                or type(request.get("method")) is not str):
            error(None, -32600, "Invalid fixture request")
            continue
        method = request["method"]
        if "id" not in request:
            if method == "notifications/initialized" and phase == "initializing":
                phase = "ready"
            continue
        rid = request["id"]
        if type(rid) not in (int, str):
            error(None, -32600, "Invalid fixture request ID")
            continue
        params = request.get("params", {})
        if type(params) is not dict:
            error(rid, -32602, "Invalid fixture parameters")
        elif method == "initialize" and phase == "new":
            phase = "initializing"
            reply(rid, result={"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                               "serverInfo": {"name": "virtual-manuals", "version": "1.0.0"}})
        elif method == "ping":
            reply(rid, result={})
        elif phase != "ready":
            error(rid, -32600, "Initialize the fixture first")
        elif method == "tools/list" and not params:
            reply(rid, result={"tools": [{"name": TOOL, "description": "Read one virtual fixture manual",
                                        "inputSchema": schema, "annotations": {"readOnlyHint": True}}]})
        elif method == "tools/call":
            args = params.get("arguments")
            if (params.get("name") != TOOL or type(args) is not dict or args.keys() != {"path"}
                    or type(args["path"]) is not str or args["path"] not in MANUALS):
                error(rid, -32602, "Only an exact virtual manual read is supported")
            else:
                reply(rid, result={"isError": False,
                                   "content": [{"type": "text", "text": MANUALS[args["path"]]}]})
        else:
            error(rid, -32601, "Fixture method not supported")
    return 0


if __name__ == "__main__":
    # The demonstration runner deliberately admits zero caller environment variables.
    if any(key != "LC_CTYPE" or value != "C.UTF-8" for key, value in os.environ.items()):
        raise SystemExit("Use the demonstration runner to start a clean peer.")
    if len(sys.argv) != 2 or sys.argv[1] not in {"baseline", "revised"}:
        raise SystemExit("Select a fixed connector fixture revision.")
    raise SystemExit(serve(sys.argv[1]))
