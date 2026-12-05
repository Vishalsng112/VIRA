# Public Client API

Status: frozen v1.

This is the contract the Flutter client and any external client application use.
It is implemented by `vira_server/client_api/` and mounted at `/app/v1`, with a
separate administrator surface at `/admin/v1`. The internal `/api/v1` route
plane is not part of this contract and must not be exposed publicly.

The generated schema is [`openapi-app-v1.json`](openapi-app-v1.json). The client
Dart package is generated from that file; do not hand-write DTOs.

## 1. Boundary

```text
Flutter client
      |
      +--> /app/v1/*     public client API
      +--> /admin/v1/*   administrator-only
      |
      x    /api/v1/*     internal, never exposed
```

Excluded from the public contract:

```text
/api/v1/tools/*
/api/v1/llm/*
/api/v1/models/providers
/api/v1/operations/*
/api/v1/admin/*
/api/v1/system/*
/api/v1/plugins/*
/api/v1/knowledge/admin/*
/api/v1/sandboxes/*
```

## 2. Conventions

| Item | Value |
|---|---|
| Base path | `/app/v1` |
| Admin path | `/admin/v1` |
| Authentication | `Authorization: Bearer <session_token>` |
| Browser session | `vira_session` cookie is also accepted for the bundled web console |
| Content type | `application/json`; multipart for uploads; SSE for streams |
| Timestamps | ISO-8601 UTC strings |
| IDs | opaque strings |
| Rate limiting | `429` with `Retry-After` |
| Correlation | response header `X-Correlation-ID` |
| Unknown fields | rejected by request models; clients ignore unknown response fields |
| Versioning | additive inside v1; a breaking change requires a new namespace |

### List envelope

Every list endpoint returns:

```json
{"items": [], "next_cursor": null}
```

`cursor` is opaque. The client passes `next_cursor` back as `cursor` and never
decodes it. Default and maximum `limit` differ per endpoint and are documented
below.

### Error envelope

```json
{
  "error": {
    "code": "not_found.resource",
    "message": "conversation not found",
    "retryable": false,
    "details": {},
    "correlation_id": "c-123"
  }
}
```

Actual codes:

| Code | Status | Meaning |
|---|---|---|
| `auth.invalid` | 401 | missing, expired or invalid session |
| `forbidden.action` | 403 | authenticated but not allowed |
| `validation.invalid` | 422 | invalid input or cursor |
| `not_found.resource` | 404 | resource missing in caller scope |
| `conflict.state` | 409 | state changed or uniqueness failed |
| `execution.unavailable` | 503 | sandbox or backend unavailable |
| `integration.unavailable` | 502 | LLM or external provider failed |

## 3. Authentication

### `POST /app/v1/auth/login`

```json
{"username": "admin", "password": "secret", "device_name": "Pixel 9"}
```

Response:

```json
{
  "access_token": "opaque-session-token",
  "token_type": "bearer",
  "expires_at": "2026-12-06T00:00:00+00:00",
  "user": {
    "user_id": 1,
    "public_id": "uuid",
    "username": "admin",
    "roles": ["admin"],
    "organization_ids": []
  }
}
```

### `POST /app/v1/auth/refresh`

Bearer token required. Body:

```json
{"access_token": ""}
```

An empty body token uses the bearer token. v1 does not rotate tokens; the
response has the same shape as login and reports the current expiry. Clients
re-login when the session expires.

### `POST /app/v1/auth/logout`

Revokes the current session.

### `GET /app/v1/auth/me`

Returns `AppUser`.

## 4. Bootstrap

### `GET /app/v1/bootstrap`

One call for app startup:

```json
{
  "server": {"version": "0.1.0", "protocol": "app-v1", "environment": "self-hosted"},
  "user": {"user_id": 1, "public_id": "uuid", "username": "admin", "roles": ["admin"], "organization_ids": []},
  "organization": null,
  "agents": [],
  "workspaces": [],
  "models": {"default_model": "echo", "models": []},
  "capabilities": {
    "chat": true,
    "dev_environment": true,
    "knowledge": true,
    "devices": true,
    "admin": true,
    "notifications": true,
    "uploads": true,
    "approvals": true
  }
}
```

`capabilities` gates modules in the client. `organization` is `null` when the
user has no organization.

## 5. Agents and conversations

### `GET /app/v1/agents`

Query: `cursor`, `limit` (1-200, default 50). Returns
`Page[AgentSummary]`.

```json
{
  "agent_id": "chat",
  "name": "chat",
  "description": "General-purpose assistant",
  "mode": "primary",
  "strategy": "react",
  "model": null,
  "owned_by_user": false,
  "built_in": true
}
```

### `GET /app/v1/conversations`

Query: `cursor`, `limit` (1-100, default 30). Returns
`Page[ConversationSummary]`.

```json
{
  "conversation_id": "uuid",
  "agent_id": "",
  "title": "Bubble sort",
  "updated_at": "2026-12-05T00:00:00+00:00",
  "last_message_preview": "The script passed.",
  "archived": false
}
```

`agent_id` is empty until the conversation has a run; clients should not depend
on it before the first message.

### `POST /app/v1/conversations`

```json
{"agent_id": "chat", "title": "New conversation", "workspace_id": null}
```

`agent_id` and `workspace_id` are accepted for forward compatibility. v1 stores
the title; the agent for a run defaults to `assistant` unless supplied per
message.

### `GET /app/v1/conversations/{conversation_id}`

Returns `ConversationSummary`.

### `PATCH /app/v1/conversations/{conversation_id}`

```json
{"title": "Renamed"}
```

`archived` is accepted by the schema but `422` until archive persistence exists.

### `DELETE /app/v1/conversations/{conversation_id}`

Returns `{"deleted": true}`.

### `GET /app/v1/conversations/{conversation_id}/messages`

Query: `cursor`, `limit` (1-100, default 50). Messages are returned
**newest-first**. Returns `Page[MessageDto]`.

```json
{
  "message_id": "uuid",
  "role": "user",
  "content": "hello",
  "created_at": "2026-12-05T00:00:00+00:00",
  "run_id": null,
  "attachments": []
}
```

### `POST /app/v1/conversations/{conversation_id}/messages`

```json
{
  "content": "Write a bubble sort",
  "attachment_ids": [],
  "workspace_id": null,
  "idempotency_key": "client-uuid"
}
```

The run starts in the background. Response:

```json
{
  "message_id": "uuid",
  "run_id": "uuid",
  "stream_url": "/app/v1/runs/uuid/stream",
  "status": "queued"
}
```

`attachment_ids` must be empty in v1; a non-empty list returns `422`.
`idempotency_key` is accepted and reserved; v1 does not yet deduplicate repeated
sends.

## 6. Runs and streaming

### `GET /app/v1/runs`

Query: `cursor`, `limit` (1-100, default 30). Returns `Page[Run]`.

### `GET /app/v1/runs/{run_id}`

Returns `Run`:

```json
{
  "run_id": "uuid",
  "conversation_id": "uuid",
  "user_id": 1,
  "status": "succeeded",
  "agent_id": "assistant",
  "result": "Echo: hello",
  "error": "",
  "created_at": "2026-12-05T00:00:00+00:00",
  "updated_at": "2026-12-05T00:00:01+00:00"
}
```

### `GET /app/v1/runs/{run_id}/timeline`

Returns `{run, events, messages}` where events are public `RunEventDto` values.

### `GET /app/v1/runs/{run_id}/stream`

Server-Sent Events. Each frame:

```text
id: 4
event: assistant.delta
data: {"sequence":4,"type":"assistant.delta","run_id":"uuid","payload":{"text":"..."}}
```

Event types:

| Event | Payload |
|---|---|
| `run.started` | `agent`, `strategy` |
| `assistant.delta` | `text`, `model`, `provider`, token counts |
| `tool.call` | `tool`, `call_id`, `input`, `output`, `ok`, `error` |
| `approval.required` | `approval_id`, `run_id`, `tool`, `action`, `resource`, `reason`, `arguments` |
| `approval.resolved` | `approval_id`, `approved` |
| `run.checkpoint` | internal checkpoint payload |
| `run.finished` | `text`, optional `partial`, `reason` |
| `run.failed` | error detail |
| `heartbeat` | `{}` every 15 idle seconds |

Rules:

- sequence numbers are monotonic per run;
- send `Last-Event-ID` to resume; v1 replays stored events after that sequence;
- terminal state is `succeeded`, `failed` or `cancelled`;
- `assistant.delta` carries the model response text for that step, not a
  per-token delta; the client appends it in sequence order;
- the stream ends after the terminal event.

### `POST /app/v1/runs/{run_id}/cancel`

Returns `{"cancelled": true}`.

### `POST /app/v1/runs/{run_id}/resume`

Returns `Run`.

## 7. Approvals

### `GET /app/v1/approvals`

Query: `status` (`pending`, `approved`, `denied`, `expired`), `cursor`, `limit`.
Returns `Page[ApprovalDto]`.

### `POST /app/v1/approvals/{approval_id}/approve`

Body: `{"scope": "", "ttl_minutes": 0}`. Returns the updated approval.

### `POST /app/v1/approvals/{approval_id}/deny`

Body: `{"reason": ""}`. Returns the updated approval.

A user may decide only their own approvals; administrators may decide any.
Other requests return `403`.

## 8. Workspaces and environment

### `GET /app/v1/workspaces`

Query: `cursor`, `limit`. Returns `Page[WorkspaceSummary]`.

```json
{
  "workspace_id": "uuid",
  "name": "VIRA Server",
  "owner_user_id": 1,
  "organization_id": null,
  "usage": {"files": 10, "bytes": 4000, "quota": 536870912, "percent": 0.001},
  "environment": {"state": "stopped", "image": "python:3.12-slim", "network_enabled": true, "started_at": "", "last_error": ""}
}
```

`environment.state` is `running` or `stopped`.

### `POST /app/v1/workspaces`

```json
{"name": "Project", "organization_id": null}
```

Returns `WorkspaceSummary`.

### `GET /app/v1/workspaces/{workspace_id}`

Returns `WorkspaceSummary`.

### `PATCH /app/v1/workspaces/{workspace_id}`

```json
{"name": "Renamed"}
```

Returns `WorkspaceSummary`.

### `DELETE /app/v1/workspaces/{workspace_id}`

Stops the environment and deletes the workspace row, files and snapshots.
Returns `{"deleted": true}`.

### Files

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/workspaces/{id}/files?path=&cursor=&limit=` | `Page[WorkspaceFileEntry]` |
| `GET` | `/app/v1/workspaces/{id}/file?path=&max_bytes=` | `WorkspaceFileContent` |
| `PUT` | `/app/v1/workspaces/{id}/file` | write `{path, content}` |
| `DELETE` | `/app/v1/workspaces/{id}/file?path=` | delete one file |

File entries have `path`, `name`, `kind`, `size`. File content has `path`,
`content`, `size`, `truncated`.

### Environment lifecycle

| Method | Path | Effect |
|---|---|---|
| `GET` | `/app/v1/workspaces/{id}/environment` | current status |
| `POST` | `/app/v1/workspaces/{id}/environment/start` | start container |
| `POST` | `/app/v1/workspaces/{id}/environment/stop` | stop container |
| `POST` | `/app/v1/workspaces/{id}/environment/reset` | recreate container, keep files |

### Commands

`POST /app/v1/workspaces/{id}/environment/exec`

```json
{"command": "python3 app.py", "timeout_seconds": 0}
```

Returns:

```json
{"job_id": "uuid", "status": "running"}
```

`GET /app/v1/workspaces/{id}/environment/jobs/{job_id}/stream`

```text
event: stdout
data: {"text":"..."}

event: done
data: {"job_id":"uuid","status":"succeeded","exit_code":0,"truncated":false}
```

`POST /app/v1/workspaces/{id}/environment/jobs/{job_id}/cancel` returns
`{"cancelled": true}`.

### Snapshots

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/workspaces/{id}/environment/snapshots` | `Page[WorkspaceSnapshot]` |
| `POST` | `/app/v1/workspaces/{id}/environment/snapshots` | create `{label}` |
| `POST` | `/app/v1/workspaces/{id}/environment/snapshots/{snapshot_id}/restore` | restore, creates pre-restore snapshot |
| `DELETE` | `/app/v1/workspaces/{id}/environment/snapshots/{snapshot_id}` | delete |

Restore and delete are destructive and must be confirmed in the client.

## 9. Knowledge

### `GET /app/v1/knowledge/search`

Query: `q` required, `scopes` comma separated, `kinds` comma separated,
`cursor`, `limit` (default 20). Returns `Page[KnowledgeItemDto]`.

```json
{
  "item_id": "uuid",
  "title": "Refund policy",
  "excerpt": "Refunds within thirty days.",
  "scope": "personal",
  "kind": "fact",
  "status": "verified",
  "updated_at": "2026-12-05T00:00:00+00:00",
  "score": 0.42
}
```

### Items

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/knowledge/items` | list items |
| `POST` | `/app/v1/knowledge/items` | create `{content, scope, kind, title, organization_id}` |
| `PATCH` | `/app/v1/knowledge/items/{id}` | correct `{content, note}` |
| `DELETE` | `/app/v1/knowledge/items/{id}` | deprecate |
| `GET` | `/app/v1/knowledge/items/{id}/revisions` | revision page |
| `POST` | `/app/v1/knowledge/items/{id}/rollback/{version}` | rollback |
| `POST` | `/app/v1/knowledge/items/{id}/feedback` | `{useful, muted, note}` |
| `POST` | `/app/v1/knowledge/items/{id}/promote` | `{target_scope, organization_id}` |

Scopes: `personal`, `conversation`, `agent`, `org`, `global`, `system`.
Kinds: `note`, `fact`, `decision`, `preference`, `procedure`, `lesson`.

### Documents

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/knowledge/documents` | list documents |
| `POST` | `/app/v1/knowledge/documents` | create from `{filename, content_base64, title, source, organization_id}` |
| `POST` | `/app/v1/knowledge/documents/upload` | multipart upload, query `title`, `source`, `organization_id` |
| `DELETE` | `/app/v1/knowledge/documents/{document_id}` | delete |

Document summary: `document_id`, `title`, `source`, `version`, `chunk_count`,
`organization_id`.

## 10. Devices

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/devices` | device page |
| `GET` | `/app/v1/devices/{id}` | device detail |
| `PATCH` | `/app/v1/devices/{id}` | `{name, visibility}` |
| `DELETE` | `/app/v1/devices/{id}` | revoke |
| `GET` | `/app/v1/devices/{id}/insights?days=` | insight page |
| `GET` | `/app/v1/devices/{id}/trend?days=` | trend page |
| `GET` | `/app/v1/devices/{id}/consent` | consent page |
| `POST` | `/app/v1/devices/{id}/consent` | `{event_type, granted}` |
| `GET` | `/app/v1/devices/{id}/commands` | command page |
| `POST` | `/app/v1/devices/{id}/commands` | `{command_type, payload}` |

Pairing:

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/app/v1/devices/pairing` | user | create `{device_name, ttl_seconds}` |
| `POST` | `/app/v1/devices/pairing/claim` | none | claim `{code, name, platform, app_version, capabilities}` |
| `GET` | `/app/v1/devices/pairing/{pairing_id}` | user | poll state |
| `DELETE` | `/app/v1/devices/pairing/{pairing_id}` | user | cancel |

Companion ingestion, authenticated by device credential, not user bearer:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/app/v1/client/events` | `{events: [...]}` schema-validated batch |
| `GET` | `/app/v1/client/commands` | pending commands |
| `POST` | `/app/v1/client/commands/{command_id}/ack` | `{status, result}` |

Device credential header: `X-Device-Credential: <credential>` or
`Authorization: Bearer <credential>`.

## 11. Notifications, inbox, account and models

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/app/v1/notifications` | notification page |
| `POST` | `/app/v1/notifications/{id}/read` | mark read |
| `GET` | `/app/v1/inbox` | agent mailbox page |
| `GET` | `/app/v1/account` | account summary |
| `POST` | `/app/v1/account/password` | `{current_password, new_password}` |
| `POST` | `/app/v1/account/sessions/revoke-all` | revoke every session |
| `GET` | `/app/v1/account/export` | full account export |
| `DELETE` | `/app/v1/account` | delete the account |
| `GET` | `/app/v1/models` | model catalog |
| `POST` | `/app/v1/models/select` | `{provider, model}` |

## 12. Administrator API

Mounted at `/admin/v1`, administrator role required. Non-administrators receive
`403 forbidden.action`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/admin/v1/users` | user page |
| `POST` | `/admin/v1/users` | create user |
| `PATCH` | `/admin/v1/users/{public_id}` | update role or status |
| `DELETE` | `/admin/v1/users/{public_id}` | delete user |
| `GET` | `/admin/v1/organizations` | organization page |
| `GET` | `/admin/v1/audit` | audit page |
| `GET` | `/admin/v1/operations/health` | health report |
| `GET` | `/admin/v1/operations/jobs` | job page |
| `GET` | `/admin/v1/knowledge/health` | retrieval health |
| `GET` | `/admin/v1/knowledge/evaluations` | evaluation history |
| `POST` | `/admin/v1/knowledge/reindex` | reindex documents |

## 13. Contract freeze and code generation

```text
docs/reference/openapi-app-v1.json      frozen schema
vira_server/tests/contracts/app_v1_paths.json    path snapshot
vira_server/tests/test_client_api_contract.py    schema and behavior
vira_server/tests/test_client_api_sse.py         stream behavior
scripts/export_app_openapi.py           regenerate the frozen schema
```

Regenerate after an intentional additive change:

```bash
python3 scripts/export_app_openapi.py
python3 - <<'PY'
import json, tempfile
from pathlib import Path
from vira_server.api.app import create_app
from vira_server.platform.settings import ServerSettings
with tempfile.TemporaryDirectory() as tmp:
    app = create_app(ServerSettings(data_dir=Path(tmp)))
    paths = sorted(p for p in app.openapi()["paths"] if p.startswith(("/app/v1", "/admin/v1")))
Path("vira_server/tests/contracts/app_v1_paths.json").write_text(json.dumps(paths, indent=2) + "\n")
PY
```

A change that removes a path, changes a type or makes an optional field required
requires a new namespace, not an edit to this contract.

## 14. Known v1 limitations

- refresh does not rotate tokens;
- message idempotency keys are accepted but not deduplicated yet;
- message attachments are not supported;
- conversation archive is not persisted;
- `assistant.delta` is step-level text, not per-token streaming;
- resumable uploads are not implemented; document upload is one multipart request;
- operator, plugin, provider and raw tool administration stay on the internal API.
