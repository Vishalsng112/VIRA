# Kernel Phase 2 — event plane

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 2 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 2 adds the new event plane. It is isolated; the live kernel still uses the
legacy bus.

## Added

| File | Responsibility |
|---|---|
| `vira/platform/events/contracts.py` | Versioned `Event`, `EventContract`, `ContractRegistry` |
| `vira/platform/events/subscriptions.py` | Copy-on-write subscription table and immutable snapshots |
| `vira/platform/events/dispatch.py` | Publish path, bounded queues, workers, drain and unsubscribe |
| `vira/platform/events/bus.py` | `EventBus` wrapper for the new plane |
| `vira/platform/events/__init__.py` | Public exports |
| `scripts/event_plane_bench.py` | Repeatable event-plane benchmark |

## Semantics

- Event types and versions must be registered in `ContractRegistry` by default.
- Required data fields are validated at the publish boundary.
- Publishing reads an immutable subscription snapshot; no global lock.
- `event type -> subscribers` is an O(1) dictionary lookup.
- Wildcard subscribers are a small tuple; each is visited.
- Each subscriber has its own bounded queue and worker.
- Queue overflow policies: `drop_new`, `drop_oldest`, `block`.
- Handler errors are isolated and counted.
- Every subscription change increments the epoch.
- Events carry the epoch under which they were published.
- Unsubscribe removes the subscriber from the new snapshot immediately, then
  drains its queue when requested.
- Stop drains queued work before cancelling workers.

## Baseline comparison

Commands:

```bash
python3 scripts/kernel_bench.py
python3 scripts/event_plane_bench.py
```

Current results:

| Plane | Events/s | Deliveries/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| Legacy bus (Phase 0) | 43,386 | 390,476 | 26.0 ms | 44.2 ms | 45.7 ms |
| New plane | 125,689 | 1,005,513 | 12.9 ms | 15.6 ms | 15.8 ms |

The new plane is roughly 2.9× faster on this workload because it removes
per-event task creation and uses one worker queue per subscriber. The comparison
is local and synthetic; it is a regression guard, not a production SLA.

## Tests

`vira/tests/platform/test_kernel_events.py` covers:

- contract registration, unknown types, versions and required fields
- duplicate contracts
- FIFO delivery
- only matching subscribers run
- wildcard delivery
- bounded queue drop-new and drop-oldest
- handler error isolation
- epoch changes on subscription mutation
- unsubscribe drain and stop-delivery
- stop drains queued work

Result: `14 passed`.

## Not in this phase

- no live bus replacement
- no agent/router integration
- no outbox or durable replay in the new plane
- no policy authorization on publish
- no control API

## Phase 3 entry criteria

1. Add the policy adapter for component lifecycle and event capabilities.
2. Make event authorization fail-closed.
3. Add lifecycle capabilities (`kernel.component.*`).
4. Keep the new plane isolated until policy and lifecycle tests pass.
