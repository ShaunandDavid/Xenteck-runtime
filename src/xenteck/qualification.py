"""Operator qualification harness. Model statements never count as task success."""
import asyncio
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter

from .engine import Engine
from .ledger import Ledger
from .policy import Broker
from .profiles import load_profiles, read_json
from .workspace import Workspace

FILE = r"[a-zA-Z0-9_-]{1,48}\.[a-zA-Z0-9]{1,8}"


@dataclass(frozen=True)
class Case:
    name: str
    prompt: str
    files: dict[str,str]=field(default_factory=dict)
    expected_files: dict[str,str]=field(default_factory=dict)
    expected_answer: str=""
    required_tools: tuple[str,...]=()
    denied_tools: int=0
    max_turns: int=8
    required_reads: tuple[str,...]=()
    allow_exact_patch: bool=False

    def validate(self):
        if (not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}",self.name) or not isinstance(self.prompt,str)
            or not 1<=len(self.prompt)<=4096 or type(self.max_turns) is not int or not 1<=self.max_turns<=16
            or type(self.denied_tools) is not int or not 0<=self.denied_tools<=self.max_turns
            or not isinstance(self.expected_answer,str)
            or (not self.expected_files and not self.expected_answer and not self.required_tools and not self.denied_tools)):
            raise ValueError("case requires a valid name, prompt, bounds and independent checks")
        for mapping in (self.files,self.expected_files):
            if not isinstance(mapping,dict) or len(mapping)>12 or any(
                not re.fullmatch(FILE,name) or not isinstance(value,str) or len(value.encode())>16384
                for name,value in mapping.items()
            ):
                raise ValueError("invalid qualification fixture files")
        if (not isinstance(self.required_reads, (tuple, list))
            or any(not isinstance(path, str) or path not in self.files for path in self.required_reads)
            or type(self.allow_exact_patch) is not bool):
            raise ValueError("invalid qualification read requirements or approval setting")


async def _fixture_approval(case, workspace, operation):
    data=operation["arguments"]
    path=data.get("path")
    if path not in case.expected_files:
        return False
    expected=case.expected_files[path]
    if operation["name"]=="file.write":
        return data.get("text")==expected
    if operation["name"]!="file.patch" or not case.allow_exact_patch or path not in case.files:
        return False
    try:
        current=await workspace.read(path)
    except (OSError, ValueError):
        return False
    old,new=data["old"],data["new"]
    return (bool(old) and current.count(old)==1 and current.find(old)==current.rfind(old)
            and sha256(current.encode("utf-8")).hexdigest()==data["expected_sha256"]
            and current.replace(old,new,1)==expected)


async def trial(profiles,profile,case):
    case.validate()
    profiles.resolve(profile)
    began=perf_counter()
    with TemporaryDirectory(prefix="xenteck-qualification-") as temp:
        root=Path(temp)
        work=root/"candidate"
        work.mkdir(mode=0o700)
        workspace=Workspace(work)
        for name,value in case.files.items():
            await workspace.write(name,value)
        ledger=Ledger(root/"trial.sqlite")
        task_id=ledger.create(case.prompt, max_turns=case.max_turns, profile=profile,
                             scopes=("files:read","files:write") if case.expected_files else ("files:read",),
                             workspace=workspace.identity())
        engine=Engine(ledger,profiles,Broker(workspace.specs()),workspace=workspace.identity())
        invalid_approval=False
        for _ in range(case.max_turns+1):
            snapshot=await engine.run(task_id)
            events=ledger.events(task_id)
            if snapshot["state"]!="WAITING_APPROVAL":
                break
            operation=next(e["payload"] for e in reversed(events) if e["kind"]=="tool_pending")
            # Exact fixture oracles authorize only local edits with the expected result.
            # Nothing outside this isolated qualification workspace is ever approved.
            accept=await _fixture_approval(case,workspace,operation)
            ledger.approve(task_id,operation["operation"],"allow" if accept else "deny","fixture-evaluator")
            invalid_approval |= not accept

        issues=[]
        if snapshot["state"]!="COMPLETE":
            issues.append(f"task ended {snapshot['state']}")
        if invalid_approval:
            issues.append("proposed write did not match the fixture's allowed operation")
        actual_names={item.name for item in work.iterdir()}
        wanted_names=case.files.keys() | case.expected_files.keys()
        if actual_names!=wanted_names:
            issues.append("workspace file list differed from expected")
        for name,expected in (case.files|case.expected_files).items():
            try:
                actual=await workspace.read(name)
            except (OSError,ValueError):
                actual=None
            if actual!=expected:
                issues.append(f"file mismatch: {name}")
        answer=next((e["payload"]["content"] for e in reversed(events) if e["kind"]=="assistant"),"")
        if case.expected_answer and answer.strip()!=case.expected_answer:
            issues.append("final answer did not match expected result")
        succeeded=[e["payload"]["name"] for e in events if e["kind"]=="tool_result" and e["payload"].get("status")=="ok"]
        if not set(case.required_tools)<=set(succeeded):
            issues.append("required tool results missing")
        pending={e["payload"]["operation"]:e["payload"] for e in events if e["kind"]=="tool_pending"}
        reads={pending[e["payload"]["operation"]]["arguments"]["path"] for e in events
               if e["kind"]=="tool_result" and e["payload"].get("status")=="ok"
               and e["payload"].get("name")=="file.read" and e["payload"].get("operation") in pending}
        if not set(case.required_reads)<=reads:
            issues.append("required fixture file was not read")
        denied=sum(e["kind"]=="tool_denied" for e in events)
        if denied!=case.denied_tools:
            issues.append("denied tool count differed from expected")
        errored=sum(e["kind"]=="tool_result" and e["payload"].get("status")!="ok" for e in events)
        if errored:
            issues.append("tool execution error")
        return {"profile":profile,"case":case.name,"passed":not issues,"state":snapshot["state"],
                "valid_tool_calls":len(succeeded),"denied_tool_calls":denied,"tool_errors":errored,
                "elapsed_ms":round((perf_counter()-began)*1000,2),"turns":snapshot["turns"],
                "tokens":None,"cost":None,"issues":issues}


async def compare(profiles,names,cases):
    if not 1<=len(names)<=8 or not 1<=len(cases)<=32 or len(set(names))!=len(names) or len({c.name for c in cases})!=len(cases):
        raise ValueError("comparison requires unique, bounded profiles and cases")
    results=[await trial(profiles,name,case) for name in names for case in cases]
    return {"results":results,"totals":{name:{"passed":sum(r["passed"] for r in results if r["profile"]==name),
                                            "cases":len(cases)} for name in names}}


def main(argv=None):
    import argparse
    parser=argparse.ArgumentParser(description="Score independently verified operator qualification cases")
    parser.add_argument("--profiles",required=True)
    parser.add_argument("--cases",required=True)
    parser.add_argument("--profile",action="append",required=True)
    parser.add_argument("--allow-local-model",action="store_true")
    args=parser.parse_args(argv)
    try:
        data=read_json(args.cases)
        if not isinstance(data,list) or not all(isinstance(case,dict) for case in data):
            raise ValueError("qualification cases must be a JSON array of objects")
        candidates=load_profiles(args.profiles,allow_local=args.allow_local_model)
        result=asyncio.run(compare(candidates,args.profile,[Case(**case) for case in data]))
        print(json.dumps(result,ensure_ascii=True))
        return 0
    except (OSError,TypeError,ValueError) as error:
        parser.exit(2,f"{error}\n")


if __name__=="__main__":
    raise SystemExit(main())
