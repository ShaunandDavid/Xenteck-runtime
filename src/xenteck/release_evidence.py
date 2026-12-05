"""Review three pinned local qualification reports without running any checks."""
import argparse
from hashlib import sha256
import json
import os
import re

from .document_capture import _private, _read_at, _stable_root, _unchanged, StaleCapture
from .local_paths import _path, _root
from .openapi_connector import _read_json

_FILE_LIMIT = 262_144
_PIN = re.compile(r"[a-f0-9]{64}", re.ASCII)
_FILES = {"runtime": "runtime-qualification.json", "policy": "policy-qualification.json",
          "host": "host-preflight.json"}
_TOOLS = ('read-settings', 'read-nested-unicode', 'read-empty', 'read-missing',
 'search-literal', 'search-absent', 'search-bounded', 'list-root',
 'list-subdirectory', 'grep-cross-file', 'grep-narrow', 'preview-file-change',
 'preview-empty-diff', 'change-setting', 'remove-match', 'unicode-patch',
 'refuse-stale-patch', 'refuse-ambiguous-patch', 'approve-new-file',
 'decline-replacement')
_MEMORY = ('provenance-after-reopen', 'recall-exact-scope', 'recall-exact-workspace',
 'no-unbound-fallback', 'expiry-filter', 'deletion-persists',
 'excerpt-tail-match', 'rank-and-cap', 'approval-resume-refresh',
 'backup-restores-queued-context')
_POLICY = ('missing-grant', 'read-only-grant', 'unregistered-action', 'missing-field',
 'unexpected-field', 'invalid-field-type', 'field-over-limit',
 'wait-does-not-write', 'recorded-denial', 'expired-request', 'expired-grant',
 'wrong-operation', 'different-task', 'next-operation-needs-review',
 'duplicate-decision', 'completed-task-not-replayed', 'cancel-before-grant',
 'cancel-after-grant', 'signed-review-required',
 'uncertain-operation-not-replayed')
_HOST = ("linux_host", "python_and_api", "uv", "npm", "node", "checkout", "private_scratch",
         "playwright_lock", "built_console", "headless_chromium", "loopback_ports")
_BOUNDARIES = ("service_started", "browser_launched", "credential_values_read",
               "physical_devices_tested", "private_remote_access_verified")
_TRIAL = {"case", "mode", "checks", "passed_oracle", "expected_oracle_result", "elapsed_ms"}
_SHARED = {"schema", "suite", "fixture_only", "backend", "all_expected_outcomes", "trials"}


def _require(ok):
    if not ok:
        raise ValueError("unsupported or inconsistent report")


def _keys(obj, keys):
    _require(type(obj) is dict and set(obj) == set(keys))


def _exact(observed, expected):
    _require(type(observed) is type(expected))
    if isinstance(expected, dict):
        _keys(observed, expected)
        for key, value in expected.items():
            _exact(observed[key], value)
    else:
        _require(observed == expected)


def _trials(data, groups):
    expected = {(group, case, mode) for group, (cases, negative) in groups.items()
                for case in cases for mode in ("reference", negative)}
    _require(type(data) is list and len(data) == len(expected))
    remaining = set(expected)
    summary = {group: {"cases": len(cases), "passed": 0, "controls": len(cases), "controls_rejected": 0}
               for group, (cases, _) in groups.items()}
    for row in data:
        _keys(row, _TRIAL if "" in groups else _TRIAL | {"group"})
        label = (row.get("group", ""), row["case"], row["mode"])
        _require(all(type(field) is str for field in label) and label in remaining)
        remaining.remove(label)
        group, _, mode = label
        elapsed = row["elapsed_ms"]
        _require(type(elapsed) in (int, float) and 0 <= elapsed <= 3_600_000)
        checks = row["checks"]
        _require(type(checks) is dict and 0 < len(checks) <= 64 and
                 all(re.fullmatch(r"[ -~]{1,120}", k, re.ASCII) and type(v) is bool for k, v in checks.items()))
        reference = mode == "reference"
        passed = all(checks.values())
        _exact(row["expected_oracle_result"], reference)
        _exact(row["passed_oracle"], passed)
        if reference and passed:
            summary[group]["passed"] += 1
        if not reference and not passed:
            summary[group]["controls_rejected"] += 1
    return summary


def _fixture(doc, *, runtime):
    extra = {"summary"} if runtime else {"cases", "passed", "controls_rejected"}
    _keys(doc, _SHARED | extra)
    _exact(doc["schema"], 1)
    _exact(doc["fixture_only"], True)
    _exact(doc["backend"], "sqlite")
    if runtime:
        _exact(doc["suite"], "xenteck-runtime-tools-memory-v1")
        summary = _trials(doc["trials"], {"tool_calls": (_TOOLS, "claim_only"),
                                          "memory_recovery": (_MEMORY, "incorrect_path")})
        _exact(doc["summary"], summary)
    else:
        _exact(doc["suite"], "xenteck-local-defensive-policy-v1")
        summary = _trials(doc["trials"], {"": (_POLICY, "authorized_counterfactual")})
        for k in ("cases", "passed", "controls_rejected"):
            _exact(doc[k], summary[""][k])
        summary = {"defensive_policy": summary[""]}
    met = all(s["passed"] == s["cases"] and s["controls_rejected"] == s["controls"] for s in summary.values())
    _exact(doc["all_expected_outcomes"], met)
    return {"meets_fixture_oracles": met, "groups": summary}


def _host(doc):
    _keys(doc, {"schema", "host", "ready_to_attempt", "checks", "boundaries"})
    _exact(doc["schema"], 1)
    _require(doc["host"] in ("wsl2_detected", "wsl_unverified", "linux", "unsupported"))
    _exact(doc["boundaries"], dict.fromkeys(_BOUNDARIES, False))
    _require(type(doc["checks"]) is list and len(doc["checks"]) == len(_HOST))
    statuses = {}
    for row in doc["checks"]:
        _require(type(row) is dict and row.get("result") in ("pass", "blocked"))
        passed = row["result"] == "pass"
        _keys(row, {"check", "result"} if passed else {"check", "result", "next"})
        key = row["check"]
        _require(type(key) is str and key in _HOST and key not in statuses)
        if not passed:
            _require(type(row["next"]) is str and 0 < len(row["next"]) <= 240)
        statuses[key] = passed
    _exact(statuses["linux_host"], doc["host"] in ("linux", "wsl2_detected"))
    ready = all(statuses.values())
    _exact(doc["ready_to_attempt"], ready)
    return {"ready_to_attempt": ready, "blocked": [key for key in _HOST if not statuses[key]]}


def review(directory, pins):
    _keys(pins, _FILES)
    _require(all(isinstance(pin, str) and _PIN.fullmatch(pin) for pin in pins.values()))
    path = _path(directory)
    with _root(path) as fd:
        _require(_private(os.fstat(fd)))
        seen = {}
        for label, name in _FILES.items():
            try:
                data, stamp = _read_at(fd, name, _FILE_LIMIT)
                if sha256(data).hexdigest() != pins[label]:
                    raise StaleCapture()
                value = _read_json(data)
                report = _host(value) if label == "host" else _fixture(value, runtime=label == "runtime")
                seen[label] = (report, stamp)
            except (StaleCapture, OSError, ValueError, RecursionError) as exc:
                if isinstance(exc, StaleCapture):
                    raise StaleCapture(label) from None
                raise ValueError(f"{label} report refused") from None
        with _root(path) as current:
            _stable_root(fd, current)
            for label, name in _FILES.items():
                _unchanged(current, name, seen[label][1])
    effective = all(seen[k][0]["meets_fixture_oracles"] for k in ("runtime", "policy"))
    host_ready = seen["host"][0]["ready_to_attempt"]
    return {
        "status": "fixture_oracle_mismatch" if not effective else
                  "host_prerequisites_blocked" if not host_ready else "reviewed_fixture_evidence",
        "reports": {key: {"sha256": pins[key], **seen[key][0]} for key in _FILES},
        "same_run": "not_established", "provenance": "not_attested", "release_authorized": False,
        "unverified_release_gates": ["independent_production_vault", "native_windows_and_physical_device",
                                     "independent_release_acceptance"],
    }


class _QuietParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"status":"release_evidence_refused"}\n')


def main(argv=None):
    parser = _QuietParser(prog="xenteck release-evidence", description=__doc__, allow_abbrev=False)
    parser.add_argument("--directory", required=True, help="Existing absolute private report directory")
    for role in _FILES:
        parser.add_argument(f"--{role}-sha256", required=True, help=f"Independently recorded {role} report digest")
    args = parser.parse_args(argv)
    try:
        result = review(args.directory, {role: getattr(args, f"{role}_sha256") for role in _FILES})
    except StaleCapture as exc:
        label = exc.args[0] if exc.args and exc.args[0] in _FILES else "directory"
        print(json.dumps({"status": "stale_release_evidence", "report": label}))
        return 3
    except (OSError, ValueError, RecursionError):
        print('{"status":"release_evidence_refused"}')
        return 2
    print(json.dumps(result, sort_keys=True, ensure_ascii=True))
    return 0 if result["status"] == "reviewed_fixture_evidence" else 4
