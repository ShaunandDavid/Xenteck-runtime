# syntax=docker/dockerfile:1.7
# The open seat's shell image: Python, Node, Bash and PowerShell in one container, with the everyday
# command-line tools and a C compiler (some Python and Node packages build one part of themselves).
#
# Build it on a trusted host that has network access. The seat never builds or pulls images,
# and shell.run starts this image with no network at all.
#   docker build --tag xenteck-seat:local infra/seat
#   docker image inspect --format '{{.Id}}' xenteck-seat:local      # prints sha256:...
#   xenteck ... --seat-budget open --shell-image sha256:...          # pin it by that id
#
# Pinned inputs: both base images by digest, and PowerShell by the SHA-256 Microsoft
# publishes for the release. Debian packages come from the base image's own apt sources and
# are not pinned by version, so pin the image you built, not this recipe.

FROM docker.io/library/node:24-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS node

FROM docker.io/library/python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ADD --checksum=sha256:e261cabc91c78a9afe8d1e5f24731ab0d38204735ab2ec94b0af55102652e10d \
    https://github.com/PowerShell/PowerShell/releases/download/v7.6.10/powershell-7.6.10-linux-x64.tar.gz \
    /tmp/powershell.tar.gz

RUN apt-get update \
 && apt-get install --yes --no-install-recommends bash ca-certificates git less libicu72 libssl3 libstdc++6 \
      curl file g++ gcc jq make patch procps ripgrep sqlite3 tree unzip xz-utils zip \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /opt/powershell \
 && tar -xzf /tmp/powershell.tar.gz -C /opt/powershell \
 && rm /tmp/powershell.tar.gz \
 && chmod 0755 /opt/powershell/pwsh \
 && ln -s /opt/powershell/pwsh /usr/local/bin/pwsh

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules

RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

ENV POWERSHELL_TELEMETRY_OPTOUT=1 \
    POWERSHELL_UPDATECHECK=Off \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    NPM_CONFIG_UPDATE_NOTIFIER=false

# Fail the build if any of the four is missing.
RUN python3 --version && node --version && npm --version && bash --version | head -n 1 \
 && pwsh -NoLogo -NoProfile -NonInteractive -Command '$PSVersionTable.PSVersion.ToString()'
