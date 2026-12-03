# AGENTS.md

Instructions for coding agents working in the VIRA repository.

## Start here

Read these in order before changing code:

1. [`docs/dev/designs/component-integration.md`](docs/dev/designs/component-integration.md)
   — the current component/SDK/API architecture and remaining maturity work.
2. [`docs/dev/roadmap/execution.md`](docs/dev/roadmap/execution.md) — completed
   migration history; do not treat it as the current work queue.
3. [`ROADMAP.md`](ROADMAP.md) — product phases and public positioning.
4. [`CONTRIBUTING.md`](CONTRIBUTING.md) — developer workflow and repository map.
5. The subsystem roadmap for the area you touch:
   [server](docs/dev/roadmap/server.md), [client](docs/dev/roadmap/client.md),
   [agents](docs/dev/roadmap/agents.md).

If the task-level roadmap and any other document disagree about what to do next,
the execution roadmap wins.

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
  `workspace.sandbox`, `database.query`, `vira.insights`.
- **No legacy tooling:** `vira.tools` was removed. Use `vira/tooling/`.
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
| One test module | `python3 -m pytest vira/tests/test_<name>.py -q` |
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
| `vira/api/` | FastAPI app and route modules |
| `vira/tooling/` | Pydantic-first tool contract, catalog, policy, registry, domain packs |
| `vira/tooling/servers/` | `web`, `runtime`, `workspace`, `database`, `vira_core` tool packs |
| `vira/mcp/servers/` | stdio entrypoints for the domain MCP servers |
| `vira/agent/` | agent loop, definitions, proactive scheduler, daily-use agents |
| `vira/agent_runtime/` | durable runs, timeline and resume |
| `vira/kernel/` | event bus, dispatcher, state, scheduler, security |
| `vira/memory/`, `vira/rag/`, `vira/knowledge/`, `vira/insights/` | memory, retrieval and device insight |
| `vira/security/` | approvals and redaction |
| `vira/generated/` | approval-gated generated tools/agents |
| `vira/evaluation/` | deterministic platform evaluation |
| `vira/web/static/` | dashboard, chat and auth UI |
| `client/` | VIRA Link (Flutter) |
| `examples/plugins/`, `examples/mcp/` | copyable extension examples |
| `docs/` | user manual, developer manual, reference and roadmaps |
| `scripts/` | installers, demo, doctor, benchmarks, evaluation, release tools |

## Where to change what

- **New tool:** add it to the relevant pack in `vira/tooling/servers/<domain>/`
  with Pydantic models and metadata; register it; add a contract test and a
  catalog entry. Read `docs/dev/architecture/tooling.md`.
- **New agent:** prefer a definition in `vira/agent/definitions/` or a class in
  `vira/agent/Agents/`; register it in `config.yaml`; add focused tests.
- **New API route:** add a `vira/api/routes_*.py` module and mount it in
  `vira/api/app.py`; update `docs/reference/api.md` and the OpenAPI contract test.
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
