FROM node:24-bookworm-slim AS console
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit
COPY web/index.html web/vite.config.js ./
COPY web/src/ ./src/
RUN npm run build

FROM python:3.12-slim-bookworm AS builder
ENV UV_PYTHON_DOWNLOADS=never
WORKDIR /opt/xenteck
RUN python -m pip install --no-cache-dir uv==0.13.9
COPY pyproject.toml uv.lock ./
COPY src/ ./src/
RUN uv sync --locked --no-dev --no-editable --extra api --extra postgres --extra mcp

FROM python:3.12-slim-bookworm AS runtime
ENV PATH=/opt/xenteck/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /opt/xenteck
RUN groupadd --gid 10001 xenteck && useradd --uid 10001 --gid 10001 --no-create-home xenteck \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/xenteck/state /var/lib/xenteck/workspace /var/lib/xenteck/workflows \
    && printf 'XenTeck simulated task input\n' > /var/lib/xenteck/workspace/input.txt \
    && chown 10001:10001 /var/lib/xenteck/workspace/input.txt \
    && chmod 0600 /var/lib/xenteck/workspace/input.txt
COPY --from=builder /opt/xenteck/.venv/ ./.venv/
COPY --from=console /build/web/dist/ ./console/
COPY examples/workflow-profiles.json ./fixtures/profiles.json
COPY infra/compose/container_app.py ./container_app.py
USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["python", "/opt/xenteck/container_app.py"]
