# syntax=docker/dockerfile:1.7

FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VIRA_API_HOST=0.0.0.0 \
    VIRA_API_PORT=8000 \
    VIRA_DATA_DIR=/data \
    VIRA_WORKSPACE_ROOT=/workspaces \
    VIRA_STORAGE_ROOT=/storage \
    VIRA_CONFIG=/data/config.yaml

RUN apt-get update && apt-get install -y --no-install-recommends \
        bubblewrap \
        ca-certificates \
        curl \
        tini \
        libpq5 \
    && rm -rf /var/lib/apt/lists/*

ARG VIRA_UID=1000
ARG VIRA_GID=1000

RUN groupadd --gid "${VIRA_GID}" vira \
    && useradd --uid "${VIRA_UID}" --gid vira --create-home \
       --home-dir /home/vira --shell /usr/sbin/nologin vira

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=vira:vira VERSION ./VERSION
COPY --chown=vira:vira vira_server ./vira_server
COPY --chown=vira:vira config.yaml ./config.yaml
COPY --chown=vira:vira deploy/entrypoint.sh ./entrypoint.sh

RUN mkdir -p /data /workspaces /storage \
    && chown -R vira:vira /data /workspaces /storage

USER vira

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/livez >/dev/null || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/app/entrypoint.sh"]
CMD ["python", "-m", "vira_server", "api"]
