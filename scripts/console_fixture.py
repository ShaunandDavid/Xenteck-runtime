"""Disposable browser smoke fixture; never use its public token outside tests."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from xenteck.api import create_app
from xenteck.profiles import load_profiles

ROOT=Path(__file__).resolve().parents[1]
os.umask(0o077)
with TemporaryDirectory(prefix="xt-console-test-") as folder:
    root=Path(folder)
    work=root/"standalone"
    work.mkdir()
    (work/"input.txt").write_text("console test fixture\n")
    graphs=root/"graph-workers"
    graphs.mkdir()
    app=create_app(root/"state.sqlite",work,"public-browser-test-fixture-token-only",
                   workflow_root=graphs,workflow_profiles=load_profiles(ROOT/"examples/workflow-profiles.json"),
                   console=ROOT/"web/dist")
    uvicorn.run(app,host="127.0.0.1",port=8876,access_log=False,proxy_headers=False)
