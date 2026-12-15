# Seat image: Python, Node, Bash and PowerShell for the open seat's shell (scoreboard row 2).
#
# Built only from images this repository already pins by digest (src/xenteck/bash_job.py,
# node_project.py and powershell_rehearsal.py), and nothing is fetched while building, so
# the same pins always give the same tools. tests/test_seat_image.py checks both.
#
#   docker build --platform linux/amd64 -t xenteck-seat infra/seat
#
# The seat runs whatever image the operator pins (--shell-image name@sha256:...): push or
# load this one, then pin it by its digest. The seat shell adds its own isolation at run
# time (no network, read-only root, no capabilities, the operator's user id).

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python
FROM node:24.22.3-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530 AS node

# Ubuntu 24.04 with Bash, the .NET 10 SDK and PowerShell 7.6.10 (/usr/bin/pwsh).
FROM mcr.microsoft.com/dotnet/sdk@sha256:ff4cfb62e462e1799984ddf29592e9ace7594fe66e1608367d358827653a5c54

# Python 3.12 (/usr/local/bin/python3, which finds its own libpython). Ubuntu's base has no
# SQLite or readline library, so the two that Python's sqlite3 and readline modules load come
# from the same pinned image; nothing else on the system uses or shadows them.
COPY --from=python /usr/local/ /usr/local/
COPY --from=python /usr/lib/x86_64-linux-gnu/libsqlite3.so.0.8.6 /usr/lib/x86_64-linux-gnu/libreadline.so.8.2 /usr/local/lib/

# Node 24 (/usr/local/bin/node) with npm and npx.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/ /usr/local/lib/node_modules/

RUN ln -s libsqlite3.so.0.8.6 /usr/local/lib/libsqlite3.so.0 \
 && ln -s libreadline.so.8.2 /usr/local/lib/libreadline.so.8 \
 && ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && ldconfig \
 && /usr/local/bin/python3 -c "import sqlite3, readline, ssl, ctypes" \
 && /usr/local/bin/node --version \
 && bash --version \
 && /usr/bin/pwsh -NoProfile -NonInteractive -Command 'exit 0'

ENV POWERSHELL_TELEMETRY_OPTOUT=1 \
    POWERSHELL_UPDATECHECK=Off \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    PYTHONDONTWRITEBYTECODE=1

LABEL org.xenteck.purpose="seat-shell"
