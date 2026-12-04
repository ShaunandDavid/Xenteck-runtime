"""Exercise the pinned JS/TS syntax-only image with committed synthetic text."""
import argparse
import json
import re
import subprocess


def _request(kind, source):
    return json.dumps({"kind": kind, "source": source}, ensure_ascii=False).encode("utf-8")


def cases(invoke):
    """Independent expected locations; invoke accepts bytes and returns a JSON object."""
    js = invoke(_request("js", """import { x } from 'not-installed';
export function loadInvoice() { throw new Error('do not execute'); }
export {y} from 'also-not-installed';
const invoice = '/never/open';
import('dynamic-not-resolved');
"""))
    assert js == {"status": "ok", "truncated": False, "declarations": [
        {"kind": "function", "text": "loadInvoice", "line": 2, "column_utf16": 17},
        {"kind": "variable", "text": "invoice", "line": 4, "column_utf16": 7}],
        "imports": [{"kind": "import", "text": "not-installed", "line": 1, "column_utf16": 19},
                    {"kind": "reexport", "text": "also-not-installed", "line": 3, "column_utf16": 17}]}, js
    tsx = invoke(_request("tsx", """/// <reference path="/never/read" />
import type { Rule } from './absent';
interface Invoice { total: number }
type PanelProps = {invoice: Invoice};
export function Panel(p: PanelProps) { return <div>{p.invoice.total}</div>; }
export const icon = <span>🌱</span>, label = 'invoice';
"""))
    assert tsx == {"status": "ok", "truncated": False, "declarations": [
        {"kind": "interface", "text": "Invoice", "line": 3, "column_utf16": 11},
        {"kind": "type", "text": "PanelProps", "line": 4, "column_utf16": 6},
        {"kind": "function", "text": "Panel", "line": 5, "column_utf16": 17},
        {"kind": "variable", "text": "icon", "line": 6, "column_utf16": 14},
        {"kind": "variable", "text": "label", "line": 6, "column_utf16": 38}],
        "imports": [{"kind": "import", "text": "./absent", "line": 2, "column_utf16": 27}]}, tsx
    assert invoke(_request("ts", "interface X {")) == {"status": "syntax_error"}
    assert invoke(b'{"kind":"js","source":"\xff"}') == {"status": "invalid_input"}
    assert invoke(_request("../ts", "const x = 1;")) == {"status": "invalid_input"}
    assert invoke(_request(["ts"], "const x = 1;")) == {"status": "invalid_input"}
    assert invoke(_request("js", "x" * (74 * 1024))) == {"status": "input_too_large"}
    bounded = invoke(_request("jsx", "\n".join(f"const thing{i} = <span/>;" for i in range(80))))
    assert bounded["status"] == "ok" and bounded["truncated"], bounded
    assert 1 <= len(bounded["declarations"]) <= 32 and not bounded["imports"], bounded
    return {"synthetic_cases_passed": 8, "javascript": js, "typescript_jsx": tsx,
            "truncation_count": len(bounded["declarations"])}


def _run(*args, **kwargs):
    return subprocess.run(["docker", "--host=unix:///var/run/docker.sock", *args], check=True, timeout=15,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs).stdout


def _invoke_isolated(image, payload):
    identity = _run("create", "--pull", "never", "--interactive", "--network", "none", "--read-only",
                    "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                    "--pids-limit", "64", "--cpus", "1", "--memory", "256m", "--memory-swap", "256m",
                    "--ipc", "none", "--ulimit", "core=0:0", image).decode("ascii").strip()
    if re.fullmatch(r"[0-9a-f]{64}", identity) is None:
        raise RuntimeError("unexpected fixture container ID")
    try:
        observed = json.loads(_run("container", "inspect", identity))[0]
        policy, config = observed["HostConfig"], observed["Config"]
        assert policy["NetworkMode"] == "none" and policy["ReadonlyRootfs"]
        assert not policy["Privileged"] and not observed["Mounts"] and not policy["Binds"]
        assert policy["CapDrop"] == ["ALL"] and any(
            value in ("no-new-privileges", "no-new-privileges:true") for value in policy["SecurityOpt"])
        assert policy["PidsLimit"] == 64 and policy["NanoCpus"] == 1_000_000_000
        assert policy["Memory"] == policy["MemorySwap"] == 256 * 1024 * 1024
        assert config["User"] == "65534:65534" and observed["Image"] == image
        raw = _run("start", "--attach", "--interactive", identity, input=payload)
        assert 0 < len(raw) <= 4096, "fixture parser output exceeds cap"
        return json.loads(raw)
    finally:
        _run("rm", "--force", identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-id", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.image_id):
        parser.error("supply the exact local ID of the prepared fixture image")
    report = cases(lambda payload: _invoke_isolated(args.image_id, payload))
    print(json.dumps({"mode": "networkless_docker_fixture", "image_id": args.image_id, **report}, sort_keys=True))


if __name__ == "__main__":
    main()
