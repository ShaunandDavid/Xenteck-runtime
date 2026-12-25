#!/bin/bash
# What the desktop shortcut runs: wait for this machine's own services after a cold start, then open the
# chat window. Closing this window stops everything it started.
printf '\033]0;XenTeck\007'
echo "Starting XenTeck. This takes a few seconds the first time..."
for _ in $(seq 60); do
  [ -S /var/run/docker.sock ] && curl -fsS -m 2 -o /dev/null http://127.0.0.1:8888/healthz 2>/dev/null && break
  sleep 1
done
"$HOME/.local/bin/xenteck" tryout "$@"
code=$?
[ "$code" = 0 ] || read -r -p "It stopped (code $code). Press Enter to close. "
