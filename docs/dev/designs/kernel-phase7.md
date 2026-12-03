# Kernel Phase 7 — cutover and legacy deletion

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 7 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 7 flips the process to the new host, consolidates on one event plane and
deletes the old kernel implementation.

## Added

| File | Responsibility |
|---|---|
| `vira/api/kernel_host.py` | `KernelHost`: process boot, composition, devices, sensors, plugins and health |
| `vira/platform/` | Shared services: config, state, scheduler, metrics, context, modules, plugins, outbox, consumers |
| `vira/tests/platform/test_kernel_host.py` | Boot, event compatibility and event round-trip tests |

## Removed

| Removed | Replacement |
|---|---|
| `vira/platform/kernel/kernel.py` | `vira/api/kernel_host.py` |
| `vira/platform/kernel/event_bus.py` | `vira/platform/events/` |
| `vira/platform/kernel/event_dispatcher.py` | `HostDispatcher` in `host.py` |
| `vira/platform/kernel/event_pipeline.py` | direct event-plane dispatch |
| `vira/platform/kernel/security_manager.py` | policy engine and event authorizer |
| `vira/platform/kernel/service_registry.py` | supervisor component registry |

Reusable process services moved out of `vira/platform/kernel/` into `vira/platform/`:

```text
vira/platform/config/manager.py       ConfigManager
vira/platform/context.py      ContextManager
vira/platform/observability/metrics.py      MetricsManager
vira/platform/modules.py      ViraModule, ModuleManager
vira/platform/plugins.py      PluginManager
vira/platform/scheduler.py    Scheduler
vira/platform/state.py        StateManager
vira/operations/outbox.py       OutboxPublisher
vira/operations/consumers.py    handle_idempotently
```

`vira/platform/kernel/` now contains the host, supervisor, component contracts, event
plane, policy adapter, controller, desired state, agent plane and integration
adapters.

## One event plane

`vira.platform.events` is now the only event implementation:

- `Event` includes the full kernel/provenance field set and `dict()` /
  `from_dict()` round-trip.
- `EventKind` and `EventPriority` live beside `Event`.
- `EventBus` keeps the compatibility surface used by existing producers
  (`subscribe`, `subscribe_all`, `unsubscribe`, `unsubscribe_all`,
  `pending_events`, `_max_queue_size`) while using copy-on-write snapshots and
  per-subscriber bounded queues.
- The host constructs the bus with permissive contracts and the policy
  authorizer, so live event types do not need pre-registration.
- The old dispatcher is replaced by `HostDispatcher`, which authorizes through
  the bus, writes durable events to the outbox and records metrics.

## Host boot

```text
LOADING_CONFIG
STARTING_PLATFORM      event bus, state, scheduler, metrics, context
device platform        server-local device, ingestion, credentials
LOADING_CORE_MODULES   HealthModule, LoggerModule, AgentOrchestratorModule
LOADING_PLUGINS
STARTING_SENSORS
RUNNING                kernel.ready published
```

Core modules are components in the supervisor. `HostModuleView` provides the
old module list/load API over the component registry. The API keeps its existing
`kernel.*` surface through `KernelHost`.

## Imports and call sites

- `run.py`, `scripts/export_openapi.py`, the API and tests now import
  `KernelHost`.
- All `vira.platform.kernel.event_bus` imports use `vira.platform.events`.
- `unsubscribe_all` is awaited at async call sites; the plugin cleanup path
  schedules the async removal.
- `security.default_permissions` was removed from `config.yaml`; policy is the
  authority.
- Docs and the good-first-issue backlog no longer point at deleted files.

## Tests

`vira/tests/platform/test_kernel_host.py` covers:

- real host boot with a temporary database and plugin directory
- core modules started as supervised components
- `kernel.ready` and health reporting
- legacy event-bus methods on the new bus
- `Event.dict()` / `from_dict()` round-trip

Result: `3 passed`. Full suite: `659 passed, 251 subtests`.

Post-cutover benchmarks:

```text
Event bus:    134,493 events/s, 1.21M deliveries/s
              p50 11.4 ms / p95 14.5 ms / p99 14.8 ms
Agent index:  0.03 us/lookup with 200 agents
Kernel boot:  1.872 s
```

The old Phase 0 scan measured 6.51 µs/lookup; the indexed directory removes the
per-event registry scan.

## Deliberate boundary

`AgentOrchestratorModule` remains a supervised module for the agent runtime,
MCP connections, workflows and proactive schedules, but its agents now run on
the Phase 6 `AgentPlane`. See
[Agent orchestrator migration](agent-orchestrator-migration.md).

## Phase 8 entry criteria

1. Migrate the live orchestrator to `AgentPlane`.
2. Add control-plane API routes for plan/apply/rollback and agent updates.
3. Add chaos tests for component failure and reconcile.
4. Re-benchmark dispatch, agent routing and boot against the Phase 0 baseline.
5. Remove any remaining compatibility surfaces once callers are migrated.
