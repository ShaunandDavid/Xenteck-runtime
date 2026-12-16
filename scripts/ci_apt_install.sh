#!/usr/bin/env bash
# Install Debian packages on a CI runner without letting an apt source the step does not use
# fail the step.
#
# `apt-get update` refreshes every source on the runner image, third-party ones included.
# Hosted CI run 49868561689 (2026-12-16) went red when the image's own packages.microsoft.com
# source answered 403, although the package it installed comes from Ubuntu's archive. A failed
# update is reported as a CI warning; the install then runs from the lists that were fetched,
# and its exit status, with the step's own checks after it, decides the step.
#
# Usage: scripts/ci_apt_install.sh [apt-get install options] PACKAGE...
# Tested by tests/test_ci_apt_install.py.
set -uo pipefail

if [ "$#" -eq 0 ]; then
  echo "usage: $0 [apt-get install options] PACKAGE..." >&2
  exit 2
fi
if [ "$(id -u)" -eq 0 ]; then
  as_root=()
else
  as_root=(sudo)
fi
"${as_root[@]}" apt-get update
status=$?
if [ "$status" -ne 0 ]; then
  echo "::warning::apt-get update exited $status; installing from the package lists it did fetch"
fi
exec "${as_root[@]}" apt-get install "$@"
