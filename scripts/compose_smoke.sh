#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
config="$repo/infra/compose/compose.yaml"
project="xenteck-smoke-${GITHUB_RUN_ID:-$$}-${GITHUB_RUN_ATTEMPT:-1}"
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
docker_bin="$(command -v docker)"
observe() {
  PYTHONPATH="$repo/src" python -m xenteck.compose_status \
    --project "$project" --docker "$docker_bin" --socket /var/run/docker.sock "$@"
}
assert_observation() {
  python - "$project" "$1" "$2" <<'PYTHON'
import json, sys
project, phase, payload = sys.argv[1:]
data = json.loads(payload)
expected = ({"runtime": "missing", "console-gateway": "missing"} if phase == "absent"
            else {"runtime": "healthy", "console-gateway": "running_no_probe"})
assert data == {
    "source": "local_compose_metadata", "project": project,
    "ready": phase != "absent", "services": expected, "backend": "observed",
}, data
PYTHON
}
assert_gateway() {
  python - "$project" "$1" "$2" <<'PYTHON'
import json, sys
project, phase, payload = sys.argv[1:]
data = json.loads(payload)
assert data == {
    "source": "local_compose_gateway", "project": project,
    "ready": phase == "ready",
    "services": ({"runtime": "missing", "console-gateway": "missing"} if phase == "absent"
                 else {"runtime": "healthy", "console-gateway": "running_no_probe"}),
    "binding": {"ready": "matched", "wrong-port": "mismatch", "absent": "not_checked"}[phase],
    "reachability": "auth_boundary_observed" if phase == "ready" else "not_checked",
    "backend": "observed",
}, data
PYTHON
}

rc=0
absent="$(observe)" || rc=$?
test "$rc" -eq 2
assert_observation absent "$absent"
rc=0
absent_gateway="$(observe --probe-port 18876)" || rc=$?
test "$rc" -eq 2
assert_gateway absent "$absent_gateway"
export XENTECK_TOKEN_FILE="$scratch/operator-token"
export XENTECK_PORT=18876
python -c 'import secrets; print(secrets.token_urlsafe(48))' > "$XENTECK_TOKEN_FILE"
chmod 0444 "$XENTECK_TOKEN_FILE"
docker compose -f "$config" -p "$project" up -d --build --wait --wait-timeout 90
assert_observation ready "$(observe)"
export XENTECK_SMOKE_URL="http://127.0.0.1:$XENTECK_PORT"
export XENTECK_SMOKE_HEADERS="$XENTECK_TOKEN_FILE"
runtime="$(docker compose -f "$config" -p "$project" ps -q runtime)"
gateway="$(docker compose -f "$config" -p "$project" ps -q console-gateway)"
docker inspect "$runtime" "$gateway" | python -c '
import json,os,sys
runtime,gateway=json.load(sys.stdin)
assert runtime["Config"]["User"]=="10001:10001"
assert gateway["Config"]["User"]=="101:101"
assert runtime["HostConfig"]["ReadonlyRootfs"] is True
assert gateway["HostConfig"]["ReadonlyRootfs"] is True
assert not runtime["HostConfig"]["PortBindings"]
networks=runtime["NetworkSettings"]["Networks"]
assert len(networks)==1 and next(iter(networks)).endswith("_isolated")
binding=gateway["HostConfig"]["PortBindings"]["8080/tcp"]
assert binding==[{"HostIp":"127.0.0.1","HostPort":os.environ["XENTECK_PORT"]}], binding
'
existing="$(python - <<'PY'
import json,os,pathlib,time,urllib.request
url=os.environ["XENTECK_SMOKE_URL"]
token=pathlib.Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
for route in ("/console/","/health"):
    request=urllib.request.Request(url+route,headers={"Authorization":"Bearer "+token})
    for attempt in range(20):
        try:
            with opener.open(request,timeout=2) as reply:
                assert reply.status==200
            break
        except OSError:
            if attempt==19:
                raise
            time.sleep(.5)
req=urllib.request.Request(url+"/tasks",data=b'{"prompt":"persist across container replacement","allow_file_write":true}',
     headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},method="POST")
with opener.open(req,timeout=5) as reply:
    task=json.load(reply)["id"]
resume=urllib.request.Request(url+"/tasks/"+task+"/resume",headers={"Authorization":"Bearer "+token},method="POST")
with opener.open(resume,timeout=5) as reply:
    row=json.load(reply)
assert row["state"]=="WAITING_APPROVAL" and row["approval"]["arguments"]["path"]=="result.txt"
print(task)
PY
)"
assert_gateway ready "$(observe --probe-port "$XENTECK_PORT")"
rc=0
wrong_port="$(observe --probe-port "$((XENTECK_PORT + 1))")" || rc=$?
test "$rc" -eq 2
assert_gateway wrong-port "$wrong_port"
export XENTECK_WORKFLOW_TEST_ID="$existing"
docker compose -f "$config" -p "$project" up -d --no-build --force-recreate --wait --wait-timeout 90
test "$runtime" != "$(docker compose -f "$config" -p "$project" ps -q runtime)"
test "$gateway" != "$(docker compose -f "$config" -p "$project" ps -q console-gateway)"
assert_observation ready "$(observe)"
echo 'Real Compose observer saw absent services, then healthy runtime and unprobed gateway before and after recreation'
python - <<'PY'
import json,os,pathlib,time,urllib.request
token=pathlib.Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
task=os.environ["XENTECK_WORKFLOW_TEST_ID"]
request=urllib.request.Request(os.environ["XENTECK_SMOKE_URL"]+"/tasks/"+task,
                               headers={"Authorization":"Bearer "+token})
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(20):
    try:
        with opener.open(request,timeout=2) as reply:
            row=json.load(reply)
        break
    except OSError:
        if attempt==19:
            raise
        time.sleep(.5)
assert row["id"]==task and row["state"]=="WAITING_APPROVAL"
base=os.environ["XENTECK_SMOKE_URL"]+"/tasks/"+task
auth={"Authorization":"Bearer "+token}
data=json.dumps({"operation":row["approval"]["operation"],"decision":"allow"}).encode()
approve=urllib.request.Request(base+"/approval",data=data,
                               headers=auth|{"Content-Type":"application/json"},method="POST")
with opener.open(approve,timeout=5) as reply:
    assert json.load(reply)["approval_state"]=="allow"
resume=urllib.request.Request(base+"/resume",headers=auth,method="POST")
with opener.open(resume,timeout=5) as reply:
    result=json.load(reply)
assert result["state"]=="COMPLETE" and "checked the result" in result["answer"]
print("Container recreated, the paused task reopened, and the approved edit completed.")
PY
assert_gateway ready "$(observe --probe-port "$XENTECK_PORT")"
echo 'Real Compose gateway reached the anonymous auth boundary before and after recreation, while refusing an absent project and wrong port'
