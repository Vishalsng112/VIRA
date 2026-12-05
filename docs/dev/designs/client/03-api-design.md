# Public Client API Design

Status: target design. The shipped and frozen v1 contract is
[`docs/reference/client-api.md`](../../../reference/client-api.md) with schema
`docs/reference/openapi-app-v1.json`. Where this document and the reference
differ, the reference is authoritative.

## 1. Boundary

```text
Flutter client
    |
    v
/app/v1/*       public client API
    |
    v
VIRA application services
    |
    +--> internal /api/v1/*   agent tools, providers, operations
    +--> /admin/v1/*          administrator-only surface
```

The client must never call:

```text
/api/v1/tools/*
/api/v1/llm/*
/api/v1/operations/*
/api/v1/admin/*
/api/v1/system/*
/api/v1/plugins/*
/api/v1/models/providers
/api/v1/knowledge/admin/*
```

The public API is an intent-level backend-for-frontend. It shapes responses for
the client and does not expose generic execution primitives.

## 2. Conventions

| Convention | Value |
|---|---|
| Base path | `/app/v1` |
| Auth | `Authorization: Bearer <token>` |
| Content type | `application/json` except uploads and SSE |
| Timestamps | ISO-8601 UTC |
| IDs | opaque strings; client treats them as opaque |
| Lists | envelope with `items`, `next_cursor` |
| Errors | envelope with `error.code`, `error.message`, `error.details`, `error.correlation_id` |
| Idempotency | `Idempotency-Key` required on message send and uploads |
| Tracing | response header `X-Correlation-ID` |
| Rate limiting | `429` with `Retry-After` |
| Unknown fields | ignored by the client |
| Unknown required enum | typed unsupported error |

### List envelope

```json
{
  "items": [],
  "next_cursor": null
}
```

### Error envelope

```json
{
  "error": {
    "code": "forbidden.role",
    "message": "administrator role required",
    "details": {},
    "correlation_id": "c-123"
  }
}
```

### Error codes

```text
auth.required
auth.expired
auth.revoked
auth.forbidden
validation.invalid
not_found
conflict
rate_limited
server.unavailable
stream.interrupted
capability.unsupported
upload.too_large
```

## 3. Authentication

### `POST /app/v1/auth/login`

Request:

```json
{"username": "admin", "password": "secret", "device_name": "Pixel 9"}
```

Response:

```json
{
  "access_token": "opaque-session-token",
  "expires_at": "2026-12-06T00:00:00Z",
  "user": {
    "user_id": 1,
    "public_id": "uuid",
    "username": "admin",
    "roles": ["admin"],
    "organization_ids": ["org-1"]
  }
}
```

### `POST /app/v1/auth/refresh`

Request:

```json
{"access_token": "opaque-session-token"}
```

Response: the same shape as login. This endpoint is reserved; v1 may rotate by
re-login until the server implements refresh.

### `POST /app/v1/auth/logout`

No body. Revokes the current session.

### `GET /app/v1/auth/me`

Returns the authenticated user, roles, active organization and capability list.

### Device pairing

```text
POST /app/v1/devices/pairing             create a pairing session
POST /app/v1/devices/pairing/claim       claim with code and device metadata
GET  /app/v1/devices/pairing/{id}        poll pairing state
```

## 4. Bootstrap

### `GET /app/v1/bootstrap`

One request for app startup:

```json
{
  "server": {
    "version": "0.2.0",
    "protocol": "app-v1",
    "environment": "production"
  },
  "user": {
    "user_id": 1,
    "username": "admin",
    "roles": ["admin"]
  },
  "organization": {
    "organization_id": "uuid",
    "name": "Home",
    "role": "owner"
  },
  "agents": [],
  "workspaces": [],
  "models": {
    "default_model": "qwen3.5:9b",
    "models": []
  },
  "capabilities": {
    "chat": true,
    "dev_environment": true,
    "knowledge": true,
    "devices": true,
    "admin": true
  }
}
```

Bootstrap is cached for the current session. It is refreshed after login, role
change, server upgrade or explicit pull-to-refresh.

## 5. Chat and conversations

### `GET /app/v1/agents`

Query: `scope=primary|subagent|all`, `cursor`, `limit`.

Response:

```json
{
  "items": [
    {
      "agent_id": "chat",
      "name": "chat",
      "description": "General-purpose assistant",
      "mode": "primary",
      "strategy": "react",
      "model": null,
      "owned_by_user": true,
      "built_in": true
    }
  ],
  "next_cursor": null
}
```

### `GET /app/v1/conversations`

Query: `agent_id`, `cursor`, `limit`.

Response items:

```json
{
  "conversation_id": "uuid",
  "agent_id": "chat",
  "title": "Bubble sort",
  "updated_at": "2026-12-05T00:00:00Z",
  "last_message_preview": "The script passed 10 tests."
}
```

### `POST /app/v1/conversations`

Request:

```json
{"agent_id": "chat", "title": "New conversation", "workspace_id": null}
```

Response: conversation object.

### `GET /app/v1/conversations/{id}`

Returns conversation metadata, participants, workspace and last run summary.

### `PATCH /app/v1/conversations/{id}`

Request fields: `title`, `archived`.

### `DELETE /app/v1/conversations/{id}`

Deletes the conversation.

### `GET /app/v1/conversations/{id}/messages`

Query: `cursor`, `limit` (default 50, max 100).

Response item:

```json
{
  "message_id": "uuid",
  "role": "user",
  "content": "Write a bubble sort",
  "created_at": "2026-12-05T00:00:00Z",
  "run_id": null,
  "attachments": []
}
```

Messages are returned newest-first for pagination and re-ordered by the client.

### `POST /app/v1/conversations/{id}/messages`

Request:

```json
{
  "content": "Write a bubble sort with 10 tests",
  "attachment_ids": [],
  "workspace_id": null,
  "idempotency_key": "client-generated-uuid"
}
```

Response:

```json
{
  "message_id": "uuid",
  "run_id": "uuid",
  "stream_url": "/app/v1/runs/uuid/stream"
}
```

The client then subscribes to the run stream. A non-streaming response is
available by setting `stream=false`.

## 6. Run streaming

### `GET /app/v1/runs/{run_id}/stream`

Server-Sent Events. Each event:

```text
id: 42
event: run.event
data: {"sequence":42,"type":"tool.call","run_id":"...","payload":{}}
```

Event types:

| Type | Meaning |
|---|---|
| `run.started` | Run accepted and strategy selected |
| `assistant.start` | Assistant message begins |
| `assistant.delta` | Incremental text |
| `assistant.end` | Assistant text complete |
| `tool.call` | Tool invocation with redacted arguments |
| `tool.result` | Tool result, error and truncation |
| `approval.required` | Human approval needed |
| `run.checkpoint` | Durable checkpoint |
| `run.finished` | Final status and text |
| `run.failed` | Terminal failure |
| `heartbeat` | Keepalive every 15 seconds |

Rules:

- sequence numbers are monotonic per run;
- reconnect sends `Last-Event-ID`;
- if replay is unavailable, the client reloads the run snapshot;
- terminal events end the subscription;
- no duplicate message is inserted for repeated IDs.

### `GET /app/v1/runs/{run_id}`

Returns run status, agent, conversation, result, error, token usage, duration and
timestamps.

### `POST /app/v1/runs/{run_id}/cancel`

Requests cancellation.

### `POST /app/v1/runs/{run_id}/resume`

Resumes a resumable partial run.

### `GET /app/v1/runs/{run_id}/timeline`

Cursor-paginated full timeline for history and diagnostics.

### `GET /app/v1/runs`

Query: `agent_id`, `status`, `from`, `to`, `cursor`, `limit`.

## 7. Approvals

### `GET /app/v1/approvals`

Query: `status=pending|approved|denied|expired`, `cursor`, `limit`.

Item:

```json
{
  "approval_id": "uuid",
  "run_id": "uuid",
  "tool": "dev.exec",
  "action": "execute",
  "resource": "workspace:...",
  "arguments_preview": "redacted",
  "expires_at": "2026-12-05T00:10:00Z"
}
```

### `POST /app/v1/approvals/{id}/approve`

Optional body: `scope`, `ttl_minutes`.

### `POST /app/v1/approvals/{id}/deny`

Optional body: `reason`.

## 8. Workspaces and environment

### `GET /app/v1/workspaces`

Envelope list of workspace summaries:

```json
{
  "workspace_id": "uuid",
  "name": "VIRA Server",
  "owner_user_id": 1,
  "organization_id": null,
  "usage": {"files": 10, "bytes": 4000, "quota": 536870912, "percent": 0.001},
  "environment": {"status": "running", "image": "python:3.12-slim", "network": "on"}
}
```

### `POST /app/v1/workspaces`

Request: `name`, `organization_id`.

### `GET /app/v1/workspaces/{id}`

Workspace detail, grants and environment summary.

### `PATCH /app/v1/workspaces/{id}`

Rename.

### `DELETE /app/v1/workspaces/{id}`

Delete workspace and its environment.

### `GET /app/v1/workspaces/{id}/files`

Query: `path`, `cursor`, `limit`.

### `GET /app/v1/workspaces/{id}/file`

Query: `path`, `max_bytes`.

### `PUT /app/v1/workspaces/{id}/file`

Request: `path`, `content`.

### `DELETE /app/v1/workspaces/{id}/file`

Query: `path`.

### `POST /app/v1/workspaces/{id}/environment/start`

Starts the environment.

### `POST /app/v1/workspaces/{id}/environment/stop`

Stops the environment.

### `POST /app/v1/workspaces/{id}/environment/reset`

Recreates the container and preserves workspace files.

### `POST /app/v1/workspaces/{id}/environment/exec`

Request:

```json
{"command": "python3 bubblesort.py", "timeout_seconds": 60}
```

Response:

```json
{"job_id": "uuid", "status": "running"}
```

### `GET /app/v1/workspaces/{id}/environment/jobs/{job_id}/stream`

SSE output:

```text
event: stdout
data: {"text":"..."}

event: done
data: {"job_id":"...","exit_code":0,"duration_ms":1234,"truncated":false}
```

### `POST /app/v1/workspaces/{id}/environment/jobs/{job_id}/cancel`

Cancels a running command.

### `GET /app/v1/workspaces/{id}/environment/snapshots`

Lists snapshots.

### `POST /app/v1/workspaces/{id}/environment/snapshots`

Request: `label`.

### `POST /app/v1/workspaces/{id}/environment/snapshots/{snapshot_id}/restore`

Restores a snapshot. The server creates a pre-restore snapshot.

### `DELETE /app/v1/workspaces/{id}/environment/snapshots/{snapshot_id}`

Deletes a snapshot.

## 9. Knowledge

### `GET /app/v1/knowledge/search`

Query: `q`, `scopes`, `kinds`, `cursor`, `limit`.

Item:

```json
{
  "item_id": "uuid",
  "title": "Refund policy",
  "excerpt": "Refunds are available within thirty days.",
  "scope": "personal",
  "kind": "fact",
  "status": "verified",
  "origin": "knowledge",
  "score": 0.42
}
```

### `GET /app/v1/knowledge/items`

Query: `scope`, `kind`, `status`, `cursor`, `limit`.

### `POST /app/v1/knowledge/items`

Request: `content`, `scope`, `kind`, `title`, `organization_id`.

### `PATCH /app/v1/knowledge/items/{id}`

Request: `content`, `note`.

### `POST /app/v1/knowledge/items/{id}/promote`

Request: `target_scope`, `organization_id`.

### `DELETE /app/v1/knowledge/items/{id}`

Deprecates the item.

### `GET /app/v1/knowledge/items/{id}/revisions`

### `POST /app/v1/knowledge/items/{id}/rollback/{version}`

### `POST /app/v1/knowledge/items/{id}/feedback`

Request: `useful`, `muted`, `note`.

### `GET /app/v1/knowledge/documents`

### `POST /app/v1/knowledge/documents/upload`

Multipart upload with size and type limits.

### `DELETE /app/v1/knowledge/documents/{id}`

## 10. Devices

### `GET /app/v1/devices`

Envelope list of devices with health and capability summary.

### `GET /app/v1/devices/{id}`

Device detail.

### `PATCH /app/v1/devices/{id}`

Rename or update metadata.

### `DELETE /app/v1/devices/{id}`

Revoke the device.

### `GET /app/v1/devices/{id}/insights`

Query: `days`.

### `GET /app/v1/devices/{id}/trend`

### `GET /app/v1/devices/{id}/consent`

### `POST /app/v1/devices/{id}/consent`

### `POST /app/v1/devices/{id}/commands`

### `GET /app/v1/devices/{id}/commands`

### `POST /app/v1/client/events`

Device telemetry ingestion for the companion role.

### `POST /app/v1/client/commands/{id}/ack`

## 11. Notifications and inbox

```text
GET  /app/v1/notifications
POST /app/v1/notifications/{id}/read
GET  /app/v1/inbox
POST /app/v1/inbox/{id}/ack
```

## 12. Account and settings

```text
GET   /app/v1/account
POST  /app/v1/account/password
POST  /app/v1/account/sessions/revoke-all
GET   /app/v1/account/export
DELETE /app/v1/account
GET   /app/v1/settings
PATCH /app/v1/settings
GET   /app/v1/models
POST  /app/v1/models/select
```

## 13. Administrator API

Mounted separately at `/admin/v1`, administrator role required:

```text
GET    /admin/v1/users
POST   /admin/v1/users
PATCH  /admin/v1/users/{id}
GET    /admin/v1/organizations
GET    /admin/v1/audit
GET    /admin/v1/operations/health
GET    /admin/v1/operations/jobs
GET    /admin/v1/knowledge/health
GET    /admin/v1/knowledge/evaluations
POST   /admin/v1/knowledge/reindex
```

The client shows the admin module only when the bootstrap capability is true.

## 14. Uploads

Multipart, resumable protocol:

```text
POST /app/v1/uploads
  headers: Idempotency-Key
  body: filename, content_type, size_bytes

PUT  /app/v1/uploads/{upload_id}/chunks/{index}
GET  /app/v1/uploads/{upload_id}
POST /app/v1/uploads/{upload_id}/complete
DELETE /app/v1/uploads/{upload_id}
```

Upload IDs are used in message attachments and knowledge documents.

## 15. Pagination

Cursor format is opaque. The client passes `cursor` and never decodes it.
Responses always include `items` and `next_cursor`. Lists without a cursor use
the same envelope for consistency.

## 16. Contract freeze

This document is the target contract. Before client implementation starts, the
contract must be materialized and frozen by:

```text
docs/reference/openapi-app-v1.json
docs/reference/client-api.md
```

Those files, the `/app/v1` routes and the contract tests do not exist yet; they
are the first delivery gate in
[07-delivery-and-testing.md](07-delivery-and-testing.md). Once frozen, the
Flutter API client is generated from the document and contract tests fail if the
server changes a public path, required field or response schema without a new
namespace.
