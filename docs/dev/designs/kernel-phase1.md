# Kernel Phase 1 — component contract and supervisor core

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 1 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 1 adds the supervisor core. It is **not integrated** with the live kernel
yet.

## Added

| File | Responsibility |
|---|---|
| `vira/core/component_manifest.py` | Frozen `Manifest` and `Requirement`, validation |
| `vira/core/component.py` | `Component` protocol, `ComponentContext`, `Health`, no-op ports |
| `vira/platform/kernel/lifecycle.py` | `State` enum and legal transitions |
| `vira/platform/kernel/graph.py` | Dependency resolution, missing dependency and cycle errors |
| `vira/platform/kernel/component_registry.py` | Component registry and manifest lookup |
| `vira/platform/kernel/supervisor.py` | Ordered start, drain, stop, health and partial-start rollback |

## Behavior

- Components are registered with a frozen manifest.
- Startup is dependency-first and deterministic.
- Missing required dependencies and cycles prevent any start.
- Optional missing dependencies are allowed.
- Start failure rolls back every component started so far, including the
  component that failed.
- Stop is reverse dependency order.
- Stop drains running components with a deadline before calling `stop`.
- Duplicate IDs and starting twice are rejected.
- Health reports lifecycle state and component health.

## Contract

```python
class Component(Protocol):
    manifest: Manifest
    async def validate(self) -> None: ...
    async def start(self, ctx: ComponentContext) -> None: ...
    async def drain(self, deadline_seconds: float) -> None: ...
    async def stop(self) -> None: ...
    def health(self) -> Health: ...
```

`ComponentContext` exposes only:

- component id
- read-only config
- event port
- policy port
- state port
- logger

It does not expose the kernel, service registry or private executor internals.

## Tests

`vira/tests/platform/test_kernel_supervisor.py` covers:

- manifest validation
- lifecycle transitions
- dependency-first start
- reverse-order stop and drain deadline
- missing dependency
- cycle detection
- optional dependency
- partial-start rollback
- duplicate registration
- double start
- health

Result: `13 passed`; full suite `599 passed, 251 subtests`.

## Not in this phase

- no live kernel integration
- no desired-state store or reconcile loop
- no control API or operation journal
- no event-bus replacement
- no policy integration
- no epochs or in-flight ledger

## Phase 2 entry criteria

1. Add the event plane: versioned contracts, O(1) subscription snapshot,
   bounded queues and epochs.
2. Benchmark 1,000 events/s without registry scans.
3. Keep the Phase 0 benchmark as the comparison point.
4. Do not replace the live event bus until the new plane passes ordering,
   overflow and epoch tests.
