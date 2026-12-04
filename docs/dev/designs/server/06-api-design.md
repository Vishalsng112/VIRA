# API Design

Status: proposed

## Base contract

- Base path: `/api/v1`
- Content type: `application/json; charset=utf-8`
- Streaming: `text/event-stream`
- Auth: secure session cookie for browsers, bearer credential for devices and
  API clients
- Versioning: path version for breaking changes; additive changes stay in v1
- OpenAPI: generated from the running app and contract-tested

## Authentication

| Principal | Source | Notes |
|---|---|---|
| User | session cookie | browser and console |
| Device | device credential | device endpoints only |
| Service | internal service token | worker and in-process operations |

Rules:

- the principal is resolved before route logic;
- request bodies never choose the caller's user or organization;
- admin routes require the admin role;
- device routes require the device scope.

## Error envelope

```json
{
  "error": {
    "code": "forbidden.tool_denied",
    "message": "workspace.write_file requires approval",
    "correlation_id": "01J...",
    "retryable": false,
    "details": {
      "approval_id": "..."
    }
  }
}
```

Rules:

- one envelope for all errors;
- HTTP status matches the category;
- secrets and stack traces never appear;
- details are optional and machine-readable.

## Request conventions

- IDs are opaque strings.
- Timestamps are ISO 8601 with an offset.
- Lists use `limit` and `cursor`.
- Default limit is 50; maximum is 200 unless a resource documents otherwise.
- Mutating requests may carry `Idempotency-Key`.
- A successful DELETE returns `204` unless it returns a result body.
- A long-running action returns `202` with a run or job ID.

## Pagination

```json
{
  "items": [],
  "next_cursor": "opaque-token"
}
```

Rules:

- cursor order is stable;
- cursor tokens are opaque and scoped;
- no offset pagination for high-volume stores.

## Streaming

Use SSE for:

- run events and chat deltas;
- kernel event tails;
- long-running job progress.

Rules:

- SSE events include an ID for resume;
- disconnect does not cancel the durable run;
- cancellation is an explicit API call.

## Resource groups

| Group | Prefix | Owner |
|---|---|---|
| setup and auth | `/auth`, `/setup` | identity |
| account | `/account` | api + identity |
| users and admin | `/admin` | identity |
| organizations | `/organizations` | identity |
| family | `/family` | identity |
| devices | `/devices`, `/client` | devices |
| access | `/access` | devices |
| insights | `/insights` | devices |
| agents | `/agents` | agent |
| conversations | `/conversations` | agent |
| runs | `/runs`, `/chat/runs` | agent |
| schedules | `/schedules` | agent |
| workflows | `/workflows` | agent |
| tools | `/tools` | tools |
| MCP | `/mcp` | tools |
| knowledge | `/knowledge` | knowledge |
| memory | `/memories` | knowledge |
| RAG | `/rag` | knowledge |
| workspaces | `/workspaces` | execution |
| storage | `/storage` | execution |
| plugins | `/plugins` | integrations |
| generated | `/generated` | integrations |
| models | `/models` | integrations |
| notifications | `/notifications` | integrations |
| updates | `/updates` | integrations |
| jobs | `/jobs` | operations |
| policy | `/policy` | security |
| permissions | `/permissions` | security |
| approvals | `/approvals` | security |
| system | `/system` | platform/api |

## Representative endpoints

```text
POST   /api/v1/auth/setup
POST   /api/v1/auth/login
POST   /api/v1/auth/logout
GET    /api/v1/auth/me

GET    /api/v1/devices
POST   /api/v1/devices/{device_id}/commands
POST   /api/v1/client/events

POST   /api/v1/conversations
GET    /api/v1/conversations/{conversation_id}/messages
POST   /api/v1/chat/runs
GET    /api/v1/runs/{run_id}
GET    /api/v1/runs/{run_id}/events
POST   /api/v1/runs/{run_id}/cancel

GET    /api/v1/tools/calls
POST   /api/v1/knowledge/search
POST   /api/v1/knowledge/write
POST   /api/v1/rag/documents

GET    /api/v1/workspaces
POST   /api/v1/workspaces
POST   /api/v1/storage/objects

GET    /api/v1/agents
GET    /api/v1/agents/{agent_id}
PATCH  /api/v1/agents/{agent_id}
GET    /api/v1/agents/{agent_id}/versions

GET    /api/v1/jobs
GET    /api/v1/jobs/{job_id}
GET    /api/v1/system/health
GET    /api/v1/system/metrics
GET    /api/v1/system/events/lag
```

## Compatibility

- additive fields are allowed in v1;
- removing or renaming a field requires a new major version;
- a deprecated endpoint documents a removal date;
- SDK and plugin paths remain stable for one release after a rename;
- the OpenAPI contract test fails on unintended path or schema removal.

## API ownership rules

- a route calls one owning module service;
- a route does not import a module store;
- a route does not implement domain policy;
- an API DTO may differ from a module contract but maps explicitly;
- shared response helpers live in `vira_server/api/responses.py`;
- route modules stay endpoint-local unless they share one resource.
