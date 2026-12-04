# Consolidation pass

Status: Complete
Date: 2026-12-04
Scope: readability, naming and file cohesion after the completed package restructure

## Why this pass exists

`code_rebase.md` is complete. The tree now has clear top-level areas, strict
layer rules and zero package-level import cycles. That solved the structural
problem, but not every area is equally easy to read.

This pass is deliberately narrower:

- improve file cohesion;
- remove confusing or redundant names;
- remove tiny re-export shims where a canonical module already exists;
- reduce over-fragmentation without changing architecture or behaviour.

It is **not** another restructure. No top-level package moves, no new layers, no
feature work and no public SDK breakage.

## Baseline

Measured after the restructure:

| Metric | Value |
|---|---:|
| Top-level packages | 15 |
| Top-level modules | 2 (`__init__.py`, `__main__.py`) |
| Python files | 488 |
| Non-test Python files | 370 |
| Non-test Python lines | 52,805 |
| Import cycles | 0 |
| Vague module names | 0 |

The file count is not automatically a problem. The candidates below exist
because the files are hard to discover, duplicate a canonical location, or
change for the same reason.

## Decision rules

A merge or rename is accepted only when at least one rule applies:

1. **One responsibility** — the files implement one concept with one reason to
   change.
2. **Canonical location** — a re-export shim duplicates a contract that already
   lives in a lower layer.
3. **Naming clarity** — the name is ambiguous or stuttering without its parent
   directory.
4. **Cohesion** — the files are always read and edited together.

Rejected when it would:

- create a god module;
- merge across layer boundaries;
- break the public `vira.sdk` path;
- hide a real adapter or lifecycle boundary;
- only reduce file count without improving comprehension.

## Inventory findings

### Over-fragmented areas

| Area | Files | Lines | Observation |
|---|---:|---:|---|
| `vira/api/routes/` | 29 | 4,799 | Mostly healthy, but some very small route modules |
| `vira/tools/packs/` | 27 | 4,255 | Every pack repeats `__init__.py`, `manifest.py`, `tools.py` |
| `vira/tools/mcp/` | 22 | 793 | Server entrypoints are intentionally separate; others can be reviewed |
| `vira/knowledge/memory/` | 9 | 723 | Several tiny model/type modules |
| `vira/tools/core/` | 9 | 1,868 | `manifest.py`, `context.py` are very small relative to `contract.py` |
| `vira/identity/auth/` | 9 | 3,749 | `models.py` is tiny; database/migrations are very large |
| `vira/sdk/ports/` | 8 | 177 | Seven tiny protocol modules |

### Confusing or redundant names

| Current | Issue |
|---|---|
| `vira/agent/base_agent.py` | Stutters and is hard to reference in prose |
| `vira/operations/maintenance/` | Nested `operations/ops` is redundant |
| `vira/api/account_export.py` | Hides that this is account export/deletion composition |
| `vira/api/responses.py` | Generic `helpers` name; should describe the response/error role |
| `vira/identity/ports.py` | Contains principals plus service protocols; “ports” overlaps with `vira/sdk/ports/` |
| `vira/integrations/plugins/api.py` | Re-export shim for `vira.sdk.plugin_api` |
| `vira/integrations/plugins/manifest.py` | Re-export shim for `vira.sdk.plugin_manifest` |
| `vira/knowledge/memory/types.py` | Re-export shim for `vira.core.memory_types` |
| `vira/integrations/plugins/base_plugin.py` | Empty file |
| `vira/identity/account/` | Package contains no implementation |

### Oversized files

Consolidation is not only about merging small files. These should be reviewed
for splitting in a later phase:

| File | Lines |
|---|---:|
| `vira/identity/auth/database.py` | 1,555 |
| `vira/identity/auth/migrations.py` | 1,516 |
| `vira/api/routes/core.py` | 1,391 |
| `vira/agent/native_loop.py` | 1,183 |
| `vira/agent/architectures.py` | 837 |
| `vira/agent/service.py` | 813 |
| `vira/devices/access/resolver.py` | 603 |
| `vira/tools/packs/web/backend.py` | 730 |

## Candidate table

Risk is implementation risk, not value. “Low” means the change is local and
easy to verify.

| Candidate | Proposed action | Risk | Reason |
|---|---|---|---|
| `agent/agent.py` | Rename to `agent/base_agent.py` | Low | Remove stutter; name states the role |
| `operations/ops/` | Rename to `operations/maintenance/` | Low | Remove redundant nesting |
| `api/account_data.py` | Rename to `api/account_export.py` | Low | Clarify export/deletion composition |
| `api/http_helpers.py` | Rename to `api/responses.py` | Low | Describe the actual responsibility |
| `integrations/plugins/base_plugin.py` | Delete | Low | Empty file |
| `identity/account/` | Remove empty package | Low | No implementation remains |
| `integrations/plugins/api.py` | Delete shim; import `vira.sdk.plugin_api` | Low | Canonical contract is in SDK |
| `integrations/plugins/manifest.py` | Delete shim; import `vira.sdk.plugin_manifest` | Low | Canonical contract is in SDK |
| `knowledge/memory/types.py` | Delete shim; import `vira.core.memory_types` | Low | Canonical contract is in core |
| Tool-pack `manifest.py` files | Merge into pack `__init__.py` where not loaded independently | Medium | Removes repeated boilerplate |
| `tools/core/manifest.py` | Merge into `tools/core/contract.py` | Medium | Tiny manifest model belongs with the tool contract |
| `identity/auth/models.py` | Merge into `identity/auth/auth.py` | Low | Request models are only used by auth |
| `sdk/ports/*.py` | Consider one `sdk/ports.py` with re-exports | Medium | Public submodule paths may be imported externally |
| `api/routes/setup.py` | Review grouping with related setup/admin routes | Medium | Very small route module |
| `identity/ports.py` | Rename to `identity/contracts.py` or keep | Medium | Avoid overlap with `sdk/ports` |
| `platform/events/bus.py` | Keep or inline into `dispatch.py` | Low | Thin subclass, but public path may matter |

## Do not merge

- MCP server entrypoint modules: they are deployable boundaries.
- LLM provider adapters: they have separate dependencies and failure modes.
- Database migrations and schema: history and ordering matter.
- Security policy/approval modules: separate review and audit boundaries.
- Test modules: the mirrored test layout is intentional.
- `vira.sdk` public paths: stability is more important than file count.

## Phases

### Phase 0 — Inventory and decisions

- Publish this document.
- Confirm or reject each proposed name.
- Approve the low-risk list before touching code.

### Phase 1 — Low-risk cleanup

- Delete empty files and empty packages.
- Remove duplicate re-export shims.
- Rename the approved confusing paths.
- Update imports, docs, framework map and forbidden paths.
- Acceptance: strict guard, zero cycles, full suite, docs build.

### Phase 2 — Intra-package merges

- Merge manifests and contracts that share a change reason.
- Review tiny route modules and test group cohesion.
- Keep public import paths stable through re-exports only where needed.
- Acceptance: same as Phase 1 plus focused tests for every merged area.

### Phase 3 — Oversized-file review

- Split only files with clearly separable responsibilities.
- Do not split database migrations mechanically.
- Acceptance: no increase in cycles or layer violations; full checks green.

### Phase 4 — Final cleanup

- Remove temporary re-exports introduced during the pass.
- Update `AGENTS.md`, docs indexes and architecture notes.
- Run the complete acceptance suite and fresh-venv suite.

## Acceptance gate

Every phase must keep:

- strict `refactor.toml` mode;
- zero package-level import cycles;
- zero vague module names;
- full suite green;
- fresh-venv suite green;
- docs build, framework map and doctor checks green;
- public SDK and plugin examples working;
- `git diff --check` clean.

## Success measures

- Fewer files in over-fragmented areas.
- Fewer ambiguous module names.
- No increase in package cycles or layer violations.
- No drop in test coverage.
- A reader can find the canonical module without guessing between a contract,
  a re-export and an implementation.

## Phase 1 status

Completed:

- `agent/agent.py` → `agent/base_agent.py`
- `operations/ops/` → `operations/maintenance/`
- `api/account_data.py` → `api/account_export.py`
- `api/http_helpers.py` → `api/responses.py`
- removed empty `integrations/plugins/base_plugin.py`
- removed empty `identity/account/` package
- removed plugin API/manifest re-export shims; imports now use `vira.sdk`
- removed the `knowledge/memory/types.py` re-export shim; imports use `vira.core.memory_types`
- merged `identity/auth/models.py` into `identity/auth/auth.py`
- updated imports, docs, framework map references and forbidden paths

Phase 2 completed:

- merged the seven tool-pack `manifest.py` files into each pack `__init__.py`
- merged `tools/core/manifest.py` into `tools/core/contract.py`
- kept `vira.sdk.ports` as a package because its submodule paths are public
- kept `api/routes/setup.py` separate because it owns a distinct `/api/v1/setup`
  prefix and route lifecycle
- updated imports, tooling docs and forbidden paths

Phase 3 completed:

- split `agent/architectures.py` into:
  - `agent/architecture_models.py` — profiles, task profile and selection rules
  - `agent/architecture_agents.py` — execution topologies
  - `agent/architectures.py` — stable public facade
- reviewed the other oversized files and deferred unsafe splits

Deferred with reasons:

- `identity/auth/database.py` — cross-domain CRUD with shared transaction boundaries.
- `identity/auth/migrations.py` — ordered history; never split mechanically.
- `api/routes/core.py` — handlers share closure state and active-run bookkeeping.
- `agent/native_loop.py` — one cohesive loop state machine.
- `agent/service.py` — one service lifecycle and composition boundary.
- `devices/access/resolver.py` — one resolution flow.
- `tools/packs/web/backend.py` — tests and callers rely on patchable module-level
  state; splitting needs dependency injection first.

Phase 4 completed:

- removed the last empty source directory (`agent/examples`)
- updated the developer index repository map
- confirmed no temporary re-export shims remain
- ran the complete acceptance suite, fresh-venv suite and docs build

## Final result

The consolidation pass reduced file count and clarified names without changing
architecture, public SDK paths or behaviour.

| Metric | Before | After |
|---|---:|---:|
| Python files | 488 | 476 |
| Non-test Python files | 370 | 358 |
| Top-level packages | 15 | 15 |
| Top-level modules | 2 | 2 |
| Import cycles | 0 | 0 |
| Vague module names | 0 | 0 |

Net result: 12 fewer Python files, clearer names, and no architectural drift.

## Open decisions

Resolved before Phase 2:

1. `operations/maintenance/` is the chosen name.
2. `identity/ports.py` remains the identity contract module.
3. `sdk/ports` remains a package for public compatibility.
4. Route modules stay endpoint-local; only clearly cohesive groups are merged.
5. Tool-pack manifests are pack metadata and now live in each pack `__init__.py`.

Phase 2 decisions:

- `tools/core/manifest.py` merged into `contract.py`.
- The small `setup` router remains separate because it owns a distinct API
  prefix and lifecycle.
