# VIRA Server

Status: Roadmap Steps 1-15 complete; owner release pending

This package is the clean implementation described in
`docs/dev/designs/server/`. The legacy `vira` package remains installed for the
compatibility window and rollback path until the owner release gates complete.

## Current scope

Implemented so far:

- `core` shared models, errors, events and component contracts
- `platform` lifecycle, event and scheduler contracts
- `sdk` plugin and component contracts
- `identity` principal and membership contracts
- `security` policy, approval and grant contracts
- `knowledge` knowledge, memory and document contracts
- `execution` workspace, sandbox and storage contracts
- `devices` device, event, consent and insight contracts
- `tools` tool, registry and executor contracts
- `integrations` LLM, notification and generated-artifact contracts
- `agent` definition, task, run and runtime contracts
- `operations` job, lease, backup and alert contracts
- `evaluation` case and report contracts
- `api` error envelope contract
- `cli` command result contract
- platform settings loader, dependency container, component supervisor and module graph
- API composition root with explicit module ordering and lifecycle
- import-boundary, settings, container, lifecycle and composition tests
- SQLite/PostgreSQL database configuration and transactions
- forward-only module migration runner
- table ownership registry and scoped repositories
- per-module ownership and migration declarations
- persistence, ownership and migration tests
- automated naming, package-directory and comment-policy tests
- in-process event bus with isolated subscriber failures
- in-memory state store and async scheduler
- component registry integrated with lifecycle supervision
- health aggregation for components and database
- platform runtime wired into the KernelHost composition root
- runnable FastAPI API with `/livez`, `/api/v1/system/health` and OpenAPI
- worker and command dispatcher modes
- container image for linux/amd64 and linux/arm64
- container acceptance for API, CLI, worker, volumes and graceful shutdown
- identity users, sessions, password hashing and principal resolution
- organization and household persistence
- policy decisions, approvals and grants
- identity and security API routes
- identity/security migrations and service tests
- scoped knowledge storage, revisions and lexical ranking
- memory storage and retrieval
- RAG document ingestion, chunking and search
- knowledge, memory and document API routes
- knowledge migrations and service tests
- device registration and hashed credentials
- consent-aware event ingestion
- device commands and insight rollups
- device, consent, command, event and insight API routes
- device migrations and service tests
- Pydantic tool contract and built-in packs
- qualified tool registry and searchable catalog
- policy-aware executor with approval and grant integration
- tool-call audit persistence
- tool catalog, invocation and audit API routes
- tool migrations and service tests
- agent definitions, runs, run events and messages
- native loop with deterministic Echo provider and tool execution
- cancellation and resumption
- schedules and run/schedule API routes
- agent migrations and service tests
- Echo, OpenAI-compatible and Ollama LLM providers
- model registry and provider selection
- plugin registry with permission validation
- generated artifact approval and enablement
- notification persistence and read state
- model, plugin, generated artifact and notification API routes
- integration migrations and service tests
- durable workspaces under configured roots
- sandbox lifecycle and command execution
- path traversal protection
- local object storage and optional S3-compatible storage
- workspace, sandbox and storage API routes
- execution migrations and service tests
- durable jobs, leases and retry/dead-letter states
- worker loop for jobs and outbox publication
- SQLite backup and restore
- alert collection for jobs and outbox
- job, outbox, backup and alert API routes
- operations migrations and service tests
- API path contract snapshot
- worker lease recovery test
- backup restore boot test
- environment-gated live provider, S3 and Bubblewrap tests
- parity checklist and legacy removal plan

The new service slices are implemented. The active work queue is now
`docs/dev/roadmap/vira_server.md`; Steps 1 through 15 are implemented. The
legacy `vira` package remains installed until the owner compatibility release and
platform validation gates complete.

## Rules

- The package must not import the legacy `vira` package.
- Module imports follow the order in `docs/dev/designs/server/03-high-level-design.md`.
- Public contracts live in `contracts.py`.
- Application code contains no inline comments.
- File and package names follow `docs/dev/designs/server/07-naming-and-code-rules.md`.

## Roadmap

Follow [`docs/dev/roadmap/vira_server.md`](../docs/dev/roadmap/vira_server.md).

## Tests

Run the new implementation tests with:

```bash
python3 -m pytest vira_server/tests -q
```

The legacy suite remains:

```bash
python3 -m pytest vira/tests -q
```
