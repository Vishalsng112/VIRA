# Agent orchestrator migration

Status: implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

The live orchestrator is now `AgentService`, a native component on the
supervised agent plane from [Phase 6](kernel-phase6.md). The old
`AgentOrchestratorModule` and `PlaneRegistry` are deleted.

## Wiring

```text
AgentOrchestratorModule
  plane            = AgentPlane(supervisor, event_bus)
  registry         = PlaneRegistry(plane)
  runtime_scheduler= AgentScheduler
  router           = AgentRouterComponent
```

- The orchestrator gets the host supervisor through `ModuleDependencies`.
- `AgentPlane` registers `core.agent_router` with the supervisor and starts it.
- Every loaded agent is registered as an `agent.*` component.
- Loading no longer calls `agent.initialize()`/`agent.start()` directly; the
  component owns that lifecycle.
- `AgentScheduler` handles event work, chat `run_task`, workflow `run_agent`,
  proactive runs, per-agent queues and drain.
- The router subscribes to the `AgentMessageBus`, applies target/exclude
  filters, and forwards `agent.response` onto the kernel event plane so chat
  callers receive responses exactly as before.
- `PlaneRegistry` serves the existing `AgentRegistry` surface for API, workflow,
  proactive and schedule callers from the directory.

## Compatibility surface

`PlaneRegistry` intentionally preserves these calls without becoming a second
source of truth:

```text
register / unregister
get_instance / get_metadata / list_agents
update_state / set_enabled
find_by_event / find_by_capability
_agent_instances
```

Metadata is projected from the directory record and the running agent. The
directory remains authoritative for routing.

## Live behavior

- Agent definitions load into the supervised directory and router index.
- Disabling an agent rebuilds the routing snapshot; the component stays loaded.
- Removing an agent drains in-flight work and unregisters its component.
- Profile reload adds new profile agents through the same path.
- Hot update is available through `AgentPlane.update_agent` (used by the host
  test); old runs finish and queued/new work uses the new epoch.

## Supervisor fix

Dynamic components started during another component's start (the router and
agents) now:

- are appended to the stop order;
- do not get re-started by the outer `start_all` loop.

`start_all` iterates over a snapshot of the resolved order.

## Host changes

`HostModuleView` only lists real `ViraModule` components, so the agent router
does not appear as a core module. Supervisor health and states still include the
router and every agent component.

## Tests

`vira/tests/platform/test_kernel_host.py` now covers the live path:

- host boot creates the supervised plane and router;
- the orchestrator's `registry` and `runtime_scheduler` are the plane's;
- registering an agent creates an `agent.*` component;
- an event routes through the new index and scheduler;
- `agent.response` from the agent message bus reaches the kernel event plane;
- a live version update is visible in metadata and the supervisor manifest;
- disabled agents stop receiving events;
- unregistering removes the component;
- replaced agents are stopped after their old runs drain.

Result: full suite `671 passed, 251 subtests`.

## Verification

```text
Kernel boot:      1.873 s
Performance gate: ok
Event bus:        186k events/s
Agent index:      0.03 µs/lookup
Docs:             strict build passed
```
