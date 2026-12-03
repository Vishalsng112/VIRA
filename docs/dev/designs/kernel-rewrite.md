# Kernel rewrite — application supervisor

Status: Phases 0–8 implemented; live agent plane migrated
Last updated: 2026-12-03
Goal: replace the current kernel with a mature application supervisor that can
add, remove, restart and update components while running, without turning the
hot path into a control-plane bottleneck.

## 1. What “kernel” means here

The kernel is an **application supervisor**, not an OS kernel.

It owns:

- composition and boot
- component lifecycle
- dependency ordering
- event routing
- policy enforcement at boundaries
- health and audit
- reconciliation between desired and actual state

It does **not** own domain logic. Agents, tools, sensors, memory and devices are
components behind contracts.

## 2. Non-negotiable performance rules

The supervisor must never make event or agent execution slow.

| Rule | Budget |
|---|---|
| Event dispatch lookup | O(1) by event type; no registry scan |
| Publish path locks | none; immutable snapshot swap |
| Non-durable event DB work | zero per event |
| Policy work on hot path | precomputed decision or O(1) cache |
| Control-plane pause | routing swap under 5 ms |
| Boot | under 2 s excluding Ollama/model/network |
| Hot update | drain in background; no global stop-the-world |
| Logging | no per-event INFO logs; metrics are counters |
| Memory | bounded subscriber queues per component |

The current `EventRouter` resolves matching agents by scanning the registry on
every event. The new kernel must index `event type -> subscribers` once and
publish against a copy-on-write snapshot.

## 3. Target shape

```text
vira/platform/kernel/
  host.py            # composition root; boot/stop only
  supervisor.py      # lifecycle, drain, restart, update
  component.py       # Component protocol + context
  manifest.py        # id, version, kind, provides/requires, capabilities
  registry.py        # live components + dependency graph
  graph.py           # topological order, cycles, reverse shutdown
  lifecycle.py       # states and transition rules
  reconcile.py       # desired state -> actual state
  control.py         # plan/apply/rollback operations
  health.py          # liveness, readiness, degraded
  audit.py           # lifecycle and policy audit
  events/
    contracts.py     # versioned event schemas
    bus.py           # bounded queues and delivery
    dispatch.py      # O(1) subscription snapshot
    subscriptions.py # per-component subscriptions, epochs
  policy.py          # adapter to vira.security.policy
  state.py           # desired state + operation journal
```

`host.py` stays thin. It constructs services and starts the supervisor. It does
not route events, run agents or decide permissions.

## 4. Component contract

Every unit that can be changed at runtime implements one contract:

```python
class Component(Protocol):
    manifest: Manifest

    async def validate(self) -> None: ...
    async def start(self, ctx: ComponentContext) -> None: ...
    async def drain(self, deadline_seconds: float) -> None: ...
    async def stop(self) -> None: ...
    def health(self) -> Health: ...
```

Manifest:

```text
id, kind, version, api_version
provides: capabilities/events/tools
requires: components/events/capabilities with version ranges
permissions: capabilities requested from the policy plane
state_version: persisted-state schema
config_schema
event_contracts: produced/consumed
trust: hash/signature for dynamic code
```

Kinds: `module`, `agent`, `sensor`, `tool_provider`, `workflow`, `policy`.
The same supervisor handles all of them; their adapters differ.

## 5. Lifecycle state machine

```text
discovered -> validated -> starting -> running
                              |           |
                              v           v
                           failed      draining -> stopped
                              |
                              +-> quarantined
```

Rules:

- Only `running` receives events.
- `draining` rejects new work and finishes in-flight work until the deadline.
- `stopped` has no subscriptions, timers or tasks.
- `failed` is visible and does not take down the host.
- Transition operations are serialized per component.
- Global apply operations are serialized; hot path never takes that lock.

## 6. Epochs and quiescence

Every routing snapshot has an epoch.

- Publish reads the current immutable snapshot.
- Update builds the next snapshot, then swaps it atomically.
- Events accepted under epoch N complete against epoch N subscribers.
- A component being removed stops receiving epoch N+1 events immediately.
- Drain waits for its in-flight epoch N work, then unsubscribes.
- This gives deterministic hot updates without stopping the bus.

## 7. Desired state and reconciliation

Source of truth:

- `config.yaml` and runtime API produce **desired state**.
- The supervisor records **actual state**.
- `reconcile()` computes the diff and applies it.

This removes the current ambiguity between config, database and in-memory
registry.

```text
desired: component X version 2, enabled
actual:  component X version 1, running
plan:    validate v2 -> start v2 -> swap routing -> drain v1 -> stop v1
```

Every operation gets:

- operation id
- idempotency key
- plan
- status
- audit entries
- rollback point

## 8. Event plane contracts

- Versioned schemas; validated at registration, not per event.
- Producers and consumers declare event types.
- O(1) routing index; wildcard subscriptions pre-expanded.
- Bounded per-subscriber queues with explicit overflow policy.
- Delivery semantics documented: at-most-once for ephemeral, at-least-once for
  durable outbox events, idempotency required for side effects.
- Unauthorized events are denied, not marked and delivered.
- No per-event JSON serialization unless the event is durable.
- Metrics are atomic counters, not log lines.

## 9. Policy plane

The kernel enforces, the policy engine decides.

- Tool calls use the existing `security.policy`.
- Event publish/subscribe use event capabilities:
  `event.publish.<type>`, `event.subscribe.<type>` with user/device/org scope.
- Lifecycle operations require an admin capability:
  `kernel.component.load`, `kernel.component.update`, `kernel.policy.apply`.
- Dynamic code loading requires hash/signature verification and an approval.
- Fail-closed: denied events and commands never reach subscribers.

## 10. Control API

```text
GET  /api/v1/kernel/state
GET  /api/v1/kernel/components
GET  /api/v1/kernel/components/{id}/health
POST /api/v1/kernel/plan          # dry run
POST /api/v1/kernel/apply         # idempotent operation
GET  /api/v1/kernel/operations/{id}
POST /api/v1/kernel/operations/{id}/cancel
POST /api/v1/kernel/rollback/{operation_id}
```

Plan/apply is the only mutation path. No scattered “load this module now”
endpoints.

## 11. Rewrite strategy

The old kernel is not patched further except for critical security fixes. The
new supervisor is built beside it, integrated in order, then the old files are
deleted. No permanent compatibility layer.

### Phase 0 — Baseline and inventory (no behavior change)

- Record boot time, event dispatch latency, memory and test baseline.
- Inventory every kernel responsibility and its callers.
- Freeze the component kinds and public imports.
- Add a performance benchmark for dispatch and boot.

Exit: baseline committed as evidence; no code moved.

### Phase 1 — Contracts and supervisor core

- Add `component.py`, `manifest.py`, `lifecycle.py`, `graph.py`, `registry.py`.
- Implement the state machine and dependency ordering.
- Unit tests for transitions, cycles, reverse stop, start failure.
- No integration yet.

Exit: a supervisor can start/stop in-memory dummy components.

### Phase 2 — Event plane

- Add versioned contracts, O(1) subscription snapshot, bounded queues, epochs.
- Benchmark: 1,000 events/s dispatch with no registry scan.
- Replace the current router lookup with the new index behind tests.

Exit: dummy producers/subscribers pass ordering, overflow and epoch tests.

### Phase 3 — Policy and security plane

- Adapter to `vira.security.policy` for components and events.
- Lifecycle capabilities and audit.
- Fail-closed event delivery.
- Remove the remaining `SecurityManager` string ACL.

Exit: unauthorized events are not delivered; lifecycle requires admin.

### Phase 4 — State, desired state and control API

- Desired-state store, operation journal, plan/apply/rollback.
- Health/readiness/degraded reporting.
- Reconcile on boot.

Exit: kill a component, reconcile restores it; plan shows the diff.

### Phase 5 — Integrate modules, sensors and tools

- Port core modules to the component contract.
- Port sensor lifecycle and ingestion.
- Tool providers declare capabilities and version.
- Remove direct kernel globals from modules.

Exit: modules/sensors can be added, restarted and removed live.

### Phase 6 — Integrate agents and orchestration

- Port agent registry, router and scheduler to the supervisor.
- Agents become components with epoch-scoped runs.
- In-flight runs drain on update/removal.
- Remove registry scans from the event path.

Exit: update an agent definition live; old runs finish, new runs use the new
version.

### Phase 7 — Cutover and delete legacy

- Flip boot to the new host.
- Update imports across API, runtime, tests and scripts.
- Delete old kernel files, duplicate registries, old dispatcher and string ACL.
- Remove compatibility shims and old config keys.
- Update docs and baseline.

Exit: `vira/platform/kernel/` contains only the new supervisor; no old kernel code paths.

### Phase 8 — Maturity and hardening

- Chaos tests: kill during update, fail start, full queues, slow subscriber.
- Performance gates in CI.
- Per-component quotas and cancellation trees.
- Operation rollback and audit review.

Exit: sustained load, hot updates and failure injection are deterministic.

## 12. Integration order

1. Config and state
2. Event bus
3. Policy
4. Modules/sensors/tools
5. Agents/orchestrator/scheduler
6. API/control plane
7. Workflows/devices
8. Delete old kernel

This order keeps each phase testable and avoids a big-bang rewrite.

## 13. Deletion map

| Old | New | Deleted |
|---|---|---|
| `kernel/kernel.py` monolith | `host.py` + `supervisor.py` | Phase 7 |
| `EventDispatcher` / `EventRouter` scans | `events/dispatch.py` indexed snapshot | Phase 2/6 |
| `SecurityManager` string ACL | policy capabilities | Phase 3 |
| in-memory agent registry as authority | component registry + desired state | Phase 6 |
| scattered module start/stop | supervisor lifecycle | Phase 5 |
| duplicate config/DB/runtime state | reconcile loop | Phase 4 |
| old kernel tests/imports | component contract tests | Phase 7 |

## 14. Risks and controls

| Risk | Control |
|---|---|
| Rewrite slows event path | benchmark gate per phase; O(1) index; no locks |
| Hot update loses work | epochs, drain deadline, in-flight ledger |
| Partial start corrupts state | validate first, start transactionally, rollback |
| Dynamic code gains privilege | manifest permissions + admin approval + hash |
| Config/runtime drift | desired-state reconcile |
| Big-bang cutover | phase gates; old kernel deleted only at Phase 7 |
| Test coverage gap | contract, chaos and performance suites per phase |

## 15. Definition of a mature supervisor

The rewrite is complete when:

- components can be added, updated, restarted and removed without stopping the
  host;
- no event is delivered to a stopped or draining component;
- in-flight work is drained or explicitly cancelled;
- dependencies and versions are validated before start;
- desired state is reconcilable after restart;
- unauthorized events and lifecycle operations are denied;
- every operation is planned, idempotent, auditable and reversible;
- dispatch and boot stay within the performance budget;
- no legacy kernel path or compatibility shim remains.
