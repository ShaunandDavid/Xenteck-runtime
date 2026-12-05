"""Run built-in project repair rehearsals without a model or a user checkout."""
import argparse
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from .checkout import export_bundle, materialize, prepare, verify_bundle
from .engine import Engine
from .ledger import Conflict, Ledger
from .models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from .policy import Broker
from .private_artifact import publish
from .project_tests import ProjectTests
from .repository import Repository, RepositoryError
from .sandbox import SandboxUnavailable
from .source_vectors import bind as bind_source_site
from .workspace import Workspace


@dataclass(frozen=True)
class Case:
    prompt: str
    term: str
    module: str
    dependency: str
    base: tuple[str, str]
    fixed: tuple[str, str]
    assertions: tuple[str, str, str]

    def project(self):
        source = dict(zip(self.changed, self.base, strict=True))
        source["src/unchanged.py"] = "LABEL = 'preserve me'\n"
        source["tests/test_regression.py"] = (
            f"import unittest\nimport {self.module}\n\nclass Regression(unittest.TestCase):\n"
            + "".join(f"    def test_case_{i}(self):\n        {line}\n" for i, line in enumerate(self.assertions)))
        return source

    @property
    def changed(self):
        return f"src/{self.module}.py", f"src/{self.dependency}.py"


CASES = {
    "pricing": Case(
        "Change the default pricing surcharge to 15 percent and honor explicit zero overrides.",
        "DEFAULT_RATE", "pricing", "settings",
        ("from settings import DEFAULT_RATE\ndef charge(amount, rate=None):\n"
         "    return amount + amount * (rate or DEFAULT_RATE) // 100\n", "DEFAULT_RATE = 10\n"),
        ("from settings import DEFAULT_RATE\ndef charge(amount, rate=None):\n"
         "    return amount + amount * (DEFAULT_RATE if rate is None else rate) // 100\n", "DEFAULT_RATE = 15\n"),
        ("self.assertEqual(pricing.charge(100), 115)", "self.assertEqual(pricing.charge(100, 0), 100)",
         "self.assertEqual(pricing.charge(100, 5), 105)"),
    ),
    "shipping": Case(
        "Offer free shipping from 75 units, including orders exactly at the threshold.",
        "FREE_AT", "shipping", "tariff",
        ("from tariff import FREE_AT\ndef fee(order):\n    return 0 if order > FREE_AT else 7\n",
         "FREE_AT = 100\n"),
        ("from tariff import FREE_AT\ndef fee(order):\n    return 0 if order >= FREE_AT else 7\n",
         "FREE_AT = 75\n"),
        ("self.assertEqual(shipping.fee(76), 0)", "self.assertEqual(shipping.fee(75), 0)",
         "self.assertEqual(shipping.fee(74), 7)"),
    ),
}


def _git(executable, root, *args):
    # Never use global configuration, credentials, or a template from a user's Git install.
    environment = {
        "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "XenTeck Fixture", "GIT_COMMITTER_NAME": "XenTeck Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }
    return subprocess.run([executable, "-C", str(root), *args], check=True, capture_output=True,
                          env=environment, timeout=8).stdout


async def _fixture_impact(case, workspace):
    """Observe exact sites for this built-in case, not resolved Python bindings."""
    module, dependency = case.changed
    imports = await workspace.python_imports(module)
    if imports["truncated"] or imports["imports"] != [
        {"line": 1, "name": case.term, "from": case.dependency}
    ]:
        raise ValueError("fixture static import differs from the expected shape")
    uses = await workspace.python_uses("src", case.term)
    if (uses["analysis"] != "unresolved_ast_uses" or uses["truncated"]
            or uses["skipped_unparseable"] or len(uses["candidates"]) != 1):
        raise ValueError("fixture did not yield one exact unresolved use candidate")
    use = uses["candidates"][0]
    if (use["path"], use["line"], use["role"], use["kind"]) != (module, 3, "read", "name"):
        raise ValueError("fixture unresolved use differs from the expected location")
    imported = await bind_source_site(workspace, module, 1)
    assigned = await bind_source_site(workspace, dependency, 1)
    if imported["sha256"] != use["sha256"]:
        raise ValueError("fixture import and use came from different snapshots")
    observed = [
        dict(path=module, line=1, sha256=imported["sha256"], kind="static_import"),
        dict(path=module, line=3, sha256=use["sha256"], kind="unresolved_read_candidate"),
        dict(path=dependency, line=1, sha256=assigned["sha256"], kind="fixture_assignment"),
    ]
    return observed


async def _verify_impact(case, workspace, sites):
    base = dict(zip(case.changed, case.base, strict=True))
    for site in sites:
        line = await workspace.source_line(site["path"], str(site["line"]), site["sha256"])
        if line["text"] != base[site["path"]].splitlines()[site["line"] - 1]:
            raise ValueError("fixture site differs from the expected baseline")
    return {site["path"]: site["sha256"] for site in sites}


def _script(case, edits, impact_pins=None):
    if impact_pins is None:
        # The separate browser fixture starts from the committed fixture text.
        impact_pins = {p: sha256(text.encode()).hexdigest()
                       for p, text in zip(case.changed, case.base, strict=True)}
    calls = [ToolCall("file.list", {"directory": "."}),
             ToolCall("file.grep", {"directory": "src", "term": case.term}),
             ToolCall("file.read", {"path": "tests/test_regression.py"})]
    for path in case.changed[:edits]:
        i = case.changed.index(path)
        calls.append(ToolCall("file.patch", {"path": path, "old": case.base[i], "new": case.fixed[i],
                                             "expected_sha256": impact_pins[path]}))
    sequence = {i: (ModelEvent("tool", call=call), ModelEvent("done")) for i, call in enumerate(calls)}
    # Intentionally the same claim in both controls, including the incomplete run.
    sequence[len(calls)] = (ModelEvent("text", "The project repair is complete."), ModelEvent("done"))
    return sequence


async def _exercise(case, workspace, db, *, edits, impact_pins):
    ledger = Ledger(db)
    identity = workspace.identity()
    task = ledger.create(case.prompt, workspace=identity, scopes=("files:read", "files:write"))
    script = _script(case, edits, impact_pins)
    expected = dict(zip(case.changed, zip(case.base, case.fixed, strict=True), strict=True))
    approved = []
    for _ in range(3):
        # Reopen between independent approvals, as a new operator invocation would.
        ledger = Ledger(db)
        engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(script)}),
                        Broker(workspace.specs()), workspace=identity)
        row = await engine.run(task)
        if row["state"] != "WAITING_APPROVAL":
            break
        pending = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_pending"][-1]
        args = pending["arguments"]
        path = args.get("path")
        before, after = expected.get(path, (None, None))
        if (pending["name"] != "file.patch" or before is None or path in approved
                or await workspace.read(path) != before or args["old"] != before or args["new"] != after
                or args["expected_sha256"] != sha256(before.encode()).hexdigest()):
            raise ValueError("fixture proposed an unexpected edit")
        ledger.approve(task, pending["operation"], "allow", "built-in rehearsal fixture")
        approved.append(path)
    if row["state"] != "COMPLETE":
        raise ValueError("fixture task did not complete")
    results = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_result"]
    expected_tools = ["file.list", "file.grep", "file.read"] + ["file.patch"] * edits
    if ([r["name"] for r in results] != expected_tools or any(r["status"] != "ok" for r in results)
            or len(approved) != edits):
        raise ValueError("fixture tool results differ from expected observations")
    paths = sorted({m["path"] for m in json.loads(results[1]["content"])["matches"]})
    if paths != sorted(case.changed):
        raise ValueError("discovery did not identify the expected dependency")
    root_entries = json.loads(results[0]["content"])["entries"]
    if {item["path"] for item in root_entries if item["kind"] == "directory"} != {"src", "tests"}:
        raise ValueError("fixture directory discovery did not locate source and tests")
    return {"discovered": paths, "approved_edits": len(approved)}


async def _test(runner, workspace, files):
    if runner is None:
        return None
    manifest, digest, captured = await runner.snapshot(workspace, list(files))
    if (captured != {path: text.encode("utf-8") for path, text in files.items()}
            or manifest["workspace"] != workspace.identity()):
        raise ValueError("isolated test input differs from the verified fixture snapshot")
    # The real runner re-captures and checks this digest before creating Docker state.
    result = await runner.run_tests(workspace, list(files), digest)
    if result["snapshot"] != digest:
        raise ValueError("isolated test result does not match the reviewed snapshot")
    if "Ran 3 tests" not in result["output"]:
        raise ValueError("the expected three fixture tests did not run")
    return result["exit_code"]


async def run_case(name, *, git, runner=None, destination=None):
    start = perf_counter()
    case = CASES[name]
    base = case.project()
    expected = base | dict(zip(case.changed, case.fixed, strict=True))
    with TemporaryDirectory(prefix="xenteck-rehearsal-") as temporary:
        root = Path(temporary)
        original = root / "original"
        original.mkdir()
        original_ws = Workspace(original)
        for path, value in base.items():
            (original / path).parent.mkdir(exist_ok=True)
            await original_ws.write(path, value)
        _git(git, original, "init", "--quiet", "--template=", "--initial-branch=fixture")
        _git(git, original, "add", "--", ".")
        _git(git, original, "commit", "--quiet", "-m", "Built-in rehearsal baseline")
        commit = _git(git, original, "rev-parse", "HEAD").decode().strip()
        repo = Repository(original_ws, git)
        index = (original / ".git/index").read_bytes()
        evidence = {}
        baseline = None
        for label, edits in (("complete", 2), ("incomplete", 1)):
            control = root / label
            created = await prepare(repo, control, commit, list(base))
            workspace = Workspace(created["workspace"])
            sites = await _fixture_impact(case, workspace)
            impact_pins = await _verify_impact(case, workspace, sites)
            if label == "complete":
                baseline = await _test(runner, workspace, base)
            result = await _exercise(case, workspace, root / f"{label}.sqlite", edits=edits, impact_pins=impact_pins)
            actual = {path: await workspace.read(path) for path in base}
            mismatches = sorted(path for path in expected if expected[path] != actual[path])
            expected_mismatches = [] if label == "complete" else [case.changed[1]]
            if mismatches != expected_mismatches:
                raise ValueError("fixture oracle did not distinguish the complete and incomplete repairs")
            scratch_review = root / f"{label}.json"
            exported = await export_bundle(repo, control, scratch_review)
            checked = await verify_bundle(repo, scratch_review, exported["bundle_sha256"])
            rendered = {edit["path"]: edit["candidate"] for edit in checked["review"]["changes"]}
            if rendered != {path: actual[path] for path in case.changed[:edits]}:
                raise ValueError("review artifact does not match the actual edits")
            candidate = await materialize(repo, scratch_review, root / f"{label}-candidate",
                                          checked["bundle_sha256"])
            rebuilt = Workspace(candidate["workspace"])
            if {path: await rebuilt.read(path) for path in base} != actual:
                raise ValueError("independently materialized candidate did not match the reviewed bytes")
            after = await _test(runner, rebuilt, base | rendered)
            if runner and (baseline != 1 or after != (0 if label == "complete" else 1)):
                raise ValueError("container regression tests did not distinguish the repair controls")
            result.update({"exact_result": not mismatches, "mismatched_files": mismatches, "impact_sites": sites,
                           "review_sha256": checked["bundle_sha256"], "test_exit": after})
            if label == "complete" and destination is not None:
                artifact = f"{name}-review.json"
                publish(destination / artifact, scratch_review.read_bytes())
                result["review_file"] = artifact
            evidence[label] = result
        source_unchanged = ({path: await original_ws.read(path) for path in base} == base
                            and (original / ".git/index").read_bytes() == index
                            and _git(git, original, "rev-parse", "HEAD").decode().strip() == commit)
        if not source_unchanged:
            raise ValueError("the source fixture changed")
        report = {"case": name, "source_unchanged": source_unchanged, "baseline_test_exit": baseline,
                  "controls": evidence, "elapsed_ms": round((perf_counter() - start) * 1000, 1)}
        if destination is not None:
            baseline_file = f"{name}-baseline.bundle"
            transfer = root / baseline_file
            _git(git, original, "bundle", "create", str(transfer), "refs/heads/fixture")
            publish(destination / baseline_file, transfer.read_bytes())
            report["baseline_file"] = baseline_file
            report["baseline_commit"] = commit
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("all", *CASES), default="all")
    parser.add_argument("--output", help="Optional new directory for the fixture report and review artifacts")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON instead of a short summary")
    parser.add_argument("--image", help="Optional preloaded digest-pinned Python image for real tests")
    parser.add_argument("--docker-socket", default="/var/run/docker.sock")
    args = parser.parse_args(argv)
    git = shutil.which("git")
    if not git:
        parser.error("a local Git executable is required")
    folder = None
    try:
        docker = shutil.which("docker") if args.image else None
        if args.image and not docker:
            raise ValueError("Docker is required when --image is provided")
        runner = ProjectTests(docker, args.docker_socket, args.image, 20) if args.image else None
        if args.output:
            target = Path(args.output).absolute()
            if target.resolve() != target or not target.parent.is_dir():
                raise ValueError("output must be a new real directory with an existing parent")
            target.mkdir(mode=0o700)
            folder = target

        async def run():
            return [await run_case(name, git=git, runner=runner, destination=folder)
                    for name in (CASES if args.case == "all" else (args.case,))]

        report = {"schema_version": 1, "mode": "scripted-fixtures", "model_tested": False,
                  "container_tests_ran": runner is not None, "cases": asyncio.run(run())}
        data = json.dumps(report, sort_keys=True) + "\n"
        if folder:
            publish(folder / "rehearsal-report.json", data.encode())
    except (OSError, Conflict, ValueError, RepositoryError, SandboxUnavailable, subprocess.SubprocessError) as exc:
        if folder is not None:
            shutil.rmtree(folder)
        parser.exit(2, f"Rehearsal did not complete: {exc}\n")
    if args.json:
        print(data, end="")
    else:
        print("Built-in coding rehearsal (scripted fixtures, no model).")
        for case in report["cases"]:
            print(f"{case['case']}: two-file repair matched; incomplete repair detected; original unchanged.")
        if runner:
            print("Container tests: baseline and incomplete repairs failed; complete repairs passed.")
            print("Source impact pins and reviewed test input verified for each fixture.")
        else:
            print("Container tests not run. Use --image with a preloaded pinned image to run them.")
        if folder:
            print(f"Report and reproducible baseline/review bundles: {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
