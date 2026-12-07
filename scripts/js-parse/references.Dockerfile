FROM node:24.22.3-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530
WORKDIR /opt/parser
ENV XENTECK_PARSE_ISOLATION=1
COPY find-references.cjs ./find-references.cjs
COPY typescript/ ./typescript/
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/node", "--permission", "--allow-fs-read=/opt/parser", "--max-old-space-size=96", "/opt/parser/find-references.cjs"]
