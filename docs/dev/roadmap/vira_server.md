# VIRA Server Roadmap

Status: active
Scope: move `vira_server` from a working scaffold to a mature replacement for `vira`
Owner: repository maintainer

This is the work queue for `vira_server`. Follow it in order. Each step must be
independently reviewable and must leave the tree passing its acceptance gate.

Do not remove `vira` until Step 15 passes.

## How to use this roadmap

1. Pick the lowest-numbered incomplete step.
2. Work one step per branch and pull request.
3. Read the step's named files and current tests first.
4. Add or update focused tests with the implementation.
5. Run the step acceptance commands.
6. Update the checkbox and evidence only after acceptance passes.
7. Do not start a later step while the current step is incomplete.

## Non-negotiable invariants

- `vira_server` must not import the legacy `vira` package.
- Public contracts live in `contracts.py`.
- Modules own their tables and migrations.
- Cross-module calls use public contracts.
- The import graph remains acyclic.
- Application code contains no inline or block comments.
- Public docstrings are allowed.
- Package, file and symbol names follow
  `docs/dev/designs/server/07-naming-and-code-rules.md`.
- No secret, token or personal value is committed.
- No feature is considered complete without tests and documentation updates.

## Current baseline

Step 0 is complete. `vira_server` currently has:

- typed contracts for all target modules;
- module composition and dependency ordering;
- SQLite persistence, migrations, ownership and scoped repositories;
- platform lifecycle, event bus, state, scheduler and health;
- identity, sessions and principal resolution;
- policy, approvals and grants;
- lexical knowledge, memory and RAG;
- device registration, consent, ingestion, commands and insights;
- tool registry, executor and audit;
- agent definitions, runs, events, cancellation, resume, schedules and subagents;
- LLM provider registry, plugin registry, generated artifacts and notifications;
- workspaces, process sandbox and local/S3 storage;
- jobs, leases, outbox, backups and worker;
- API, CLI, worker and container modes.

Baseline tests:

```bash
python3 -m pytest vira_server/tests -q
```

## Dependency flow

```text
Step 0
  -> Step 1 Event kernel
  -> Step 2 Platform durability and observability
  -> Step 3 Identity parity
  -> Step 4 Security administration
  -> Step 5 Knowledge parity
  -> Step 6 Execution parity
  -> Step 7 Device parity
  -> Step 8 Tool contract and LLM schemas
  -> Step 9 MCP
  -> Step 10 Built-in tool packs
  -> Step 11 Integrations
  -> Step 12 Agent runtime parity
  -> Step 13 Operations
  -> Step 14 API, Web, CLI and SDK parity
  -> Step 15 Migration and cutover
```

Each step depends on all earlier steps. A step may borrow code from the legacy
package, but it must not import it at runtime.

## Step 0 — Baseline

Status: complete

Completed:

- [x] typed contracts for every target module;
- [x] composition root and module dependency ordering;
- [x] persistence, migrations, table ownership and scoped repositories;
- [x] platform runtime, events, state, scheduler and health;
- [x] identity, security, knowledge, devices, tools, agent, integrations, execution and operations scaffolds;
- [x] API, CLI, worker and container modes;
- [x] strict import, cycle, naming and comment guardrails;
- [x] baseline tests and design documentation.

Baseline snapshot: 2026-12-04

| Metric | Value |
|---|---:|
| `vira_server` Python files | 118 |
| `vira_server` test modules | 16 |
| New suite result | 113 passed, 2 skipped |
| New suite subtests | 367 |
| Top-level packages | 15 |
| Import cycles | 0 |
| Vague module names | 0 |
| Container image | `vira-server:step14` |
| Verified platforms | linux/amd64, linux/arm64 |

Evidence:

- `vira_server/tests/`
- `vira_server/tests/contracts/api_paths.json`
- `vira_server/tests/test_api_contract.py`
- `vira_server/tests/test_live_validation.py`
- `scripts/refactor/check.py --strict`
- `scripts/docs.sh build`
- `deploy/Dockerfile`

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 scripts/refactor/check.py --strict
./scripts/docs.sh build
```

## Step 1 — Event kernel and authorization

Status: complete

Goal: every event is validated, authorized and auditable before delivery.

Depends on: Step 0
Enables: platform durability, security administration, all later event flows

Tasks:

- add an event contract registry with event name and schema version;
- validate required fields, schema version and payload shape;
- add event kinds and priorities equivalent to the legacy event plane;
- implement `SecurityEventAuthorizer` from `EventAuthorizer`;
- authorize publish and subscribe decisions;
- add explicit rejected/denied publish results;
- ensure denied events never reach subscribers;
- audit accepted and denied decisions;
- expose event lag and failed-delivery metrics;
- add tests for unauthorized publish, unauthorized subscribe, bad schema, bad
  payload, duplicate subscriber, slow subscriber and subscriber failure.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_platform_runtime.py -q
python3 -m pytest vira_server/tests -q
python3 scripts/refactor/check.py --strict
```

Completed:

- [x] event contract registry and schema validation;
- [x] event kinds and priorities;
- [x] publish and subscribe authorization;
- [x] explicit rejected/published/partial results;
- [x] denied events never reach subscribers;
- [x] in-memory event audit;
- [x] publish, rejection, delivery, failure and lag metrics;
- [x] slow-subscriber timeout and duplicate-subscription guards;
- [x] `/api/v1/system/events/metrics` endpoint.

Evidence: `vira_server/tests/test_platform_runtime.py`,
`vira_server/tests/test_api_app.py`, `vira_server/platform/events.py`.

## Step 2 — Platform durability and observability

Status: complete

Goal: the platform can survive restarts and explain its state.

Depends on: Step 1
Enables: identity, security, tools, agent and operations recovery

Tasks:

- persist platform state and checkpoints;
- persist scheduler jobs and restore them on startup;
- add component conformance and dependency graph validation;
- add desired-state reconciliation and lifecycle journaling;
- add structured logging configuration;
- add metrics service and request/tool/run/event counters;
- add tracing hooks with correlation IDs;
- add configuration schema validation and startup diagnostics;
- add health details for database, event bus, scheduler and components;
- add restart, corrupted-state and checkpoint-recovery tests.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 scripts/refactor/check.py --strict
./scripts/docs.sh build
```

Completed:

- [x] durable platform state backed by SQLite;
- [x] checkpoint creation and restore;
- [x] corrupted-state detection;
- [x] persistent scheduler jobs and startup restore;
- [x] component and manifest conformance checks;
- [x] desired-state reconciliation;
- [x] durable lifecycle journal;
- [x] structured console and JSON logging;
- [x] metrics service for requests, tools, runs and events;
- [x] correlation ID tracing;
- [x] configuration diagnostics and unknown-key validation;
- [x] health details for events, scheduler and metrics;
- [x] `/api/v1/system/metrics`.

Evidence: `vira_server/tests/test_platform_durability.py`,
`vira_server/tests/test_api_app.py`, `vira_server/platform/state.py`,
`vira_server/platform/scheduler.py`, `vira_server/platform/journal.py`.

## Step 3 — Identity parity

Status: complete

Goal: identity matches the legacy admin and account lifecycle.

Depends on: Steps 1-2
Enables: security administration, device ownership, account export and orgs

Tasks:

- add admin user create/update/disable/delete/list APIs;
- add public-ID lookup and role changes;
- add recovery-code generation and password reset;
- add revoke-all-sessions;
- add account export and deletion APIs;
- add organization create/list/membership APIs;
- add family household and notebook APIs;
- add identity audit listing and export;
- add session purge job registration;
- add tests for every lifecycle transition and permission boundary.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_identity_security.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] admin user create/list/get/update/delete APIs;
- [x] public-ID lookup and role/status changes;
- [x] recovery-code issue and password reset;
- [x] revoke-all-sessions;
- [x] account export and deletion across identity, knowledge, devices, agents, notifications and execution metadata;
- [x] organization create/list and membership APIs;
- [x] family household, membership and notebook APIs;
- [x] identity audit listing and export;
- [x] session purge job registration;
- [x] permission-boundary tests.

Evidence: `vira_server/tests/test_identity_admin.py`,
`vira_server/tests/test_identity_security.py`,
`vira_server/api/routes/identity_admin.py`.

## Step 4 — Security administration and secrets

Status: complete

Goal: policy, approvals, grants and secrets are usable in production.

Depends on: Steps 1-3
Enables: safe tools, safe events and safe device commands

Tasks:

- add policy rule configuration loading;
- add grant create/list/revoke APIs;
- add approval list/detail/approve/deny APIs;
- consume approved approvals during tool execution;
- add secret encryption and storage;
- add redaction for tool output, logs and audit;
- add command risk classification;
- add login throttling and account lockout;
- add CSRF/origin protection and secure cookie settings;
- add tests for approval replay, expired grant, redaction and lockout.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_identity_security.py vira_server/tests/test_tools.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] configurable policy-rule storage and admin APIs;
- [x] grant create/list/revoke APIs;
- [x] approval detail, approve and deny APIs;
- [x] approval consumption during tool execution;
- [x] encrypted secret storage;
- [x] redaction for tool data, audit and logs;
- [x] command risk classification;
- [x] login throttling and account lockout;
- [x] origin protection and security headers;
- [x] secure cookie configuration.

Evidence: `vira_server/tests/test_security_admin.py`,
`vira_server/security/store.py`, `vira_server/security/secrets.py`,
`vira_server/security/commands.py`, `vira_server/core/redaction.py`.

## Step 5 — Knowledge parity

Status: complete

Goal: knowledge is semantic, versioned and administrable.

Depends on: Steps 1-4
Enables: knowledge tool pack, agent context, RAG APIs and consolidation

Tasks:

- add embedding provider contract and local provider;
- add vector index and semantic search;
- add knowledge correction, supersede and revision rollback;
- add knowledge feedback and usage tracking;
- add consolidation and promotion policy;
- add PDF and file ingestion;
- add organization-scoped documents;
- add memory compaction, summarize and reindex;
- add embedding backup and restore;
- add knowledge health and observability API;
- add tests for embeddings, revision history and consolidation.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_knowledge.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] deterministic embedding provider and vector index;
- [x] lexical plus semantic ranking for knowledge, memory and documents;
- [x] correction, revision history, rollback and supersede;
- [x] feedback and usage counting;
- [x] scope promotion and organization-scoped retrieval;
- [x] text and PDF file ingestion through base64 upload;
- [x] memory compaction, summarization and document reindex;
- [x] embedding export and import;
- [x] knowledge health and observability API;
- [x] embedding cleanup during account deletion.

Evidence: `vira_server/tests/test_knowledge.py`,
`vira_server/tests/test_knowledge_parity.py`,
`vira_server/knowledge/embeddings.py`, `vira_server/knowledge/ingest.py`.

## Step 6 — Execution parity

Status: complete

Goal: execution is isolated, file-capable and production-safe.

Depends on: Steps 1-5
Enables: workspace, shell, sandbox and storage tool packs

Tasks:

- add Bubblewrap sandbox backend;
- add backend selection and unavailable-mode errors;
- add command cancellation and streaming output;
- add sandbox file APIs;
- add workspace file APIs and search;
- add workspace access grants;
- add object upload/download and metadata APIs;
- add S3 live validation;
- add resource limits and timeout enforcement;
- add path traversal and symlink escape tests;
- add container tests for sandbox and storage.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_execution.py vira_server/tests/test_execution_parity.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] Bubblewrap sandbox backend with preflight validation;
- [x] host and Bubblewrap backend selection;
- [x] explicit unavailable-mode errors;
- [x] command cancellation and streamed job output;
- [x] sandbox file list/read/write/delete APIs;
- [x] workspace file list/read/write/delete APIs and content search;
- [x] read/write workspace access grants;
- [x] object upload, download, metadata and health APIs;
- [x] S3 live validation path and gated test;
- [x] CPU, memory, process, timeout and output limits;
- [x] path traversal and symlink escape tests;
- [x] container sandbox and storage tests;
- [x] workspace and sandbox embedding cleanup during account deletion.

Evidence: `vira_server/tests/test_execution.py`,
`vira_server/tests/test_execution_parity.py`,
`vira_server/tests/test_execution_container.py`,
`vira_server/execution/sandbox.py`.

## Step 7 — Device parity

Status: complete

Goal: devices match the legacy multi-device contract.

Depends on: Steps 1-6
Enables: device tool pack, VIRA context, insights and push flows

Tasks:

- add host sensor components;
- add pairing and QR flow;
- add LAN, Tailscale and Cloudflare access providers;
- add FCM and push-relay delivery;
- add command delivery and acknowledgement;
- add event schema validation and ingestion rate limits;
- add fleet, trend and richer insight summaries;
- add device visibility and access grants;
- add client endpoint compatibility tests;
- add device UI API parity.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_devices.py vira_server/tests/test_devices_parity.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] host system, hardware, process, network and activity sensors;
- [x] pairing sessions with QR payloads and code claiming;
- [x] LAN, Tailscale and Cloudflare access providers;
- [x] FCM HTTP v1 and push-relay senders;
- [x] push token registration, delivery records and delivery APIs;
- [x] command delivery, acknowledgement and client polling;
- [x] event schema validation and per-device ingestion rate limits;
- [x] fleet summary, trends and richer insight rollups;
- [x] device visibility, access grants and shared device listing;
- [x] client endpoint compatibility through credential headers;
- [x] device UI APIs for fleet, sensors, access, pairing, push and trends;
- [x] device data cleanup during account deletion.

Evidence: `vira_server/tests/test_devices.py`,
`vira_server/tests/test_devices_parity.py`,
`vira_server/devices/events.py`, `vira_server/devices/push.py`,
`vira_server/devices/sensors.py`, `vira_server/devices/access.py`.

## Step 8 — Tool contract and LLM schemas

Status: complete

Goal: models can discover and call real tools safely.

Depends on: Steps 1-7
Enables: MCP, tool packs and agent tool loops

Tasks:

- generate JSON schemas from tool input models;
- expose tool metadata and schemas to provider requests;
- add tool search and describe endpoints;
- add approval consumption to the executor;
- add output redaction to the executor;
- add tool usage accounting;
- add duplicate, unknown and malformed tool-call tests;
- add parallel safe-call support;
- add tool timeout and cancellation tests.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_tools.py vira_server/tests/test_tools_parity.py -q
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] strict JSON schemas generated from Pydantic input and output models;
- [x] OpenAI, Ollama and Anthropic provider schema adapters;
- [x] provider requests include discoverable tool schemas;
- [x] tool search, describe, schema and usage endpoints;
- [x] approval consumption and output redaction in the executor;
- [x] per-tool usage accounting and call durations;
- [x] duplicate, unknown and malformed tool-call handling;
- [x] parallel safe-call execution with serial fallback;
- [x] tool timeout enforcement and cancellation accounting;
- [x] schema snapshot and provider payload tests.

Evidence: `vira_server/tests/test_tools.py`,
`vira_server/tests/test_tools_parity.py`,
`vira_server/tests/contracts/tool_schemas.json`,
`vira_server/tools/schemas.py`, `vira_server/tools/executor.py`.

## Step 9 — MCP

Status: complete

Goal: external MCP tools work through the same registry and policy.

Depends on: Step 8
Enables: full tool catalogue and external integrations

Tasks:

- add MCP client connection lifecycle;
- add external MCP tool adapter;
- add MCP catalog and server registry;
- add MCP policy and permission mapping;
- add stdio server entrypoints for domain packs;
- add reconnect and failure tests;
- add MCP tool schema conversion;
- add container test with a sample MCP server.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
```

Completed:

- [x] lazy MCP client lifecycle over stdio and streamable HTTP;
- [x] single-retry reconnect and explicit unavailable errors;
- [x] external MCP tool adapters registered in the main tool registry;
- [x] MCP server registry persistence and catalog APIs;
- [x] MCP tool schema conversion from server schemas to provider schemas;
- [x] MCP server and subject-based tool policy mapping;
- [x] bundled core MCP stdio server entrypoint;
- [x] connection failure, reconnect, policy and round-trip tests;
- [x] container round-trip test with the sample MCP server.

Evidence: `vira_server/tests/test_mcp.py`,
`vira_server/tests/test_mcp_container.py`,
`vira_server/tools/mcp/connection.py`,
`vira_server/tools/mcp/manager.py`,
`vira_server/tools/mcp/adapter.py`.

## Step 10 — Built-in tool packs

Status: complete

Goal: restore the useful tool surface.

Depends on: Steps 5-9
Enables: agent parity and benchmark parity

Tasks:

- add `web.search`, `web.browse`, `web.research`;
- add the unified `dev.*` workspace container;
- add `dev.exec`, `dev.read`, `dev.write` and `dev.list`;
- add `dev.snapshot`, `dev.restore` and `dev.reset` lifecycle tools;
- add database schema/query/tables/examples tools;
- add knowledge search/write tools;
- add VIRA context, insights, chat statistics and verification tools;
- add pack manifests and contract tests;
- add policy defaults for read-only tools;
- add offline benchmark parity.

Acceptance:

```bash
python3 -m pytest vira_server/tests/test_tools.py vira_server/tests/test_tool_packs.py -q
python3 scripts/benchmark.py --offline
```

Completed:

- [x] `web.search`, `web.browse` and `web.research`;
- [x] unified `dev.exec`, `dev.read`, `dev.write` and `dev.list`;
- [x] `dev.snapshot`, `dev.restore` and `dev.reset` over the persistent workspace;
- [x] retired `workspace.*`, `shell.*` and `sandbox.*` tool names; stored
      definitions are aliased to `dev.*` in `vira_server/agent/store.py`;
- [x] read-only `database.tables`, `schema`, `query` and `examples`;
- [x] `knowledge.search` and `knowledge.write`;
- [x] `vira.context`, `vira.insights`, `vira.chat_stats` and `vira.verify`;
- [x] pack manifests and manifest-to-registry contract tests;
- [x] default policy rules for read-only tool capabilities;
- [x] deterministic offline tool scenarios and benchmark parity.

Evidence: `vira_server/tests/test_tool_packs.py`,
`vira_server/tools/packs/`, `vira_server/tools/policy_defaults.py`,
`scripts/benchmark.py --offline`.

## Step 11 — Integrations

Status: complete

Goal: real providers, plugins, generated artifacts and delivery work.

Depends on: Steps 1-10
Enables: real agent runs, plugin ecosystem and notifications

Tasks:

- live OpenAI-compatible, Ollama and Anthropic provider tests;
- model selection and fallback;
- streaming responses;
- LLM usage accounting;
- plugin dynamic loading and lifecycle;
- plugin tool/route/sensor/agent registration;
- plugin runtime permission enforcement;
- generated artifact execution and enablement;
- notification delivery and push relay;
- update check service;
- integration API parity;
- gated live tests.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 scripts/evaluate.py
```

Completed:

- [x] OpenAI-compatible, Ollama and Anthropic provider adapters;
- [x] model selection, provider fallback and provider tests;
- [x] streaming chat for all providers and SSE API delivery;
- [x] LLM usage persistence and summary API;
- [x] dynamic plugin loading, permissions and lifecycle;
- [x] plugin tool, router, sensor and agent registration;
- [x] generated artifact approval, enablement and execution;
- [x] notification webhook delivery with delivery state;
- [x] update check service and persisted release metadata;
- [x] integration APIs for chat, usage, plugins, artifacts, updates and notifications;
- [x] gated live provider tests with documented environment skips.

Evidence: `vira_server/tests/test_integrations.py`,
`vira_server/tests/test_integrations_parity.py`,
`vira_server/tests/test_integrations_live.py`,
`vira_server/integrations/providers.py`,
`vira_server/integrations/plugins.py`,
`scripts/evaluate.py`.

## Step 12 — Agent runtime parity

Status: complete

Goal: agents match legacy behavior and can use real tools.

Depends on: Steps 5-11
Enables: API parity, evaluation and operations

Tasks:

- add markdown profile loader and profile catalog;
- add built-in chat and curator agents;
- add architecture strategies;
- add compaction and context assembly;
- add lessons and verification;
- add todos and questions;
- add prompt history and versioning;
- add streaming chat runs and SSE;
- add run timeline and metrics APIs;
- add schedule execution engine;
- add mailbox and durable workflows;
- add subagent depth, count and timeout enforcement;
- add tool-result truncation and parallel safe calls;
- add memory and knowledge context injection;
- add end-to-end agent tests.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 scripts/evaluate.py
```

Completed:

- [x] markdown profile loader and profile catalog;
- [x] built-in assistant, chat, curator, researcher and reviewer agents;
- [x] direct, ReAct, plan-execute and review strategies;
- [x] context assembly, compaction, knowledge injection and lessons;
- [x] todos, questions, lessons and run verification;
- [x] prompt history and versioning;
- [x] streaming runs and SSE events;
- [x] run timeline, verification and metrics APIs;
- [x] cron schedule execution and operations job registration;
- [x] mailbox messages and durable workflows;
- [x] subagent depth, count and timeout enforcement;
- [x] tool-result truncation and parallel safe tool calls;
- [x] end-to-end runtime and API tests.

Evidence: `vira_server/tests/test_agent_parity.py`,
`vira_server/agent/profiles.py`, `vira_server/agent/runtime.py`,
`vira_server/agent/service.py`, `scripts/evaluate.py`.

## Step 13 — Operations parity

Status: complete

Goal: maintenance, recovery and scale-out work automatically.

Depends on: Steps 1-12
Enables: production operation and cutover

Tasks:

- add retention, rollup and reindex job handlers;
- add scheduled backup jobs;
- wire outbox writes into business transactions;
- add scaling broker;
- add worker health and lease recovery tests;
- add alert rules, acknowledgement and notification;
- add backup retention and encryption;
- add restore-while-running procedure;
- add multi-worker container test;
- add operations API parity.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
docker compose --env-file .env -f deploy/compose.yaml config
```

Completed:

- [x] retention, device rollup, knowledge reindex and backup job handlers;
- [x] scheduled backup creation and retention pruning;
- [x] outbox events wired from agent runs, knowledge writes and device ingestion;
- [x] durable scaling broker over jobs;
- [x] worker health, worker crash and lease recovery tests;
- [x] configurable alert rules, deduplication, acknowledgement and notifications;
- [x] encrypted backups and backup retention;
- [x] restore-while-running with a safety backup;
- [x] multi-worker container test;
- [x] operations APIs for maintenance, workers, broker, outbox, alerts and backups.

Evidence: `vira_server/tests/test_operations.py`,
`vira_server/tests/test_operations_parity.py`,
`vira_server/tests/test_operations_container.py`,
`vira_server/operations/maintenance.py`,
`vira_server/operations/broker.py`.

## Step 14 — API, Web, CLI and SDK parity

Status: complete

Goal: users can use the new server without the legacy package.

Depends on: Steps 1-13
Enables: cutover

Tasks:

- add conversation and message APIs;
- add chat streaming and SSE;
- add kernel control and system APIs;
- add model selection API;
- add remaining admin, account, org, family, access and insight APIs;
- add workflow and MCP APIs;
- serve the existing web console from `vira_server`;
- port doctor, setup check, config migration and policy explain to the new CLI;
- provide the stable SDK and plugin import surface;
- add API snapshot parity and web smoke tests.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 -m pytest vira_server/tests -q
./scripts/docs.sh build
```

Completed:

- [x] conversation create/list/detail and message APIs;
- [x] conversation chat and SSE streaming replies;
- [x] kernel status, reconcile, component and system info APIs;
- [x] runtime model selection API;
- [x] existing admin, account, organization, family, access, workflow and MCP APIs retained;
- [x] web console and branding served from `vira_server`;
- [x] CLI doctor, setup check, config migration and policy explain commands;
- [x] stable SDK plugin contracts and plugin context aliases;
- [x] route-group parity and web console smoke tests.

Evidence: `vira_server/tests/test_api_web_cli.py`,
`vira_server/api/routes/system.py`, `vira_server/api/routes/agents.py`,
`vira_server/cli/commands.py`, `vira_server/sdk/contracts.py`.

## Step 15 — Migration and cutover

Status: complete — legacy package removed; compatibility release validation pending

Goal: replace `vira` without data loss and with a rollback path.

Depends on: Step 14
Enables: legacy removal

Tasks:

- write a data importer from legacy SQLite/Postgres to new schema;
- add a dry-run migration mode and row-count report;
- run old and new servers against copied data;
- compare API responses and persisted state;
- switch the default container command to `python -m vira_server api`;
- publish one compatibility release with the new package and removal notes;
- keep the plugin import surface stable through the window;
- remove `vira` only after the compatibility window;
- update AGENTS, docs, Dockerfiles and release notes.

Acceptance:

```bash
python3 -m pytest vira_server/tests -q
python3 -m pytest vira_server/tests -q
./scripts/docs.sh build
docker compose --env-file .env -f deploy/compose.yaml config
```

Completed:

- [x] legacy SQLite and PostgreSQL importer in `vira_server/cli/migration.py`;
- [x] dry-run mode and per-table row-count report;
- [x] import of identity, devices, knowledge, conversations, runs, workspaces,
      usage, plugins, MCP and notification data;
- [x] imported database boots the new server;
- [x] rollback via pre-import backup and restore-while-running test;
- [x] CLI `migrate` command with report output;
- [x] default container command is `python -m vira_server api`;
- [x] cutover, dual-run and rollback documentation;
- [x] compatibility release checklist and release notes;
- [x] plugin import paths documented through the window;
- [owner] publish the compatibility release and tag;
- [owner] run Linux amd64/arm64, macOS Docker and Windows Docker validation;
- [x] remove the legacy `vira` package on explicit owner instruction.

Evidence: `vira_server/tests/test_migration_cutover.py`,
`docs/dev/migration/vira-server-cutover.md`,
`docs/dev/releases.md`.

The legacy `vira` package has been removed. The compatibility release and
cross-platform Docker validation remain owner actions.

## Definition of done for every step

- focused tests pass;
- full `vira_server` suite passes;
- strict refactor guard passes;
- docs build passes;
- no comments in new code;
- no legacy `vira` imports;
- no new package cycle;
- roadmap checkbox and evidence updated.

## Legacy removal gate

The legacy package was removed on explicit owner instruction after Steps 1-15
completed and the importer/rollback tests passed. The remaining release gates
are still required before publishing:

- the new image passes Linux amd64, Linux arm64, macOS Docker and Windows Docker;
- one compatibility release ships with the new package and removal notes.
