# Functional Requirements

Status: proposed

## Actors

| Actor | Description |
|---|---|
| Owner | First admin who installs and configures the server |
| Admin | Manages users, devices, policies and operations |
| User | Uses chat, agents, knowledge and workspaces |
| Device | Registered endpoint that sends events and receives commands |
| Agent | Runtime actor that executes tasks and calls tools |
| Plugin | External extension loaded through the SDK |
| Operator | Runs containers, backups, upgrades and diagnostics |

## Capability map

| Module | Functional responsibility | Requirements |
|---|---|---|
| `identity` | users, sessions, principals, organizations, family households | FR-IDN-01..08 |
| `devices` | registration, pairing, credentials, consent, ingestion, sensors, push, access, insights | FR-DEV-01..10 |
| `agent` | profiles, runtime, schedules, subagents, mailbox, workflows | FR-AGT-01..09 |
| `tools` | tool contract, registry, policy, execution, packs, MCP | FR-TOL-01..08 |
| `knowledge` | scoped knowledge, memory, RAG documents, retrieval, consolidation | FR-KNW-01..07 |
| `execution` | sandboxes, workspaces, object storage | FR-EXE-01..06 |
| `integrations` | LLM providers, plugins, generated extensions, notifications, updates | FR-INT-01..07 |
| `operations` | jobs, maintenance, backups, alerts, scaling, worker | FR-OPS-01..07 |
| `api` | HTTP edge, authentication, DTOs, streaming, composition | FR-API-01..07 |
| `cli` | setup, doctor, config migration, operational commands | FR-CLI-01..05 |
| `sdk` | stable component, capability and plugin contracts | FR-SDK-01..04 |
| `evaluation` | deterministic tool and agent evaluation | FR-EVL-01..03 |
| `web` | dashboard, chat and console assets | FR-WEB-01..04 |

## Identity

| ID | Requirement |
|---|---|
| FR-IDN-01 | First run creates exactly one admin through a setup flow. |
| FR-IDN-02 | Users authenticate with a password and receive an expiring session. |
| FR-IDN-03 | Admins can create, disable, re-enable and delete users. |
| FR-IDN-04 | Every request resolves to a typed user, device or service principal. |
| FR-IDN-05 | Users can change their password and revoke their sessions. |
| FR-IDN-06 | Organizations provide membership and owner/admin/member roles. |
| FR-IDN-07 | Family households provide adult/child/guest membership and notebooks. |
| FR-IDN-08 | Account export and deletion cover identity-owned and user-authored data. |

## Devices

| ID | Requirement |
|---|---|
| FR-DEV-01 | A device can pair with a user account through a short-lived code. |
| FR-DEV-02 | Device credentials are scoped, revocable and stored as hashes. |
| FR-DEV-03 | Devices declare capabilities, platform and app version. |
| FR-DEV-04 | Consent is explicit per event type and can be withdrawn. |
| FR-DEV-05 | Event ingestion validates schema, timestamp, scope and rate limits. |
| FR-DEV-06 | Host sensors emit system, hardware, process, network and activity events. |
| FR-DEV-07 | Push delivery supports FCM and a no-push mode. |
| FR-DEV-08 | Access providers resolve LAN, Tailscale, Cloudflare and custom URLs. |
| FR-DEV-09 | Device insights produce daily rollups, summaries and trends. |
| FR-DEV-10 | Admins can inspect devices, events, consent and command history. |

## Agents

| ID | Requirement |
|---|---|
| FR-AGT-01 | Built-in chat and curator agents are registered from configuration. |
| FR-AGT-02 | Markdown profiles define primary agents and subagents. |
| FR-AGT-03 | The native loop supports tool calls, parallel safe calls, retries and budgets. |
| FR-AGT-04 | Runs persist events, messages, todos, questions and cancellation state. |
| FR-AGT-05 | Schedules trigger agent runs with stored inputs. |
| FR-AGT-06 | Subagents run with bounded depth, count and timeout. |
| FR-AGT-07 | Agent mailboxes support durable agent-to-agent messages. |
| FR-AGT-08 | Workflows support durable steps, retries and status. |
| FR-AGT-09 | The agent plane provides directory, routing and lifecycle health. |

## Tools

| ID | Requirement |
|---|---|
| FR-TOL-01 | Every tool declares a typed input model, output model and metadata. |
| FR-TOL-02 | Tool names are qualified as `namespace.verb`. |
| FR-TOL-03 | The registry supports discovery, versioning and agent-scoped views. |
| FR-TOL-04 | Policy applies allow, deny and ask decisions with obligations. |
| FR-TOL-05 | The executor redacts secrets, audits calls and enforces approvals. |
| FR-TOL-06 | Domain packs cover web, workspace, shell, sandbox, knowledge, database and VIRA core. |
| FR-TOL-07 | MCP tools can be consumed from external servers. |
| FR-TOL-08 | Domain MCP servers expose the same packs over stdio. |

## Knowledge

| ID | Requirement |
|---|---|
| FR-KNW-01 | Knowledge items have scope, kind, status, confidence and provenance. |
| FR-KNW-02 | Search merges knowledge, uploaded documents and episodic memory. |
| FR-KNW-03 | Users can upload, list and delete RAG documents. |
| FR-KNW-04 | Memory supports store, retrieve, summarize, compact and export. |
| FR-KNW-05 | Consolidation promotes, merges or deprecates durable facts. |
| FR-KNW-06 | Feedback and usage signals affect ranking. |
| FR-KNW-07 | Embedding backends are configurable and degrade to lexical ranking. |

## Execution

| ID | Requirement |
|---|---|
| FR-EXE-01 | A workspace is a durable host directory owned by a user or organization. |
| FR-EXE-02 | A sandbox is an isolated execution environment attached to a workspace. |
| FR-EXE-03 | Sandboxes support create, run, stream, install, archive and restore. |
| FR-EXE-04 | Storage supports local filesystem and S3-compatible backends. |
| FR-EXE-05 | Execution paths are validated against workspace and sandbox roots. |
| FR-EXE-06 | Platform-specific sandbox features degrade with a clear error. |

## Integrations

| ID | Requirement |
|---|---|
| FR-INT-01 | LLM providers include Ollama, OpenAI-compatible and Anthropic-compatible APIs. |
| FR-INT-02 | Model selection and usage accounting are configuration-driven. |
| FR-INT-03 | Plugins declare permissions and register tools, routes, sensors or agents. |
| FR-INT-04 | Generated tools and agents require explicit approval before use. |
| FR-INT-05 | Notifications support local and push delivery modes. |
| FR-INT-06 | Update checks read release metadata without changing installed code. |
| FR-INT-07 | Provider failures return typed, retryable errors. |

## Operations

| ID | Requirement |
|---|---|
| FR-OPS-01 | Durable jobs have leases, retries and dead-letter handling. |
| FR-OPS-02 | A worker processes jobs, retention and rollups. |
| FR-OPS-03 | Backup and restore cover the database and configured artifacts. |
| FR-OPS-04 | Alerts report operational anomalies without leaking secrets. |
| FR-OPS-05 | Scaling brokers support database-backed and external queue modes. |
| FR-OPS-06 | The outbox publishes committed events with retries. |
| FR-OPS-07 | Maintenance commands are safe to run while the API is live. |

## API, CLI and Web

| ID | Requirement |
|---|---|
| FR-API-01 | All server capabilities are available through versioned HTTP APIs. |
| FR-API-02 | Errors use one stable envelope with code, message and correlation ID. |
| FR-API-03 | Long-running work uses polling or server-sent events. |
| FR-API-04 | The OpenAPI document is generated and contract-tested. |
| FR-API-05 | The CLI exposes doctor, setup check and config migration. |
| FR-API-06 | The web console covers chat, operations, devices, knowledge and settings. |
| FR-API-07 | The SDK exposes stable component and plugin contracts. |

## User journeys

### First run

1. Operator starts the container.
2. Setup page creates the first admin.
3. Server initializes the database and default policies.
4. Admin optionally adds an LLM provider and connects a device.

### Chat with tools

1. User sends a message.
2. API creates a run and starts the agent loop.
3. Agent receives a filtered tool catalog.
4. Tool calls pass policy, approval and audit.
5. Run events stream to the client.
6. Final answer and usage are persisted.

### Device event to insight

1. Device sends a signed event batch.
2. Ingestion validates schema, consent and scope.
3. Event is stored and published on the event plane.
4. Insight rollups update daily summaries.
5. User asks for a summary and the agent calls the insight tool.

### Knowledge capture

1. User uploads a document or asks the agent to remember a fact.
2. Knowledge validates scope and deduplicates content.
3. Embeddings are stored behind the vector port.
4. Search merges knowledge, documents and memory.
5. Citations and provenance remain attached to results.

## Non-goals

- No cross-server agent federation.
- No public multi-tenant SaaS control plane.
- No built-in cloud account.
- No automatic installation of host dependencies inside a container.
