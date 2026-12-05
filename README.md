# VIRA

VIRA is a self-hosted server for AI agents that need access to your devices,
files, notes and tools.

It runs on your own machine, enforces permissions on the server, and keeps an
audit trail. Ollama is the default model provider; OpenAI-compatible and
Anthropic providers are also supported.

VIRA has two pieces:

- **VIRA Server** — API, web console, chat, agents, tools, knowledge, devices and
  background jobs.
- **VIRA Client** — a Flutter app for Android, iOS, web, Linux, Windows
  and macOS that collects device signals you explicitly enable.

The server is under active development. Treat APIs and configuration as stable
enough to use, but not frozen.

## Requirements

- Docker Engine or Docker Desktop with Compose v2 for the container install
- Python 3.11+ for source development
- Ollama, or an API-compatible model provider
- About 8 GB RAM for the default local model

## Quick start with Docker

The recommended path uses a published image. It does not clone or build the
source.

### One command

Linux/macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/scripts/install.sh | bash
```

Windows PowerShell:

```powershell
irm https://raw.githubusercontent.com/Vishalsng112/VIRA/main/scripts/install.ps1 | iex
```

The installer reads `VERSION`, pulls the matching
`ghcr.io/vishalsng112/vira-server` image, starts the server and worker, and
pulls the default model.

### Manual image install

```bash
mkdir -p ~/vira && cd ~/vira
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/deploy/compose.release.yaml -o compose.yaml
curl -fsSL https://raw.githubusercontent.com/Vishalsng112/VIRA/main/.env.example -o .env
```

Set the image tag in `.env`:

```bash
VIRA_SERVER_IMAGE=ghcr.io/vishalsng112/vira-server:0.8.0-alpha.1
```

Start it:

```bash
docker compose --env-file .env -f compose.yaml pull
docker compose --env-file .env -f compose.yaml up -d
docker compose --env-file .env -f compose.yaml --profile setup run --rm model-pull
```

Open <http://localhost:8000> and create the administrator account.

To use Ollama already running on the host, download
`deploy/compose.release.host-ollama.yaml` instead and start that file.

Full deployment options: [Docker and deployment](docs/user/install/docker.md).

## Run from source

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

mkdir -p var/data var/workspaces var/storage
export VIRA_DATA_DIR="$PWD/var/data"
export VIRA_WORKSPACE_ROOT="$PWD/var/workspaces"
export VIRA_STORAGE_ROOT="$PWD/var/storage"
export VIRA_OLLAMA_URL="http://127.0.0.1:11434"

python -m vira_server api
```

For the worker:

```bash
python -m vira_server worker
```

Run the diagnostics command with the same environment variables:

```bash
python -m vira_server doctor
```

## What it does

- Authenticated web console with chat, runs, agents, tools, knowledge, devices,
  permissions, integrations and operations views.
- Agent runtime with tool calling, approvals, run history, cancellation,
  resumption and schedules.
- Built-in tools for web access, a persistent `dev.*` workspace container
  (`dev.exec`, `dev.read`, `dev.write`, `dev.list`, `dev.snapshot`,
  `dev.restore`, `dev.reset`), knowledge search and read-only database queries.
- Consent-gated device events from VIRA Client, with pairing and per-device
  credentials.
- Scoped knowledge, memory and document retrieval.
- MCP and plugin registration.
- SQLite by default, PostgreSQL supported for larger deployments.
- Durable jobs, backups, outbox delivery and a separate worker.
- Non-root container, dropped capabilities and read-only root filesystem, with
  Docker-sandboxed workspace execution through a documented socket mount.

## Default model

The default configuration uses `qwen3.5:9b` through Ollama:

```bash
ollama pull qwen3.5:9b
```

Smaller models can work, but tool calling is less reliable below roughly 8 GB
of RAM. Model settings live under `server.llm_providers` in `config.yaml`.
Provider `options` such as `num_ctx`, `top_p` and `seed` are forwarded to
Ollama unchanged and are final; agents cannot override them. See
[docs/user/models.md](docs/user/models.md) for the full example.
`VIRA_OLLAMA_URL` and `VIRA_OLLAMA_MODEL` override the local provider.

## Web console

The console is served by VIRA Server:

- `/app/overview` — health, activity and runtime summary
- `/app/chat` — conversations, streaming answers and run traces
- `/app/tools` — tool catalog and recent calls
- `/app/devices` — device fleet and pairing
- `/app/settings` — theme, models and provider configuration

The source is in `vira_server/web/frontend`. The built assets are committed under
`vira_server/web/static/app`.

## VIRA Client

VIRA Client is the Flutter application for a self-hosted VIRA server. The
current scaffold provides login, bootstrap, navigation and the generated `/app/v1`
client. Feature screens are being built against the frozen contract.

```bash
cd vira_client
flutter pub get
flutter run -d chrome        # or android, ios, linux, windows, macos
```

See [VIRA Client](docs/user/client.md) and
[`vira_client/README.md`](vira_client/README.md).

## Repository layout

```text
vira_server/             server package
vira_server/web/         web console source and built assets
vira_server/tests/       server test suite
vira_client/             VIRA Client Flutter application
deploy/                  Dockerfile, Compose files and container scripts
docs/                    user, developer and reference documentation
scripts/                 installers and development tooling
examples/mcp/            MCP server examples
config.yaml              server configuration
```

## Development

```bash
pip install -r requirements-dev.txt
python3 -m pytest vira_server/tests -q
```

Client checks:

```bash
cd vira_client
flutter analyze
flutter test
```

Web console build:

```bash
cd vira_server/web/frontend
npm ci
npm run build
```

Documentation:

```bash
./scripts/docs.sh serve
./scripts/docs.sh build
```

See [CONTRIBUTING](.github/CONTRIBUTING.md) before opening a pull request.

## Security

Set a strong `VIRA_SESSION_SECRET` before exposing the server. Keep
`auth_cookie_secure: false` only for local HTTP; use TLS behind a trusted reverse
proxy in any other environment. The default Compose file binds port 8000 to all
interfaces; set `VIRA_BIND_ADDRESS=127.0.0.1` for local-only access.

Read the [security overview](docs/user/security.md) and the
[threat model](docs/dev/security/threat-model.md). Report vulnerabilities through
[SECURITY](.github/SECURITY.md), not a public issue.

## Documentation

- [Getting started](docs/user/getting-started.md)
- [Docker and deployment](docs/user/install/docker.md)
- [Five-minute proof](docs/user/demo.md)
- [Platform support](docs/user/platforms.md)
- [Models](docs/user/models.md)
- [API reference](docs/reference/api.md)
- [Developer manual](docs/dev/index.md)
- [Server design](docs/dev/designs/server/README.md)
- [Server roadmap](docs/dev/roadmap/vira_server.md)
- [Product roadmap](docs/project/ROADMAP.md)
- [Changelog](docs/project/CHANGELOG.md)

The documentation site is built from `docs/` with MkDocs.

## License

MIT. See [LICENSE](LICENSE).
