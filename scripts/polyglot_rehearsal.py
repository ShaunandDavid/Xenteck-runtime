"""Run a mixed Python/TypeScript navigation exercise in a disposable fixture."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

PYTHON = """from pricing import calculate
raise RuntimeError('fixture is never imported')
def invoice_total(items):
    return calculate(items)
"""
TYPESCRIPT = """import type { LineItem } from './billing-types';
interface Invoice { items: LineItem[] }
export const invoiceTotal = (invoice: Invoice) => invoice.items.length;
export const panel = <span>{String(invoiceTotal)}</span>;
"""
NAMES = {"python": "src/backend.py", "typescript": "src/frontend.tsx"}


def _cli(root, *args, error=None):
    invoked = subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(root), *args],
                             capture_output=True, text=True, timeout=30, check=False)
    if error is not None:
        assert invoked.returncode == 2 and not invoked.stdout and error in invoked.stderr, args[0]
        return None
    if invoked.returncode != 0:
        raise RuntimeError(f"fixture {args[0]} failed: {invoked.stderr.strip()}")
    return json.loads(invoked.stdout)


def rehearse(enrollment=None):
    with tempfile.TemporaryDirectory(prefix="xenteck-polyglot-") as temp:
        base = Path(temp)
        work = base / "project"
        source = work / "src"
        source.mkdir(parents=True)
        (work / NAMES["python"]).write_text(PYTHON)
        (work / NAMES["typescript"]).write_text(TYPESCRIPT)
        other = base / "unavailable.tsx"
        other.write_text("export const invoiceTotal = 'outside fixture';")
        (source / "linked.tsx").symlink_to(other)
        (source / ".private.tsx").write_text("export const invoiceTotal = 'hidden fixture';")
        ignored = source / "node_modules"
        ignored.mkdir()
        (ignored / "generated.tsx").write_text("export const invoiceTotal = 'generated fixture';")
        report = {"fixture": "python_typescript_billing", "sources": {}}
        for language, bytes_text, label in (("python", PYTHON, "invoice_total"), ("typescript", TYPESCRIPT, "invoiceTotal")):
            path = NAMES[language]
            hits = _cli(work, "rank", "invoice total", "--directory", "src", "--language", language)
            assert not hits["truncated"] and len(hits["matches"]) == 1
            hit = hits["matches"][0]
            assert hit["path"] == path and hit["line"] == 3 and hit["sha256"] == sha256(bytes_text.encode()).hexdigest()
            line = _cli(work, "line", path, "3", "--sha256", hit["sha256"])
            assert line["text"] == bytes_text.splitlines()[2] and label in line["text"]
            report["sources"][language] = {"path": path, "line": 3, "sha256": hit["sha256"]}

        py = _cli(work, "symbols", "invoice_total", "--directory", "src")
        assert py["definitions"] == [{"path": NAMES["python"], "name": "invoice_total", "kind": "function", "line": 3}]
        imported = _cli(work, "imports", NAMES["python"])
        assert imported["imports"] == [{"line": 1, "name": "calculate", "from": "pricing"}]
        report["sources"]["python"]["static_import"] = "pricing.calculate"

        ts = report["sources"]["typescript"]
        if enrollment is not None:
            syntax = _cli(work, "syntax", NAMES["typescript"], "--enrollment", enrollment, "--sha256", ts["sha256"])
            assert syntax["status"] == "ok" and syntax["sha256"] == ts["sha256"]
            assert any(d["text"] == "invoiceTotal" and d["line"] == 3 for d in syntax["declarations"])
            assert [i["text"] for i in syntax["imports"]] == ["./billing-types"]
            ts["static_import"] = "./billing-types"
            ts["parser"] = "enrolled_isolated_docker"
        else:
            ts["parser"] = "not_run_no_enrollment"

        optional_control = base / "private"
        optional_control.mkdir(mode=0o700)
        selected = enrollment if enrollment is not None else str(optional_control / "not-enrolled.json")
        _cli(work, "syntax", "src/linked.tsx", "--enrollment", selected, error="symbolic links")
        _cli(work, "syntax", "src/.private.tsx", "--enrollment", selected, error="visible relative")
        fixture = work / NAMES["typescript"]
        fixture.write_text(TYPESCRIPT.replace("items.length", "items[0]"))
        _cli(work, "line", NAMES["typescript"], "3", "--sha256", ts["sha256"], error="source changed")
        _cli(work, "syntax", NAMES["typescript"], "--enrollment", selected, "--sha256", ts["sha256"],
             error="source changed")
        report["controls"] = {"stale_line_denied": True, "stale_parse_denied": True,
                              "linked_file_denied": True, "private_source_denied": True}
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enrollment", help="Explicit local parser enrollment; omit for a lexical-only TS check")
    args = parser.parse_args()
    print(json.dumps(rehearse(args.enrollment), sort_keys=True))


if __name__ == "__main__":
    main()
