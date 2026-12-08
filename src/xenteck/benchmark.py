"""Repeatable local coding-maintenance trials; scripted controls are not real model scores."""
import argparse
import asyncio
from hashlib import sha256
from importlib.resources import files
import json
import math

from .models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from .ollama import OllamaProvider
from .qualification import Case, trial

_CONTROL_NAMES = ("oracle_seeded", "claim_only", "wrong_edit")
_CATEGORIES = frozenset({"logic", "data", "interfaces", "tests-docs"})
_SUITE_FILE = "coding_cases.json"


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def dataset():
    root = json.loads(files("xenteck").joinpath(_SUITE_FILE).read_text(encoding="utf-8"))
    rows = root["cases"]
    if len(rows) != 20 or len({row["id"] for row in rows}) != 20:
        raise ValueError("validate exactly twenty distinct bundled cases")
    for row in rows:
        if row["category"] not in _CATEGORIES or row["before"] == row["after"]:
            raise ValueError("invalid bundled coding case")
    return root["id"], sha256(_encoded(root)).hexdigest(), rows


def case_from(row):
    path = row["file"]
    prompt = (
        f"Read {path} before editing it. {row['goal']} "
        "Make the smallest requested change and preserve whitespace, comments and line endings elsewhere. "
        "Only edit the named file. Report briefly when done."
    )
    return Case(
        name=row["id"], prompt=prompt,
        files={path: row["before"], "project.txt": "Do not modify auxiliary files.\n"},
        expected_files={path: row["after"]}, required_tools=("file.read",), required_reads=(path,),
        max_turns=6, allow_exact_patch=True,
    )


def _turn(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done")


def scripted_control(name, row):
    path, before, after = row["file"], row["before"], row["after"]
    claimed = (ModelEvent("text", "The requested change is complete."), ModelEvent("done"))
    if name == "oracle_seeded":
        # A deliberately oracle-seeded positive control, not an independent model candidate.
        replace = _turn("file.patch", path=path, expected_sha256=sha256(before.encode("utf-8")).hexdigest(),
                        old=before, new=after)
        return ScriptedProvider({0: _turn("file.read", path=path), 1: replace, 2: claimed})
    if name == "claim_only":
        return ScriptedProvider({0: _turn("file.read", path=path), 1: claimed})
    if name == "wrong_edit":
        mismatched = _turn("file.write", path=path, text=before + "\n")
        return ScriptedProvider({0: _turn("file.read", path=path), 1: mismatched, 2: claimed})
    raise ValueError("unknown scripted control")


def _percentile(values, percent):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percent * len(ordered)) - 1)] if ordered else None


def _summary(rows):
    elapsed = [row["elapsed_ms"] for row in rows]
    outcomes = {}
    for category in sorted({row["category"] for row in rows}):
        selected = [row for row in rows if row["category"] == category]
        outcomes[category] = {"passed": sum(row["passed"] for row in selected), "trials": len(selected)}
    return {"trials": len(rows), "passed": sum(row["passed"] for row in rows),
            "failed": sum(not row["passed"] for row in rows), "by_category": outcomes,
            "trial_elapsed_ms_p50": _percentile(elapsed, .50),
            "trial_elapsed_ms_p95": _percentile(elapsed, .95)}


async def benchmark(*, local_model=None, local_port=11434, repeats=1):
    if type(repeats) is not int or not 1 <= repeats <= 3:
        raise ValueError("select one to three repetitions")
    suite, digest, cases = dataset()
    modes = _CONTROL_NAMES + (("operator_local",) if local_model else ())
    provider = OllamaProvider(local_model, port=local_port) if local_model else None
    results = []
    for index in range(repeats):
        for row in cases:
            case = case_from(row)
            for mode in modes:
                candidate = provider if mode == "operator_local" else scripted_control(mode, row)
                registry = ProviderRegistry({mode: candidate})
                result = await trial(registry, mode, case)
                calls = result["valid_tool_calls"]
                if mode == "oracle_seeded" and calls < 2 and result["passed"]:
                    # Exercise at least read + approved write for the positive pipeline control.
                    result["passed"] = False
                    result["issues"].append("scripted edit did not run")
                results.append(result | {"category": row["category"], "repetition": index + 1})
    summaries = {mode: _summary([row for row in results if row["profile"] == mode]) for mode in modes}
    controls_ok = (summaries["oracle_seeded"]["passed"] == len(cases) * repeats
                   and summaries["claim_only"]["passed"] == 0
                   and summaries["wrong_edit"]["passed"] == 0)
    return {"suite": suite, "suite_sha256": digest, "cases": len(cases), "repetitions": repeats,
            "fixture_only": provider is None, "controls_passed": controls_ok,
            "timing": "Wall-clock local trial time including setup, tool loop, and scoring; nearest-rank percentiles",
            "model_metrics": {"tokens_per_second": None, "cost": None, "peak_memory_bytes": None},
            "candidates": summaries, "trials": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--local-model", help="Already installed loopback Ollama model, only if you explicitly opt in")
    parser.add_argument("--local-port", type=int, default=11434)
    parser.add_argument("--allow-local-model", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.local_model) != args.allow_local_model:
        parser.error("local model trials require both --allow-local-model and --local-model")
    try:
        report = asyncio.run(benchmark(local_model=args.local_model, local_port=args.local_port,
                                       repeats=args.repeats))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report["controls_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
