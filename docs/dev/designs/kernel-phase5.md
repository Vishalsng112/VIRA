# Kernel Phase 5 — modules, sensors and tools

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 5 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 5 connects the existing module, sensor and tool surfaces to the new
component contract. It is still isolated: `run.py`, the FastAPI app and the
legacy kernel remain authoritative until Phase 7.

## Added

| File | Responsibility |
|---|---|
| `vira/api/kernel_integration/modules.py` | `ModuleComponent`, `ModuleDependencies` and core module builders |
| `vira/api/kernel_integration/sensors.py` | `SensorComponent`, built-in sensor builders and contract registration |
| `vira/api/kernel_integration/tools.py` | `ToolProviderComponent` and versioned tool-pack manifests |
| `vira/api/kernel_integration/events.py` | `EventBusPort` and `LegacyEventPublisher` |
| `vira/api/kernel_integration/context.py` | Narrow component contexts backed by the new event plane |
| `vira/platform/kernel/supervisor.py` | Runtime `unregister_component` |
| `vira/platform/kernel/controller.py` | Runtime `register` and `unregister` with journaling |
| `vira/tests/platform/test_kernel_integration.py` | 12 focused integration tests |

## Modules

`ModuleComponent` wraps a `ViraModule` without exposing the kernel:

- a fresh module instance is created on every start, so restart picks up
  configuration changes;
- dependencies are injected through existing `set_*` methods from an explicit
  `ModuleDependencies` object;
- `initialize` and `start` run in order;
- a module that reports `_running = False` after start fails the component;
- async module health is refreshed during start and periodically in the
  background because the frozen `health()` contract is synchronous;
- `drain` is forwarded if the module implements it.

Core builders:

```python
health_module_component(deps)
logger_module_component(deps)
agent_orchestrator_component(deps)
```

The wrapper is a Phase 5 bridge. The classes still implement `ViraModule`; the
adapter is removed when Phase 7 deletes the legacy module manager.

### Direct kernel imports removed

The core modules and sensor modules no longer import the `vira.platform.kernel` package
root. They import the specific `module_manager` or `event_bus` module. No module
reads kernel globals; dependencies are explicit.

## Sensors

`SensorComponent` runs an existing sensor under the supervisor:

- the sensor keeps its own polling or watchdog loop;
- legacy `Event` objects are translated onto the new event plane by
  `LegacyEventPublisher`;
- event contracts are registered from `produces_events` before the first
  publish;
- restart creates a new sensor instance;
- removal stops the sensor and removes it from the supervisor.

Built-in sensors can be built directly from the same configuration shape the
legacy kernel uses:

```python
builtin_sensor_component(sensor_config, contracts=contracts)
builtin_sensor_components(kernel_config["sensors"], contracts=contracts)
```

Supported names: `hardware_sensor`, `process_sensor`, `network_sensor`,
`user_activity_sensor`, `wayland_idle_sensor`, `filesystem_sensor`.

Only enabled sensors are returned by `builtin_sensor_components`.

## Tool providers

Each domain pack becomes a `tool_provider` component:

```python
ToolProviderComponent(manifest, server_manifest, tools, registry)
tool_providers(registry)
```

The manifest declares:

- provider `version` from the domain `ServerManifest`;
- `provides` as every qualified tool name;
- `permissions` as the union of tool capabilities and declared tool
  permissions;
- kind `tool_provider`.

Lifecycle:

- `validate()` rejects empty packs and tools outside `provides`;
- `start()` registers the pack and rejects tools already registered by another
  provider;
- `stop()` unregisters only the tools this provider added;
- restart re-registers exactly once;
- health reports missing tools.

## Live lifecycle

- `ComponentSupervisor.unregister_component` stops and removes a component
  without stopping the host.
- `KernelController.register` registers a runtime component and records it as
  desired.
- `KernelController.unregister` stops, unregisters, journals the operation and
  removes it from desired state.

Tests cover live add, restart and remove for both a module and a sensor, plus
tool-provider registration and removal.

## Tests

`vira/tests/platform/test_kernel_integration.py` covers:

- module dependency injection and lifecycle
- module restart creating a fresh instance
- failed module start
- core module manifests
- live module add and remove
- sensor delivery on the new event plane
- sensor restart and unregister
- invalid sensor event types
- live sensor add and remove through the controller
- built-in sensor builders
- tool registration, restart and removal
- provider version, capabilities and tool declarations
- duplicate tool registration rejection
- all domain providers started and stopped

Result: `12 passed`. Full suite: `648 passed, 251 subtests`.

## Not in this phase

- no live host cutover; the legacy kernel boots the process
- modules still implement `ViraModule` behind an adapter
- agent registry, router and scheduler integration is Phase 6
- no tool-provider hot update by version; restart is the update mechanism
- no policy decision inside module sensors beyond the event-plane authorizer

## Phase 6 entry criteria

1. Port the agent registry, router and scheduler to the supervisor.
2. Make agents components with epoch-scoped runs and a drain contract.
3. Replace registry scans on the event path with an O(1) index.
4. Keep old runs alive while new definitions take effect.
5. Keep the legacy path authoritative until Phase 7 cutover.
