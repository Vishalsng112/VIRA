# Running VIRA with Docker

This is the supported cross-platform way to run **VIRA Server**. The server runs
as a Linux container on Linux, macOS or Windows. The **VIRA Client** client remains
a native app so it can reach the device sensors.

## First: Server vs client

| Piece | What it is | Where it runs |
|---|---|---|
| **VIRA Server** | API, web dashboard, chat workspace, agents, tools, memory, database, scheduler, admin | Docker container (Linux) |
| **Ollama** | Local model HTTP service | Docker container or native host service |
| **VIRA Client** | Device companion: collectors, offline ledgers, sync, command polling | Native app on each phone/desktop, or its web build |
| **Web console** | Browser UI served by VIRA Server (`/app/overview`, `/app/chat`) | Browser; no separate install |

The browser UI is part of the server. VIRA Client is the client that produces
device telemetry. You do **not** need VIRA Client to use the dashboard or chat.

## Recommended installation: Compose + bundled Ollama

This path uses the published server image. It does not clone or build the
source.

### Requirements

- Docker Engine or Docker Desktop
- Docker Compose v2+
- About 6–10 GB free disk for models and images
- 8 GB RAM minimum; 16 GB+ recommended for larger local models

### 1. Download the release Compose file

```bash
mkdir -p ~/vira && cd ~/vira
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/deploy/compose.release.yaml -o compose.yaml
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/.env.example -o .env
```

Set the image tag and local options in `.env`:

```dotenv
VIRA_SERVER_IMAGE=ghcr.io/vishalsng112/vira-server:0.8.0-alpha.1
VIRA_BIND_ADDRESS=0.0.0.0
VIRA_PORT=8000
VIRA_OLLAMA_MODEL=qwen3.5:9b
```

- `VIRA_BIND_ADDRESS=127.0.0.1` exposes the server only on this machine.
- `VIRA_BIND_ADDRESS=0.0.0.0` allows other devices on your LAN to connect.
- `VIRA_OLLAMA_MODEL` must match the model you pull.

### 2. Start the image

```bash
docker compose --env-file .env -f compose.yaml pull
docker compose --env-file .env -f compose.yaml up -d
```

This starts:

- `vira-server` — API + web console on port `8000`
- `vira-worker` — durable jobs, retention, rollups, backups
- `vira-ollama` — Ollama on an internal Docker network

### 3. Pull the model

```bash
docker compose --env-file .env -f compose.yaml --profile setup run --rm model-pull
```

Or pull a different model manually:

```bash
docker compose --env-file .env -f compose.yaml exec ollama ollama pull qwen3.5:9b
```

### 4. Open VIRA

```text
http://localhost:8000
```

The first visit creates the administrator account.

- `/app/overview` — control center
- `/app/chat` — chat workspace
- `http://<server-LAN-IP>:8000` — server URL for VIRA Client on other devices

### 5. Connect VIRA Client

Install/open VIRA Client and enter:

```text
Server URL: http://<server-LAN-IP>:8000
```

Do not use `localhost` on a phone or another computer.

## Ollama connectivity modes

Ollama is just an HTTP service. VIRA Server reads its endpoint from
`VIRA_OLLAMA_URL`:

| Mode | URL | Best for |
|---|---|---|
| Bundled Ollama container | `http://ollama:11434` | Simplest, CPU-only, Linux/NVIDIA |
| Native Ollama on the host | `http://host.docker.internal:11434` | macOS Metal, existing installs, fastest host GPU |
| Remote GPU server | `https://ollama.example.internal` | Teams, shared GPU machine |

The default `compose.yaml` uses the bundled container.

### Native Ollama on macOS / Windows

Download the host-ollama Compose file:

```bash
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/deploy/compose.release.host-ollama.yaml -o compose.host-ollama.yaml
docker compose --env-file .env -f compose.host-ollama.yaml up -d
```

It adds `host.docker.internal` automatically. Make sure the native Ollama service
accepts connections from Docker:

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
```

On macOS with the Ollama app, set the variable for the app session and restart it:

```bash
launchctl setenv OLLAMA_HOST "0.0.0.0:11434"
```

Only expose `11434` on trusted networks. Do not publish it to the internet.

### Existing native Ollama on Linux

```bash
OLLAMA_HOST=0.0.0.0:11434 ollama serve
docker compose --env-file .env -f compose.host-ollama.yaml up -d
```

Alternative for a local-only setup: `network_mode: host` on Linux, but that
reduces container isolation. Prefer `host.docker.internal` or the bundled network.

### Remote Ollama

```dotenv
VIRA_OLLAMA_URL=https://ollama.example.internal
```

Put the remote endpoint behind TLS, authentication or a VPN. VIRA Server should
not expose an unauthenticated model server to the public internet.

### NVIDIA GPU with bundled Ollama

Install the NVIDIA Container Toolkit, then download the GPU override and start:

```bash
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/deploy/compose.release.gpu.yaml -o compose.gpu.yaml
docker compose --env-file .env -f compose.yaml -f compose.gpu.yaml up -d
```

For Apple Silicon, prefer native Ollama: Docker Desktop runs Linux containers in
a VM and does not provide Metal acceleration to the Ollama container.

## Data and persistence

Named Docker volumes keep state across rebuilds:

```text
vira_vira-data        -> /data (database)
vira_vira-workspaces  -> /workspaces (agent workspaces)
vira_vira-storage     -> /storage (object storage)
vira_ollama-models    -> /root/.ollama (model weights)
```

VIRA Server's important files:

```text
/data/config.yaml           runtime configuration
/data/vira-server.sqlite3   SQLite database
/storage/                   uploaded objects
/workspaces/                durable user workspaces
```

### Back up

```bash
mkdir -p backups
docker run --rm \
  -v vira_vira-data:/data \
  -v "$PWD/backups":/backup \
  alpine sh -c 'tar czf /backup/vira-data-$(date +%Y%m%d-%H%M%S).tgz -C /data .'
```

The in-app backup job supports SQLite only. For PostgreSQL, use
`pg_dump`/`pg_restore` or a provider snapshot; for S3, use the storage
provider's backup tools.

### Restore

```bash
docker compose --env-file .env -f compose.yaml down
docker run --rm \
  -v vira_vira-data:/data \
  -v "$PWD/backups":/backup \
  alpine sh -c 'cd /data && tar xzf /backup/vira-data-YYYYMMDD-HHMMSS.tgz'
docker compose --env-file .env -f compose.yaml up -d
```

Back up all three data volumes together so the database, workspaces and stored
objects stay consistent.

### Reset everything (destructive)

```bash
docker compose --env-file .env -f compose.yaml down -v
```

This deletes the VIRA database, workspaces, objects and Ollama models.

## Upgrade

Set `VIRA_SERVER_IMAGE` in `.env` to the new release tag, then:

```bash
docker compose --env-file .env -f compose.yaml pull
docker compose --env-file .env -f compose.yaml up -d
```

Database migrations run automatically on server startup. Back up first. Check:

```bash
docker compose --env-file .env -f compose.yaml ps
docker compose --env-file .env -f compose.yaml logs --tail=100 vira
```

## Configuration

The image includes a default configuration. On first boot it is copied to
`/data/config.yaml` on the data volume. Edit it on the host or through the
dashboard, then restart:

```bash
docker compose --env-file .env -f compose.yaml restart vira worker
```

If dashboard saves fail on Linux, the container user cannot write the host file.
Set `VIRA_UID` and `VIRA_GID` in `.env` to your host UID/GID and rebuild:

```bash
VIRA_UID=$(id -u) VIRA_GID=$(id -g) docker compose --env-file .env -f compose.yaml up -d
```

Environment overrides:

| Variable | Meaning |
|---|---|
| `VIRA_OLLAMA_URL` | Ollama endpoint used by chat and by Ollama-backed knowledge unless explicitly overridden |
| `VIRA_OLLAMA_MODEL` | Model name override |
| `VIRA_EMBEDDING_BASE_URL` | Explicit embedding endpoint override |
| `VIRA_EMBEDDING_MODEL` | Explicit embedding model override |
| `VIRA_RERANKER_BASE_URL` | Explicit reranker endpoint override |
| `VIRA_RERANKER_MODEL` | Explicit reranker model override |
| `VIRA_BIND_ADDRESS` | Host bind address for port 8000 |
| `VIRA_PORT` | Host port |
| `VIRA_DATABASE_URL` | PostgreSQL URL instead of SQLite |
| `VIRA_SESSION_SECRET` | Session signing secret |
| `VIRA_DOCKER_GID` | Host GID of `/var/run/docker.sock`; required for `dev.*` and sandbox execution |
| `VIRA_DATA_DIR` / `VIRA_WORKSPACE_ROOT` / `VIRA_STORAGE_ROOT` | Data paths |

On Linux, set `VIRA_DOCKER_GID` to the socket group:

```bash
stat -c '%g' /var/run/docker.sock
```

Docker Desktop normally uses `0`. The one-command installer detects this value
automatically. The socket mount gives the server host-level Docker control; keep
the deployment on a trusted machine.

Run `python -m vira_server doctor` if the server does not start cleanly.

Before exposing the server beyond localhost:

- set `VIRA_SESSION_SECRET` to a long random value
- terminate TLS at a trusted reverse proxy (Caddy, Traefik, nginx)
- keep Ollama private
- review device consent, tool permissions and quotas
- back up the data volumes regularly

## Container hardening and host sensing

The default Compose services already apply:

- non-root user (`VIRA_UID` / `VIRA_GID`);
- `no-new-privileges: true`;
- all Linux capabilities dropped;
- a read-only root filesystem;
- a small `noexec` `/tmp` tmpfs;
- process limits;
- no Docker socket mount and no `privileged` mode.

Runtime state lives on the `vira-data` volume. If you add a feature that writes
outside that volume, mount an explicit path instead of disabling the read-only
root filesystem.

Docker limits host sensing. The server container sees its own CPU, memory,
process, filesystem and network view, not the full host. App usage, focus,
battery and health signals come from **VIRA Client** on phones and desktops. See
the [security overview](../security.md#what-host-sensing-looks-like-inside-docker)
for the exact boundaries.

Verify the flags Compose will apply:

```bash
docker compose --env-file .env -f compose.yaml config | grep -E 'privileged|cap_drop|read_only|no-new-privileges|docker.sock'
```

## Developer workflow

### Run the working tree in the container

```bash
docker compose --env-file .env -f deploy/compose.yaml -f deploy/compose.dev.yaml up -d --build
docker compose --env-file .env -f deploy/compose.yaml -f deploy/compose.dev.yaml logs -f vira
```

### Run tests in the container

```bash
docker compose --env-file .env -f deploy/compose.yaml -f deploy/compose.dev.yaml run --rm vira python -m pytest -q
```

### Build only

```bash
docker build -f deploy/Dockerfile -t vira:latest .
# or
./deploy/docker_build.sh
```

### Open a shell

```bash
docker compose --env-file .env -f deploy/compose.yaml run --rm vira bash
```

### Rebuild after code changes

```bash
docker compose --env-file .env -f deploy/compose.yaml up -d --build vira worker
```

### Plugin development

Mount your plugin package into the container and register its `module:object`
entrypoint from the Integrations page. The server imports it from the running
Python environment; see [Plugin SDK](../../dev/plugin-sdk.md).

## Troubleshooting

### The server restarts immediately

```bash
docker compose --env-file .env -f compose.yaml logs --tail=120 vira
```

Common causes: config parse error, database permission, or a missing Python
dependency after a code update (rebuild the image).

### `curl http://localhost:8000/livez` works but `/api/v1/system/health` returns 401

This should no longer happen. `/api/v1/system/health` now returns a public minimal status
without a session. A valid administrator session receives the detailed health
payload; unauthenticated callers receive only `status` and `service`.

### Ollama connection refused

Check the endpoint from inside the VIRA container:

```bash
docker compose --env-file .env -f compose.yaml exec vira python -c "import urllib.request,os; print(urllib.request.urlopen(os.environ['VIRA_OLLAMA_URL']+'/api/tags').status)"
```

Check the bundled service:

```bash
docker compose --env-file .env -f compose.yaml exec ollama ollama list
```

If using native Ollama, make sure it is listening on `0.0.0.0:11434` and the
host-ollama compose file is in use.

### Model not found

```bash
docker compose --env-file .env -f compose.yaml exec ollama ollama pull qwen3.5:9b
```

Then set `VIRA_OLLAMA_MODEL` to the same name and restart `vira worker`.

### Port 8000 is already in use

```dotenv
VIRA_PORT=8080
```

Then `docker compose --env-file .env -f compose.yaml up -d`.

### VIRA Client cannot connect

Use the server machine's LAN IP, not `localhost`, and ensure the host firewall
allows port `8000`. If using Docker Desktop on macOS/Windows, the server container
is reachable through the published host port.

### Apple Silicon feels slow

Docker runs a Linux VM. Use native Ollama on the host with
`compose.host-ollama.yaml` so Ollama can use Metal.

## Operator cheat sheet

```bash
# start
docker compose --env-file .env -f compose.yaml up -d

# pull model
docker compose --env-file .env -f compose.yaml --profile setup run --rm model-pull

# status / logs
docker compose --env-file .env -f compose.yaml ps
docker compose --env-file .env -f compose.yaml logs -f vira worker ollama

# restart after config edit
docker compose --env-file .env -f compose.yaml restart vira worker

# stop
docker compose --env-file .env -f compose.yaml down

# stop and delete all data/models
docker compose --env-file .env -f compose.yaml down -v

# native Ollama on macOS/Linux
docker compose --env-file .env -f compose.host-ollama.yaml up -d

# NVIDIA GPU
docker compose --env-file .env -f compose.yaml -f compose.gpu.yaml up -d

# development
docker compose --env-file .env -f deploy/compose.yaml -f deploy/compose.dev.yaml up -d --build
```

## Related docs

- [Architecture](../../assets/VIRA_architecture.svg)
- [Deployment roadmap](../../dev/roadmap/vira_server.md)
- [Plugin SDK](../../dev/plugin-sdk.md)
- [Server design](../../dev/designs/server/README.md)
- [Client README](https://github.com/Vishalsng112/VIRA/blob/main/vira_client/README.md)
