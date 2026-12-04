# Component integration — target framework design

Status: implemented — component integration and legacy removal complete
Last updated: 2026-12-03
Related: [Kernel rewrite](kernel-rewrite.md), [Agent orchestrator migration](agent-orchestrator-migration.md), [Tooling architecture](../architecture/tooling.md)

This document defines how every framework capability becomes a first-class
component of the supervised kernel, how components reach each other, and how the
HTTP API is generated from them. It is the target design for removing the
remaining legacy wiring.

The kernel rewrite itself is already live:

- `KernelHost` owns boot and process lifecycle.
- `ComponentSupervisor` owns component lifecycle, ordering and drain.
- `vira.platform.events` is the only event plane.
- Agents run on `AgentPlane` with an indexed directory and epoch-scoped scheduler.
- Policy, desired state, operation journal and cancellation scopes exist.

What remains legacy is the way **domain services are packaged and wired**:
`ViraModule`, `AgentOrchestratorModule`, direct `ToolRegistry` access, global
knowledge/memory entry points and route modules that reach into the host object.

## Implementation status

The first slice is implemented:

| Piece | Location | State |
|---|---|---|
| Public SDK | `vira/sdk/` | implemented |
| Manifest v2 types | `vira/core/component_manifest.py`, `vira/sdk/manifest.py` | implemented |
| Capability resolver + scoped view | `vira/core/capabilities.py` | implemented |
| Capability-aware start order | `vira/platform/kernel/graph.py`, `vira/platform/kernel/supervisor.py` | implemented |
| Service/tool/route conformance | `vira/tests/platform/test_sdk_conformance.py` | passing |
| Kernel graph conformance | `vira/platform/kernel/conformance.py` | duplicate capabilities, route collisions and requirement versions |
| Supervisor epochs/quotas | `vira/platform/kernel/supervisor.py` | per-start epochs and manifest task quotas |
| First service conversion | `vira/knowledge/rag/component.py` | implemented and started by `KernelHost`; atomic ingestion and true cosine scoring |
| Tool plane service | `vira/tools/core/service.py` | implemented and started by `KernelHost` |
| Tool providers | `vira/api/kernel_integration/tools.py` | started before agents |
| Tool-plane conformance | `vira/tests/platform/test_sdk_conformance.py` | passing |
| Tool registry ownership | `vira/tools/core/registry.py` | duplicate rejection, owner-scoped removal and explicit replace |
| Tool ports | `vira/sdk/ports/tools.py` | `ToolCatalogPort`, `ToolInvokePort` |
| Port-only agent toolbox | `vira/agent/tooling/toolbox.py` | live catalog-port path |
| Knowledge service | `vira/knowledge/component.py` | implemented; REST routes use scoped service get/list/delete/revisions |
| Memory service | `vira/knowledge/memory/component.py` | scoped store/retrieve/summarize/compact, deterministic digest |
| Insights service | `vira/devices/insights/component.py` | implemented; rollups and long-window event loading |
| Context-service ports | `vira/sdk/ports/{knowledge,memory,insights}.py` | implemented |
| Service parity tests | `vira/tests/platform/test_service_phase11.py` | passing |
| Agent runtime service | `vira/agent/service.py` | implemented |
| Legacy orchestrator module | deleted | replaced by `AgentService` |
| PlaneRegistry | deleted | `AgentService` control methods |
| Device service | `vira/devices/core/component.py` | implemented |
| Ingestion service | `vira/devices/core/component.py` | implemented |
| Workflow service | `vira/agent/orchestration/workflow_component.py` | implemented; validated DAG definitions and durable step state |
| Job service | `vira/operations/jobs/component.py` | durable queue with worker lease enforcement |
| Sensor components | `vira/api/kernel_integration/sensors.py` | built-ins use injected ingestion publisher |
| Device/workflow/job tests | `vira/tests/platform/test_service_phase13.py` | passing |
| API route providers | `vira/api/route_provider.py`, `vira/api/route_plane.py` | implemented |
| Kernel control API | `vira/api/routes/kernel.py` | implemented |
| Control API tests | `vira/tests/platform/test_kernel_control_api.py` | passing |
| Core route provider | `vira/api/routes/core.py` | auth, chat, runs, memories and operations |
| Core request models | `vira/api/models.py` | shared by app and providers |
| Core route helpers | `vira/api/responses.py` | redaction, errors and chat errors |
| Native health/logger | `vira/api/system_services.py` | implemented |
| Plugin SDK | `vira/sdk/plugin.py` | public plugin surface |
| Plugin manager | `vira/integrations/plugins/manager.py` | moved out of platform |
| Plugin trust/quotas | plugin manifest + manager | hash verification and task quota |

The RAG routes still call the existing module functions; route-provider
conversion belongs to Phase 14. The component, port and capability path is
proven and the route can be switched without changing RAG logic.

The tool plane now has one authority:

- `service.tool` owns the registry, executor, catalog, policy and audit path;
- each domain pack is a `tool_provider` component with a `tool.catalog`
  dependency;
- the host starts tools and providers before the orchestrator loads agents;
- the orchestrator and agent runtime receive the tool service instead of
  constructing a registry;
- sandbox, MCP and plugin tools register through the same service.

The live agent toolbox resolves names, descriptors, actions and versions
through `ToolCatalogPort`. It does not read the registry and fails loudly if a
tool port is missing or a listed tool has no spec.

The context services now have one authority each:

- `service.knowledge` owns the configured knowledge store and read/write ports;
- `service.memory` owns the `MemoryManager` and emits memory events;
- `service.insights` owns device summaries, daily rollups and fleet reports;
- the orchestrator receives the memory service instead of constructing a
  second manager;
- the orchestrator declares `memory` and `knowledge.read` requirements, so the
  services start before agent loading.

The agent runtime is now a native service component:

- `service.agent_runtime` owns LLM, memory, tool and approval wiring;
- it provides `agent.control` and `agent.runtime`;
- `AgentService` implements the agent control methods directly, replacing
  `PlaneRegistry`;
- `vira/modules/core/agent_orchestrator.py` and `PlaneRegistry` are deleted;
- the API prefers `kernel.agent_service` with a temporary fallback for tests
  that still construct an `agent_orchestrator` double.

`HealthModule` and `LoggerModule` were replaced by native `service.health` and
`service.logger` components. `ViraModule`, `ModuleManager`, `HostModuleView`,
`ModuleComponent` and the `vira/modules/` package are deleted.

Devices, sensors, workflows and jobs are now supervised services:

- `service.device` and `service.ingestion` wrap the device domain with ports;
- workflow execution is exposed by `service.workflow`;
- durable jobs are exposed by `service.jobs`;
- built-in and plugin sensors are components and publish through the injected
  local ingestion dispatcher, preserving device provenance;
- the host registers all of them and starts them in dependency order.

Proactive schedules still live inside `AgentService`.

The modular HTTP surface is now composed from route-provider components:

- `route_plane.py` creates one component per modular route module;
- `create_app` includes provider routers when the host has a route plane and
  keeps the legacy builder path for lightweight test kernels;
- `/api/v1/kernel/*` exposes health, components, capabilities, operations,
  rollback and event metrics;
- the shared event stream manager now lives in `vira/api/streams.py` so both
  the app and route providers use the same fan-out state.

The core route closures were moved out of `create_app` into `route.core`:

- `routes_core.py` owns auth, chat, conversations, runs, memories, diagnostics,
  config, health, metrics and operations routes;
- request models live in `core_models.py`;
- shared redaction/error helpers live in `core_helpers.py`;
- `create_app` now handles middleware, static files, database init, event
  forwarding and provider composition only;
- lightweight test kernels still use the direct core-router fallback.

The host starts 26 route providers, including `route.core`.

---

## 1. Target outcome

```text
HTTP API / CLI / SDK / plugins
          |
          v
   API route providers        thin transport
          |
          v
   service component ports    explicit contracts
          |
          v
   kernel planes              events, policy, lifecycle, control, agents, tools
          |
          v
   adapters                  SQLite, Postgres, Ollama, MCP, sandbox, storage
```

One rule:

> No component imports another component's implementation. Components talk
> through versioned ports, events or capability lookups.

At the end of this design:

- every domain capability is a component or a tool provider;
- every service has a narrow port and a component wrapper;
- the API is composed from route-provider components;
- plugins use only `vira.sdk`;
- `ViraModule`, `ModuleManager`, `AgentOrchestratorModule`, `AgentRegistry`,
  `EventRouter`, `RuntimeScheduler`, `PlaneRegistry` and the legacy `EventBus`
  compatibility methods are deleted;
- `vira/platform/kernel/` contains the supervisor, planes and host only.

---

## 2. Principles

| Principle | Consequence |
|---|---|
| Kernel is control plane, not domain logic | Domain services live in their packages, wrapped as components |
| One owner per state | No service owns agent state and another owns the agent index |
| Narrow contexts | A component receives ports, never the kernel or a generic service locator |
| Capability-based composition | Dependencies are `capability@version`, not Python imports |
| Hot path stays data-plane only | Dispatch, routing and tool lookup are O(1) or bounded |
| Fail-closed boundaries | Events, tools, routes and lifecycle operations are authorized |
| Versions everywhere | Component, port, event, tool and API versions are explicit |
| One extension mechanism | Plugins, generated code and built-ins use the same component contract |
| API is a client | Routes call service ports; they never reach into kernel internals |
| Delete, don't shim | Old paths are removed after parity tests pass, not kept forever |

---

## 3. Component taxonomy

The existing `kind` field is extended into a small set of component families.
Each family uses the base `Component` lifecycle and adds a typed extension
protocol.

| Kind | Extension | Provides | Examples |
|---|---|---|---|
| `service` | `ServiceComponent` | one or more service ports | `auth`, `storage`, `device`, `workflow`, `api` |
| `agent` | `AgentComponent` | agent capabilities and event subscriptions | chatbot, analyst |
| `tool_provider` | `ToolProviderComponent` | qualified tools | `web`, `workspace`, MCP server |
| `knowledge` | `KnowledgeComponent` | knowledge read/write/search ports | SQLite knowledge, vector backend |
| `memory` | `MemoryComponent` | memory store/retrieve/compact ports | scoped memory, vector memory |
| `sensor` | `SensorComponent` | sensor readings and events | hardware, filesystem |
| `device` | `DeviceComponent` | device registry and ingestion | local device, remote endpoint |
| `workflow` | `WorkflowComponent` | workflow definitions and runs | morning brief, ingestion pipeline |
| `policy` | `PolicyComponent` | policy decisions or approvals | approval service |
| `route_provider` | `RouteProviderComponent` | HTTP routes and schemas | `/api/v1/agents`, `/api/v1/knowledge` |
| `module` | compatibility only | temporary migration bridge | deleted at the end |

A single implementation may provide more than one capability (for example, a
device service can provide registry and ingestion ports), but the manifest must
declare each capability explicitly.

---

## 4. Manifest v2

Manifest v2 turns today's free-form `provides` list into a typed capability
contract.

```python
@dataclass(frozen=True)
class Capability:
    name: str                 # "knowledge.search"
    version: int = 1          # port/contract version
    kind: str = "port"        # port | tool | event | route | agent
    optional: bool = False

@dataclass(frozen=True)
class Requirement:
    capability: str
    version: str = ">=1,<2"
    optional: bool = False

@dataclass(frozen=True)
class Manifest:
    id: str
    kind: str
    version: str
    api_version: int
    provides: tuple[Capability, ...]
    requires: tuple[Requirement, ...]
    permissions: tuple[str, ...]
    config_schema: dict
    state_version: int
    produces_events: tuple[EventContract, ...]
    consumes_events: tuple[EventContract, ...]
    routes: tuple[RouteContract, ...]
    quotas: QuotaSpec
    trust: str
```

Rules:

- `id` is stable and namespaced: `service.knowledge`, `toolprovider.web`,
  `agent.chatbot`, `route.knowledge`.
- `version` follows semver for components and tools.
- `api_version` protects the component protocol itself.
- `provides` and `requires` are capabilities, not Python module names.
- `routes` is only present for `route_provider`.
- `trust` is a hash/signature for plugin or dynamically generated code.

The supervisor validates:

- unique capability ownership;
- required capability versions;
- dependency cycles;
- route prefix collisions;
- event contract compatibility;
- config against schema;
- quota and permission declarations.

---

## 5. Component context v2

The context stays narrow, but it becomes capability-oriented.

```python
@dataclass(frozen=True)
class ComponentContext:
    component_id: str
    config: Mapping[str, Any]          # immutable snapshot
    events: EventPort                  # publish/subscribe with epoch
    policy: PolicyPort                 # decide(capability, resource)
    state: StatePort                   # component-scoped durable state
    scope: CancellationScope           # tasks and quotas
    logger: Logger
    metrics: MetricsPort
    clock: ClockPort
    services: CapabilityResolver       # only declared requirements
    secrets: SecretsPort
```

`CapabilityResolver` is not a service locator:

```python
resolver.require("knowledge.read", version=1) -> KnowledgeReadPort
resolver.optional("llm.call") -> LLMPort | None
```

If a requirement was not declared in the manifest, resolution fails at start.
No component receives the host, the supervisor, the registry or another
component instance.

---

## 6. Lifecycle and update model

The existing lifecycle is kept:

```text
discovered -> validated -> starting -> running -> draining -> stopped
                         \-> failed -> quarantined
```

Additions:

- **Epochs**: every start/update gets a new epoch. Routes, agent records and
  tool-provider entries carry the epoch they were created under.
- **Drain contract**: a draining component accepts no new work; in-flight work
  either finishes or is cancelled by its scope.
- **Quotas**: `max_tasks`, `max_queue`, `max_concurrent_calls`,
  `max_event_rate`, `max_memory_mb` declared in the manifest.
- **Health**: every component returns readiness, liveness and detail.
- **Update transaction**: validate new manifest, resolve capabilities, start new
  instance, swap routing snapshot, retire old instance after its epoch drains.
- **Rollback**: a failed update restores the previous desired state and records
  the operation journal entry.

No global stop-the-world update is allowed.

---

## 7. The service plane

Every domain service becomes a `service` component with a port.

### 7.1 Port pattern

```python
class KnowledgePort(Protocol):
    async def search(self, query: KnowledgeQuery,
                     principal: Principal) -> list[KnowledgeHit]: ...
    async def write(self, item: KnowledgeItem,
                    principal: Principal) -> str: ...

class KnowledgeComponent(ServiceComponent):
    manifest = Manifest(id="service.knowledge", ...)
    async def start(self, ctx): ...
    async def stop(self): ...
    def port(self) -> KnowledgePort: ...
```

The supervisor exposes the port through a capability resolver, not by handing
out the component instance.

### 7.2 Service inventory

| Service | Ports | Current code to absorb |
|---|---|---|
| `service.auth` | `AuthPort`, `PrincipalPort` | `vira/identity/auth/` |
| `service.account` | `AccountPort` | `vira/api/account_export.py` |
| `service.organization` | `OrganizationPort` | `vira/identity/organizations/` |
| `service.storage` | `StoragePort` | `vira/execution/storage/`, `vira/execution/workspace/` |
| `service.device` | `DevicePort`, `IngestionPort`, `ConsentPort` | `vira/devices/core/` |
| `service.tool` | `ToolCatalogPort`, `ToolInvokePort` | `vira/tools/` |
| `service.knowledge` | `KnowledgeReadPort`, `KnowledgeWritePort` | `vira/knowledge/` |
| `service.memory` | `MemoryPort` | `vira/knowledge/memory/` |
| `service.rag` | `RagPort` | `vira/knowledge/rag/` |
| `service.insights` | `InsightsPort` | `vira/devices/insights/` |
| `service.llm` | `LLMPort` | `vira/integrations/llm/` |
| `service.workflow` | `WorkflowPort`, `JobPort` | `vira/agent/orchestration/workflow.py`, `vira/operations/jobs/` |
| `service.agent_runtime` | `AgentRuntimePort` | `vira/agent/runtime/`, `vira/agent/` |
| `service.api` | `ApiPort` | `vira/api/` |
| `service.plugin` | `PluginPort` | `vira/integrations/plugins/`, `vira/platform/plugins.py` |

### 7.3 Repository adapters

Persistence stays behind ports:

```text
service.knowledge
  -> KnowledgeRepositoryPort
       -> SqliteKnowledgeRepository
       -> PostgresKnowledgeRepository
       -> MemoryKnowledgeRepository
```

Services own their schema and migrations. The host runs registered migrations in
component order. No service writes into another service's tables.

---

## 8. Event plane integration

Events remain the data plane between services and agents.

### 8.1 Contract ownership

Each component declares event contracts:

```python
EventContract(
    event_type="knowledge.written",
    version=1,
    required_fields=("item_id", "scope"),
    producer="service.knowledge",
)
```

The contract registry is per deployment, built from manifests at boot. Unknown
events are rejected in strict mode.

### 8.2 Event rules

- Domain events are facts: past tense, immutable, versioned.
- Commands are requests: `*.requested`, handled by exactly one owner.
- A command result is a separate event: `*.completed` / `*.failed`.
- Non-durable events do no database work on the publish path.
- Durable events go through the outbox before delivery.
- Consumers use idempotency keys and `handle_idempotently`.
- Subscriptions are component-scoped and removed on stop.
- Event authorization uses capabilities, not event-type strings alone:
  `event.publish.knowledge.written`, `event.subscribe.knowledge.*`.

### 8.3 Event flow example

```text
sensor.filesystem
  -> file.created
  -> service.ingestion validates and persists
  -> knowledge.ingestion.requested
  -> workflow.ingest_document
  -> service.knowledge.write
  -> knowledge.written
  -> service.rag.indexes
  -> rag.indexed
```

---

## 9. Tool plane

The tool registry becomes a service, not a global singleton.

### 9.1 Components

- `service.tool` owns the catalog, invocation and audit.
- `tool_provider` components own tool implementations and versions.
- MCP servers are tool providers behind an adapter.
- Built-in domain packs, generated tools and plugin tools all use the same
  provider contract.

```python
class ToolProvider(Protocol):
    manifest: ToolProviderManifest
    async def tools(self) -> list[ToolDescriptor]: ...
    async def invoke(self, name: str, arguments: dict,
                     context: ToolContext) -> ToolEnvelope: ...
```

### 9.2 Invocation path

```text
agent / API / workflow
  -> ToolInvokePort.invoke(name, args, principal, run)
  -> policy decision (capability + resource + risk)
  -> approval if required
  -> quota / cancellation scope
  -> provider (local or MCP)
  -> audit record
  -> ToolEnvelope
```

No caller imports `ToolRegistry` or `ToolExecutor`.

### 9.3 Catalog

The catalog is an index, not a registry:

- index by namespace, capability, tag and alias;
- shortlist bounded by prompt budget;
- version-aware;
- provider health affects availability;
- hot add/remove updates the index in O(1) per event lookup.

---

## 10. Agent plane

The live `AgentPlane` becomes the only agent runtime.

### 10.1 Components

- `service.agent_runtime` owns LLM, memory, knowledge, tool and approval ports.
- `agent.*` components are loaded from definitions or code.
- `AgentDirectory`, `AgentRouter`, `AgentScheduler` are kernel plane services.
- The scheduler tracks every direct task and every re-entrant event task, so
  `pending()`, `drain()` and `cancel()` account for all in-flight work rather
  than only the latest task per agent.
- The API talks to `AgentControlPort`, not an orchestrator module.

### 10.2 Runtime ports

```python
AgentRuntimePort:
  llm: LLMPort
  tools: ToolInvokePort
  memory: MemoryPort
  knowledge: KnowledgeReadPort
  policy: PolicyPort
  approvals: ApprovalPort
  events: EventPort
  scope: CancellationScope
```

### 10.3 Agent definition flow

```text
config / markdown / plugin
  -> definition store
  -> AgentService.validate
  -> AgentPlane.update or add
  -> new epoch
  -> route snapshot swap
  -> old runs drain
```

The agent definition record is a domain object; the component is the running
instance. Versioned definitions are independent of Python modules.

### 10.4 Deletions

- `vira/modules/core/agent_orchestrator.py`
- `vira/agent/orchestration/registry.py` (keep only shared enums during migration)
- `vira/agent/orchestration/router.py`
- `vira/agent/orchestration/scheduler.py`
- `PlaneRegistry`
- `HostModuleView`

---

## 11. Knowledge, memory, RAG and insights

These are services with explicit ports, not package globals.

### 11.1 Knowledge

- `KnowledgeReadPort`: search, get, list, explain.
- `KnowledgeWritePort`: write, supersede, deprecate, promote.
- `KnowledgeAdminPort`: rebuild index, stats, retention.
- Scopes: user, organization, agent role, conversation.
- Writes publish `knowledge.*` events.
- Consolidation and promotion are workflows/jobs.

### 11.2 Memory

- `MemoryPort`: store, retrieve, delete, compact, summarize.
- Scope is mandatory: user, agent, conversation, type.
- Vector index is an adapter, not a global.
- Retrieval pipeline is a component with a bounded budget.

### 11.3 RAG

- `RagPort`: index, search, delete.
- Backends: SQLite FTS, vector store, external.
- Indexing is event-driven and idempotent.

Current implementation: `service.rag` owns ingestion, listing, search and
deletion. Ingestion embeds every chunk before writing, then inserts the
document and chunks in one transaction, so an embedding failure leaves no
partial document. Vector scoring uses true cosine similarity and returns zero
for zero-norm or different-dimension vectors, which keeps model changes from
silently comparing incompatible embeddings.

### 11.4 Insights

- `InsightsPort`: query, aggregate, roll up.
- Rollups are jobs, not request-path work.
- Device events feed insights through the event plane.

Current implementation: `refresh_daily()` deletes rows inside the refreshed
window before rebuilding, so deleted or retained-out events cannot leave stale
`insight_daily` rows. The raw event loader covers up to 180 days so a 90-day
report can compare its full previous window. Reports remain event-derived;
`insight_daily` is the durable rollup for daily endpoints and fleet summaries.

---

## 12. Device and sensor plane

- `service.device` owns device records, credentials, consent and access.
- `service.ingestion` validates, deduplicates, persists and publishes device
  events.
- `sensor.*` components own polling/watchdog loops and publish through the
  ingestion port, not directly to the bus.
- Local sensors use the same ingestion path as remote devices.
- Sensor components declare event types, intervals and quotas.
- Device credentials are authenticated by the API/device surface and never
  trusted from payloads.

---

## 13. Workflow and job plane

- `service.workflow` owns definitions, runs, steps and resume.
- `service.jobs` owns durable queued work, retries and dead letters.
- Workers claim with an `owner` lease; completion/failure is accepted only by
  the worker that still holds the lease, so a reclaimed stale job cannot be
  finished twice.
- Workflow steps invoke agent/tool/knowledge ports.
- Every step is idempotent and recorded.
- Cancellation propagates through component scopes.
- Proactive schedules are job definitions, not a separate scheduler.
- Workflows can be plugin-provided `workflow` components.

---

## 14. API plane

The API becomes a composition of route-provider components.

### 14.1 Route provider contract

```python
class RouteProviderComponent(ServiceComponent):
    manifest: Manifest            # includes routes
    def router(self) -> APIRouter: ...
```

A route provider declares:

- prefix and API version;
- auth dependency (`public`, `user`, `admin`, `device`);
- request/response schemas;
- required service ports;
- idempotency and rate-limit rules;
- event-stream endpoints.

### 14.2 API composition

```text
vira/api/app.py
  -> create FastAPI
  -> install middleware, auth, errors, correlation
  -> resolve route_provider components from supervisor
  -> include routers
  -> serve OpenAPI
```

`vira/api/app.py` becomes small. Domain route modules remain as route-provider
implementations but only call service ports.

Current implementation: `create_app` uses `kernel.route_plane` when present and
otherwise calls `build_route_plane` once; there is no second hard-coded router
list. Error responses use one `{detail, error:{code,message,correlation_id}}`
contract, and `X-Correlation-ID` is echoed on every response. See
`vira/tests/api/test_http_edge.py`.

### 14.3 Route map

Public data plane:

```text
/api/v1/auth            /api/v1/account
/api/v1/conversations   /api/v1/chat/runs
/api/v1/agents          /api/v1/tools
/api/v1/knowledge       /api/v1/memory
/api/v1/rag             /api/v1/insights
/api/v1/devices         /api/v1/workflows
/api/v1/schedules       /api/v1/plugins
/api/v1/storage         /api/v1/organizations
/api/v1/events/stream
```

Kernel control plane:

```text
/api/v1/kernel/health
/api/v1/kernel/components
/api/v1/kernel/components/{id}
/api/v1/kernel/plan
/api/v1/kernel/apply
/api/v1/kernel/operations
/api/v1/kernel/operations/{id}/rollback
/api/v1/kernel/events
/api/v1/kernel/metrics
/api/v1/kernel/policy
/api/v1/kernel/plugins
```

### 14.4 API rules

- Routes never touch `kernel.*`, databases or registries directly.
- Every handler receives typed ports through dependencies.
- Error envelope is stable: `{detail, error: {code, message, correlation_id}}`.
- Idempotency keys are enforced at the route/service boundary.
- OpenAPI is generated from component route contracts.
- The web UI is just an API client; it is out of scope for this design.

---

## 15. Plugin and SDK design

### 15.1 Public SDK

```text
vira/sdk/
  __init__.py
  component.py       Component, Manifest
  context.py         ComponentContext, ports
  ports/             events, policy, tools, agents, knowledge, memory, llm
  testing.py         contract test harness
  plugin.py          PluginBase
```

Plugins must never import `vira.platform.kernel.*` internals or `vira.platform.*`.

### 15.2 Plugin package

```text
my-plugin/
  vira-plugin.json
  plugin.py
  components/
    tools.py
    routes.py
```

`vira-plugin.json`:

```json
{
  "id": "acme.forecast",
  "version": "1.0.0",
  "api_version": 1,
  "entrypoint": "plugin:Plugin",
  "permissions": ["toolprovider.register", "events.publish.acme.*"],
  "requires": [{"capability": "service.tool", "version": ">=1,<2"}],
  "trust": "sha256:..."
}
```

### 15.3 Plugin lifecycle

```text
discover -> verify manifest/trust -> check permissions
         -> load in isolated scope -> validate components
         -> start components -> running
         -> drain -> unload
```

- Hot reload is optional and versioned.
- A failed plugin start is rolled back; other plugins keep running.
- Plugins receive quotas and cancellation scopes.
- Dynamic code never receives the host, supervisor or raw registry.

### 15.4 SDK tools

```text
vira plugin new acme.forecast
vira plugin test .
vira plugin pack .
vira plugin inspect .
```

The test harness runs manifest validation, lifecycle, policy and contract tests
without booting the whole server.

---

## 16. Target package layout

```text
vira/platform/kernel/
  host.py
  supervisor.py
  component.py
  manifest.py
  lifecycle.py
  scope.py
  controller.py
  state.py
  events/
  policy.py
  agents/
  tools/

vira/sdk/
  ...

vira/services/
  auth/ account/ organizations/ storage/
  devices/ workflows/ jobs/
  tools/ knowledge/ memory/ rag/ insights/
  agent_runtime/ api/ plugins/

vira/domain/            # shared typed models only
vira/adapters/          # sqlite, postgres, ollama, mcp, sandbox, vector
vira/api/               # app bootstrap + route providers
vira/integrations/plugins/           # plugin host/loader, not SDK
```

Existing domain packages can remain in place during migration and move under
`vira/services/` only when their component boundary is stable. Moving files is
not the goal; removing hidden coupling is.

---

## 17. Performance model

| Path | Budget |
|---|---|
| Event dispatch lookup | O(1) by event type |
| Agent routing lookup | O(1) by event type |
| Tool lookup | O(1) by qualified name; bounded catalog search |
| Publish path locks | none; immutable snapshot |
| Non-durable event DB work | zero |
| API request overhead | one port call plus policy where required |
| Component update | routing swap under 5 ms |
| Boot | under 2 s excluding model/network |
| Logging | no per-event INFO |

The API must not become a second orchestration layer. It validates transport,
resolves the principal, calls one service port and returns.

---

## 18. Migration plan

Each phase is independently releasable and keeps the server green.

### Phase 9 — SDK and contracts

- Add `vira/sdk/` with component, manifest, context, ports and testing helpers.
- Add manifest v2 alongside v1.
- Add capability resolver and port lookup to the supervisor.
- Add contract tests and a plugin conformance suite.
- No domain behavior changes.

Exit: a sample service/tool/route component passes the SDK suite.

### Phase 10 — Tool plane

- Create `service.tool` with catalog, invoke and audit ports.
- Convert built-in packs, generated tools, MCP servers and plugin tools to
  `tool_provider` components.
- Move agents to `ToolInvokePort`; delete direct `ToolRegistry` access.
- Delete the global registry path from the agent runtime.

Exit: parity for every tool; tool add/remove/update is live; no caller imports
`ToolRegistry` or `ToolExecutor`.

### Phase 11 — Knowledge, memory, RAG and insights

- Add service components and ports for each.
- Move globals (`get_store`, database calls) behind adapters.
- Convert API routes to call ports.
- Publish/consume knowledge and memory events.

Exit: services start/stop independently; no domain module imports another
service's implementation.

### Phase 12 — Agent runtime service

- Create `service.agent_runtime`; move LLM, memory, knowledge, tool and approval
  ports into it.
- Move agent loading, definitions and profiles into `AgentService`.
- Delete `AgentOrchestratorModule`, `PlaneRegistry`, old registry/router/
  scheduler modules and `HostModuleView`.
- Agent CRUD uses the control plane plus the definition store.

Exit: no module manager, no orchestrator module, agents fully supervised.

### Phase 13 — Devices, sensors, workflows and jobs

- Componentize device, ingestion, consent, sensor, workflow and job services.
- Route sensor events through ingestion.
- Replace proactive scheduler with job/workflow definitions.
- Add durable resume and cancellation tests.

Exit: all device and workflow paths use components and ports.

### Phase 14 — API plane

- Convert each route module into a `route_provider` component.
- Shrink `vira/api/app.py` to bootstrap and composition.
- Add `/api/v1/kernel/*` control routes.
- Generate OpenAPI from route contracts.
- Add API conformance tests for every public surface.

Exit: no route imports kernel internals or domain implementations.

### Phase 15 — Plugins and legacy deletion

- Rewrite plugin loading around `vira.sdk` components.
- Add trust, quotas, hot reload and a compatibility policy.
- Delete `ViraModule`, `ModuleManager`, legacy `EventBus` compatibility methods,
  `kernel.*` facade access from routes and the remaining bridge adapters.
- Update docs, tests and baselines.

Exit: the deletion map below is empty.

---

## 19. Deletion map

| Old design | New owner | Phase |
|---|---|---|
| `ViraModule`, `ModuleManager` | `Component`, `ComponentSupervisor` | 12–15 |
| `AgentOrchestratorModule` | `service.agent_runtime` + `AgentPlane` | 12 |
| `AgentRegistry` | `AgentDirectory` | 12 |
| `EventRouter` | `AgentRouter` component | 12 |
| `RuntimeScheduler` | `AgentScheduler` | 12 |
| `PlaneRegistry` | `AgentControlPort` | 12 |
| `HostModuleView` | component registry API | 12 |
| global `ToolRegistry` / `ToolExecutor` | `service.tool` + providers | 10 |
| `vira.knowledge.get_store` globals | `KnowledgePort` + adapters | 11 |
| direct `database.*` calls in routes | service repositories | 11–14 |
| `vira/api/app.py` monolith | route-provider composition | 14 |
| `PluginContext.register_*` internals | `vira.sdk` component registration | 15 |
| legacy `EventBus` methods | event-plane API only | 15 |
| `kernel.*` route access | ports and control API | 14 |

---

## 20. Testing strategy

Every phase adds:

- contract tests for manifests, ports and versions;
- parity tests against the old path before deletion;
- lifecycle tests for start, drain, update, remove and rollback;
- chaos tests for failed start, slow subscriber, full queue, cancellation;
- policy tests for every new capability;
- API conformance tests for status, errors, idempotency and auth;
- performance gates for event, agent, tool and API paths;
- plugin conformance tests using only `vira.sdk`.

Definition of done for the full migration:

- a component can be added, updated, restarted and removed live;
- no component receives the host, registry or another component instance;
- no API route imports a domain implementation or database module;
- a plugin can add a tool, route, sensor, agent or workflow using only the SDK;
- old paths are deleted, not wrapped;
- performance budgets still pass;
- docs describe only the new design.

---

## 21. Risks and controls

| Risk | Control |
|---|---|
| Migration stalls with permanent adapters | deletion map and phase exit criteria |
| Ports become a service locator | declared requirements + capability resolver |
| API becomes a second orchestration layer | route providers may call one port only |
| Plugin ecosystem breaks | SDK versioning and conformance suite |
| Hot update loses work | epochs, drain, cancellation scopes |
| Hidden DB coupling | repository ports and imports check |
| Performance regression | gates per phase |
| Big-bang rewrite | one service plane at a time |

---

## 22. First implementation slice

When implementation starts, do not begin with the API. Start with the contract
that every later phase depends on:

1. `vira/sdk` with `Component`, `Manifest` v2, `ComponentContext` and
   `CapabilityResolver`.
2. A conformance test that starts a dummy service, tool provider and route
   provider under the existing supervisor.
3. Convert one low-risk domain — `insights` or `rag` — to a service component
   and prove parity.
4. Then move to the tool plane, because agents, knowledge and API all depend on
   it.

That slice proves the component boundary before the larger services are touched.


## Phase 15 result

The final cleanup is implemented:

- `ViraModule`, `ModuleManager`, `ModuleComponent`, `HostModuleView` and the
  `vira/modules/` package are deleted.
- Health and event logging are native services (`service.health`,
  `service.logger`).
- The plugin manager moved to `vira/integrations/plugins/manager.py`.
- `vira/sdk` exposes the public plugin surface.
- Plugin manifests support `trust: sha256:<hex>` and `quotas`; the manager
  verifies entrypoint hashes and enforces `max_tasks`.
- Plugin reload, enable/disable and dependency ordering remain supported.
- Legacy `EventBus` state accessors and callback-style unsubscribe are removed;
  subscribers use subscription IDs and public `subscriber_count`,
  `pending_events` and `max_queue_size`.
- `agent_orchestrator` fallbacks are removed from the API, plugin manager and
  setup checks.
- `kernel.modules_dir` and `kernel.sensors_dir` are removed from configuration
  and the schema.
- The old `EventRouter`, `RuntimeScheduler` and module-manager paths are deleted.

Remaining optional work is not a legacy path: embedding storage, cross-process
brokers, richer plugin sandboxing and distributed worker execution.
