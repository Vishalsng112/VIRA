# High-Level Design

Status: proposed

## System context

```mermaid
flowchart LR
    U[User browser] -->|HTTPS| API[VIRA API container]
    D[VIRA Companion device] -->|HTTPS events and commands| API
    C[CLI operator] -->|same image, command mode| API
    P[External plugin] -->|SDK or MCP| API
    L[LLM provider] <-->|chat and embeddings| API
    W[Worker container] -->|same image, worker mode| DB[(SQLite or PostgreSQL)]
    API --> DB
    API --> V[(Volumes: data, workspaces, storage)]
    W --> V
    API --> N[Optional push or update service]
```

## Modular monolith

The server is one deployable codebase with one runtime process boundary. Modules
are Python packages with explicit contracts. They do not call each other over
HTTP, do not share private tables and do not import each other's adapters.

```mermaid
flowchart TB
    subgraph Edge
        API[api]
        CLI[cli]
        WEB[web assets]
    end
    subgraph Orchestration
        OPS[operations]
        AGENT[agent]
    end
    subgraph Integration
        INT[integrations]
        TOOLS[tools]
    end
    subgraph Domain
        DEV[devices]
        KNW[knowledge]
        EXE[execution]
        IDN[identity]
    end
    subgraph Foundation
        PLAT[platform]
        SDK[sdk]
        SEC[security]
        CORE[core]
    end
    API --> OPS
    API --> AGENT
    API --> TOOLS
    API --> DEV
    API --> KNW
    API --> EXE
    API --> IDN
    API --> INT
    API --> SEC
    OPS --> AGENT
    OPS --> DEV
    OPS --> KNW
    OPS --> INT
    OPS --> PLAT
    AGENT --> TOOLS
    AGENT --> KNW
    AGENT --> EXE
    AGENT --> INT
    AGENT --> IDN
    AGENT --> SEC
    TOOLS --> DEV
    TOOLS --> KNW
    TOOLS --> EXE
    TOOLS --> IDN
    TOOLS --> SEC
    INT --> TOOLS
    INT --> DEV
    INT --> IDN
    DEV --> IDN
    DEV --> SEC
    DEV --> PLAT
    KNW --> IDN
    KNW --> PLAT
    EXE --> IDN
    EXE --> PLAT
    SEC --> IDN
    SEC --> PLAT
    IDN --> PLAT
    PLAT --> CORE
    SDK --> CORE
```

The implementation may use fewer arrows than this diagram. It may never use an
arrow in the opposite direction.

## Allowed dependency order

```text
core
  <- platform
  <- sdk
  <- identity
  <- security
  <- knowledge
  <- execution
  <- devices
  <- tools
  <- integrations
  <- agent
  <- operations
  <- evaluation
  <- api
  <- cli
```

`api` and `cli` are composition layers. They may import any lower layer. `web`
contains static assets and does not import Python modules.

## Composition root

The API process owns the composition root:

1. load configuration;
2. initialize logging and metrics;
3. open the database;
4. construct module services;
5. register components and event subscribers;
6. start lifecycle-managed components;
7. serve HTTP;
8. stop components in reverse order.

The composition root is the only place that knows all modules. It wires ports to
adapters and passes dependencies explicitly.

## Module contract

Every module exposes a small public surface:

```text
vira_server/<module>/
  contracts.py      typed requests, responses, protocols and errors
  service.py        application service that other modules may call
  component.py      lifecycle and capability registration, when applicable
  store.py          persistence owned by the module
  models.py         domain models
  policy.py         module-specific policy, when applicable
  adapters/         external implementations
```

Other modules import only `contracts.py`, `service.py` and `component.py`.
They never import `store.py`, `models.py`, `policy.py` or `adapters/` from
another module.

## Primary flows

### HTTP request

```mermaid
sequenceDiagram
    participant Client
    participant API as api
    participant Auth as identity
    participant Service as owning module
    participant Store as module store
    Client->>API: request
    API->>Auth: resolve principal
    Auth-->>API: typed principal
    API->>Service: application call
    Service->>Store: transactional read or write
    Store-->>Service: result
    Service-->>API: typed result or error
    API-->>Client: JSON or SSE
```

### Event flow

```mermaid
sequenceDiagram
    participant Producer
    participant Store
    participant Outbox
    participant Bus as platform events
    participant Consumer
    Producer->>Store: commit business state
    Store->>Outbox: enqueue event in same transaction
    Outbox->>Bus: publish committed event
    Bus->>Consumer: bounded delivery
    Consumer->>Store: idempotent handling
```

### Tool call

```mermaid
sequenceDiagram
    participant Agent
    participant Registry as tools registry
    participant Policy as security policy
    participant Executor as tools executor
    participant Tool
    Agent->>Registry: resolve qualified name
    Registry-->>Agent: tool contract
    Agent->>Policy: authorize action and resource
    Policy-->>Agent: allow, ask or deny
    Agent->>Executor: execute with typed context
    Executor->>Tool: invoke input model
    Tool-->>Executor: output model or typed error
    Executor-->>Agent: redacted result and audit record
```

### Agent run

```mermaid
sequenceDiagram
    participant API
    participant AgentService as agent service
    participant Runtime as agent runtime
    participant LLM as integrations llm
    participant Tools as tools
    participant Store as run store
    API->>AgentService: start run
    AgentService->>Store: create run
    AgentService->>Runtime: execute loop
    Runtime->>LLM: chat with tool schema
    LLM-->>Runtime: answer or tool call
    Runtime->>Tools: execute allowed tools
    Runtime->>Store: append events and messages
    Runtime-->>AgentService: final result
    AgentService->>Store: finalize run
    API-->>API: stream events or return result
```

## Data ownership

| Module | Owned data |
|---|---|
| identity | users, sessions, credentials, audit, organizations, households |
| devices | devices, consent, device events, commands, push tokens, insight rollups |
| agent | agent definitions, runs, run events, messages, todos, questions, schedules, mailbox, workflows |
| tools | tool catalog metadata, MCP server registry, tool call audit |
| knowledge | knowledge items, revisions, embeddings metadata, memory, RAG documents |
| execution | workspace metadata, sandbox metadata, storage object metadata |
| integrations | plugin registry, generated artifacts, LLM usage, update metadata |
| operations | jobs, leases, outbox, alerts, maintenance state |
| platform | component state, event subscriptions, configuration, metrics |

Modules may read another module's data only through its service or a declared
port. Cross-module SQL joins are prohibited.

## Runtime topology

The same image supports three modes:

| Mode | Command | Responsibility |
|---|---|---|
| API | `python -m vira_server api` | HTTP, SSE, composition root, in-process modules |
| Worker | `python -m vira_server worker` | durable jobs, retention, backups, rollups |
| CLI | `python -m vira_server <command>` | setup, doctor, migration, one-shot operations |

SQLite mode runs one API process. PostgreSQL mode may run multiple API and worker
containers behind a load balancer.

## Failure boundaries

- A failed LLM provider returns a typed integration error; it does not stop the
  API.
- A failed optional device sensor marks that sensor degraded.
- A failed job is retried and then dead-lettered.
- A failed tool call returns a structured tool error to the agent.
- A failed non-critical subscriber is isolated by its bounded queue.
- A failed migration stops startup before traffic is accepted.

## Design constraints

- One public Python package tree named `vira`.
- No module imports a higher layer.
- No cross-module private imports.
- No cross-module database writes.
- No comments used to explain unclear code.
- No host-specific assumption in the default container path.
