"""Isolated, loopback-only browser review fixture; never serve production data."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xenteck.api import create_app
from xenteck.cli import build_runtime
from xenteck.ledger import Ledger
from xenteck.models import ProviderRegistry, ScriptedProvider
from xenteck.rehearsal import CASES, _script

TOKEN = "public-browser-review-fixture-token-only"
CASE = CASES["pricing"]
PORT = 8878
ROOT = Path(__file__).resolve().parents[1]


def seed_fixture(root):
    """Caller supplies a new disposable directory, never a checkout."""
    work = root / "pricing"
    work.mkdir(mode=0o700)
    baseline = CASE.project()
    for name, text in baseline.items():
        path = work / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(text.encode())
    return work


def fixture_app(root, *, console=None):
    work = seed_fixture(root)
    return reopen_fixture(work, root / "state.sqlite", TOKEN, console=console)


def reopen_fixture(work, database, token, *, console=None):
    """Reopen a known synthetic workspace and this rehearsal's database."""
    baseline = CASE.project()
    after = dict(zip(CASE.changed, CASE.fixed, strict=True))

    def build(*args, **kwargs):
        ledger, engine = build_runtime(*args, **kwargs)
        engine.providers = ProviderRegistry({"fixture": ScriptedProvider(_script(CASE, edits=2))})

        async def verify(_row, _events):
            return all((work / name).read_bytes() == text.encode() for name, text in (baseline | after).items())

        engine.verifier = verify
        return ledger, engine

    with patch("xenteck.api.build_runtime", side_effect=build):
        app = create_app(database, work, token, console=console)

    @app.get("/_fixture/observations")
    def observations():
        # Test witness: use an independent ledger and read actual host bytes,
        # never trust provider text, UI state or the task verifier's claim.
        ledger = Ledger(database)
        rows = ledger.list()
        if len(rows) > 1:
            return {"unexpected_task_count": len(rows)}
        events = ledger.events(rows[0]["id"]) if rows else []
        actual = {path.relative_to(work).as_posix(): path.read_bytes()
                  for path in work.rglob("*") if path.is_file()}
        files = {}
        for name in CASE.changed:
            observed = actual.get(name)
            files[name] = ("baseline" if observed == baseline[name].encode() else
                           "expected" if observed == after[name].encode() else "mismatch")
        return {
            "task": rows[0]["id"] if rows else None,
            "files": files,
            "other_files_unchanged": (set(actual) == set(baseline) and all(
                actual[name] == text.encode() for name, text in baseline.items() if name not in after)),
            "approved": [e["payload"]["operation"] for e in events
                         if e["kind"] == "approval" and e["payload"]["decision"] == "allow"],
            "applied": [e["payload"]["operation"] for e in events if e["kind"] == "tool_result"
                        and e["payload"].get("name") == "file.patch" and e["payload"].get("status") == "ok"],
            "completions": sum(e["kind"] == "state" and e["payload"]["to"] == "COMPLETE" for e in events),
        }

    return app


def main():
    import uvicorn

    os.umask(0o077)
    with TemporaryDirectory(prefix="xenteck-review-browser-") as folder:
        app = fixture_app(Path(folder), console=ROOT / "web/dist")
        uvicorn.run(app, host="127.0.0.1", port=PORT, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
