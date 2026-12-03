# API v1 redesign

Status: canonical v1 and async chat implemented
Last updated: 2026-12-03
Related: [Component integration](component-integration.md), [Kernel rewrite](kernel-rewrite.md)

This document replaces the mixed versioned/unversioned API surface with one
canonical contract. It also defines asynchronous chat runs and partial PATCH
semantics.

## Decisions

1. **One API version: `/api/v1`.**
   - HTML pages stay at `/`, `/login`, `/chat`, `/dashboard`, `/setup`.
   - API routes do not live at the root.
   - Unversioned API routes are temporary aliases only during the web-UI
     migration, then removed.

2. **Resources have a consistent shape.**
   - `GET /api/v1/<resource>` — list with cursor/limit.
   - `GET /api/v1/<resource>/{id}` — read one.
   - `POST /api/v1/<resource>` — create, `201`.
   - `PATCH /api/v1/<resource>/{id}` — partial update.
   - `DELETE /api/v1/<resource>/{id}` — delete, `204`.

3. **PATCH is partial.**
   - Only fields present in the JSON body are changed.
   - Unknown fields are rejected with `422`.
   - `null` clears an optional field.
   - Collection/map fields replace the value, not merge.
   - `updated_at` is returned; optional `If-Unmodified-Since` guards races.

4. **Chat is asynchronous.**
   - Submit returns a run immediately.
   - Poll, stream and cancel operate on the run.
   - The old synchronous `/api/v1/chat` endpoint is removed.
   - `/api/v1/chat/stream` remains for clients that want live progress.

5. **Agent file edits stay patch-like.**
   - `workspace.edit_file` continues to apply scoped text/file patches.
   - HTTP PATCH is for resource metadata, not file contents.

## Canonical core routes

```text
POST   /api/v1/auth/login
POST   /api/v1/auth/logout
GET    /api/v1/auth/me

GET    /api/v1/conversations
POST   /api/v1/conversations
GET    /api/v1/conversations/{id}
PATCH  /api/v1/conversations/{id}
DELETE /api/v1/conversations/{id}
GET    /api/v1/conversations/{id}/messages

POST   /api/v1/chat/runs
GET    /api/v1/chat/runs/{run_id}
GET    /api/v1/chat/runs/{run_id}/events
POST   /api/v1/chat/runs/{run_id}/cancel
POST   /api/v1/chat/runs/{run_id}/retry

GET    /api/v1/agents
GET    /api/v1/agents/{id}
PUT    /api/v1/agents/{id}
PATCH  /api/v1/agents/{id}
DELETE /api/v1/agents/{id}
GET    /api/v1/agents/{id}/policy
GET    /api/v1/agents/{id}/versions
GET    /api/v1/agents/{id}/versions/{revision}
POST   /api/v1/agents/{id}/versions/{revision}/activate

GET    /api/v1/tools
GET    /api/v1/tools/calls
GET    /api/v1/tools/{name}

GET    /api/v1/knowledge/items
POST   /api/v1/knowledge/items
GET    /api/v1/knowledge/items/{id}
PATCH  /api/v1/knowledge/items/{id}
DELETE /api/v1/knowledge/items/{id}

GET    /api/v1/memories
POST   /api/v1/memories
GET    /api/v1/memories/{id}
DELETE /api/v1/memories/{id}

GET    /api/v1/workspaces
POST   /api/v1/workspaces
GET    /api/v1/workspaces/{id}
PATCH  /api/v1/workspaces/{id}
DELETE /api/v1/workspaces/{id}

GET    /api/v1/system/health
GET    /api/v1/system/config
PATCH  /api/v1/system/config
GET    /api/v1/system/metrics
GET    /api/v1/system/security
GET    /api/v1/system/orchestration
```

Kernel control stays under `/api/v1/kernel/*`.

## Async chat contract

### Submit

```http
POST /api/v1/chat/runs
Idempotency-Key: <required>
Content-Type: application/json

{
  "message": "What is time now?",
  "conversation_id": null,
  "agent_id": null,
  "workspace": null,
  "metadata": {}
}
```

Response `202 Accepted`:

```json
{
  "run_id": "uuid",
  "conversation_id": "uuid",
  "message_id": "uuid",
  "status": "queued",
  "status_url": "/api/v1/chat/runs/{run_id}",
  "events_url": "/api/v1/chat/runs/{run_id}/events"
}
```

Reusing the `Idempotency-Key` returns the existing run.

### Poll

```http
GET /api/v1/chat/runs/{run_id}
```

```json
{
  "run_id": "uuid",
  "conversation_id": "uuid",
  "status": "queued|running|succeeded|failed|cancelled",
  "response": "...",
  "error": null,
  "created_at": "...",
  "updated_at": "..."
}
```

### Stream

```http
GET /api/v1/chat/runs/{run_id}/events
Accept: application/x-ndjson
```

The stream emits the existing progress event shapes (`started`, `status`,
`assistant_delta`, `tool_start`, `tool_end`, `metrics`, `done`, `error`).

### Cancel

```http
POST /api/v1/chat/runs/{run_id}/cancel
```

Cancellation is cooperative:

1. mark the run `cancelled`;
2. set the process-wide cancellation token;
3. stop at the next agent step;
4. cancel in-flight tools where possible;
5. persist the partial trace.

## Runtime change

Current `_submit_chat` does four jobs in one HTTP call:

1. validate the request;
2. create conversation, message and run;
3. publish `user.message`;
4. wait for `agent.response`, then persist the result.

Split it into:

```text
prepare_chat_run(...) -> ChatRunHandle
finish_chat_run(handle) -> result
submit_chat_run(handle) -> background task
```

- `prepare_chat_run` is shared by sync and async entry points.
- `submit_chat_run` creates the background task and returns immediately.
- The sync endpoint awaits `finish_chat_run`.
- The async endpoint returns the handle.
- The run record is the durable source of truth.
- A process restart marks `queued`/`running` runs interrupted and recoverable.

## PATCH rules

Example workspace PATCH:

```http
PATCH /api/v1/workspaces/{id}
Content-Type: application/json

{"name": "new-name", "execution_mode": "host"}
```

Only `name` and `execution_mode` change. Omitted fields are untouched.

Rules:

- Pydantic model uses `Optional[...]` with `model_fields_set`/`exclude_unset`.
- Unknown fields return `422` because `extra="forbid"`.
- Explicit `null` clears nullable fields.
- Server-owned fields (`id`, `created_at`, `owner_user_id`) are rejected.
- Path changes are not a PATCH; they require a move operation.
- The response is the full updated resource.

## Web UI migration

1. Add the async chat endpoints.
2. Update `vira/web/frontend/src/pages/ChatPage.tsx` to submit, then poll or stream the run.
3. Update all `fetch()` paths to `/api/v1/...`.
4. Add GET-by-id endpoints where missing.
5. Remove unversioned API aliases.
6. Update OpenAPI contract tests and docs.

## Migration order

1. Add `/api/v1/chat/runs` submit/poll/cancel/stream.
2. Remove the blocking chat path and keep stream/run helpers.
3. Add missing GET-by-id endpoints and partial PATCH models.
4. Move config/context/metrics/security/orchestration under `/api/v1/system`.
5. Move the web UI to versioned endpoints.
6. Remove unversioned API routes.
7. Add API conformance tests for every resource shape.

## Acceptance

- Every API call in the web UI uses `/api/v1`.
- No API route is mounted at the root.
- A long chat run returns `202` immediately, can be polled/streamed/cancelled.
- Cancelling a run stops further tool calls.
- Every resource has consistent list/get/create/patch/delete behavior.
- PATCH only changes supplied fields and rejects unknown/server-owned fields.
- Full suite, docs build and performance gates pass.
