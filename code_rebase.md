# VIRA code rebase — package layout and migration process

Status: active
Last updated: 2026-12-04
Baseline commit: `311ae7b`
Owner: repository maintainer
Scope: repository-wide package layout, naming and import-cycle cleanup

This file is the execution plan for restructuring the `vira` Python package.
It is not a feature backlog. Agents must follow it for any repository-wide move,
rename or import-cycle cleanup.

## Why this exists

The current tree has accumulated too many top-level concepts and overlapping
names:

- 35 top-level packages and 13 top-level modules.
- 100 test modules in one flat `vira/tests/` directory.
- 28 packages currently sit in one import cycle:
  `account`, `agent`, `agent_orchestration`, `agent_runtime`, `api`, `auth`,
  `devices`, `family`, `generated`, `insights`, `jobs`, `kernel`, `knowledge`,
  `llm`, `mcp`, `memory`, `ops`, `organizations`, `platform`, `plugins`, `rag`,
  `sandbox`, `sdk`, `security`, `storage`, `tooling`, `updates`, `workspace`.

Renaming folders alone will not fix the coupling. The process therefore has two
tracks:

1. **Structure and naming:** reduce top-level areas and remove duplicate names.
2. **Cycle-breaking:** introduce ports and enforce import layers.

Do not start a broad rename before the guardrails and movement tooling exist.

## Mandatory agent rules

1. Read this file before any repository-wide move.
2. Work on the next unchecked stage or cluster, not an arbitrary folder.
3. One cluster per branch/worktree and one reviewable commit or PR.
4. Never mix file moves with behaviour changes. Fix behaviour separately.
5. Use `git mv`, never copy-and-delete.
6. Move with the refactor tool; do not run a blind `sed` over the repository.
7. Update imports, tests, config, docs, framework map and database module paths.
8. Run every acceptance command before marking a stage complete.
9. Update the progress table and the stage checkbox in the same change.
10. If acceptance fails, stop and report the failing command and file. Do not
    continue moving more code on top of a broken tree.
11. Do not move `client/`, `scripts/`, `docs/`, `examples/`, `data/`, generated
    frontend assets under `vira/web/static/`, or `vira/web/frontend/`.
12. Keep `vira/sdk/` import paths stable for one release. Add a compatibility
    shim only for documented public imports, with a removal date.
13. Persisted agent `module` values in the database and `config.yaml` must be
    migrated when an agent module moves.
14. Do not commit, push or tag unless the user explicitly asks in the current
    request. Prepare one commit per stage; the user decides when to publish.

## Current baseline

Final baseline (Stage 14 + cleanup):

| Metric | Value |
|---|---:|
| Top-level packages | 15 |
| Top-level modules | 2 |
| Test modules | 101 |
| Python files | 488 |
| Packages in one SCC | 0 |
| Full suite at final cleanup | 817 passed |

Re-measure before starting. If the baseline has drifted, update this section.

## Target layout

Aim for roughly 15 top-level areas:

```text
vira/
  core/           # errors, types, event schemas, primitive contracts
  platform/       # kernel, supervisor, scheduler, state, metrics, outbox, config, events
  security/       # policy, approvals, grants, redaction, secrets, command policy
  identity/       # auth, account, organizations, family
  devices/        # devices, sensors, push, clients, access, insights
  agent/          # loop, prompts, profiles, builtin agents, orchestration, runtime
  tools/          # contract, registry, executor, catalog, policy, packs, MCP, backends
  knowledge/      # knowledge, RAG, memory
  execution/      # sandbox, workspace, storage
  integrations/   # LLM, plugins, generated, notifications, updates
  operations/     # jobs, ops, scaling, worker
  api/            # app, routes, models, deps, streams
  cli/            # doctor, setup_check, migrate_config, __main__
  sdk/            # public plugin/extension API (stable)
  evaluation/     # deterministic evaluation suites
  web/            # frontend + static assets
  tests/          # mirrored by target area
```

### Target dependency layers

The final tree must satisfy these import directions. `core` has no `vira.*`
imports.

```text
core
  <- platform
  <- security
  <- identity
  <- devices
  <- knowledge
  <- execution
  <- agent
  <- tools
  <- integrations
  <- operations
  <- api
  <- cli
  <- sdk (public contracts only)
```

Rules:

Final acyclic order (each layer may import the layers before it):

```text
core
  <- db
  <- sdk
  <- identity
  <- security
  <- platform
  <- knowledge
  <- execution
  <- devices
  <- tools
  <- integrations
  <- agent
  <- operations
  <- evaluation
  <- api / cli
```

Rules:

- `core` imports only the standard library and Pydantic.
- `db` and `sdk` are low-level contracts; `sdk` must not import concrete domains.
- `identity` owns auth, organizations and family; account aggregation lives in
  the API composition layer.
- `security` owns policy, approvals, grants and redaction.
- `platform` owns the kernel, events, config, observability and platform ports.
- Domain layers import only lower layers or declared ports.
- `api` and `cli` may import any layer and own process composition.
- `tests` may import anything.
- Function-local imports are explicit lazy boundaries and are excluded from the
  import-time dependency graph used by the guardrail.

Stable contracts are exposed from `vira/core/`, `vira/platform/ports/`,
`vira/identity/ports/` and `vira/sdk/`. Plugin authors use `vira.sdk`; the old
`vira.plugins` and `vira.agent.Agents` shims were removed.

## Naming rules

| Rule | Example |
|---|---|
| One concept, one word | `tools`, not `tooling`; `agent`, not `agent_runtime` |
| Lowercase only | `agent/builtin`, not `agent/Agents` |
| Collections plural, abstractions singular | `devices/`, `tools/`, `agent/`, `security/` |
| No vague `base.py` | `ports.py`, `types.py`, `interfaces.py` |
| Role suffixes | `service.py`, `manager.py`, `store.py`, `router.py`, `models.py`, `policy.py`, `component.py`, `ports.py` |
| Concrete implementations | `backends/` or `impl/` |
| Entrypoints only | `servers/` only under `tools/mcp/`; `cli/` for CLI |
| No catch-alls | no `utils.py`, `helpers.py`, `common.py` |

## Mapping

### Top-level consolidation

| Current | Target |
|---|---|
| `vira/agent`, `vira/agent_runtime`, `vira/agent_orchestration`, `vira/kernel/agents`, `vira/agent/Agents` | `vira/agent/` |
| `vira/tooling`, `vira/mcp`, `vira/tooling/services`, `vira/tooling/servers`, `vira/mcp/servers` | `vira/tools/` |
| `vira/kernel`, `vira/platform` | `vira/platform/` |
| `vira/knowledge`, `vira/rag`, `vira/memory` | `vira/knowledge/` |
| `vira/sandbox`, `vira/workspace`, `vira/storage` | `vira/execution/` |
| `vira/auth`, `vira/account`, `vira/organizations`, `vira/family` | `vira/identity/` |
| `vira/devices`, `vira/sensors`, `vira/push`, `vira/clients`, `vira/access`, `vira/insights` | `vira/devices/` |
| `vira/llm`, `vira/plugins`, `vira/generated`, `vira/notifications.py`, `vira/updates` | `vira/integrations/` |
| `vira/jobs`, `vira/ops`, `vira/scaling`, `vira/worker.py` | `vira/operations/` |
| `vira/doctor.py`, `vira/setup_check.py`, `vira/migrate_config.py`, `vira/__main__.py` | `vira/cli/` |
| `vira/config_schema.py` | `vira/platform/config/schema.py` |
| `vira/errors.py`, `vira/event_schemas.py` | `vira/core/` |
| `vira/observability.py`, `vira/ratelimit.py` | `vira/platform/` |
| `vira/secrets.py` | `vira/security/` |

### Special cases

| Current | Target |
|---|---|
| `vira/agent/Agents/` | `vira/agent/builtin/` |
| `vira/agent/definitions.py` | `vira/agent/profiles/loader.py` |
| `vira/agent/definitions/*.md` | `vira/agent/profiles/definitions/*.md` |
| `vira/agent/profiles.py` | `vira/agent/profiles/catalog.py` |
| `vira/agent_runtime/` | `vira/agent/runtime/` |
| `vira/agent_orchestration/` | `vira/agent/orchestration/` |
| `vira/kernel/agents/` | `vira/agent/plane/` |
| `vira/agent/tool_output.py`, `toolcalls.py`, `toolbox.py` | `vira/agent/tooling/` |
| `vira/tooling/servers/` | `vira/tools/packs/` |
| `vira/tooling/services/webtools.py` | `vira/tools/packs/web/backend.py` |
| `vira/tooling/services/database_query.py` | `vira/tools/packs/database/backend.py` |
| `vira/tooling/{contract,registry,executor,catalog,policy,context,manifest,service}.py` | `vira/tools/core/` |
| `vira/tooling/mcp.py`, `mcp_tool.py` | `vira/tools/mcp/` |
| `vira/mcp/{catalog,connection,policy,store}.py` | `vira/tools/mcp/` |
| `vira/mcp/servers/` | `vira/tools/mcp/servers/` |
| `vira/api/routes_*.py` | `vira/api/routes/` |
| `vira/api/{app,core_helpers,core_models,deps,streams}.py` | `vira/api/` (`models.py`, `deps.py`, `helpers.py`) |

Do not move generated frontend assets or the Flutter client in this process.

## Stages

Update the checkbox and progress table only after acceptance passes.

### Stage 0 — Baseline and guardrails

- [x] Add `scripts/refactor/inventory.py` (inventory, import graph, cycles).
- [x] Add `scripts/refactor/check.py` and `refactor.toml` (layer rules, old-path checks, cycle ledger).
- [x] Add `vira/tests/test_import_layers.py`.
- [x] Record baseline metrics and the current 28-package SCC.
- [x] Reference this file from `AGENTS.md`.
- [x] No file moves in this stage.

Acceptance:

```bash
python3 scripts/refactor/inventory.py
python3 scripts/refactor/check.py --baseline
python3 -m pytest vira/tests/test_import_layers.py -q
```

### Stage 1 — Build the move tool

- [x] Add `scripts/refactor/move.py`.
- [x] Support `--from`, `--to`, `--dry-run`, `--check`.
- [x] Use `git mv`; rewrite Python imports with LibCST.
- [x] Rewrite Markdown, YAML, JSON and test imports.
- [x] Update relative imports, strings and stale references; verify `__all__` string entries through text rewriting.
- [x] Report every changed reference and fail on stale old paths.
- [x] Validate on a disposable fixture, not the real tree.
- [x] Add `libcst>=1.0` to `requirements-dev.txt`.

Acceptance:

```bash
python3 scripts/refactor/move.py --from vira/tooling/services --to vira/tools/packs --dry-run
python3 -m pytest vira/tests/test_import_layers.py -q
```

### Stage 2 — Pilot the tools cluster

- [x] `vira/tooling/` → `vira/tools/core/` and `vira/tools/packs/`.
- [x] `vira/tooling/services/` → pack backends (`web/backend.py`, `database/backend.py`).
- [x] `vira/tooling/servers/` → `vira/tools/packs/`.
- [x] `vira/mcp/` → `vira/tools/mcp/`.
- [x] `vira/mcp/servers/` → `vira/tools/mcp/servers/`.
- [x] Update `vira/tools/mcp/servers/__init__.py` imports.
- [x] Update tool tests, policy CLI, framework map and docs.
- [x] Keep public `vira.sdk` paths stable.
- [x] Update the refactor baseline to 27 packages and forbid old tooling paths.

Acceptance:

```bash
python3 -m pytest vira/tests -q
python3 scripts/refactor/check.py
python3 scripts/benchmark.py --offline
python3 scripts/evaluate.py
python3 scripts/framework_map.py --check
./scripts/docs.sh build
python3 -m vira doctor --no-docker
git diff --check
```

### Stage 3 — Platform, kernel and SDK

- [x] `vira/kernel/` → `vira/platform/kernel/`.
- [x] `vira/platform/*` → `vira/platform/` submodules (`config/`, `events/`, `observability/`).
- [x] `vira/config_schema.py` → `vira/platform/config/schema.py`.
- [x] `vira/errors.py`, `vira/event_schemas.py` → `vira/core/`.
- [x] Keep `vira/sdk/` paths stable; import only ports/contracts.
- [x] Update component manifests, capabilities and framework map.
- [x] Forbid old kernel, config, errors, event-schema and observability paths.

Acceptance: full Stage 2 commands plus `docker compose config >/dev/null`.

### Stage 4 — Agent cluster

- [x] `vira/agent_runtime/` → `vira/agent/runtime/`.
- [x] `vira/agent_orchestration/` → `vira/agent/orchestration/`.
- [x] `vira/platform/kernel/agents/` → `vira/agent/plane/`.
- [x] `vira/agent/Agents/` → `vira/agent/builtin/`.
- [x] `vira/agent/definitions.py` → `vira/agent/profiles/loader.py`.
- [x] `vira/agent/definitions/*.md` → `vira/agent/profiles/definitions/`.
- [x] `vira/agent/profiles.py` → `vira/agent/profiles/catalog.py`.
- [x] `vira/agent/tool_output.py`, `toolcalls.py`, `toolbox.py` → `vira/agent/tooling/`.
- [x] Migrate `config.yaml` agent `module` paths.
- [x] Add database migration 36 for `agent_definitions.module`.
- [x] Add a temporary alias for the old `vira.agent.Agents.*` path with a removal date.
- [x] Forbid old agent-runtime, orchestration, plane and tooling paths.

Acceptance: full suite, persisted-agent boot tests, config doctor, docs.

### Stage 5 — Knowledge cluster

- [x] `vira/knowledge/` remains the home.
- [x] `vira/rag/` → `vira/knowledge/rag/`.
- [x] `vira/memory/` → `vira/knowledge/memory/`.
- [x] Replace cross-imports with knowledge ports.
- [x] Update knowledge/rag/memory tests and docs.
- [x] Forbid old memory/rag package paths.

### Stage 6 — Execution cluster

- [x] `vira/sandbox/` → `vira/execution/sandbox/`.
- [x] `vira/workspace/` → `vira/execution/workspace/`.
- [x] `vira/storage/` → `vira/execution/storage/`.
- [x] Update tool packs, API routes, tests and ops docs.
- [x] Forbid old sandbox, workspace and storage package paths.

### Stage 7 — Identity cluster

- [x] `vira/auth/` → `vira/identity/auth/`.
- [x] `vira/account/` → `vira/identity/account/`.
- [x] `vira/organizations/` → `vira/identity/organizations/`.
- [x] `vira/family/` → `vira/identity/family/`.
- [x] Move principal and identity service imports behind `vira/identity/ports.py`.
- [x] Update migrations and auth tests.
- [x] Forbid old auth, account, organization and family package paths.

### Stage 8 — Devices cluster

- [x] `vira/devices/` → `vira/devices/core/`.
- [x] `vira/sensors/` → `vira/devices/sensors/`.
- [x] `vira/push/` → `vira/devices/push/`.
- [x] `vira/clients/` → `vira/devices/clients/`.
- [x] `vira/access/` → `vira/devices/access/`.
- [x] `vira/insights/` → `vira/devices/insights/`.
- [x] Update device APIs, capabilities and tests.
- [x] Keep the `vira.insights` tool name unchanged while moving the package.
- [x] Forbid old sensor, push, client, access and insight package paths.

### Stage 9 — Integrations cluster

- [x] `vira/llm/` → `vira/integrations/llm/`.
- [x] `vira/plugins/` → `vira/integrations/plugins/`.
- [x] `vira/generated/` → `vira/integrations/generated/`.
- [x] `vira/notifications.py` → `vira/integrations/notifications.py`.
- [x] `vira/updates/` → `vira/integrations/updates/`.
- [x] Keep plugin SDK and example imports stable via `vira/plugins/` shim (removal 2027-06-01).
- [x] Forbid old LLM, generated, update and notification package paths.

### Stage 10 — Operations cluster

- [x] `vira/jobs/` → `vira/operations/jobs/`.
- [x] `vira/ops/` → `vira/operations/ops/`.
- [x] `vira/scaling/` → `vira/operations/scaling/`.
- [x] `vira/worker.py` → `vira/operations/worker.py`.
- [x] Update CLI, compose, backup and metrics references.
- [x] Forbid old jobs, ops, scaling and worker paths.

### Stage 11 — API and CLI

- [x] `vira/api/routes_*.py` → `vira/api/routes/`.
- [x] `vira/api/core_models.py` → `vira/api/models.py`.
- [x] `vira/api/core_helpers.py` → `vira/api/helpers.py`.
- [x] `vira/doctor.py`, `setup_check.py`, `migrate_config.py` → `vira/cli/`.
- [x] Keep root `vira/__main__.py` as a thin entrypoint.
- [x] Update OpenAPI contract and docs.
- [x] Fix relative imports, repository-root detection and static asset paths after the move.
- [x] Forbid old route, API model/helper and CLI module paths.

### Stage 12 — Tests and docs

- [x] Mirror `vira/tests/` under `agent/`, `tools/`, `knowledge/`, `execution/`, `identity/`, `devices/`, `integrations/`, `operations/`, `api/`, `platform/`, `cli/`, plus `security/`, `evaluation/`, `web/` and `docs/`.
- [x] Keep one `support.py` and shared fixtures.
- [x] Update `docs/`, `mkdocs.yml`, framework map and benchmark references.
- [x] Update the inventory and canonical commands for nested test modules.
- [x] Remove empty directories and stale `__pycache__`.

### Stage 13 — Cycle-breaking and final enforcement

- [x] Add/extend `vira/platform/ports/` and move shared component contracts into `vira/core/`.
- [x] Move plugin contracts into `vira/sdk/` and identity/account aggregation into the API layer.
- [x] Move the composition root out of `platform` into `vira/api/kernel_host.py`.
- [x] Reduce the cycle ledger to zero packages.
- [x] Enforce layer rules with no exceptions.
- [x] Remove temporary `vira.agent.Agents` and `vira.plugins` compatibility shims.
- [x] Final import graph has no package-level SCC.
- [x] Rename vague `base.py`, `helpers.py` and `common.py` modules in moved areas.
- [x] Make `refactor.toml` strict and update the layer contract to the final acyclic order.

### Stage 14 — Final acceptance

- [x] No old package names remain in imports or docs.
- [x] No vague `base.py`/`common.py`/`utils.py` names remain in moved areas.
- [x] Full suite green.
- [x] Fresh-venv suite green.
- [x] Benchmark, evaluation, docs, framework map, doctor and compose checks green.
- [x] Public SDK and plugin examples still work.
- [x] Progress table shows every stage complete.

### Final cleanup

- [x] `vira/ratelimit.py` → `vira/platform/ratelimit.py`.
- [x] `vira/secrets.py` → `vira/security/secrets.py`.
- [x] `vira/db/postgres.py` → `vira/identity/auth/postgres.py`.
- [x] `vira/db/postgres_schema.sql` → `vira/identity/auth/postgres_schema.sql`.
- [x] Remove the empty `vira/db/` and `vira/data/` directories.
- [x] Forbid the old paths and re-run full acceptance.

## Tooling specification

### `scripts/refactor/inventory.py`

Outputs:

- top-level package/module inventory;
- Python file count and test count;
- import graph between top-level packages;
- strongly connected components;
- stale old-path references;
- vague file names (`base.py`, `common.py`, `utils.py`).

### `scripts/refactor/check.py` and `refactor.toml`

`refactor.toml` declares layers and temporary cycle exceptions:

```toml
[layers]
core = []
platform = ["core"]
security = ["core", "platform"]
identity = ["core", "platform", "security"]
devices = ["core", "platform", "security", "identity"]
knowledge = ["core", "platform", "security"]
execution = ["core", "platform", "security"]
agent = ["core", "platform", "security", "tools", "knowledge", "integrations"]
tools = ["core", "platform", "security"]
integrations = ["core", "platform", "security"]
operations = ["core", "platform", "security", "integrations"]
api = ["*"]
cli = ["*"]
sdk = ["core", "platform"]

[cycles]
# Temporary entries must include an expiry and an owner.
```

`check.py` fails on forbidden imports, stale paths and cycles except expiring
entries.

### `scripts/refactor/move.py`

Requirements:

- dry-run by default;
- `git mv` for files and directories;
- LibCST/Rope Python import rewriting;
- Markdown/YAML/JSON reference rewriting;
- `__all__` and relative import updates;
- a report of every changed file;
- `--check` mode that fails if the old path is still referenced;
- no logic edits.

## Per-stage checklist

```text
[ ] inventory/check baseline updated
[ ] git mv performed with the refactor tool
[ ] imports and __all__ rewritten
[ ] config, migrations, docs, tests updated
[ ] old paths removed from the tree
[ ] python3 -m pytest vira/tests -q
[ ] python3 -m pytest vira/tests/test_import_layers.py -q
[ ] python3 scripts/benchmark.py --offline
[ ] python3 scripts/evaluate.py
[ ] python3 scripts/framework_map.py --check
[ ] ./scripts/docs.sh build
[ ] python3 -m vira doctor --no-docker
[ ] docker compose config >/dev/null
[ ] git diff --check
[ ] progress table and checkbox updated
```

## Risk register

| Risk | Mitigation |
|---|---|
| Persisted agent modules still point to old paths | DB migration plus temporary import alias |
| Public plugin imports break | Keep `vira/sdk/` stable; deprecation window and alias |
| Move and behaviour change in one commit | Separate move and fix commits |
| Stale imports in docs/tests/config | `move.py --check` and layer check |
| Half-moved tree | One cluster per branch; stop on failing acceptance |
| Framework map/docs drift | Regenerate every stage |
| Hidden external imports | Search docs, examples, plugins, scripts and config |
| `agent/definitions.py` and `agent/definitions/` ambiguity | Collapse into `agent/profiles/` in Stage 4 |
| Cycle returns | Layer test is mandatory in CI |

## Progress

| Stage | Status | Branch/PR | Notes |
|---|---|---|---|
| 0 Baseline and guardrails | Complete | | Inventory/check/test added; 814 passed |
| 1 Move tool | Complete | | LibCST move/rewrite + fixture tests |
| 2 Tools pilot | Complete | | `vira/tools/{core,packs,mcp}`; 27-package baseline |
| 3 Platform/kernel/SDK | Complete | | `vira/platform/{kernel,events,config,observability}`, `vira/core/`; 26-package baseline |
| 4 Agent cluster | Complete | | `vira/agent/{builtin,profiles,runtime,orchestration,plane,tooling}`; 24-package baseline |
| 5 Knowledge | Complete | | `vira/knowledge/{memory,rag}`; 22-package baseline |
| 6 Execution | Complete | | `vira/execution/{sandbox,workspace,storage}`; 20-package baseline |
| 7 Identity | Complete | | `vira/identity/{auth,account,organizations,family}` + ports; 17-package baseline |
| 8 Devices | Complete | | `vira/devices/{core,sensors,push,clients,access,insights}`; 16-package baseline |
| 9 Integrations | Complete | | `vira/integrations/{llm,plugins,generated,updates}`; plugin shim; 13-package baseline |
| 10 Operations | Complete | | `vira/operations/{jobs,ops,scaling,worker.py}`; 12-package baseline |
| 11 API/CLI | Complete | | `vira/api/routes/`, `vira/cli/`; 13-package baseline |
| 12 Tests/docs | Complete | | tests mirrored by area; shared support.py; 819 passed |
| 13 Cycle-breaking | Complete | | strict layers; zero package SCC; shims removed |
| 14 Final acceptance | Complete | | 817 passed; strict guard, zero cycles, SDK/plugin examples green |
| Final cleanup | Complete | | no non-entrypoint top-level modules; 15 packages |

## Non-goals

- No feature work in this process.
- No changes to `client/` (Flutter), release scripts or deployment topology.
- No rewrite of agent or tool behaviour.
- No big-bang branch that moves every package at once.
- No deletion of user data, generated client artifacts or unrelated untracked work.

## Definition of done

The restructure is done only when:

- the target tree exists and the old top-level names are gone;
- the package import graph has no strongly connected components;
- `scripts/refactor/check.py` passes with an empty cycle ledger;
- `vira/tests/test_import_layers.py` passes;
- the full suite, fresh-venv suite, benchmark, evaluation, docs, framework map,
  doctor and compose checks pass;
- public SDK/plugin examples still import and run;
- `code_rebase.md` progress shows every stage complete.
