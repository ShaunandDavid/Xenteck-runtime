"""Exercise the pinned JS/TS syntax-only image with committed synthetic text."""
import argparse
import asyncio
import json

from xenteck.js_parser_image import verify_enrollment
from xenteck.js_syntax import isolated_request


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enrollment", required=True)
    args = parser.parse_args()
    selected = verify_enrollment(args.enrollment)
    report = cases(lambda payload: asyncio.run(isolated_request(args.enrollment, selected, payload)))
    if verify_enrollment(args.enrollment) != selected:
        raise ValueError("parser enrollment changed during qualification")
    print(json.dumps({"mode": "networkless_docker_fixture", "image_id": selected["image_id"], **report},
                     sort_keys=True))


if __name__ == "__main__":
    main()
