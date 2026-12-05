# Contributing to VIRA

Thanks for helping. Bug reports, tests, documentation and focused pull requests
are all useful.

VIRA is a Python/FastAPI server (`vira_server/`) with a Flutter client app
(`vira_client/`). You can work on one area without understanding the whole
codebase.

## Set up

Requirements: Python 3.11+, Git, and Node.js for the web console. Flutter is only
needed for client changes.

```bash
git clone https://github.com/Vishalsng112/VIRA.git
cd VIRA
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Run the server with local data directories:

```bash
mkdir -p var/data var/workspaces var/storage
export VIRA_DATA_DIR="$PWD/var/data"
export VIRA_WORKSPACE_ROOT="$PWD/var/workspaces"
export VIRA_STORAGE_ROOT="$PWD/var/storage"

python -m vira_server api
```

Ollama is optional for most tests. For live model testing, start Ollama and set
`VIRA_OLLAMA_URL=http://127.0.0.1:11434`.

## Tests

```bash
# all server tests
python3 -m pytest vira_server/tests -q

# one area
python3 -m pytest vira_server/tests/test_agents.py -q

# client
cd vira_client
flutter analyze
flutter test

# web console
cd vira_server/web/frontend
npm ci
npm run build
```

Tests run in parallel with `pytest-xdist`. Use `-n0` when debugging test order.

## Project layout

| Path | Contents |
|---|---|
| `vira_server/api/` | FastAPI app, dependencies and route modules |
| `vira_server/agent/` | agent runtime, runs, profiles and schedules |
| `vira_server/tools/` | tool contract, registry, executor and packs |
| `vira_server/knowledge/` | knowledge, memory and RAG |
| `vira_server/execution/` | workspaces, sandbox and storage |
| `vira_server/identity/` | users, sessions, organizations and households |
| `vira_server/devices/` | device registration, consent and event ingestion |
| `vira_server/security/` | policy, approvals, grants and secrets |
| `vira_server/integrations/` | model providers, plugins and notifications |
| `vira_server/operations/` | jobs, outbox, backups and the worker |
| `vira_server/web/` | console source and built assets |
| `vira_server/tests/` | server tests |
| `vira_client/` | VIRA Client Flutter app |
| `deploy/` | Dockerfile, Compose files and container scripts |
| `docs/` | user, developer and reference documentation |

## Versioning

`VERSION` at the repository root is the source of truth. The server version,
client `pubspec.yaml`, web console `package.json` and changelog section must
match it. Do not create separate server and client version numbers.

## Code rules

- Server code must not import the removed legacy `vira` package.
- Application code has no inline or block comments. Public docstrings are fine.
- Public contracts live in `contracts.py`.
- Tools are Pydantic-first and use qualified names such as `web.search` and
  `dev.read`. The `dev.*` pack is the single workspace, command and sandbox
  surface; `workspace.*`, `shell.*` and `sandbox.*` tool names are retired.
- Add or update a focused test with behaviour changes.
- Keep secrets, personal hostnames, real device data and session transcripts out
  of commits.

## Common changes

- **Tool:** add it to `vira_server/tools/packs/`, register it, add a contract test
  and update the catalog.
- **Agent profile:** add a Markdown definition under
  `vira_server/agent/profiles/definitions/`.
- **API route:** add a module under `vira_server/api/routes/`, mount it in the
  route plane and update `docs/reference/api.md`.
- **Policy or approval:** update `vira_server/security/` and its tests together.
- **Client:** follow the existing service and screen patterns under
  `vira_client/lib/`.
- **Web console:** change `vira_server/web/frontend/src/` and rebuild the assets.
- **Docs:** keep claims tied to code or tests; run `./scripts/docs.sh build`.

## Pull requests

Keep the change focused. A good pull request:

- explains the problem and the fix;
- includes tests or a clear reason tests are not possible;
- passes the relevant suite;
- updates docs when behaviour or configuration changes;
- avoids unrelated refactors and formatting noise;
- contains no generated build output unless the repository tracks it.

Use the existing issue and pull-request templates. For security issues, follow
[SECURITY](SECURITY.md) instead of opening a public issue.

## Community

Be direct about code and respectful to people. The
[Code of Conduct](CODE_OF_CONDUCT.md) applies in every project space.
