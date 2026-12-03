# Kernel Phase 8 — maturity and hardening

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 8 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 8 hardens the supervisor under failure and load: cancellation trees,
per-component quotas, bounded stops, audit review and a CI performance gate.

## Added

| File | Responsibility |
|---|---|
| `vira/platform/kernel/scope.py` | Parent/child cancellation tree and task quotas |
| `vira/platform/kernel/supervisor.py` | Per-component scopes cancelled on stop/rollback |
| `vira/platform/kernel/controller.py` | `audit`, `review` and `recover_interrupted` |
| `scripts/kernel_perf_gate.py` | Event, index, routing-swap and boot budgets |
| `vira/tests/platform/test_kernel_hardening.py` | Cancellation, quota, queue, slow-subscriber and audit tests |
| `vira/tests/platform/test_kernel_perf_gate.py` | Deterministic smoke test for the gate |
| `.github/workflows/tests.yml` | Runs the performance gate in CI |

## Cancellation trees

Every component start gets a `CancellationScope` in its `ComponentContext`:

```python
ctx.scope.spawn(coro)
child = ctx.scope.child("worker", max_tasks=4)
await ctx.scope.cancel(timeout=5)
```

- Cancelling a scope cancels children and every spawned task.
- Cancellation cascades from parent to child.
- Stop/rollback cancels the component scope after `stop()`, so background work
  cannot outlive a component.
- `max_tasks` turns excess work into a deterministic `QuotaExceeded` error.
- `ComponentSupervisor(max_tasks_per_component=N)` applies a quota to every
  component.

## Failure injection

`vira/tests/platform/test_kernel_hardening.py` covers:

- cancellation cascading through three scope levels
- quota rejection
- component background tasks cancelled on stop
- partial-start rollback cancelling tasks from already-started components
- slow subscriber stop with a bounded timeout
- full event queue drop accounting
- full agent queue dropping oldest events while the running task finishes
- agent update followed by removal during an in-flight run
- audit review, rollback and interrupted-operation recovery

## Audit and rollback

`KernelController` now provides:

```python
controller.audit(limit=100)          # newest-first operation records
controller.review(operation_id)      # status, actions, diff, rollback flag
controller.recover_interrupted()     # planned/running -> failed after restart
```

`review()` reports whether an operation can be rolled back. `rollback()` remains
a new, journaled operation, and the original operation is marked `rolled_back`.

## Performance gate

```bash
python3 scripts/kernel_perf_gate.py --quick
python3 scripts/kernel_perf_gate.py --json
python3 scripts/kernel_perf_gate.py --boot
```

Budgets:

| Metric | Default budget |
|---|---|
| Event throughput | ≥ 5,000 events/s |
| Agent index lookup | ≤ 25 µs |
| Routing swap | ≤ 50 ms |
| Boot (`--boot`) | ≤ 3 s |

Current full run:

```text
Event bus:    186,353 events/s, 1.49M deliveries/s
Agent index:  0.031 us/lookup with 200 agents
Routing swap: 0.029 ms
Gate:         ok
```

CI runs the quick gate with wider thresholds to stay robust on shared runners.

## Verification

```text
Hardening + gate tests: 11 passed
Full suite:             670 passed, 251 subtests
Performance gate:       ok
```

## Definition-of-done review

| Requirement | Evidence |
|---|---|
| Add/update/restart/remove live | Phase 5/6 lifecycle tests |
| No events to stopped/draining components | Directory removal before drain |
| In-flight work drained or cancelled | Agent and supervisor drain tests |
| Dependencies/versions validated | Manifest and graph tests |
| Desired state reconcilable | Controller reconcile and recovery tests |
| Unauthorized events/lifecycle denied | Policy and fail-closed event tests |
| Operations planned, idempotent, auditable, reversible | Journal, audit, review, rollback tests |
| Dispatch and boot budgets | `kernel_perf_gate.py` |
| No old kernel path | Phase 7 cutover |

## Follow-up

The live agent orchestrator was migrated onto `AgentPlane` after this phase; see
[Agent orchestrator migration](agent-orchestrator-migration.md).
