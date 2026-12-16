#!/usr/bin/env bash
# Make or remove a TEST ROOM on this machine: a second ordinary account, xtroom, reached only
# through a real sshd on loopback with pinned ed25519 keys. Tests only (docs/SOLID_ROOM.md, P4):
# a real room is a separate machine. Run on a throwaway machine (a CI runner, a cloud box).
#
#   sudo bash scripts/test_room.sh up DIR BENCH_USER   # writes DIR/room.env for the tests
#   sudo bash scripts/test_room.sh down DIR
#
# The room account's outbound network is closed by an owner-match firewall rule (loopback stays
# open, which is how the bench's SSH reaches it), as docs/SOLID_ROOM.md asks of a room whose
# settings say "network": "closed"; the room channel probes it before use.
#
# DIR is created for BENCH_USER (the account the tests run as) and holds only the bench's side:
# its client keys and known-hosts files. The room's side (host key, authorized keys, sshd
# configuration) lives in /etc/xenteck-test-room, owned by root, out of both accounts' reach.
set -euo pipefail

ROOM_USER=xtroom
ETC=/etc/xenteck-test-room

usage() { echo "usage: $0 up DIR BENCH_USER | down DIR" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 2; }
[ $# -ge 2 ] || usage
command=$1 dir=$2
case $dir in /*) ;; *) echo "DIR must be absolute" >&2; exit 2 ;; esac

firewall() {  # firewall -I|-D UID
  for tool in iptables ip6tables; do
    "$tool" -w "$1" OUTPUT -m owner --uid-owner "$2" -m comment --comment xenteck-test-room -j DROP 2>/dev/null \
      || { [ "$1" = -D ] || { echo "warning: $tool could not close the room's network" >&2; [ "$tool" = ip6tables ]; }; }
    "$tool" -w "$1" OUTPUT -o lo -m owner --uid-owner "$2" -m comment --comment xenteck-test-room -j ACCEPT 2>/dev/null \
      || [ "$1" = -D ] || [ "$tool" = ip6tables ]
  done
}

down() {
  if [ -f "$ETC/sshd.pid" ]; then kill "$(cat "$ETC/sshd.pid")" 2>/dev/null || true; fi
  if id "$ROOM_USER" >/dev/null 2>&1; then
    firewall -D "$(id -u "$ROOM_USER")"
    pkill -KILL -u "$ROOM_USER" 2>/dev/null || true
    userdel --remove "$ROOM_USER" 2>/dev/null || true
  fi
  rm -rf -- "$ETC" "$dir"
}

case $command in
down) down; exit 0 ;;
up) [ $# -eq 3 ] || usage ;;
*) usage ;;
esac

bench=$3
id "$bench" >/dev/null
[ "$bench" != root ] || { echo "the bench account must not be root" >&2; exit 2; }
[ -x /usr/sbin/sshd ] && [ -x /usr/bin/ssh ] && [ -x /usr/bin/python3 ] \
  || { echo "needs /usr/sbin/sshd, /usr/bin/ssh and /usr/bin/python3" >&2; exit 2; }
if id "$ROOM_USER" >/dev/null 2>&1 || [ -e "$ETC" ] || [ -e "$dir" ]; then
  echo "a test room is already set up here; run down first" >&2; exit 2
fi

# The room account: ordinary, its own home, /bin/sh as its shell, no password ('*' is "no password
# login", not "locked", so sshd without PAM still accepts its key).
useradd --create-home --shell /bin/sh "$ROOM_USER"
usermod -p '*' "$ROOM_USER"
# -I puts each rule first: the loopback ACCEPT (inserted second) ends up above the DROP.
firewall -I "$(id -u "$ROOM_USER")"

install -d -o root -g root -m 755 "$ETC"
ssh-keygen -q -t ed25519 -N '' -C xenteck-test-room-host -f "$ETC/host"
ssh-keygen -q -t ed25519 -N '' -C xenteck-test-room-wrong-host -f "$ETC/wrong-host"

install -d -o "$bench" -g "$(id -gn "$bench")" -m 700 "$dir"
runuser -u "$bench" -- ssh-keygen -q -t ed25519 -N '' -C xenteck-test-room-client -f "$dir/client"
runuser -u "$bench" -- ssh-keygen -q -t ed25519 -N '' -C xenteck-test-room-wrong-client -f "$dir/wrong-client"
install -o root -g root -m 644 "$dir/client.pub" "$ETC/authorized_keys"

port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
cat > "$ETC/sshd_config" <<EOF
Port $port
ListenAddress 127.0.0.1
HostKey $ETC/host
HostKeyAlgorithms ssh-ed25519
PidFile $ETC/sshd.pid
AuthorizedKeysFile $ETC/authorized_keys
AllowUsers $ROOM_USER
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
HostbasedAuthentication no
UsePAM no
PermitRootLogin no
PermitUserRC no
PermitUserEnvironment no
PermitTTY no
AllowAgentForwarding no
AllowTcpForwarding no
AllowStreamLocalForwarding no
X11Forwarding no
PermitTunnel no
GatewayPorts no
StrictModes yes
MaxStartups 64:30:128
LogLevel ERROR
EOF
install -d -o root -g root -m 755 /run/sshd
/usr/sbin/sshd -t -f "$ETC/sshd_config"
/usr/sbin/sshd -f "$ETC/sshd_config" -E "$ETC/sshd.log"
for _ in $(seq 50); do
  python3 -c "import socket,sys; socket.create_connection(('127.0.0.1', $port), 1).close()" 2>/dev/null && break
  sleep 0.1
done

write() { runuser -u "$bench" -- sh -c 'umask 022; cat > "$1"' sh "$1"; }
printf '[127.0.0.1]:%s %s\n' "$port" "$(cut -d' ' -f1,2 "$ETC/host.pub")" | write "$dir/known-host"
printf '[127.0.0.1]:%s %s\n' "$port" "$(cut -d' ' -f1,2 "$ETC/wrong-host.pub")" | write "$dir/wrong-known-host"
printf '[127.0.0.1]:%s %s\n' "$((port + 1))" "$(cut -d' ' -f1,2 "$ETC/host.pub")" | write "$dir/unpinned-known-host"
cat <<EOF | write "$dir/room.env"
export XENTECK_TEST_ROOM=1
export XENTECK_TEST_ROOM_HOST=127.0.0.1
export XENTECK_TEST_ROOM_PORT=$port
export XENTECK_TEST_ROOM_USER=$ROOM_USER
export XENTECK_TEST_ROOM_UID=$(id -u "$ROOM_USER")
export XENTECK_TEST_ROOM_NETWORK=closed
export XENTECK_TEST_ROOM_KNOWN_HOSTS=$dir/known-host
export XENTECK_TEST_ROOM_WRONG_KNOWN_HOSTS=$dir/wrong-known-host
export XENTECK_TEST_ROOM_UNPINNED_KNOWN_HOSTS=$dir/unpinned-known-host
export XENTECK_TEST_ROOM_IDENTITY=$dir/client
export XENTECK_TEST_ROOM_WRONG_IDENTITY=$dir/wrong-client
EOF
echo "test room $ROOM_USER on 127.0.0.1:$port; source $dir/room.env"
