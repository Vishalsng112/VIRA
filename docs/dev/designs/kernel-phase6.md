# Kernel Phase 6 — agents and orchestration

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 6 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 6 adds a supervised agent plane: an indexed directory, an epoch-scoped
scheduler, a router component and agents as components. The legacy
`AgentOrchestratorModule` is still the live path until Phase 7.

## Added

| File | Responsibility |
|---|---|
| `vira/agent/plane/directory.py` | Immutable agent snapshots and O(1) event index |
| `vira/agent/plane/scheduler.py` | Epoch-scoped runs, bounded queues, retarget, drain |
| `vira/agent/plane/router.py` | Router component over the new event plane |
| `vira/agent/plane/component.py` | `AgentComponent`, update/retire and health |
| `vira/agent/plane/plane.py` | `AgentPlane` facade over the supervisor |
| `vira/tests/platform/test_kernel_agents.py` | 8 focused tests |

## Directory

`AgentDirectory` maps `event type -> agents` through a copy-on-write snapshot:

```python
snapshot.by_event[event_type]   # O(1)
snapshot.wildcard               # small tuple
snapshot.for_event(event_type)  # tuple concatenation
```

- Mutations rebuild the snapshot and increment an epoch.
- Dispatch never scans every agent.
- A wildcard agent appears only in `wildcard`, not duplicated per event.
- The test with 100 non-matching agents proves their `can_handle` is never
  called and their runs stay empty.

## Scheduler

`AgentScheduler` runs agent work by epoch:

- re-entrant agents run events concurrently;
- serial agents run one task and queue the rest;
- each run keeps the record and epoch it started under;
- queued work is retargeted to the new record on update;
- removal drops queued work but waits for in-flight runs;
- queue overflow drops the oldest event and counts it;
- `drain(agent_id, epoch=..., timeout=...)` waits for a specific generation;
- metrics expose queued, running, completed, failed, dropped and epochs.

## Router

`AgentRouter` subscribes once to the new event plane:

- reads one immutable directory snapshot per event;
- looks up matching agents by event type in O(1);
- appends wildcard subscribers;
- calls `can_handle` only for candidates;
- submits to the scheduler without creating a task per event in the router.

`AgentRouterComponent` runs the router under the supervisor with manifest
`core.agent_router`.

## Agents as components

`AgentComponent` wraps a `BaseAgent`:

- manifest kind `agent`, version from the agent, capabilities as `provides`,
  subscriptions as `consumes_events`;
- start initializes the agent, starts it and publishes the directory record;
- health maps agent state to `healthy`, `degraded` or `failed`;
- update:
  1. validates the new manifest,
  2. initializes and starts the new agent,
  3. atomically replaces the directory record with a new epoch,
  4. retargets queued work,
  5. lets old-epoch runs finish, then stops the old agent;
- drain removes the agent from the directory first, drops queued work and waits
  for in-flight runs;
- stop cancels any remainder and stops the current agent.

## Live lifecycle

`AgentPlane` ties the pieces to the supervisor:

```python
plane = AgentPlane(supervisor, bus)
await plane.start()
await plane.add_agent(agent)
await plane.update_agent(agent_id, new_agent)
await plane.restart_agent(agent_id)
await plane.remove_agent(agent_id)
```

- `add_agent` registers and starts the component.
- `update_agent` swaps the version and updates the supervisor registry.
- `remove_agent` hides, drains and unregisters the component.
- `health()` reports directory epoch, per-agent health and scheduler metrics.

## Exit evidence

`vira/tests/platform/test_kernel_agents.py` covers:

- O(1) routing with 100 non-matching agents
- wildcard delivery
- live update: old run finishes on v1, new run uses v2
- manifest/registry version update
- removal drains in-flight and hides the agent from routing
- removal drops queued work
- restart and live add
- health and scheduler metrics
- re-entrant concurrency

Result: `8 passed`. Full suite: `656 passed, 251 subtests`.

## Not in this phase

- no live cutover; the legacy orchestrator still owns the running process
- agent definitions, profile reload and proactive schedules still use the
  legacy registry
- workflow engine and MCP connections still use the legacy runtime
- no durable run ledger or resume (runtime durability remains a later phase)
- no API route for the new plane until Phase 7

## Phase 7 entry criteria

1. Flip boot to the new host and new event plane.
2. Replace legacy orchestrator imports across API, runtime, tests and scripts.
3. Delete the old kernel dispatcher, duplicate registries, legacy router and
   string event ACL.
4. Remove the Phase 5/6 bridge adapters where native components exist.
5. Update configuration, docs and the baseline test count.
