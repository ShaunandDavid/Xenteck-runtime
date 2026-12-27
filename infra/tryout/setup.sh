#!/bin/bash
# One-time set-up of a tryout machine (docs/TRYOUT.md): Ubuntu 24.04, also inside WSL. Run as root from
# the repository. It can be run again at any time; it changes only what it made itself.
#   sudo infra/tryout/setup.sh
# What it puts on the machine: Docker's own engine and Google Chrome (from Ubuntu and Google), the seat's
# image, an internal Docker network with no way out, a firewall rule that closes this machine to that
# network except the gateway's port, and a private search service (SearXNG) on this machine only.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run this as root"; exit 1; }
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
NETWORK=xenteck-gateway BRIDGE=xtgw0 PORT=3128 SEARCH_PORT=8888
SEARXNG="${SEARXNG_IMAGE:-docker.io/searxng/searxng:latest}"
docker() { /usr/bin/docker --host=unix:///var/run/docker.sock "$@"; }
export DEBIAN_FRONTEND=noninteractive

dpkg --configure -a  # finish an install that was cut short, if there was one
# zstd unpacks the program that runs a model on this computer, if the operator ever asks for one in the window
# (src/xenteck/local_models.py). Nothing of that program is fetched here.
if [ ! -x /usr/bin/dockerd ] || ! python3.12 -c 'import ensurepip' 2>/dev/null || ! command -v zstd >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends docker.io docker-buildx iptables python3.12-venv zstd
fi
systemctl enable --now docker
# The person who will use it must be able to start the terminal's containers. (Whoever can do that can become
# root in this Linux, so give it to that one user.) It counts from their next sign-in to this Linux.
who="${XENTECK_USER:-${SUDO_USER:-root}}"
[ "$who" = root ] || usermod --append --groups docker "$who"
echo "1/5 Docker's engine $(docker version --format '{{.Server.Version}}')"

if ! command -v google-chrome >/dev/null; then
  temp="$(mktemp -d)"; chmod 755 "$temp"
  curl -fsSL -o "$temp/chrome.deb" https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb
  apt-get update -qq
  apt-get install -y -qq --no-install-recommends "$temp/chrome.deb" fonts-liberation
  rm -rf "$temp"
fi
echo "2/5 $(google-chrome --version)"

docker build --quiet --tag xenteck-seat:local "$here/infra/seat"
echo "3/5 the seat's image"

docker network inspect "$NETWORK" >/dev/null 2>&1 ||
  docker network create --internal -o com.docker.network.bridge.name="$BRIDGE" "$NETWORK" >/dev/null
cat > /usr/local/sbin/xenteck-gateway-firewall <<RULES
#!/bin/sh
# Close this machine to the seat's containers, except the allow-list gateway's port.
while iptables -D INPUT -i $BRIDGE -j REJECT 2>/dev/null; do :; done
while iptables -D INPUT -i $BRIDGE -p tcp --dport $PORT -j ACCEPT 2>/dev/null; do :; done
iptables -I INPUT -i $BRIDGE -j REJECT && iptables -I INPUT -i $BRIDGE -p tcp --dport $PORT -j ACCEPT
RULES
chmod 755 /usr/local/sbin/xenteck-gateway-firewall
cat > /etc/systemd/system/xenteck-gateway-firewall.service <<'UNIT'
[Unit]
Description=Close this machine to the XenTeck seat's containers, except the gateway
After=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/xenteck-gateway-firewall
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --quiet xenteck-gateway-firewall
systemctl restart xenteck-gateway-firewall
echo "4/5 the terminal's network and its firewall rule"

install -d -m 755 /etc/xenteck /etc/xenteck/searxng
cat > /etc/xenteck/searxng/settings.yml <<'YAML'
use_default_settings: true
general: {instance_name: XenTeck}
search: {formats: [html, json], safe_search: 0}
server: {limiter: false, image_proxy: false}
YAML
[ -s /etc/xenteck/searxng.env ] || (umask 077; echo "SEARXNG_SECRET=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')" > /etc/xenteck/searxng.env)
docker pull --quiet "$SEARXNG" >/dev/null
docker rm --force xenteck-search >/dev/null 2>&1 || true
docker run --detach --name xenteck-search --restart unless-stopped --publish "127.0.0.1:$SEARCH_PORT:8080" \
  --env-file /etc/xenteck/searxng.env --volume /etc/xenteck/searxng/settings.yml:/etc/searxng/settings.yml:ro \
  --cap-drop ALL --security-opt no-new-privileges --memory 512m "$SEARXNG" >/dev/null
for _ in $(seq 60); do curl -fsS -o /dev/null "http://127.0.0.1:$SEARCH_PORT/healthz" 2>/dev/null && break; sleep 1; done
curl -fsS -o /dev/null "http://127.0.0.1:$SEARCH_PORT/healthz"
echo "5/5 the search service ($(docker image inspect --format '{{index .RepoDigests 0}}' "$SEARXNG"))"
