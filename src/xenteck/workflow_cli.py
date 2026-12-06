"""Local operator CLI for persisted workflow plans."""
import argparse
import asyncio
import json
import os

from .cli import status
from .extension_profiles import select as select_extensions
from .extensions import ExtensionRegistry, load_extensions
from .ledger import Conflict, Ledger
from .plugin_store import PluginStore
from .profiles import load_profiles, read_json
from .workflow import Node, Workflow


def parse_nodes(items, extensions):
    if not isinstance(items,list) or not all(isinstance(item,dict) for item in items):
        raise ValueError("workflow plan must be a JSON array of node objects")
    result=[]
    for item in items:
        fields=dict(item)
        skills=fields.pop("skills",[])
        result.append(extensions.activate(Node(**fields),skills))
    return tuple(result)



def load_nodes(path, extensions):
    return parse_nodes(read_json(path, 64 * 1024), extensions)


def main(argv=None):
    os.umask(0o077)
    parser=argparse.ArgumentParser(description="Manage local workflows and their operator approval gates")
    backend=parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--db")
    backend.add_argument("--postgres",action="store_true")
    parser.add_argument("--workspaces",required=True)
    parser.add_argument("--profiles",required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--extensions", help="Use a direct local catalog, pinned at workflow creation")
    source.add_argument("--extension-registry", help="Use an enrolled local extension profile")
    source.add_argument("--plugin-store", help="Use a private local store of reviewed declarative plugins")
    parser.add_argument("--plugin", metavar="NAME@REVISION")
    parser.add_argument("--plugin-sha256")
    parser.add_argument("--extension-profile")
    parser.add_argument("--allow-local-model",action="store_true")
    sub=parser.add_subparsers(dest="command",required=True)
    create=sub.add_parser("create")
    create.add_argument("plan")
    create.add_argument("--parallel",type=int,default=2)
    create.add_argument("--due",type=float)
    for name in ("inspect","run-once","cancel"):
        sub.add_parser(name).add_argument("workflow")
    batch=sub.add_parser("run-batch",help="Run one bounded batch of already eligible fixture nodes")
    batch.add_argument("workflow")
    batch.add_argument("--limit",type=int,required=True)
    for name in ("resume","approve"):
        subcommand=sub.add_parser(name)
        subcommand.add_argument("workflow")
        subcommand.add_argument("label")
        if name=="approve":
            subcommand.add_argument("operation")
            subcommand.add_argument("decision",choices=("allow","deny"))
    args=parser.parse_args(argv)
    try:
        if args.command=="run-batch" and (args.allow_local_model or not 1 <= args.limit <= 4):
            raise ValueError("foreground batch requires fixtures only and a limit from 1 to 4")
        if args.postgres:
            from .postgres import PostgresLedger
            dsn=os.environ.get("XENTECK_POSTGRES_DSN")
            if not dsn:
                raise ValueError("XENTECK_POSTGRES_DSN is required")
            ledger=PostgresLedger(dsn)
        else:
            ledger=Ledger(args.db)
        if bool(args.extension_registry) != bool(args.extension_profile):
            raise ValueError("use --extension-registry and --extension-profile together")
        plugin_flags = [arg is not None for arg in (args.plugin_store, args.plugin, args.plugin_sha256)]
        if any(plugin_flags) and not all(plugin_flags):
            raise ValueError("use --plugin-store, --plugin and --plugin-sha256 together")
        if args.plugin_store:
            extensions = PluginStore(args.plugin_store, args.workspaces).select(args.plugin, args.plugin_sha256)
        elif args.extension_registry:
            extensions=select_extensions(args.extension_registry,args.extension_profile,workspace_root=args.workspaces)
        elif args.extensions:
            extensions=load_extensions(args.extensions,workspace_root=args.workspaces)
        else:
            extensions=ExtensionRegistry()
        workflow=Workflow(ledger,args.workspaces,load_profiles(args.profiles,allow_local=args.allow_local_model),
                          extensions=extensions)
        if args.command=="create":
            key=workflow.create(load_nodes(args.plan,extensions),parallel=args.parallel,due=args.due)
            result=workflow.inspect(key)
        elif args.command=="run-once":
            result={"executed":asyncio.run(workflow.run_once(args.workflow))}
        elif args.command=="run-batch":
            results=asyncio.run(workflow.run_batch(args.workflow,limit=args.limit))
            result={"executed":results}
            if any(row["status"]=="INTERRUPTED" for row in results):
                print(json.dumps(result,ensure_ascii=True))
                return 1
        elif args.command=="inspect":
            result=workflow.inspect(args.workflow)
            for node in result["nodes"]:
                if node["status"] in {"WAITING","COMPLETE","FAILED"}:
                    node["task"]=status(ledger,node["task_id"])
        else:
            if args.command=="cancel":
                workflow.cancel(args.workflow)
            elif args.command=="resume":
                workflow.resume(args.workflow,args.label)
            else:
                node=next((n for n in workflow.inspect(args.workflow)["nodes"] if n["label"]==args.label),None)
                if not node or node["status"]!="WAITING":
                    raise Conflict("not a waiting workflow node")
                ledger.approve(node["task_id"],args.operation,args.decision,f"uid:{os.getuid()}")
                workflow.resume(args.workflow,args.label)
            result=workflow.inspect(args.workflow)
        print(json.dumps(result,ensure_ascii=True))
        return 0
    except (Conflict, KeyError, OSError, ValueError, TypeError) as error:
        parser.exit(2,f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
