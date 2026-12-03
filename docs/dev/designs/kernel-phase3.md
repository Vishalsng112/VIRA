# Kernel Phase 3 — policy and security plane

> Historical record of a completed phase. Current architecture: [component-integration.md](component-integration.md).

Status: Phase 3 implemented
Last updated: 2026-12-03
Parent: [Kernel rewrite strategy](kernel-rewrite.md)

Phase 3 connects the new supervisor and event plane to the shared policy engine.
The live kernel still uses its legacy path.

## Added

| File | Responsibility |
|---|---|
| `vira/platform/kernel/policy.py` | `KernelPolicy` adapter, lifecycle capabilities, event authorizer |
| `vira/platform/kernel/policy.py` | `AllowAllEventAuthorizer`, `DenyAllEventAuthorizer` for tests |
| `vira/platform/events/dispatch.py` | Fail-closed publish/subscribe authorization, `EventDenied` |
| `vira/platform/kernel/supervisor.py` | Optional lifecycle policy checks on load/start/stop |
| `config.yaml` | `system` role and `kernel` policy |

## Capabilities

Lifecycle:

```text
kernel.component.load
kernel.component.start
kernel.component.stop
kernel.component.update
kernel.component.unload
kernel.policy.apply
```

Events:

```text
event.publish.<event.type>
event.subscribe.<event.type>
```

Resources:

```text
kernel:<component-id>
event:<event.type>
```

## Configuration

```yaml
security:
  policy:
    roles:
      system:
        grants:
          - "kernel.component.*"
          - "event.publish.*"
          - "event.subscribe.*"
    policies:
      kernel:
        grants:
          - "kernel.component.*"
          - "event.publish.*"
          - "event.subscribe.*"
        scope: ["kernel:*", "event:*"]
        rules:
          - id: allow-component
            match: {capability: "kernel.component.*"}
            effect: allow
          - id: allow-publish
            match: {capability: "event.publish.*"}
            effect: allow
          - id: allow-subscribe
            match: {capability: "event.subscribe.*"}
            effect: allow
```

Users do not receive kernel or event grants. Internal components use the
`system` role. External events must carry authenticated actor roles; missing
roles fall back to the default system principal only for internal callers.

## Event plane behavior

- `EventBus` defaults to **deny all**. It is fail-closed.
- A denied publish raises `EventDenied` and delivers nothing.
- A denied subscribe raises `EventDenied`.
- Authorization runs before contract validation.
- Denials increment a global metric.
- `AllowAllEventAuthorizer` exists for isolated tests and benchmarks only.

## Supervisor behavior

- `register()` requires `kernel.component.load`.
- `start_all()` requires `kernel.component.start` for each component.
- `stop_all()` requires `kernel.component.stop`.
- A denied start is rolled back through the same partial-start path.
- Supervisors without a policy remain permissive for Phase 1 contract tests;
  production wiring must pass `KernelPolicy`.

## Tests

`vira/tests/platform/test_kernel_policy.py` covers:

- system vs user lifecycle decisions
- event publish scoped by actor roles
- event subscribe grants
- missing grants denied
- fail-closed default bus
- allowed publish/subscribe
- denied unknown event type
- load denied for user
- start denied and rollback path

Combined Phase 1–3 focused tests: `36 passed`.
Full suite: `622 passed, 251 subtests`.

## Not in this phase

- no live event bus replacement
- no live supervisor integration
- no control API
- no operation journal
- no reconciliation loop
- no per-component policy context propagation (events use actor roles)

## Phase 4 entry criteria

1. Add desired-state store and operation journal.
2. Add plan/apply/rollback for components.
3. Reconcile components after restart.
4. Expose health/readiness/degraded state.
5. Keep the new plane isolated until the control API tests pass.
