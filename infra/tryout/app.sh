#!/bin/bash
# Install or update the tryout app itself, as the ordinary user, from the repository it sits in
# (docs/TRYOUT.md). Every package is pinned by hash in uv.lock.
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "run this as your own user, not root"; exit 1; }
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
tools="$HOME/.local/share/xenteck-uv"
[ -x "$tools/bin/uv" ] || { python3.12 -m venv --clear "$tools"; "$tools/bin/pip" install -q uv; }
"$tools/bin/uv" sync -q --locked --no-dev --python python3.12 --extra api --extra search --extra approval --extra voice
mkdir -p "$HOME/.local/bin"
ln -sfn "$PWD/.venv/bin/xenteck" "$HOME/.local/bin/xenteck"
echo "The app is installed: $(git log -1 --format='%h %s')"
