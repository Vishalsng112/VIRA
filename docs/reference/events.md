# Event reference

All VIRA events share one structure, defined in `vira/platform/events/contracts.py`.
Events use a `domain.entity.action` naming convention and are published through
the `KernelHost` dispatcher, which checks the event authorizer, writes durable
events to the outbox and then publishes to the event plane.

For the full dataclass, priority levels and publishing examples, see
[Event standard](../dev/architecture/framework.md#event-standard-kernel-events).

## Namespaces

| Namespace | Examples | Emitted by |
|---|---|---|
| `sensor.*` | `sensor.hardware.state`, `sensor.system.state` | Sensors |
| `kernel.*` | `kernel.ready`, `kernel.shutdown` | Kernel |
| `agent.*` | `agent.registered`, `agent.response` | `service.agent_runtime` |
| `user.*` | `user.message`, `user.activity` | User-activity sensor / API |
| `fs.*` | `fs.file.created`, `fs.file.modified`, `fs.file.deleted` | FileSystemSensor |
| `workflow.*` | `workflow.started`, `workflow.completed`, `workflow.failed` | WorkflowEngine |
| `memory.*` | `memory.stored`, `memory.retrieved` | MemoryManager |
| `tool.*` | `tool.invoked`, `tool.result` | ToolExecutor |
| `device.*` | `device.enrolled`, `device.focus.session` | Device service / VIRA Link |

## Priority levels

| Priority | Value | When to use |
|---|---|---|
| `LOW` | 0 | Background metrics, periodic logs |
| `NORMAL` | 1 | Default for sensor readings |
| `HIGH` | 2 | User-triggered actions |
| `CRITICAL` | 3 | Security violations, kernel errors, OOM signals |

## Durability

Set `durable=True` on state-changing events. The dispatcher records them in the
SQLite outbox before delivery and the kernel retries pending rows after restart.
High-frequency sensor telemetry stays non-durable by default.

Consumers that update durable state should use `vira.operations.consumers.handle_idempotently`
so a retried event is applied once per consumer.
