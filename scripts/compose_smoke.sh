#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
config="$repo/infra/compose/compose.yaml"
project="xenteck-smoke-${GITHUB_RUN_ID:-$$}-$(python -c 'import secrets; print(secrets.token_hex(6))')"
docker_bin="$(command -v docker)"
scratch="$(mktemp -d)"
recovery_volume=""
owns_project=0
docker() {
  env -u DOCKER_HOST -u DOCKER_CONTEXT "$docker_bin" --host=unix:///var/run/docker.sock "$@"
}
cleanup() {
  rc=$?
  if [ "$rc" -ne 0 ] && [ "$owns_project" -eq 1 ]; then
    docker compose -f "$config" -p "$project" ps || true
    docker compose -f "$config" -p "$project" logs --tail=30 || true
  fi
  if [ "$owns_project" -eq 1 ]; then
    docker compose -f "$config" -p "$project" down -v >/dev/null || true
  fi
  if [ -n "$recovery_volume" ]; then
    docker volume rm "$recovery_volume" >/dev/null || true
  fi
  rm -rf "$scratch"
}
trap cleanup EXIT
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
case "$(docker info --format '{{.OSType}}/{{.Architecture}}')" in
  linux/x86_64|linux/amd64) image_platform=linux/amd64 ;;
  linux/aarch64|linux/arm64) image_platform=linux/arm64 ;;
  *) echo 'This Compose image qualification requires Linux amd64 or arm64' >&2; exit 2 ;;
esac
export DOCKER_DEFAULT_PLATFORM="$image_platform"
python "$repo/scripts/compose_image_pins.py" --platform "$image_platform" > "$scratch/images"
while read -r role reference; do
  docker pull --platform "$image_platform" "$reference" >/dev/null
  repository_tag="${reference%@*}"
  local_ref="${repository_tag%:*}@${reference##*@}"
  docker image inspect --format '{"id":{{json .Id}},"os":{{json .Os}},"arch":{{json .Architecture}},"layers":{{json .RootFS.Layers}}}' "$local_ref" \
    | python "$repo/scripts/compose_image_pins.py" --platform "$image_platform" --verify-image "$role"
done < "$scratch/images"
export XENTECK_TOKEN_FILE="$scratch/operator-token"
export XENTECK_PORT=18876
python -c 'import secrets; print(secrets.token_urlsafe(48))' > "$XENTECK_TOKEN_FILE"
chmod 0444 "$XENTECK_TOKEN_FILE"
owns_project=1
docker compose -f "$config" -p "$project" up -d --build --wait --wait-timeout 90
assert_observation ready "$(observe)"
export XENTECK_SMOKE_URL="http://127.0.0.1:$XENTECK_PORT"
export XENTECK_SMOKE_HEADERS="$XENTECK_TOKEN_FILE"
runtime="$(docker compose -f "$config" -p "$project" ps -q runtime)"
gateway="$(docker compose -f "$config" -p "$project" ps -q console-gateway)"
test "$(docker inspect --type container --format '{{.Config.Image}}' "$runtime")" = xenteck-runtime:local
runtime_expected="$(docker inspect --type container --format '{{.Image}}' "$runtime")"
gateway_expected="$(docker inspect --type container --format '{{.Image}}' "$gateway")"
python "$repo/scripts/compose_image_pins.py" --platform "$image_platform" --verify-gateway "$gateway_expected"
assert_images() {
  test "$(docker inspect --type container --format '{{.Image}}' "$1")" = "$runtime_expected"
  test "$(docker inspect --type container --format '{{.Image}}' "$2")" = "$gateway_expected"
}
assert_images "$runtime" "$gateway"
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
assert_images "$(docker compose -f "$config" -p "$project" ps -q runtime)" \
  "$(docker compose -f "$config" -p "$project" ps -q console-gateway)"
assert_observation ready "$(observe)"
echo 'Real Compose observer saw absent services, then healthy runtime and unprobed gateway before and after recreation'
assert_gateway ready "$(observe --probe-port "$XENTECK_PORT")"

# Move only the ledger checkpoint; workspace and workflow volume identities
# remain the same. Keep the trusted digest separate from transferred bytes.
checkpoint_code="$(cat "$repo/scripts/compose_checkpoint_fixture.py")"
umask 077
docker compose -f "$config" -p "$project" exec -T runtime \
  python -c "$checkpoint_code" backup > "$scratch/pending.sqlite"
read -r checkpoint_sha _ < <(sha256sum "$scratch/pending.sqlite")
python - "$scratch/pending.sqlite" "$scratch/damaged.sqlite" <<'PY'
from pathlib import Path
import sys
data = bytearray(Path(sys.argv[1]).read_bytes())
assert data[:16] == b"SQLite format 3\0"
data[-1] ^= 1
Path(sys.argv[2]).write_bytes(data)
PY
export XENTECK_SMOKE_CARD="$scratch/pending-card.json"
XENTECK_SMOKE_RESTORE_MARKER="$(python - <<'PY'
import json, os, urllib.request
from pathlib import Path
url = os.environ["XENTECK_SMOKE_URL"]
token = Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
auth = {"Authorization": "Bearer " + token}
task = os.environ["XENTECK_WORKFLOW_TEST_ID"]
with opener.open(urllib.request.Request(url + "/tasks/" + task, headers=auth), timeout=5) as response:
    row = json.load(response)
assert row["state"] == "WAITING_APPROVAL" and row["id"] == task
Path(os.environ["XENTECK_SMOKE_CARD"]).write_text(json.dumps(row["approval"]))
req = urllib.request.Request(url + "/tasks", data=b'{"prompt":"original state marker"}',
                             headers=auth | {"Content-Type": "application/json"}, method="POST")
with opener.open(req, timeout=5) as response:
    print(json.load(response)["id"])
PY
)"
export XENTECK_SMOKE_RESTORE_MARKER
docker compose -f "$config" -p "$project" stop console-gateway runtime
name="$project-restored-$(python -c 'import secrets; print(secrets.token_hex(8))')"
test "$(docker volume create --label org.xenteck.rehearsal=checkpoint "$name")" = "$name"
recovery_volume="$name"
override="$scratch/restore.yaml"
printf 'volumes:\n  control-state:\n    external: true\n    name: %s\n' "$recovery_volume" > "$override"
recovered() { docker compose -f "$config" -f "$override" -p "$project" "$@"; }
recovered config --quiet
rc=0
recovered run --rm --no-deps -T --entrypoint python runtime \
  -c "$checkpoint_code" restore "$checkpoint_sha" < "$scratch/damaged.sqlite" 2> "$scratch/refusal.log" || rc=$?
test "$rc" -eq 2
grep -Fqx 'fixture checkpoint fingerprint mismatch' "$scratch/refusal.log"
recovered run --rm --no-deps -T --entrypoint python runtime \
  -c "$checkpoint_code" restore "$checkpoint_sha" < "$scratch/pending.sqlite"
recovered up -d --no-build --force-recreate --wait --wait-timeout 90
restored_runtime="$(recovered ps -q runtime)"
assert_images "$restored_runtime" "$(recovered ps -q console-gateway)"
docker inspect "$restored_runtime" | python -c '
import json,sys
mounts={m["Destination"]:m for m in json.load(sys.stdin)[0]["Mounts"]}
assert mounts["/var/lib/xenteck/state"]["Name"] == sys.argv[1]
assert mounts["/var/lib/xenteck/workspace"]["Name"] == sys.argv[2] + "_workspace"
assert mounts["/var/lib/xenteck/workflows"]["Name"] == sys.argv[2] + "_workflows"
' "$recovery_volume" "$project"
recovered exec -T runtime python -c '
from pathlib import Path
assert not Path("/var/lib/xenteck/workspace/result.txt").exists()
'
python - <<'PY'
import json,os,pathlib,time,urllib.request
from urllib.error import HTTPError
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
assert row["approval"] == json.loads(pathlib.Path(os.environ["XENTECK_SMOKE_CARD"]).read_text())
late = urllib.request.Request(os.environ["XENTECK_SMOKE_URL"] + "/tasks/" + os.environ["XENTECK_SMOKE_RESTORE_MARKER"],
                              headers={"Authorization":"Bearer "+token})
try:
    opener.open(late, timeout=5)
except HTTPError as exc:
    assert exc.code == 404
else:
    raise AssertionError("post-checkpoint marker reached the restored volume")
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
with opener.open(resume,timeout=5) as reply:
    assert json.load(reply)["state"]=="COMPLETE"
print("The restored paused task reopened, and the approved edit completed.")
PY
assert_gateway ready "$(observe --probe-port "$XENTECK_PORT")"
echo 'Real Compose gateway reached the anonymous auth boundary before and after recreation, while refusing an absent project and wrong port'
recovered exec -T runtime python -c '
from contextlib import closing
from pathlib import Path
import sqlite3, sys
assert Path("/var/lib/xenteck/workspace/result.txt").read_bytes() == b"fixture complete\n"
with closing(sqlite3.connect("file:/var/lib/xenteck/state/ledger.sqlite?mode=ro", uri=True)) as db:
    assert db.execute(
        "SELECT count(*) FROM approval WHERE task_id=? AND consumed=1 AND decision=?",
        (sys.argv[1], "allow"),
    ).fetchone() == (1,)
' "$XENTECK_WORKFLOW_TEST_ID"
# Reopen the original while retaining the exact same workspace volume.
# The old pending card is evidence only; do not resume it.
docker compose -f "$config" -p "$project" up -d --no-build --force-recreate --wait --wait-timeout 90
assert_images "$(docker compose -f "$config" -p "$project" ps -q runtime)" \
  "$(docker compose -f "$config" -p "$project" ps -q console-gateway)"
python - <<'PY'
import json, os, time, urllib.request
from pathlib import Path
url = os.environ["XENTECK_SMOKE_URL"]
token = Path(os.environ["XENTECK_SMOKE_HEADERS"]).read_text().strip()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def read(key):
    req = urllib.request.Request(url + "/tasks/" + key, headers={"Authorization":"Bearer "+token})
    for attempt in range(20):
        try:
            with opener.open(req, timeout=2) as reply:
                return json.load(reply)
        except OSError:
            if attempt == 19:
                raise
            time.sleep(.5)
original = read(os.environ["XENTECK_WORKFLOW_TEST_ID"])
assert original["state"] == "WAITING_APPROVAL"
assert original["approval"] == json.loads(Path(os.environ["XENTECK_SMOKE_CARD"]).read_text())
marker = os.environ["XENTECK_SMOKE_RESTORE_MARKER"]
assert read(marker)["id"] == marker
PY
docker compose -f "$config" -p "$project" down -v
owns_project=0
docker volume rm "$recovery_volume"
remaining="$(docker volume ls --format '{{.Name}}')"
for removed in "$recovery_volume" "${project}_control-state" "${project}_workspace" "${project}_workflows"; do
  ! grep -Fqx "$removed" <<< "$remaining"
done
recovery_volume=""
echo 'Real Compose restored an exact paused review into a fresh state volume and preserved the original ledger'
echo 'Real Docker verified all three pinned Compose platform layer sets and kept exact service images through recovery'
