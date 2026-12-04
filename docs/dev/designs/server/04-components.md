# Components

Status: proposed

## Component inventory

| Component | Owns | Public contract | Depends on |
|---|---|---|---|
| `core` | errors, IDs, time, result types, event schemas, component contracts | `vira_server.core.contracts` | none |
| `platform` | lifecycle, supervision, events, scheduling, config, metrics, platform ports | `vira_server.platform.contracts` | core |
| `sdk` | stable component, capability and plugin contracts | `vira_server.sdk.contracts` | core |
| `identity` | users, sessions, principals, organizations, households | `vira_server.identity.contracts` | core, platform |
| `security` | policy engine, approvals, grants, redaction, secrets | `vira_server.security.contracts` | core, platform, identity |
| `knowledge` | knowledge, memory, RAG, embeddings, ranking | `vira_server.knowledge.contracts` | core, platform, identity |
| `execution` | sandboxes, workspaces, object storage | `vira_server.execution.contracts` | core, platform, identity |
| `devices` | devices, sensors, consent, push, access, insights | `vira_server.devices.contracts` | core, platform, security, identity |
| `tools` | tool contract, registry, executor, packs, MCP | `vira_server.tools.contracts` | core, platform, security, identity, knowledge, execution, devices |
| `integrations` | LLM, plugins, generated extensions, notifications, updates | `vira_server.integrations.contracts` | core, platform, identity, devices, tools |
| `agent` | profiles, runtime, orchestration, schedules, mailbox, workflows | `vira_server.agent.contracts` | core, platform, security, identity, knowledge, execution, tools, integrations |
| `operations` | jobs, maintenance, backups, alerts, scaling, worker | `vira_server.operations.contracts` | core, platform, identity, devices, knowledge, integrations, agent |
| `evaluation` | deterministic suites and harness | `vira_server.evaluation.contracts` | lower layers |
| `api` | HTTP edge, DTOs, route composition, streaming | `vira_server.api.app` | all lower layers |
| `cli` | setup, doctor, config migration, commands | `vira_server.cli` | all lower layers |
| `web` | static console and assets | none | none |
| `tests` | unit, contract, integration, end-to-end tests | none | all |


## `core`

Responsibilities:

- typed error hierarchy;
- canonical IDs and timestamps;
- event schema primitives;
- component, manifest and capability contracts;
- shared result and pagination types.

Rules:

- no imports from other `vira` modules;
- standard library and Pydantic only;
- no persistence, network or configuration access.

## `platform`

Responsibilities:

- application lifecycle and supervisor;
- event bus, contracts, dispatch and subscriptions;
- scheduler, state and outbox primitives;
- configuration loading and schema validation;
- structured logging and metrics;
- platform ports.

Rules:

- platform owns runtime mechanics, not domain policy;
- it may import `core` and `security` only;
- composition belongs to `api` or `operations`.

## `sdk`

Responsibilities:

- stable component base classes;
- capability and manifest contracts;
- plugin SDK;
- stable ports for integrations.

Rules:

- contracts only;
- no concrete domain imports;
- public paths remain stable for one release after a rename.

## `security`

Responsibilities:

- policy decision engine;
- approvals, grants and obligations;
- command risk classification;
- secret encryption and redaction;
- audit-safe security context.

Rules:

- every allow/ask/deny decision returns a typed reason and rule ID;
- approvals are single-use unless a grant explicitly delegates;
- secrets never cross a log or API boundary unredacted.

## `identity`

Responsibilities:

- first-run setup and admin creation;
- password, session and recovery flows;
- typed principals;
- users, roles, organizations and family households;
- identity-owned audit and account lifecycle.

Rules:

- identity never imports agent, devices, knowledge or tools;
- account aggregation across modules lives in `api/account_export.py`;
- every request resolves exactly one principal.

## `knowledge`

Responsibilities:

- scoped knowledge items and revisions;
- memory and episodic recall;
- RAG document ingestion and chunking;
- ranking, consolidation and feedback;
- embedding providers and vector index.

Rules:

- storage is behind repository, vector and cache ports;
- search returns one ranked list with origin and provenance;
- no module reads knowledge tables directly.

## `execution`

Responsibilities:

- durable user workspaces;
- sandbox lifecycle and command execution;
- local and S3-compatible object storage;
- path and root validation.

Rules:

- host paths never escape configured roots;
- platform-specific backends expose a typed unavailable state;
- storage metadata stays in the execution module.

## `devices`

Responsibilities:

- device registration and pairing;
- credentials, consent and commands;
- event schemas and ingestion;
- host sensors;
- push delivery;
- access providers;
- device insights.

Rules:

- every event is scoped to a user and device;
- consent is checked before persistence;
- insights read events through the device store, not raw SQL from other modules.

## `tools`

Responsibilities:

- Pydantic tool contract and metadata;
- registry, catalog and agent-scoped toolbox;
- policy-aware executor;
- built-in domain packs;
- MCP client and server adapters.

Rules:

- qualified names only: `namespace.verb`;
- every tool declares input and output models;
- tool output is redacted before audit or streaming;
- packs do not import `agent` or `api`.

## `integrations`

Responsibilities:

- LLM provider adapters and model catalog;
- plugin discovery, lifecycle and permissions;
- generated tools and agents;
- notifications;
- update metadata.

Rules:

- provider failures are typed and retryable where safe;
- plugins use only `vira_server.sdk`;
- generated artifacts remain disabled until approved.

## `agent`

Responsibilities:

- agent profiles and built-in agents;
- native loop, tool calls, compaction and verification;
- durable run events and cancellation;
- schedules and proactive work;
- subagents, mailbox and workflows;
- agent plane routing and lifecycle.

Rules:

- agent orchestrates lower modules; it does not own their stores;
- every run is durable and resumable;
- tool access is filtered by policy and profile.

## `operations`

Responsibilities:

- durable job queue and leases;
- worker process;
- retention, rollups and cleanup;
- backups, restore and drills;
- alerts and operational overview;
- scaling brokers and outbox.

Rules:

- jobs are idempotent or guarded by leases;
- maintenance commands are safe alongside the API;
- worker and API share the same image and configuration.

## `api`

Responsibilities:

- FastAPI application and route modules;
- authentication dependencies;
- request and response models;
- composition root;
- SSE and long-running run polling;
- OpenAPI contract.

Rules:

- API owns HTTP, not domain logic;
- each route calls one owning module service;
- errors use the canonical envelope;
- no route imports another module's store.

## `cli`

Responsibilities:

- `doctor`;
- setup self-test;
- configuration migration;
- operational one-shot commands.

Rules:

- root `vira_server/__main__.py` stays a thin dispatcher;
- commands use public module services;
- commands return stable exit codes.

## `web`

Responsibilities:

- dashboard, chat and console shell;
- static assets;
- accessibility and responsive behavior.

Rules:

- no Python imports;
- API access uses public `/api/v1` endpoints;
- generated build assets are not committed.

## `evaluation`

Responsibilities:

- deterministic tool-selection suite;
- agent platform evaluation;
- benchmark harness.

Rules:

- no live model dependency in the default suite;
- reports are reproducible;
- evaluation imports public contracts, not private stores where possible.

## `tests`

Responsibilities:

- unit tests next to the owning area;
- contract tests for module boundaries;
- integration tests for API and persistence;
- container smoke tests.

Rules:

- one shared `support.py`;
- no test imports another test's private helpers without a shared support module;
- tests may import any layer.
