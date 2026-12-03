# Kernel Phase 0 — baseline, inventory and frozen contract

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 0 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

This phase changes no runtime behavior. It records the current kernel, freezes
the component contract and makes future improvements measurable.

## Baseline

Environment: Linux, Python 3.14.6, current `main` implementation.

Commands:

```bash
python3 scripts/kernel_bench.py
python3 scripts/kernel_boot_bench.py
python3 -m pytest vira/tests -q
```

Recorded results:

| Metric | Value |
|---|---|
| Event bus, 2,000 events × 9 subscribers | 43,386 events/s |
| Event deliveries | 390,476 deliveries/s |
| Dispatch p50 / p95 / p99 | 26.0 / 44.2 / 45.7 ms |
| Router lookup, 200 agents × 2,000 | 6.51 µs/lookup |
| Router lookups | 153,560/s |
| Kernel boot (temp DB, no scheduler) | 1.873 s |
| Full suite | 586 passed, 251 subtests |

The p50/p95 values are end-to-end from first publish to handler completion, not
handler execution time. They include queue batching and `asyncio.gather`.

Important readings from the baseline:

1. **The router scans every agent per event.** `EventRouter._route_message`
   calls `registry.find_by_event`, which is O(agents). This grows with the number
   of agents and is the first target for the O(1) index.
2. **Event dispatch creates one task per subscriber per event.** The event bus
   gathers callbacks per event. It is fast for small fan-out but allocates
   proportionally to deliveries.
3. **Boot is under 2 s** excluding model load. The rewrite must not regress this.
4. **A wildcard logging subscriber is always present.** Every event also goes
   through `log_event`, which is a fixed per-event cost.

## Kernel responsibility inventory

| Responsibility | Current code | Callers | Hot path? |
|---|---|---|---|
| Boot/lifecycle | `kernel/kernel.py` | `run.py`, API | Boot/stop |
| Config | `ConfigManager` | kernel, modules, orchestrator | Boot (cached reads) |
| Event bus | `kernel/event_bus.py` | dispatcher, API, agents, devices | Yes |
| Event dispatch | `kernel/event_dispatcher.py` | API, kernel, agents | Yes |
| Event pipeline | `kernel/event_pipeline.py` | dispatcher | Yes |
| Outbox | `kernel/outbox.py` | dispatcher/worker | Durable events |
| State/checkpoints | `kernel/state_manager.py` | kernel | Boot/periodic |
| Scheduler | `kernel/scheduler.py` | kernel, agents | Periodic |
| Security ACL | `kernel/security_manager.py` | dispatcher | Publish |
| Metrics | `kernel/metrics_manager.py` | kernel, dispatcher | Per event |
| Context | `kernel/context_manager.py` | kernel, agents | Per run |
| Service registry | `kernel/service_registry.py` | kernel, modules | Boot |
| Module manager | `kernel/module_manager.py` | kernel | Boot/stop |
| Device platform | `kernel/device_*`, `devices/` | kernel, API, ingestion | Event ingestion |
| Agent orchestrator | `modules/core/agent_orchestrator.py` | kernel | Boot/run |
| Agent registry/router | `agent_orchestration/` | orchestrator, API | Per event |
| Agent runtime | `agent_runtime/runtime.py` | agents | Per run |
| API | `api/app.py` | server | Per request |

## Caller map

The rewrite must account for these imports and call sites:

```text
run.py
  -> Kernel, kernel.boot(), kernel.stop()

vira/api/app.py
  -> kernel.dispatcher.publish, kernel.event_bus, kernel.config_manager
  -> kernel.agent_orchestrator, kernel.device_service, kernel.ingestion_service
  -> kernel.security_manager, kernel.get_status

vira/modules/core/*
  -> ViraModule, kernel.service_registry, event bus, scheduler

vira/agent/orchestration/*
  -> EventBus, AgentRegistry, RuntimeScheduler, AgentRuntime

vira/devices/core/*
  -> event bus, dispatcher, device services

vira/agent/runtime/runtime.py
  -> LLMManager, ToolExecutor, ContextManager, MemoryManager
  (no kernel import, but constructed by the orchestrator)

scripts/*
  -> Kernel/doctor/benchmark entry points
```

Frozen rule: after Phase 7, no caller imports internals such as
`kernel._state`, `registry._agents`, `tool_executor._registry` or
`tool_executor._policy`.

## Current lifecycle findings

- Module/agent start order is implicit boot order.
- `BaseAgent.initialize/start/stop` exists, but no formal state machine or drain.
- Agent definitions reload at the start of a run; in-flight runs keep their
  loaded object but there is no epoch or drain contract.
- A failed module start is logged and the boot continues; partial start is not
  reconciled.
- There is no desired-state store or operation journal.
- Event subscriptions are added/removed with no epoch or quiescence.

These become Phase 1–4 work.

## Frozen component contract

Phase 0 freezes the public contract. Implementation lands in Phase 1.

### Kinds

`module`, `agent`, `sensor`, `tool_provider`, `workflow`, `policy`, `device`.

### Manifest

```text
id: str
kind: one of the kinds
version: semver
api_version: int
provides: list[str]        # capabilities, events, tools
requires: list[Requirement] # id + version range, optional
permissions: list[str]     # capabilities requested from policy
state_version: int
config_schema: dict
produces_events: list[str]
consumes_events: list[str]
trust: hash/signature for dynamic code
```

### Protocol

```python
class Component(Protocol):
    manifest: Manifest
    async def validate(self) -> None: ...
    async def start(self, ctx: ComponentContext) -> None: ...
    async def drain(self, deadline_seconds: float) -> None: ...
    async def stop(self) -> None: ...
    def health(self) -> Health: ...
```

### States

```text
discovered -> validated -> starting -> running
                              |           |
                              v           v
                           failed      draining -> stopped
                              |
                              +-> quarantined
```

Only `running` receives events. `draining` accepts no new work and must finish
or cancel in-flight work before `stop`.

### Component context

The context is deliberately narrow:

```text
config       read-only snapshot
policy       decide(capability, resource)
events       publish/subscribe with epoch
state        component-scoped store
logger       component-scoped
health       report(readiness, detail)
clock        monotonic time
```

No component receives the kernel object or a service registry.

### Public imports after cutover

```text
vira.api.kernel_host.KernelHost
vira.core.component.Component
vira.core.component.ComponentContext
vira.core.component_manifest.Manifest
vira.platform.kernel.health.Health
vira.platform.events.EventBus
```

Old imports will be removed in Phase 7.

## Hot-path rules frozen for the rewrite

- Event dispatch uses an immutable `event type -> subscribers` snapshot.
- Publish never takes a global lock.
- The router never scans the agent registry per event.
- No DB work per non-durable event.
- No per-event INFO logging; the wildcard logging subscriber is removed or put
  behind TRACE.
- Bounded per-subscriber queues; overflow policy is explicit.
- Policy decisions are cached or precomputed for internal events.

## Phase 0 exit

- Baseline scripts exist and run.
- Results recorded above.
- Kernel responsibilities and callers inventoried.
- Component kinds, manifest, protocol, states and public imports frozen.
- No runtime behavior changed.

## Phase 1 entry criteria

1. Add the contract modules and a supervisor that can start/stop dummy
   components.
2. Do not integrate with the live kernel yet.
3. Add contract tests for state transitions, dependency order, cycles and
   partial-start rollback.
4. Keep the baseline scripts green.
