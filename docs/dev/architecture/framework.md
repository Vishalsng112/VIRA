# VIRA Framework — Developer Documentation

> **V**irtual **I**ntelligent **R**untime **A**gent framework  
> An async, event-driven AI kernel for building context-aware autonomous agents.

For a generated, always-current view of the components and wiring, see the
[Framework map](framework-map.md).

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Boot Sequence](#boot-sequence)
3. [Event Standard (Kernel Events)](#event-standard-kernel-events)
4. [Agent Specification](#agent-specification)
5. [Sensor Specification](#sensor-specification)
6. [Memory Schema](#memory-schema)
7. [Workflow Schema](#workflow-schema)
8. [Config Reference](#config-reference)
9. [LLM Providers](#llm-providers)

---

## Architecture Overview

![Project Screenshot](../../assets/VIRA_architecture.png)

For the target high-level and low-level design, persistence boundaries,
database selection guidance, and migration plan, see
[SYSTEM_DESIGN.md](./system-design.md).

---

## Boot Sequence

When `python run.py` is executed, the kernel boots in this exact order:

| Step | State | What happens |
|------|-------|--------------|
| 1 | `LOADING_CONFIG` | `ConfigManager` reads `config.yaml` |
| 2 | `STARTING_PLATFORM` | Event plane, state manager, scheduler, metrics and context start |
| 3 | device platform | Server-local device, ingestion and credential services initialise |
| 4 | `STARTING_SERVICES` | Tool, agent, knowledge, memory, insights, RAG, health and logger services start |
| 5 | `LOADING_PLUGINS` | Plugin directory scanned |
| 6 | `STARTING_API` | HTTP route-provider components start |
| 7 | `STARTING_SENSORS` | Enabled sensors start as supervised components |
| 8 | `RUNNING` | `kernel.ready` event published; API server starts |

---

## Event Standard (Kernel Events)

All events in VIRA share a single structure, defined in `vira/kernel/events/contracts.py`.

### Event dataclass

```python
@dataclass
class Event:
    type: str                          # dot-namespaced string, e.g. "sensor.hardware.state"
    data: Any                          # dict payload — structure depends on event type
    source: str = "kernel"             # component that created the event
    kind: EventKind = DOMAIN           # DOMAIN | COMMAND | SYSTEM
    priority: EventPriority = NORMAL   # LOW | NORMAL | HIGH | CRITICAL
    event_id: str = uuid4()            # stable identity for retries/idempotency
    correlation_id: str = uuid4()      # links related events across the system
    causation_id: Optional[str]        # event that caused this event
    timestamp: float = time.time()     # Unix timestamp (seconds)
    durable: bool = False              # persist through the SQLite outbox
    verified: bool = False             # set by producers that have authenticated the source
```

### Event naming convention

Events follow a **`domain.entity.action`** pattern:

| Namespace | Examples | Emitted by |
|-----------|----------|------------|
| `sensor.*` | `sensor.hardware.state`, `sensor.system.state` | Sensors |
| `kernel.*` | `kernel.ready`, `kernel.shutdown` | Kernel |
| `agent.*` | `agent.registered`, `agent.response` | `service.agent_runtime` |
| `user.*` | `user.message`, `user.activity` | User-activity sensor / API |
| `fs.*` | `fs.file.created`, `fs.file.modified`, `fs.file.deleted` | FileSystemSensor |
| `workflow.*` | `workflow.started`, `workflow.completed`, `workflow.failed` | `service.workflow` |
| `memory.*` | `memory.stored`, `memory.retrieved` | `service.memory` |
| `tool.*` | `tool.invoked`, `tool.result` | `service.tool` |

### Priority levels

| `EventPriority` | Value | When to use |
|----------------|-------|-------------|
| `LOW` | 0 | Background metrics, periodic logs |
| `NORMAL` | 1 | Default for all sensor readings |
| `HIGH` | 2 | User-triggered actions |
| `CRITICAL` | 3 | Security violations, kernel errors, OOM signals |

### Publishing an event

```python
# Through the host dispatcher (policy, outbox and metrics)
await kernel.dispatcher.publish(Event(
    type="user.message",
    data={"text": "Hello", "session_id": "abc123"},
    source="api",
    priority=EventPriority.HIGH
))

# Convenience dict form
await dispatcher.publish_dict("sensor.cpu.spike", {"cpu_pct": 92.4}, source="hardware_sensor")
```

Durable state changes set `durable=True`. The dispatcher records those events
in the SQLite outbox before delivery. The kernel retries pending outbox rows
after restart. High-frequency sensor telemetry remains non-durable by default.
Commands use `kind=EventKind.COMMAND` and are checked against command
permissions before they are accepted.

Consumers that update durable state should use
`vira.platform.consumers.handle_idempotently` so a retried event is applied once per
consumer. Operational status is available from `/api/v1/system/health`, `/api/v1/system/metrics`,
`/api/v1/system/sensors`, and `/api/v1/system/events/lag`.

## Agents and tools

Agents are registered with versioned metadata independent of their in-memory
instances. Capabilities carry input and output schemas, and subscribed event
types determine routing. Agent definitions are stored in SQLite and can be
enabled, disabled, or unregistered through the authenticated `/api/v1/agents` API.

Agent modules must match `agent_policy.allowed_modules` in `config.yaml`.
By default only agents listed in the startup `agents:` configuration are loaded.
Set `agent_policy.load_persisted_agents: true` to also load durable definitions
from SQLite; a persisted definition then replaces a configured agent with the
same `agent_id` or `(name, module, class)` identity, and a disabled persisted
definition stays disabled. This is what makes prompt edits and rollbacks from
`/api/v1/agents` survive a restart. The allow-list is still enforced before
importing any agent module.

Tool execution goes through `ToolExecutor`, which checks both the tool's
declared actions and the central security manager before execution. Every
attempt is recorded in SQLite with the request, result, status, permission
decision, duration, agent ID, and correlation ID. Recent records are
available from `/api/v1/tools/calls`.

## Conversations, runs, memory, and context

Conversations, messages, and agent runs are persisted in SQLite and scoped to
the authenticated user. Message creation accepts an `Idempotency-Key`, keeps
sequence ordering, correlation IDs, and run IDs, and exposes paginated history
through `/conversations/{conversation_id}/messages`. The `/api/v1/chat/runs` endpoint
creates a queued run, uses bounded persisted history, and records the assistant
message and final run status.

Memory is stored with user, agent, conversation, type, metadata, importance,
and expiry scope. Use `/memories` for explicit storage, filtered search, and
deletion. `MemoryManager` provides the same scoped operations to agents.
`ContextManager.assemble_context` bounds messages and memories before they are
sent to an LLM.

### Subscribing to events

```python
# Subscribe to a specific event type
subscription = event_bus.subscribe(
    "sensor.hardware.state", my_async_callback)

# Subscribe to all events (wildcard)
subscription = event_bus.subscribe_all(debug_logger)
await event_bus.unsubscribe(subscription)
```

---

## Agent Specification

Agents extend `BaseAgent` (`vira/agent/base.py`) and implement **`execute`**. The
old `think`/`plan`/`act`/`reflect` pipeline was removed; those names remain only
as non-required compatibility hooks and must not be used for new agents.

For multi-agent coordination, extend one of the architecture bases in
`vira/agent/architectures.py` (`SingleAgent`, `IndependentAgentSystem`,
`CentralizedAgentSystem`, `DecentralizedAgentSystem`, `HybridAgentSystem`, or the
runtime selector `AdaptiveAgentSystem`). See
[Agent architectures](agent-architectures.md).

### Required interface

```python
from vira.agent import BaseAgent
from vira.agent_orchestration.types import AgentCapability


class MyAgent(BaseAgent):
    name = "MyAgent"
    role = "my-agent"                 # stable knowledge scope, not the runtime id

    def __init__(self, runtime, **config):
        super().__init__(
            name=self.name,
            description="What this agent does in one sentence.",
            runtime=runtime,
            **config,
        )
        self._capabilities = [
            AgentCapability(
                name="do_something",
                description="Does the thing",
                input_schema={"text": "str"},     # optional JSON schema dict
                output_schema={"result": "str"},
            )
        ]
        # Declare which kernel events this agent handles
        self._subscribed_events = ["user.message", "sensor.hardware.state"]
        # Optional: run on an interval (seconds), set to None for event-only
        self._interval_seconds = None

    # ---- Mandatory method ----

    async def execute(self, request):
        """Handle one TaskRequest. Return a string, dict or TaskResult."""
        result = await self.call_tool("some_tool", text=request.message)
        return {"response": result}
```

`initialize()` rejects classes that do not override `execute`. `run_task` adds
lifecycle and error handling, per-task identity and return-value normalisation;
raise an exception to record a failed task, or return a `TaskResult` for control
over the error and duration fields.

### Task contract

```python
@dataclass
class TaskRequest:
    input: Any = None
    event: Any = None
    user_id: Optional[int] = None
    organization_id: Optional[str] = None
    conversation_id: Optional[str] = None
    device_id: Optional[str] = None
    run_id: Optional[str] = None
    history: List[Dict[str, Any]] = ...
    metadata: Dict[str, Any] = ...
    timeout: Optional[float] = None
    context: Any = None

@dataclass
class TaskResult:
    text: str = ""
    data: Dict[str, Any] = ...
    steps: List[Any] = ...
    tool_calls: int = 0
    stopped: str = "final"
    error: Optional[str] = None
    duration_ms: float = 0.0
    raw: Any = None
```

`request.message` returns the text from a dict `input` (`message`/`text`), or the
plain string input.

### Lifecycle hooks (optional)

`setup()`, `on_start()`, `on_stop()`, `on_error(request, error)`,
`before_run(request)` and `after_run(request, result)`.

### Agent lifecycle states

```
INITIALIZED → READY → RUNNING → READY
                              ↘ FAILED
                    → WAITING
                    → TERMINATED
```

### Registering an agent in config.yaml

```yaml
agents:
  - name: MyAgent
    module: my_package.my_agent       # Python import path
    class: MyAgent                    # Class name inside the module
    enabled: true
    config:
      some_param: value               # passed to the agent constructor
    subscribed_events:
      - "user.message"
```

### Sending events from inside an agent

```python
await self.send_event(
    event_type="agent.my_agent.result",
    data={"output": result},
    target_agent_ids=None            # None = broadcast; list of IDs = targeted
)
```

---

## Sensor Specification

All sensors extend `BaseSensor` (`vira/sensors/base_sensor.py`).

### Required interface

```python
class MySensor(BaseSensor):
    def __init__(self, interval: float, publisher):
        super().__init__(name="my_sensor")
        self._interval = interval
        self._publisher = publisher

    async def start(self) -> None:
        """Start the polling loop."""
        self._running = True
        asyncio.create_task(self._poll())

    async def stop(self) -> None:
        self._running = False

    async def read(self):
        """Read raw sensor data. Return a dict."""
        return {"value": 42}

    async def _poll(self):
        while self._running:
            data = await self.read()
            await self._publisher.publish(Event(
                type="sensor.my_sensor.state",
                data=data,
                source=self.name
            ))
            await asyncio.sleep(self._interval)
```

### Registering a custom sensor

```python
from vira.kernel.integration import SensorComponent, sensor_manifest

component = SensorComponent(
    sensor_manifest("my_sensor", ["sensor.my_sensor.state"]),
    lambda cfg, publisher: MySensor(
        interval=cfg.get("interval", 5.0), publisher=publisher),
    config={"interval": 5.0},
)
```

Then enable it in `config.yaml`:

```yaml
sensors:
  - name: my_sensor
    enabled: true
    interval: 5.0
```

---

## Memory Schema

`service.memory` is the single authority for memory: `MemoryService` wraps
`MemoryManager`, emits `memory.stored` / `memory.deleted` / `memory.compacted`
events, and exposes store, retrieve, summarize, delete and compact through the
`memory` capability. The manager has no parallel store registry; SQLite is the
persistent store and `memory_embeddings` provides optional vector candidates.

`summarize(user_id=...)` returns a deterministic, scoped digest ordered by the
database's importance/recency policy, capped by `max_items` and `max_chars`. It
never mixes users and returns an empty string for a user with no memories.

The in-process item contract is `MemoryItem` in `vira/memory/base.py`; persistent
memories are stored and scoped by `vira/auth/database.py` (user, agent,
conversation, type, importance, expiry).

```python
class MemoryItem(BaseModel):
    id: str                            # UUID
    content: str                       # text content of the memory
    embedding: Optional[List[float]]   # vector embedding for similarity search
    metadata: Dict[str, Any]           # tags, source, scope identifiers
    timestamp: datetime
    ttl: Optional[int]                 # seconds; None = no expiry
```

### Memory types

| Type | Lifetime | Use case |
|------|----------|----------|
| `short_term` | Minutes–hours | Current task context, recent messages |
| `long_term` | Indefinite | User preferences, learned patterns |
| `episodic` | Indefinite | Records of past events and agent actions |
| `semantic` | Indefinite | Facts, domain knowledge, distilled understanding |

---

## Workflow Schema

Defined in `vira/agent_orchestration/workflow.py`:

```python
class WorkflowStep(BaseModel):
    id: str                            # unique step identifier
    name: str                          # human-readable label
    agent_id: str                      # which registered agent to invoke
    input: Dict[str, Any] = {}         # static input; supports {{ context.key }} and {{ results.step_id }} placeholders
    depends_on: List[str] = []         # step IDs that must complete first (DAG edges)
    retry_policy: Optional[Dict] = None  # {"max_retries": 3, "delay": 1}
    compensation: Optional[str] = None  # step ID to invoke on failure (saga pattern)

class Workflow(BaseModel):
    id: str
    name: str
    steps: List[WorkflowStep]
    status: WorkflowStatus             # pending | running | completed | failed | cancelled
    context: Dict[str, Any] = {}       # shared context across all steps
    created_at: float
    completed_at: Optional[float]
```

`Workflow.validate_definition()` runs before persistence and rejects:

- empty workflows, duplicate step ids or self-dependencies;
- unknown dependency or compensation ids;
- dependency cycles;
- missing step name/agent id;
- negative or invalid retry values.

```python
await workflow_engine.create(wf, user_id=user_id)
await workflow_engine.start(wf.id)
```

### Example workflow

```python
from vira.agent_orchestration.workflow import Workflow, WorkflowStep

wf = Workflow(
    id="wf-001",
    name="file_analysis",
    context={"target_path": "/home/user/docs"},
    steps=[
        WorkflowStep(id="scan", name="Scan files", agent_id="scanner_agent_id"),
        WorkflowStep(
            id="summarize",
            name="Summarise findings",
            agent_id="summarizer_agent_id",
            depends_on=["scan"],
            input={"scan_result": "{{ results.scan }}"}
        ),
    ]
)

```

---

## Config Reference

Full `config.yaml` key reference:

```yaml
kernel:
  name: VIRA
  checkpoint_dir: ./data/checkpoints    # StateManager save location
  logs_dir: ./data/logs
  plugins_dir: ./vira/plugins           # scanned for plugin classes

auth:
  secret_key: "CHANGE_ME"              # random secret for session tokens
  session_cookie_name: "vira_session"
  session_max_age: 86400               # seconds (24h)
  database_url: "sqlite:///data/vira.sqlite3"

scheduler:
  tick_interval: 1.0                   # seconds between scheduler ticks

security:
  policy:                              # tool/agent/event policy
    default: deny

metrics:
  enabled: true
  retention_minutes: 60

sensors:                               # list of sensor configs
  - name: wayland_idle_sensor          # must match a registered factory name
    enabled: true
    interval: 5.0                      # polling interval in seconds

llm:
  default_model: "qwen3.5:9b"       # VIRA's final default local model choice
  models:
    - name: "local-llama"
      provider: "ollama"               # "ollama" | "openai" | "anthropic"
      model: "qwen3.5:9b"
      base_url: "http://localhost:11434"
      temperature: 0.8
      num_ctx: 16384
    - name: "gpt-4"
      provider: "openai"
      api_key: "${OPENAI_API_KEY}"     # resolved from env
      model: "gpt-4"
      max_tokens: 4096
      temperature: 0.7

agents:                                # auto-loaded agents
  - name: MyAgent
    module: my_package.my_agent
    class: MyAgent
    enabled: true
    config: {}
    subscribed_events: []

mcp_server:
  command: ["python", "-m", "vira.mcp.servers.web.server"]
  permissions: ["read", "write", "execute"]
```

---

## LLM Providers

VIRA supports three LLM backends via `vira/llm/`:

| Provider | Class | Config key | Auth |
|----------|-------|------------|------|
| Ollama (local) | `OllamaLLM` | `provider: "ollama"` | None — local HTTP |
| OpenAI | `OpenAILLM` | `provider: "openai"` | `api_key` in config or `$OPENAI_API_KEY` |
| Anthropic | `AnthropicLLM` | `provider: "anthropic"` | `api_key` in config or `$ANTHROPIC_API_KEY` |

VIRA ships configured for **`qwen3.5:9b`** through Ollama. This is the final default
model choice for the framework; install it with `ollama pull qwen3.5:9b`. Other
providers and models remain fully supported and can be selected explicitly.

The `LLMManager` selects the backend at runtime via `LLMFactory`. Agents call:

```python
response = await self.runtime.call_llm(self.agent_id, prompt)
```

The runtime resolves which model to use from the agent's config or falls back to `llm.default_model` in `config.yaml`.
