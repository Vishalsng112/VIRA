# VIRA Developer Manual

This manual is for people who **build, extend or operate VIRA from source**.

## Start here

- [Contributing](contributing.md) — workflow, coding standards and docs rules
- [Server design](designs/server/README.md) — requirements, components and API design
- [Server roadmap](roadmap/vira_server.md) — active work queue

## Extend VIRA

- [Plugin SDK](plugin-sdk.md) — manifest, lifecycle, permissions and extension points
- [VIRA Server roadmap](roadmap/vira_server.md) — active work queue for `vira_server`
- [External validation kit](external-validation.md) — tester script, scorecard and feedback template
- [Client roadmap](roadmap/client.md) — VIRA Client delivery plan

## Design documents

- [Client system design](designs/client-system-design.md)
- [Multi-device design](designs/multi-device-design.md)
- [Multi-device implementation notes](designs/multi-device-implementation.md)
- [Server redesign](designs/server/README.md)
- [Agent system](designs/agent-system.md)
- [Wayland sensor design](designs/wayland-sensor.md)

## Reference

- [HTTP API reference](../reference/api.md)
- [Event reference](../reference/events.md)
- [Configuration reference](../reference/configuration.md)

## Repository map

| Path | Purpose |
|---|---|
| `vira_server/` | Python server package |
| `vira_server/core/` | Shared errors, event schemas and component contracts |
| `vira_server/platform/` | Lifecycle, settings, database, events and scheduler |
| `vira_server/api/` | FastAPI application, composition root and route modules |
| `vira_server/agent/` | Agent runtime, profiles, runs, events and schedules |
| `vira_server/tools/` | Tool contracts and built-in packs |
| `vira_server/knowledge/` | Knowledge, memory and document retrieval |
| `vira_server/execution/` | Sandboxes, workspaces and object storage |
| `vira_server/identity/` | Auth, organizations and family households |
| `vira_server/devices/` | Devices, consent, events, access, push and insights |
| `vira_server/integrations/` | LLM providers, plugins and notifications |
| `vira_server/operations/` | Jobs, outbox, backups, scaling and the worker |
| `vira_server/cli/` | Doctor, setup check, config migration and policy explanation |
| `vira_server/sdk/` | Stable component and plugin SDK |
| `vira_server/web/` | Web console source and built assets |
| `vira_client/` | Flutter VIRA Client application |
| `scripts/` | Installers and developer tooling |
| `docs/` | This documentation site |

## Local development loop

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m vira_server api
```

The server starts on <http://localhost:8000>. Interactive API docs are disabled
by default; enable them for local development with
`VIRA_API_DOCS_ENABLED=true`, then open `/docs` or `/redoc`.

To preview this documentation site locally:

```bash
./scripts/docs.sh serve
```

The script creates a project-local `.venv` with the docs toolchain, so it does
not depend on a system-wide `mkdocs`. Open <http://127.0.0.1:8001>. Use
`./scripts/docs.sh build` for a strict build and `./scripts/docs.sh pdf` for both
PDF manuals.
