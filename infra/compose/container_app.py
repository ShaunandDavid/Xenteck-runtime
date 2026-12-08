"""Container-only operator service; the Compose file publishes a loopback port."""
import os
from pathlib import Path
import sys
from urllib.request import Request, build_opener, ProxyHandler

TOKEN = Path("/run/xenteck-secrets/operator-token")


def operator_token():
    value=TOKEN.read_text(encoding="utf-8").strip()
    if not 32<=len(value)<=256 or not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("operator token must be nonempty ASCII and at least 32 characters")
    return value


def health():
    request=Request("http://127.0.0.1:8765/health",headers={"Authorization":"Bearer "+operator_token()})
    with build_opener(ProxyHandler({})).open(request,timeout=2) as reply:
        return 0 if reply.status==200 else 1


def serve():
    import uvicorn
    from xenteck.api import create_app
    from xenteck.profiles import load_profiles

    os.umask(0o077)
    root=Path("/var/lib/xenteck")
    app=create_app(root/"state/ledger.sqlite",root/"workspace",operator_token(),
                   console="/opt/xenteck/console",workflow_root=root/"workflows",
                   workflow_profiles=load_profiles("/opt/xenteck/fixtures/profiles.json"))
    # Only the controlled Compose bridge may reach this container. Do not publish beyond loopback.
    uvicorn.run(app,host="0.0.0.0",port=8765,proxy_headers=False,access_log=False)
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(health() if sys.argv[1:]==["--health"] else serve())
    except (OSError,ValueError):
        raise SystemExit("XenTeck launch or health check failed; verify the local token file and volume permissions.") from None
