# Kernel Phase 4 — state, desired state and control API

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 4 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 4 adds desired state, an operation journal and a programmatic control API.
The live kernel still uses its legacy path; nothing in this phase is wired into
`run.py` or the FastAPI app.

## Added

| File | Responsibility |
|---|---|
| `vira/platform/kernel/state.py` | `DesiredState`, `DesiredComponent`, atomic JSON store, `Operation`, `OperationJournal` |
| `vira/platform/kernel/controller.py` | `KernelController`: plan, apply, rollback, reconcile, health |
| `vira/platform/kernel/supervisor.py` | Per-component start/stop/restart with dependency checks |
| `vira/tests/platform/test_kernel_controller.py` | Desired state, journal, plan/apply/rollback/reconcile and health tests |

## Desired state

`DesiredStateStore` is the source of truth for reconciliation. It stores:

```json
{
  "version": 3,
  "components": {
    "core.events": {
      "id": "core.events",
      "enabled": true,
      "version": "*",
      "config": {}
    }
  }
}
```

- Writes are atomic (`tempfile` + `fsync` + `os.replace`).
- Each save increments `version`.
- A corrupt file raises `StateError`; it is not silently replaced.
- `set_component` and `remove_component` are the only mutators.

## Operation journal

Every apply is recorded before it runs and updated after each outcome:

```text
planned -> running -> succeeded
                   -> failed
        rolled_back
```

Each operation records:

- kind (`apply`, `reconcile`, `rollback`)
- idempotency key
- status
- planned actions
- desired state before and after
- timestamps
- error and rollback result

`idempotency_key` returns the existing operation instead of applying twice.

## Control API

`KernelController` is the control surface:

```python
controller = KernelController(supervisor, store, journal)
controller.plan()                      # diff, no mutation
await controller.apply(desired)        # journaled, reversible
await controller.rollback(operation_id)
await controller.reconcile()           # applies desired state if it drifted
controller.health()                    # status, drift, failed
```

Plan rules:

- disabled or missing desired components are stopped in reverse dependency
  order;
- enabled components that are not running are started in dependency order;
- a version mismatch on a running component plans a restart;
- an unavailable requested version raises `PlanError` instead of pretending;
- desired components that are not registered raise `PlanError`.

Apply rules:

- one operation per apply;
- actions run in plan order;
- on failure, applied actions are inverted in reverse order and the operation is
  marked `failed` with rollback errors;
- successful applies persist desired state unless `persist=False`;
- `reconcile()` uses `persist=False` because desired state already exists.

Rollback rules:

- `rollback(operation_id)` applies the recorded `before` state as a new
  operation;
- the original operation is marked `rolled_back`.

## Health

`KernelController.health()` reports:

```text
status           healthy | degraded
desired_version
components       supervisor state + component health
drift            desired but not running, or version drift
failed           components reporting failed health
```

## Tests

`vira/tests/platform/test_kernel_controller.py` covers:

- desired-state round trip, version increments and removal
- corrupt state file
- journal persistence and idempotency keys
- start and stop plans in dependency order
- unknown component and version drift rejection
- successful apply and journaling
- partial apply rollback
- stop plan reverse order
- idempotent apply
- operation rollback restores the previous desired state
- reconcile after restart
- reconcile restores a stopped component
- health drift and recovery

Result: `14 passed`. Full suite: `636 passed, 251 subtests`.

## Not in this phase

- no live kernel integration
- no HTTP control routes (the controller is the programmatic control API)
- no scheduled reconcile loop
- no config/DB/runtime state reconciliation beyond component lifecycle
- no in-flight run ledger or epochs for agent runs

## Phase 5 entry criteria

1. Port core modules to the component contract behind the new supervisor.
2. Port sensor lifecycle and ingestion.
3. Tool providers declare capabilities and versions.
4. Remove direct kernel globals from modules.
5. Keep the legacy path authoritative until Phase 7 cutover.
