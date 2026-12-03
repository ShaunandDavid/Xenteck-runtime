#!/usr/bin/env bash
set -euo pipefail

config="$(cd "$(dirname "$0")/.." && pwd)/infra/compose/compose.yaml"
project="xenteck-smoke-${GITHUB_RUN_ID:-$$}"
scratch="$(mktemp -d)"
cleanup() {
  rc=$?
  if [ "$rc" -ne 0 ]; then
    docker compose -f "$config" -p "$project" ps || true
    docker compose -f "$config" -p "$project" logs --tail=30 || true
  fi
  docker compose -f "$config" -p "$project" down -v >/dev/null || true
  rm -rf "$scratch"
}
trap cleanup EXIT
export XENTECK_TOKEN_FILE="$scratch/operator-token"
export XENTECK_PORT=18876
python -c 'import secrets; print(secrets.token_urlsafe(48))' > "$XENTECK_TOKEN_FILE"
chmod 0444 "$XENTECK_TOKEN_FILE"
docker compose -f "$config" -p "$project" up -d --build --wait --wait-timeout 90
export XENTECK_SMOKE_URL="http://127.0.0.1:$XENTECK_PORT"
export XENTECK_SMOKE_HEADERS="$XENTECK_TOKEN_FILE"
runtime="$(docker compose -f "$config" -p "$project" ps -q runtime)"
docker inspect --format '{{json .Config.User}} {{json .HostConfig.ReadonlyRootfs}} {{json .HostConfig.PortBindings}}' "$runtime"
docker inspect "$runtime" | python -c '
import json,os,sys
runtime=json.load(sys.stdin)[0]
assert runtime["Config"]["User"]=="10001:10001", runtime["Config"]["User"]
host=runtime["HostConfig"]
assert host["ReadonlyRootfs"] is True
binding=host["PortBindings"]["8765/tcp"]
assert binding==[{"HostIp":"127.0.0.1","HostPort":os.environ["XENTECK_PORT"]}], binding
'
existing="$(python - <<'PY'
import json,os,pathlib,urllib.request
url=os.environ["XENTECK_SMOKE_URL"]
token=pathlib.Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
for route in ("/console/","/health"):
    request=urllib.request.Request(url+route,headers={"Authorization":"Bearer "+token})
    with urllib.request.urlopen(request,timeout=5) as reply:
        assert reply.status==200
req=urllib.request.Request(url+"/tasks",data=b'{"prompt":"persist across container replacement"}',
     headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},method="POST")
with urllib.request.urlopen(req,timeout=5) as reply:
    print(json.load(reply)["id"])
PY
)"
export XENTECK_WORKFLOW_TEST_ID="$existing"
docker compose -f "$config" -p "$project" up -d --no-build --force-recreate --wait --wait-timeout 90
python - <<'PY'
import json,os,pathlib,urllib.request
token=pathlib.Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
task=os.environ["XENTECK_WORKFLOW_TEST_ID"]
request=urllib.request.Request(os.environ["XENTECK_SMOKE_URL"]+"/tasks/"+task,
                               headers={"Authorization":"Bearer "+token})
with urllib.request.urlopen(request,timeout=5) as reply:
    row=json.load(reply)
assert row["id"]==task and row["state"]=="NEW"
print("Container recreated and persisted task reopened.")
PY
