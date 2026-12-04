# AGENTS.md

Instructions for coding agents working in the VIRA repository.

## Start here

Read these in order before changing code:

1. [`docs/dev/roadmap/vira_server.md`](docs/dev/roadmap/vira_server.md) — the
   active work queue for the new `vira_server` implementation.
2. [`docs/dev/designs/server/README.md`](docs/dev/designs/server/README.md) —
   the target server design.
3. [`docs/dev/designs/component-integration.md`](docs/dev/designs/component-integration.md)
   — the legacy component/SDK/API architecture.
4. [`docs/dev/roadmap/execution.md`](docs/dev/roadmap/execution.md) — completed
   migration history; do not treat it as the current work queue.
5. [`ROADMAP.md`](ROADMAP.md) — product phases and public positioning.
6. [`CONTRIBUTING.md`](CONTRIBUTING.md) — developer workflow and repository map.
7. The subsystem roadmap for the area you touch:
   [server](docs/dev/roadmap/server.md), [client](docs/dev/roadmap/client.md),
   [agents](docs/dev/roadmap/agents.md).
8. [`code_rebase.md`](code_rebase.md) for any repository-wide package move,
   rename or import-cycle cleanup.
9. [`docs/dev/migration/vira-server-cutover.md`](docs/dev/migration/vira-server-cutover.md)
   for the legacy data importer, dry-run report, dual-run procedure and
   rollback path.

If the task concerns `vira_server`, the VIRA Server roadmap wins over the legacy
execution roadmap. If no `vira_server` step applies, the remaining roadmap order
applies.

## Repository restructure

Any repository-wide restructure must follow [`code_rebase.md`](code_rebase.md).
Read it before moving or renaming packages. It defines the target layout, stage
order, naming rules, move tooling, compatibility rules, cycle-breaking and the
acceptance gates. Do not start a broad rename or folder move outside that
process.

## What VIRA is

VIRA is a self-hosted, local-first context and tool server for AI agents. It
gives agents permissioned access to devices, memory, data and MCP tools. The
server is Python/FastAPI; `client/` is the Flutter device companion (VIRA Link).

```text
device/sensor -> validated event -> stored fact -> agent context -> tool call -> answer
```

The server is the policy authority. Consent, user/device scoping, approvals,
retention and audit are enforced server-side.

## Task protocol

1. Pick the lowest-numbered unblocked task in P0, then P1, then P2 of the
   execution roadmap.
2. Work one task per branch/PR. Do not bundle opportunistic cleanup.
3. Read the task's named files and evidence links first.
4. Add or update the focused test before or with the implementation.
5. Run the task's acceptance command, then the full server suite.
6. Update the task checkbox and the baseline snapshot only after acceptance
   passes. Never mark an untested task complete.
7. If a task needs credentials, accounts, people or hardware, mark it `[owner]`
   and move on.

Do not start P2 while P0 or P1 has an unblocked task. Do not reopen the
"Deferred research and explicit non-goals" list in `ROADMAP.md` unless the owner
asks.

## Git and release safety

- **Do not commit, push, create tags or publish releases unless the user
  explicitly asks for that action in the current request.**
- "Implement this", "do the recommended work" or "finish the task" is not
  permission to commit, push, tag or release.
- Preparing files, running tests, and writing release notes are fine; stop
  before the git/release action and report what is ready.
- If the user explicitly asks for a release, follow the release workflow and
  report the published URL and artifact list.

## Invariants

- **Qualified tool names only:** `namespace.verb`, for example
  `shell.run`, `knowledge.search`, `database.query`.
- **One tooling layer:** the tool framework and packs live under `vira/tools/`.
- **Pydantic-first tools:** every tool declares `input_model` and
  `output_model`; JSON is the wire format.
- **No personal or secret values in tracked files:** use `example.com`, empty
  hostnames and empty keys in `config.yaml`, `.env.example` and docs.
- **Docs must match code:** do not document unbuilt capabilities as shipped.
  Mark future work as roadmap.
- **Respect user work:** never delete or overwrite unrelated local changes,
  untracked notes, `data/`, `.venv/`, `dist/` or generated client artifacts.

## Canonical commands

Run from the repository root unless noted.

| Purpose | Command |
|---|---|
| Install dev/test tools | `pip install -r requirements-dev.txt` |
| Full server suite | `python3 -m pytest vira/tests -q` (parallel via pytest-xdist) |
| One test module | `python3 -m pytest vira/tests/<area>/test_<name>.py -q` |
| Tool-use benchmark (offline) | `python3 scripts/benchmark.py --offline` |
| Agent platform evaluation | `python3 scripts/evaluate.py` |
| Doctor | `python3 -m vira doctor --no-docker` |
| Docs strict build | `./scripts/docs.sh build` |
| Docs preview | `./scripts/docs.sh serve` |
| Client analyze/test | `cd client && flutter analyze && flutter test` |
| Web console build | `cd vira/web/frontend && npm ci && npm run build` |
| Compose validation | `docker compose config >/dev/null` |

Baseline on `main` (2026-12-03, all permission levels): `718 passed`. Re-measure
before relying on this number.

## Repository map

| Path | Contents |
|---|---|
| `vira/api/` | FastAPI app, dependencies, models and route plane |
| `vira/api/kernel_host.py` | process composition root and kernel boot |
| `vira/api/routes/` | HTTP route modules grouped by domain |
| `vira/cli/` | doctor, setup check and config migration commands |
| `vira/tools/core/` | Pydantic-first tool contract, catalog, policy, registry and executor |
| `vira/tools/packs/` | `web`, `workspace`, `shell`, `sandbox`, `knowledge`, `database`, `vira_core` tool packs |
| `vira/tools/mcp/` | MCP client, adapter and server helpers |
| `vira/tools/mcp/servers/` | stdio entrypoints for the domain MCP servers |
| `vira/agent/base_agent.py` | canonical agent base class and task contract |
| `vira/agent/` | agent loop, prompts, proactive scheduler and daily-use agents |
| `vira/agent/builtin/` | shipped chat and curator agents |
| `vira/agent/profiles/` | markdown profile loader, catalog and built-in definitions |
| `vira/agent/runtime/` | durable runs, timeline and resume |
| `vira/agent/orchestration/` | workflows, mailboxes and message bus |
| `vira/agent/plane/` | agent directory, router, scheduler and per-agent components |
| `vira/agent/tooling/` | tool-call parsing, output shaping and per-agent toolboxes |
| `vira/core/` | errors, event schemas, component contracts and primitives |
| `vira/platform/kernel/` | supervisor, controller, policy, state and agent plane |
| `vira/platform/ports/` | stable platform contract re-exports |
| `vira/platform/events/` | versioned event contracts, bus and dispatch |
| `vira/platform/config/` | configuration manager and schema |
| `vira/platform/observability/` | logging and metrics |
| `vira/platform/ratelimit.py` | HTTP rate limiting |
| `vira/knowledge/` | scoped knowledge store, ranking and consolidation |
| `vira/knowledge/memory/` | scoped memory, embeddings and context recall |
| `vira/knowledge/rag/` | uploaded-document ingestion, chunking and search |
| `vira/execution/sandbox/` | Bubblewrap sandbox lifecycle and policies |
| `vira/execution/workspace/` | durable user workspaces and resolution |
| `vira/execution/storage/` | pluggable local/S3 object storage |
| `vira/identity/auth/` | users, sessions, principals, PostgreSQL adapter, schema and migrations |
| `vira/api/account_export.py` | per-user export and deletion |
| `vira/identity/organizations/` | organizations and membership |
| `vira/identity/family/` | family households |
| `vira/devices/core/` | device registration, credentials, consent and event ingestion |
| `vira/devices/sensors/` | system, hardware, process, network and activity sensors |
| `vira/devices/push/` | Firebase Cloud Messaging delivery |
| `vira/devices/clients/` | reference endpoint client |
| `vira/devices/access/` | LAN, Tailscale and Cloudflare access providers |
| `vira/devices/insights/` | device insight generation |
| `vira/security/` | approvals, grants, redaction and secrets |
| `vira/security/secrets.py` | encryption at rest and secret helpers |
| `vira/integrations/llm/` | Ollama, OpenAI and Anthropic adapters |
| `vira/integrations/plugins/` | plugin host, loader and SDK runtime |
| `vira/integrations/generated/` | approval-gated generated tools/agents |
| `vira/integrations/notifications.py` | notification delivery |
| `vira/integrations/updates/` | update checks and release metadata |
| `vira/operations/jobs/` | durable job queue and job component |
| `vira/operations/maintenance/` | backups, alerts, drills and embedding export |
| `vira/operations/scaling/` | broker implementations for scale-out workers |
| `vira/operations/worker.py` | background worker for durable jobs |
| `vira/operations/consumers.py` | durable event consumer helpers |
| `vira/operations/outbox.py` | durable outbox publication |
| `vira/operations/observability.py` | cross-store operational overview |
| `vira/evaluation/` | deterministic platform evaluation |
| `vira/tests/` | pytest suite mirrored by target area with shared `support.py` |
| `vira/web/static/` | dashboard, chat and auth UI |
| `client/` | VIRA Link (Flutter) |
| `examples/plugins/`, `examples/mcp/` | copyable extension examples |
| `docs/` | user manual, developer manual, reference and roadmaps |
| `scripts/` | installers, demo, doctor, benchmarks, evaluation, release tools |

## Where to change what

- **New tool:** add it to the relevant pack in `vira/tools/packs/<domain>/`
  with Pydantic models and metadata; register it; add a contract test and a
  catalog entry. Read `docs/dev/architecture/tooling.md`.
- **New agent:** prefer a definition in `vira/agent/profiles/definitions/` or a class in
  `vira/agent/builtin/`; register it in `config.yaml`; add focused tests.
- **New API route:** add a module under `vira/api/routes/` and mount it in
  `vira/api/route_plane.py`; update `docs/reference/api.md` and the OpenAPI
  contract test.
- **Policy or approval change:** update `vira/security/approvals.py`, the
  relevant tests and `docs/user/security.md` together.
- **Client collector:** follow `docs/dev/roadmap/client.md` §10; update the
  capability matrix and `client/README.md`.
- **Docs-only change:** keep claims tied to code or tests; run the strict docs
  build.

## Definition of done

A task is done only when:

- [ ] the focused acceptance command passes;
- [ ] `python3 -m pytest vira/tests -q` passes (or the only failure is a known,
      separately tracked blocker);
- [ ] docs/configuration references are updated when behaviour changes;
- [ ] the execution roadmap checkbox and evidence link are updated;
- [ ] no secret, personal hostname or generated artifact is added to git.

## Owner-only actions

Do not fake or claim completion of work that needs the owner: publishing GitHub
metadata, recruiting external testers/contributors, Apple signing credentials,
store accounts, or hardware-specific validation. Mark those `[owner]` in the
roadmap.
