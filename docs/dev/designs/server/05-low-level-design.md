# Low-Level Design

Status: proposed

## Module layout

Every server module follows the same internal shape unless it has a documented
reason not to:

```text
vira_server/<module>/
  contracts.py      public types, protocols and errors
  models.py         internal domain models
  service.py        application service used by other modules
  store.py          persistence for this module only
  component.py      lifecycle and capability registration
  policy.py         module policy, when applicable
  adapters/         concrete external implementations
  routes.py         HTTP boundary, only in api modules
```

A module may omit a file that has no responsibility. It may not add a
`common.py`, `utils.py`, `helpers.py` or `base.py`.

## Public and private surface

Public:

- `contracts.py`
- `service.py`
- `component.py`
- module package `__init__.py` only for stable exports

Private:

- `models.py`
- `store.py`
- `policy.py`
- `adapters/`
- internal packages

Other modules import public modules only. The import guardrail treats a private
import as a design error even when Python allows it.

## Typed contracts

Every public operation has:

- one request model;
- one response model;
- one error type;
- one owner service method.

```python
class WriteKnowledgeRequest(BaseModel):
    content: str
    scope: str
    kind: str
    user_id: int


class WriteKnowledgeResponse(BaseModel):
    item_id: str
    status: str


class KnowledgeService(Protocol):
    async def write(self, request: WriteKnowledgeRequest) -> WriteKnowledgeResponse: ...
```

Rules:

- no bare `dict` across a public module boundary;
- no `Any` in a public signature unless the value is genuinely open;
- no optional field without a documented default;
- no return value that mixes success and error.

## Error model

```python
class ViraError(Exception):
    code: str
    message: str
    status: int
    retryable: bool
    details: dict[str, object]
```

Canonical categories:

| Code prefix | Meaning |
|---|---|
| `validation.*` | caller input is invalid |
| `auth.*` | missing or invalid principal |
| `forbidden.*` | principal is known but not allowed |
| `not_found.*` | resource does not exist in the caller's scope |
| `conflict.*` | state changed or a uniqueness rule failed |
| `rate_limit.*` | retry later |
| `integration.*` | external provider failed |
| `tool.*` | tool failed or was denied |
| `run.*` | agent run lifecycle error |
| `internal.*` | unexpected server failure |

Rules:

- errors carry a stable code, not a user-facing sentence alone;
- internal errors do not leak stack traces or secrets;
- retryable errors say whether the caller should retry;
- every error can carry a correlation ID.

## Identifiers and time

- Persisted IDs are UUID strings unless a table needs a numeric key.
- Public API IDs are opaque strings.
- Timestamps are timezone-aware ISO 8601 strings at the storage boundary.
- Duration values are numeric seconds with an explicit unit in the field name.
- No module formats user-facing dates without the API or web layer.

## Persistence

Each module owns its tables and migrations.

Rules:

- no cross-module foreign keys;
- no cross-module SQL joins;
- cross-module references use opaque IDs and service calls;
- transactions never span modules;
- an event that represents committed state is written through the outbox in the
  same transaction;
- migrations are forward-only and ordered;
- a module never writes another module's table.

SQLite mode uses one writer. PostgreSQL mode uses the same SQL contract through
the database adapter.

## Events

```python
@dataclass(frozen=True)
class Event:
    event_id: str
    type: str
    schema_version: int
    occurred_at: str
    actor_user_id: int | None
    payload: dict[str, object]
```

Rules:

- event names use `domain.action`, for example `device.event.ingested`;
- schema versions are integers;
- subscribers handle duplicates idempotently;
- subscriber queues are bounded;
- failed subscribers do not block unrelated subscribers.

## Tool execution

```text
agent -> ToolRegistry -> Policy -> ToolExecutor -> Tool
```

Rules:

- registry resolves qualified names only;
- the executor validates input before invoking the tool;
- the executor applies policy and approval obligations;
- the executor redacts output before returning it;
- the executor writes an audit record;
- tool calls have a timeout and a cancellation path;
- a tool never receives the raw HTTP request or session object.

## Agent runtime

The runtime owns one loop iteration:

1. build the bounded prompt and tool schema;
2. call the LLM adapter;
3. parse text or tool calls;
4. validate tool names and arguments;
5. execute safe calls in parallel;
6. append run events;
7. stop on final answer, budget, cancellation or unrecoverable error.

Rules:

- the loop state is explicit and serializable;
- all durable state goes through the run store;
- cancellation is checked before every tool call;
- a failed tool becomes an observation, not an exception that kills the run;
- prompt, tool and total budgets are enforced before the LLM call.

## Security context

Every application call receives a typed context:

```python
@dataclass(frozen=True)
class RequestContext:
    principal: Principal
    correlation_id: str
    agent_id: str | None
    run_id: str | None
    organization_id: str | None
```

Rules:

- identity comes from the principal, never from the request body;
- authorization happens before data access;
- resource scopes are validated in the owning module;
- secrets are decrypted only inside the module that owns them.

## Configuration

- configuration is loaded once at startup;
- environment variables override file values;
- secrets come from mounted files or environment variables;
- unknown keys fail validation outside development;
- configuration is immutable after startup;
- reload requires a new process.

## Logging and metrics

- logs are structured and include `correlation_id`, `run_id`, `module` and
  `event`;
- high-frequency event traces use a lower log level than ordinary operations;
- metrics use module and operation labels with bounded cardinality;
- no metric label contains a user ID, token, prompt or tool output.

## Testing

| Level | Scope |
|---|---|
| unit | one module, no network |
| contract | public module contract and conformance |
| integration | API, database and event plane |
| end-to-end | first run, chat, tool call, device event, backup |
| container | image startup, health, shutdown and volume persistence |

Rules:

- every public contract has at least one success and one failure test;
- every module boundary has an import test;
- every migration has an upgrade test;
- every tool pack has a contract test.

## Code comments

- No inline comments in application code.
- No block comments explaining implementation.
- Public module and class docstrings are allowed because they are part of the
  public contract.
- Generated files and vendored code are excluded.
- If a block needs a comment, rename it, extract it or simplify it.

## File-size guidance

Not a hard limit, but review triggers:

- under 20 lines: likely a shim or a missing merge;
- over 500 lines: likely multiple responsibilities;
- over 800 lines: requires a documented reason to remain one file.
