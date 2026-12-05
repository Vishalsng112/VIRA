# VIRA Server — Whitebox Audit Report

- **Date:** 2026-12-05
- **Base commit:** `2743d17` (`fix: resolve sandbox workspace mount under host networking`)
- **Image:** `vira-tester:verified`, built from `deploy/Dockerfile`
- **Runtime:** Docker 29.9.1, host networking, fresh SQLite/data/workspace/storage volumes
- **Server version:** `0.8.0-alpha.1`
- **Method:** source inspection, live API probes, structured/console log inspection, and direct SQLite inspection
- **Source changes made:** none
- **Status:** 26 open findings — 3 critical, 5 high, 14 medium, 4 low

This is a whitebox pass. It complements, and does not replace, the black-box verification in
`VIRA_SERVER_TEST_REPORT.md`. Black-box checks can all pass while the framework still has
cross-tenant and data-lifecycle defects that only show up when source, database state and logs are
inspected together.

---

## 1. Executive summary

The most serious problems are not isolated endpoint bugs. They are framework-level ownership and
lifecycle gaps:

1. **User deletion is incomplete.** Deleting a user leaves owned rows behind, and SQLite reuses the
   deleted integer user ID. A new account can therefore inherit the deleted user's organization,
   household, tool calls, grants, approvals and agent definitions. This is a direct cross-tenant
   takeover path.
2. **Approval gates are self-service.** Any authenticated user can create an arbitrary reusable
   grant for themselves through `/api/v1/grants`, then use it to bypass `ask` policy decisions.
3. **Organization-scoped knowledge is authorized by the request body.** A user who is not a member of
   an organization can read, create and promote knowledge in that organization by supplying its ID.

Several secondary issues are consistent with the same pattern: admin-only behavior exists in one
route but is missing from a compatibility or client-API twin, and documented security/config behavior
is not wired into the code.

---

## 2. Findings

### WB-01 — Critical — User deletion leaves owned data behind; user-ID reuse reassigns it

**Observed**

Deleting a user through the admin API removes only the `users` row and sessions. It does not run the
account-data cleanup used by `DELETE /api/v1/account`. A subsequent user receives the deleted user's
integer ID because SQLite reuses the highest row ID, and inherits every row keyed by that integer.

Reproduced on a fresh stack:

```text
create dave (user_id=4) -> dave creates "Dave Org" and "Dave Home" -> admin deletes dave
create eve    (user_id=4) -> eve GET /api/v1/organizations      => Dave Org (owner_user_id=4)
                            eve GET /api/v1/family/households     => Dave Home
                            eve GET .../members                   => eve is owner/admin
```

```text
create frank (user_id=5) -> frank invokes core.echo with FRANK-TOOL-SECRET -> admin deletes frank
create grace (user_id=5) -> grace GET /api/v1/tools/calls => frank's call, arguments and result
```

```text
create ivy (user_id=6) -> ivy creates a dev.exec grant and a pending approval -> admin deletes ivy
create jack (user_id=6) -> jack GET /api/v1/grants and /api/v1/approvals => ivy's grant and approval
```

Self-deletion (`DELETE /api/v1/account`) is also incomplete. It removes sessions, memberships,
notebooks and that user's audit rows, but leaves organizations, households, tool calls, grants,
approvals, agent definitions and prompt versions.

Direct SQLite inspection confirmed orphan rows:

```text
organizations        owner_user_id = 4   (user 4 no longer exists)
household_members    user_id = 4
tool_calls           user_id = 5, arguments/result contain FRANK-TOOL-SECRET
grants               principal_id = "user:6"
approvals            principal_id = "user:6"
agent_definitions    user-owned definitions are not deleted by delete_user_data()
```

**Root cause**

- `IdentityService.delete_user()` calls only `revoke_user_sessions()` and `Users.delete()`.
- `AccountService.delete()` composes cleanup for some modules but omits `security`, `tools`,
  organization/household ownership and `agent_definitions`/`agent_prompt_versions`.
- `users.id` is `INTEGER PRIMARY KEY` without `AUTOINCREMENT`, so SQLite reuses deleted IDs.
- Most tables have no `FOREIGN KEY ... ON DELETE CASCADE`; `PRAGMA foreign_keys=ON` therefore does
  not protect these relationships.

**Framework-level fix**

- Put user deletion behind one owner (`AccountService` or a dedicated identity lifecycle service) and
  make every module's `delete_user_data` part of the same transaction.
- Delete or reassign all user-keyed rows, including `tool_calls`, `grants`, `approvals`,
  `agent_definitions`, `agent_prompt_versions`, `organizations`, `households`, `login_attempts`, and
  any run/checkpoint/mailbox child rows that are not already covered.
- Add real foreign keys with `ON DELETE CASCADE`/`SET NULL`, or use opaque user IDs as the only
  cross-module identifier.
- Use `INTEGER PRIMARY KEY AUTOINCREMENT` (or UUIDs) so a deleted account cannot be inherited by a
  later account.
- Add a regression test that creates org/household/agent/tool-call/grant/approval data, deletes the
  user through **both** deletion paths, creates a new user, and asserts the new user sees none of it.

---

### WB-02 — Critical — The last administrator can delete the account and reopen first-run setup

**Observed**

On a fresh server:

```text
POST /api/v1/auth/setup {"username":"admin","password":"AdminPass123!"} -> 200
POST /api/v1/auth/login {"username":"admin","password":"AdminPass123!"} -> 200
DELETE /api/v1/account                                                    -> 200
POST /api/v1/auth/setup {"username":"attacker","password":"AttackerPass123!"} -> 200
POST /api/v1/auth/login {"username":"attacker","password":"AttackerPass123!"} -> 200
```

`create_first_admin()` only checks `count_users() > 0`. Once the last user is deleted, the setup
endpoint is open again. The same result is reachable by deleting the last admin through the admin user
API. Demoting the last admin to `user` leaves no recovery administrator and setup remains blocked.

**Root cause**

- No last-admin guard in `update_user`, `delete_user`, or `AccountService.delete`.
- No distinction between "no users" and "no active administrator" in `create_first_admin`.
- Soft-deleted/disabled users still count as users, but no active admin check is made.

**Framework-level fix**

- Reject deletion, demotion and disabling of the last active administrator.
- Require an explicit ownership-transfer step for the last admin.
- Make first-run setup depend on "no active administrator exists" and require an out-of-band recovery
  token when users exist but no admin does.
- Test self-deletion, admin deletion, demotion, disable and password reset as the last admin.

---

### WB-03 — Critical — Any authenticated user can self-grant approval bypasses

**Observed**

The normal approval path works:

```text
POST /api/v1/tools/knowledge.write/invoke
=> {"ok":false,"error":{"code":"tool.approval_required", ...}}
```

But the same user can create a reusable grant and immediately retry:

```text
POST /api/v1/grants
{"capability":"knowledge.write","resource_pattern":"knowledge.*","ttl_seconds":3600}
=> 200

POST /api/v1/tools/knowledge.write/invoke
=> {"ok":true,"data":{"item":{...}}}   # no approval consumed
```

`SecurityService.authorize()` converts an `ASK` decision into `ALLOW` whenever
`GrantStore.allows(owner, capability, resource)` is true. Grants have no provenance or approval link,
and `/api/v1/grants` accepts arbitrary capabilities/patterns from any authenticated user. This makes
the approval gate optional for any user who knows the capability name. Grants can also be persistent
(`ttl_seconds=0`).

**Root cause**

- `SecurityService.add_grant()` performs no authorization or capability ceiling.
- `GrantStore` has no `created_by`, `approval_id`, `agent_id`, scope or maximum-grant metadata.
- `authorize()` trusts every grant equally, regardless of how it was created.

**Framework-level fix**

- Only the approval lifecycle (or an administrator) may create grants.
- Record grant provenance (`approval_id`, creator, agent, scope, expiry) and enforce a capability
  ceiling.
- Do not let a user grant themselves a capability that policy marks `ask`.
- Add a policy test: a user cannot convert `ask` to `allow` without an approved approval.

---

### WB-04 — High — Organization knowledge is readable and writable with an arbitrary organization ID

**Observed**

Admin writes organization knowledge:

```text
POST /api/v1/knowledge/write
{"content":"ORG-PRIVATE-MARKER","scope":"org","organization_id":"<admin-org>"}
```

Bob, who is **not** a member, can read it:

```text
POST /api/v1/knowledge/search
{"text":"ORG-PRIVATE-MARKER","scopes":["org"],"organization_id":"<admin-org>"}
=> 200 with the admin's item
```

The same leak exists through:

- `GET /api/v1/knowledge/search?q=...&organization_id=<org>`
- `GET /api/v1/search?q=...&organization_id=<org>` (global command palette)

Bob can also write and promote into the organization through the client API:

```text
POST /app/v1/knowledge/items
{"content":"BOB-INJECTED-ORG-KNOWLEDGE","scope":"org","organization_id":"<admin-org>"}
=> 200, item stored with Bob as author

POST /app/v1/knowledge/items/<bob-item>/promote
{"target_scope":"org","organization_id":"<admin-org>"}
=> {"promoted":true}
```

**Root cause**

- `scope_filters()` and `can_read`/`can_write`/`can_promote` trust the `organization_id` passed in the
  request. They never verify that the authenticated user is a member of that organization.
- Canonical `POST /knowledge/write` has a `require_organization` check, but `POST /knowledge/search`
  and the client-API create/promote paths do not.
- The same problem exists in the compatibility search route and global search.

**Framework-level fix**

- Resolve the caller's organization memberships once and pass a verified set of organization IDs into
  knowledge queries.
- Reject any `organization_id` not in that set at the API boundary **and** in the knowledge service.
- Apply the check consistently to search, write, promote, revisions, events and documents.
- Add cross-user tests for all three search routes and both client write/promote routes.

---

### WB-05 — High — MCP server environment secrets are returned to every authenticated user

**Observed**

Admin creates an MCP server with a secret environment value:

```text
POST /api/v1/mcp/servers
{"name":"secret-mcp","transport":"stdio","command":"echo","env":{"API_KEY":"MCP-SECRET-MARKER"}}
=> 200, response includes env
```

Bob, a normal user, lists MCP servers:

```text
GET /api/v1/mcp/servers
=> 200 [{"name":"secret-mcp","env":{"API_KEY":"MCP-SECRET-MARKER"}, ...}]
```

`MCPServerConfig.env` is part of the public response model, and the list route has no admin check.
The same route also lets a normal user see command lines, URLs, allowed/denied tools and the last
connection error.

**Root cause**

- `build_mcp_router()` marks write/connect/delete as admin but leaves `GET /mcp/servers`,
  `GET /mcp/servers/{id}/tools`, `GET /mcp/tools` and policy listing available to all authenticated
  users.
- `MCPServerConfig` exposes `env` instead of a redacted view.

**Framework-level fix**

- Return a redacted MCP DTO (`has_env`, never values) to non-admin callers.
- Keep server configuration and connection control admin-only; expose only a tool catalog to normal
  users if that is a product requirement.
- Add a secret-leak regression test that creates an MCP server as admin and lists it as a normal user.

---

### WB-06 — High — Agent definitions and prompt history are readable across users

**Observed**

Admin creates a private agent with a secret prompt. Bob can read it by name:

```text
GET /api/v1/agents/private-agent
=> {"agent":{"name":"private-agent","prompt":"SECRET-PROMPT-MARKER", ...}}

GET /api/v1/agents/private-agent/versions?include_payload=true
=> prompt in revision payload

GET /api/v1/agents/private-agent/prompts
=> prompt in prompt history
```

Bob cannot update the agent (`PATCH` correctly returns 403), but read access already leaks another
user's private system prompt and configuration.

**Root cause**

- `AgentService.prompt_history()` is unscoped.
- The canonical `/api/v1/agents/{agent_id}/prompts` route calls it without checking ownership.
- Compatibility `GET /api/v1/agents/{agent_id}` and `GET /api/v1/agents/{agent_id}/versions` also
  read any definition by name.

**Framework-level fix**

- Apply the same visibility/ownership rule used by `list_definitions()` to every single-agent read.
- Return 404 (not 403) for another user's private agent to avoid existence leaks.
- Add read/update/delete matrix tests with two users and a custom agent.

---

### WB-07 — High — Household role escalation and organization member-list authorization gap

**Observed**

A household guest can add another user as an administrator:

```text
admin creates household; adds Bob as "guest"
Bob POST /api/v1/family/households/<id>/members
{"user_id":<charlie>,"role":"admin"}
=> 200, Charlie is now household admin
```

Organization members can be listed by any authenticated user who knows the organization ID:

```text
Bob GET /api/v1/organizations/<admin-org>/members
=> 200 [{"user_id":1,"role":"owner"}]
```

**Root cause**

- `add_household_member()` checks only "is any household member", not "is household admin".
- `list_organization_members()` checks that the organization exists but not that the caller is a member
  or admin.

**Framework-level fix**

- Enforce household roles for member management: only household admin/owner may add or change roles.
- Enforce organization membership for member listing, or make it admin-only.
- Add role-escalation tests for guest/child -> admin and org non-member listing.

---

### WB-08 — High — Non-admin client can change the server-wide default model

**Observed**

Bob changes the global model through the client API:

```text
POST /app/v1/models/select {"provider":"echo","model":"echo"}
=> 200 {"name":"echo","default":true}

Admin GET /api/v1/models
=> echo is now the default for the whole server
```

The canonical route correctly rejects Bob:

```text
POST /api/v1/models/select
=> 403 forbidden.action "administrator role required"
```

**Root cause**

- `client_api/account.py::select_model()` has no admin check, while
  `api/routes/integrations.py::select_model()` does.
- The client API duplicated an admin operation with a weaker implementation.

**Framework-level fix**

- Reuse one model-selection service/route contract; require admin consistently.
- If per-user model selection is desired, store a user preference instead of mutating the global
  registry.

---

### WB-09 — Medium — Compatibility admin endpoints expose global jobs and alerts to normal users

**Observed**

Bob can list global jobs through the compatibility route:

```text
GET /api/v1/admin/jobs -> 200, includes admin-created job metadata and status
GET /api/v1/jobs/<id>  -> 403, canonical route correctly requires admin
```

Bob can also list global alerts:

```text
GET /api/v1/ops/alerts -> 200, includes the global "no backups" alert
GET /api/v1/operations/alerts -> 403, canonical route correctly requires admin
```

**Root cause**

- `web_compat.admin_jobs()` and `web_compat.legacy_alerts()` have no admin check.
- The compatibility router duplicated the canonical routes with weaker authorization.

**Framework-level fix**

- Remove the duplicate handlers or make them delegate to the canonical admin-checked route.
- Add a route-parity test that every `/api/v1/admin/*` and `/api/v1/ops/*` compatibility route rejects
  a non-admin.

---

### WB-10 — Medium — Public metrics and detailed health violate the documented contract

**Observed**

No authentication is required for:

```text
GET /api/v1/system/metrics        -> 200 full request/event/scheduler metrics
GET /api/v1/system/events/metrics -> 200 event counters
GET /api/v1/system/health         -> 200 component health, event metrics, HTTP counters
```

Docs say:

- `/api/v1/system/health` is a **public minimal status**, with admin detail only for a session;
- `/api/v1/system/metrics` is **administrator**.

The actual health response includes all component states, scheduler counts, event counters and HTTP
metric counters for anonymous callers.

**Root cause**

- The three routes are registered directly on the FastAPI app in `api/app.py`, outside the
  authenticated system router.
- No public-vs-admin projection exists for `HealthReport`.

**Framework-level fix**

- Add an authentication/admin dependency to the metrics routes.
- Split health into a public minimal DTO (`state`, `database`) and an admin detail DTO.
- Update the OpenAPI contract test to assert 401/403 for the protected variants.

---

### WB-11 — Medium — Interactive API docs are enabled despite the security documentation

**Observed**

```text
GET /docs      -> 200 text/html
GET /redoc     -> 200 text/html
GET /openapi.json -> 200
```

`docs/user/security.md` says: "Interactive `/docs` and `/redoc` are disabled by default."

**Root cause**

- `FastAPI(... docs_url="/docs", openapi_url="/openapi.json")` enables them unconditionally.
- There is no setting such as `api_docs_enabled`.

**Framework-level fix**

- Disable docs/redoc by default in production and expose one explicit setting.
- If docs must remain public for local-first installs, correct the security documentation and the
  deployment threat model.

---

### WB-12 — Medium — Error responses are inconsistent and generic 500s bypass the envelope, headers and metrics

**Observed**

The typed error envelope is correct for many `ViraError`s:

```text
GET /api/v1/jobs/nonexistent
=> 404 {"error":{"code":"not_found.resource", ...,"correlation_id":""}}
   response header x-correlation-id: <generated UUID>
```

The body correlation ID is empty even though the header and logs have a generated ID. Other error
classes do not use the envelope at all:

```text
POST /api/v1/auth/login {}                 -> 422 {"detail":[ ... ]}
GET  /api/v1/does-not-exist                -> 404 {"detail":"Not Found"}
POST /api/v1/agents/profiles {"max_steps":"abc"} -> 500 text/plain "Internal Server Error"
POST /api/v1/admin/users {"username":"bob", ...} -> 500 (duplicate username)
POST /api/v1/organizations {"slug":"dup", ...}   -> 500 on duplicate slug
```

The 500 response has no security headers (X-Frame-Options, CSP, referrer policy), no correlation
header, no JSON envelope, and the observability middleware never records the request because the
exception bypasses response handling. In repeated probes, the next request on the same keep-alive
client failed with `ReadError: Connection reset by peer`; a fresh client worked. Metrics confirmed
the 500 was not counted:

```text
http.requests before 500: 1526
after login + metrics GET: 1528   # the failed 500 request was not counted
```

**Root cause**

- Only `ViraError` has an exception handler.
- `RequestValidationError`, `StarletteHTTPException` (unknown routes/methods) and generic `Exception`
  use FastAPI/Starlette defaults.
- `vira_error_handler` reads `request.headers["x-correlation-id"]` instead of
  `current_correlation_id()`.
- Database `IntegrityError` is not mapped to `ConflictError`.

**Framework-level fix**

- Add handlers for `RequestValidationError`, `StarletteHTTPException` and `Exception` using one typed
  error DTO.
- Use `current_correlation_id()` in the handler.
- Map uniqueness violations to typed `409` conflicts.
- Ensure the observability/security middleware records and decorates failures, not only successful
  responses.
- Add contract tests for 401/403/404/405/409/422/429/500 body and header shape.

---

### WB-13 — Medium — The `/app` prefix bypasses the rate limiter, including client login

**Observed**

With the same 600/min limiter:

```text
620 x GET /api/v1/system/info  -> 573 x 401, 47 x 429
620 x GET /app/v1/bootstrap    -> 620 x 401, 0 x 429
```

`RateLimitMiddleware._EXEMPT` includes `"/app"` and matches with `startswith`, so the entire client
API (`/app/v1/...`) is exempt. That includes `/app/v1/auth/login`.

**Root cause**

- The exemption was intended for the static `/app` console but is applied to the client API prefix.
- There is no separate rate-limit policy for `/app/v1/auth/login`.

**Framework-level fix**

- Exempt only the static console paths (`/app`, `/app/`, `/app/index.html`, static assets), not
  `/app/v1`.
- Add a dedicated login rate limit keyed by account and source.
- Test that `/app/v1/auth/login` and `/app/v1/...` are limited while `/app/index.html` is not.

---

### WB-14 — Medium — Trusted-proxy configuration is not implemented; rate limiting is per process and proxy-blind

**Observed**

`VIRA_TRUSTED_PROXIES` is documented but never read. Sending different `CF-Connecting-IP` headers to a
5/min limiter still produced the sixth request as `429`:

```text
CF-Connecting-IP: 203.0.113.0 ... 203.0.113.6
=> 401,401,401,401,401,429,429
```

Sending different `X-Forwarded-For` values did create separate buckets because Uvicorn's proxy-header
handling rewrote `request.client.host` (the local `127.0.0.1` peer was trusted by Uvicorn). This is
not controlled by `VIRA_TRUSTED_PROXIES`, and the rate limiter still has no explicit trusted-proxy
model.

`RateLimitMiddleware` keeps its counters in process memory. With multiple workers/replicas the
effective limit is multiplied by the number of processes.

**Root cause**

- No proxy-header middleware; the app relies on Uvicorn defaults.
- `RateLimitMiddleware` keys only on `request.client.host`.
- No shared limiter backend.

**Framework-level fix**

- Add an explicit trusted-proxy configuration and normalize `request.client` from it.
- Use `CF-Connecting-IP`/`X-Forwarded-For` only when the immediate peer is trusted.
- Document the multi-worker limit, or push counters into a shared store for scaled deployments.
- Test spoofed headers from trusted and untrusted peers.

---

### WB-15 — Medium — Logging flags are documented but ignored

**Observed**

Starting the server with:

```text
VIRA_LOG_JSON=1 VIRA_ACCESS_LOG=0 VIRA_LOG_LEVEL=INFO
```

still produced console text and an access log line for every request:

```text
INFO:     Started server process [8]
INFO:     127.0.0.1:... - "GET /livez HTTP/1.1" 200 OK
```

`configure_logging()` is called with `json_logs=False` unconditionally in both the API and worker.
No code reads `VIRA_LOG_JSON`, `VIRA_ACCESS_LOG` or `VIRA_UVICORN_LOG_LEVEL`.

**Root cause**

- Runtime entry points hard-code `json_logs=False`.
- Uvicorn access logging is left at its default enabled state.
- Documented environment variables are not in the settings/env mapping.

**Framework-level fix**

- Read the logging flags in `load_settings` and pass them to `configure_logging`/`uvicorn.run`.
- Disable Uvicorn access logs when `VIRA_ACCESS_LOG` is off, or document that Uvicorn logs are
  separate.
- Add an integration test that starts with each flag and asserts the output format/presence.

---

### WB-16 — Medium — Security documentation overstates controls that are not implemented

**Observed/code inspection**

| Documented control | Actual |
|---|---|
| Passwords/recovery codes hashed with **bcrypt** | `PasswordHasher` uses **scrypt** (`hashlib.scrypt`) |
| Session secret `VIRA_SESSION_SECRET` signs/protects sessions | Loaded into settings, never read by identity/session code |
| HSTS on HTTPS and `Cross-Origin-Resource-Policy` | No HSTS or CORP header in `SecurityHeadersMiddleware` |
| Cross-site **Origin/Referer** rejection, `csrf_blocked` code | Only `Origin` is checked; `Referer`-only write succeeds with 200; code is `forbidden.origin` |
| Admin-only health/metrics | Metrics and detailed health are public |
| Interactive `/docs` and `/redoc` disabled | Both return 200 |

The Origin rejection response itself lacks the normal security headers because it returns before the
security-header middleware.

**Root cause**

- Security documentation has drifted from the new implementation.
- Several controls were described as implemented during the cutover but were not ported.

**Framework-level fix**

- Decide the actual contract, then either implement the controls or correct the docs and threat model.
- If `session_secret` is not needed because sessions are random hashes, remove it from the docs and
  environment table rather than presenting it as a signing key.
- Put Origin/Referer and CSRF checks in one middleware and use a consistent error code.

---

### WB-17 — Medium — Redaction does not handle JSON/quoted secrets or sensitive object keys

**Observed**

```python
redact('{"password": "hunter2", "api_key": "sk-secret"}')
# unchanged: '{"password": "hunter2", "api_key": "sk-secret"}'

redact('api_key=sk-secret password=hunter2')  # works
```

`redact_value()` only applies `redact()` to values; it never redacts based on a key name. Tool audit
calls:

```python
redact_value(call.arguments)
```

so an argument object like `{"password": "hunter2"}` is persisted unchanged in `tool_calls`. The JSON
formatter also writes exception tracebacks (`record.exc_info`) without redaction.

**Root cause**

- Regex patterns require unquoted `key=`/`key:` forms.
- `redact_value` is value-only, not key-aware.
- Exception text is not passed through redaction.

**Framework-level fix**

- Add a key-aware redactor for dict/list payloads (`password`, `token`, `secret`, `api_key`,
  `authorization`, `cookie`, etc.).
- Support quoted JSON keys in `redact()`.
- Redact exception tracebacks before writing structured logs.
- Add unit tests for both JSON and nested object forms.

---

### WB-18 — Medium — Failed logins and lockouts are not audited

**Observed**

After two failed logins for a nonexistent user, the admin audit endpoint contained only:

```text
session.created
user.created
```

`login_attempts` had the failure row, but no `auth_audit` row existed for:
- failed login,
- account lockout,
- logout,
- session revocation,
- organization/household membership changes.

The security page says authentication and admin actions are auditable.

**Root cause**

- `IdentityService.authenticate()` records only successful `session.created` audits.
- Throttle failure/lockout transitions have no audit hook.
- Admin actions outside `IdentityService` do not write to `auth_audit`.

**Framework-level fix**

- Record typed audit events for login failure, lockout, unlock, logout, revocation and membership
  changes.
- Keep secrets out of audit details.
- Add audit tests for a failed-login/lockout sequence and for org/household member changes.

---

### WB-19 — Medium — The configuration reference lists sections that make the server fail to start

**Observed**

Following `docs/reference/configuration.md` with:

```yaml
server:
  auth:
    session_secret: x
  sandbox:
    backend: container
```

fails in `load_settings()`:

```text
ValidationError: 2 validation errors for ServerSettings
auth: Extra inputs are not permitted
sandbox: Extra inputs are not permitted
```

The actual schema is flat under `server` (`session_secret`, `sandbox_backend`, etc.). The docs also
refer to `auth.secret_key`, `rate_limits`, `jobs`, `metrics`, `notifications`, `agent_scheduler` and
other sections that are not `ServerSettings` fields.

**Root cause**

- The configuration reference still describes the legacy nested configuration.
- `ServerSettings` uses `extra="forbid"`, so the documented shape fails closed at startup.

**Framework-level fix**

- Regenerate the configuration reference from `ServerSettings`/`config.yaml`, or add a compatibility
  migration layer for the documented nested sections.
- Add a docs test that validates every documented YAML example by calling `load_settings()`.
- Add a `config-migrate` test for the old nested shape.

---

### WB-20 — Medium — Approval requests expire after 5 minutes, not the documented 30 minutes

**Observed/code inspection**

```python
ApprovalStore.create(request, ttl_seconds: int = 300)
```

All normal request-approval paths call `create(request)` without a TTL. The security docs say
"expiry (30 minutes by default)"; the reference configuration also says `ttl_minutes` defaults to
`30`.

**Root cause**

- Store default and documentation disagree.
- No settings field controls approval TTL.

**Framework-level fix**

- Add `approval_ttl_seconds`/`ttl_minutes` to settings, default it to 1800, and pass it through the
  approval service.
- Add an expiry test for 30 minutes and an explicit configured value.

---

### WB-21 — Medium — Backups ignore `database_url` and only support the default SQLite path

**Observed/code inspection**

```python
BackupService._source() -> settings.data_dir / "vira-server.sqlite3"
```

With `database_url = sqlite:////tmp/.../custom.sqlite3`, `_source()` still returns
`/tmp/.../vira-server.sqlite3`. With PostgreSQL, it also targets a local SQLite file. `create()` uses
`sqlite3.connect()` directly and `restore()` uses `sqlite3.backup()`.

The docs tell PostgreSQL/S3 users to use the in-app backup job, but in-app backup cannot back up a
PostgreSQL or custom-SQLite database.

**Root cause**

- Backup service is hard-coded to the default SQLite file.
- No database adapter method exposes a backup/restore contract.

**Framework-level fix**

- Add a `DatabaseBackup` adapter selected from `database_url` (SQLite file copy, `pg_dump`/restore or
  provider snapshot for PostgreSQL).
- Fail with a typed configuration error when backups are requested for an unsupported backend.
- Test custom SQLite path, PostgreSQL and restore-drill behavior.

---

### WB-22 — Medium — Admin tool audit only shows the admin's own calls; usage is global

**Observed**

Bob invokes `core.echo`. Bob sees his call, but admin sees none:

```text
GET /api/v1/tools/calls (Bob)   => Bob's call with arguments/result
GET /api/v1/tools/calls (Admin) => []
GET /api/v1/tools/usage (Admin) => global counts
```

The security docs list tool calls as auditable and describe administrator audit access. The canonical
tool-call route always passes `user.user_id`, even for admin. The effects route, by contrast, already
passes `None` for admin.

**Root cause**

- `api/routes/tools.py::list_calls()` does not branch on `user.is_admin`.
- `ToolCallStore.list_calls(None)` already supports global listing, so the route is the only missing
  piece.

**Framework-level fix**

- For admin, call `audit.list_calls(None, limit)`; keep user-scoped calls for normal users.
- Add a test where a normal user invokes a tool and an admin can see it in the audit.

---

### WB-23 — Low — Create responses omit timestamps that the stored row already has

**Observed**

`POST /api/v1/knowledge/write` returns:

```json
{"created_at": "", "updated_at": "", ...}
```

A subsequent list returns the real values:

```json
{"created_at":"2026-12-05T14:43:03.475020+00:00",
 "updated_at":"2026-12-05T14:43:03.475020+00:00"}
```

`POST /api/v1/jobs` similarly returns `"created_at": ""` while the job row and later GET have a real
timestamp.

**Root cause**

- Store `create` methods construct the API model before re-reading the persisted row, or omit the
  timestamp fields in the returned object.
- The API contract allows the blank value, so clients may cache/sort incorrectly.

**Framework-level fix**

- Return the persisted row after insert, or populate timestamps on the constructed model.
- Add create-vs-get equality tests for timestamp fields.

---

### WB-24 — Low — Admin console reads health fields the API does not return

**Observed/code inspection**

`OperationsPage.tsx` reads:

```text
health.kernel_state
health.schema_version
conformance.findings
components.filter(c => c.state === "running")
```

The server returns `HealthReport.state` (values such as `healthy`), has no `kernel_state` or
`schema_version`, and component states are `healthy`, not `running`. The UI therefore displays
fallback values (`unknown`, `—`, `0 findings`, `0 running`) even when the server is healthy.

`app.tsx` also probes `health.status`, which is absent (`state` is the field), so it falls back to
"healthy" without checking degradation.

**Root cause**

- The web console and the new health contract were not updated together.

**Framework-level fix**

- Either add a versioned console DTO with the expected fields or update the frontend to the canonical
  `state/components` contract.
- Add a contract test or generated client types shared by server and console.

---

### WB-25 — Low — `/api/v1/events/stream` is a placeholder, not an event stream

**Observed/code inspection**

`web_compat.event_stream()` yields one `ready` event and then keepalive comments. It never subscribes
to the platform `EventBus`. The knowledge page opens this endpoint and expects `knowledge.*` events to
update its live badge/list.

**Root cause**

- Compatibility endpoint is a stub from the cutover.
- No bridge exists from `EventBus` subscriptions to SSE.

**Framework-level fix**

- Bridge the authenticated SSE endpoint to the event bus with per-user filtering, or mark the endpoint
  as unsupported and remove the UI's live-event claim.
- Add an integration test that publishes a knowledge event and observes it on the stream.

---

### WB-26 — Low — Session/login-attempt cleanup is registered but never scheduled

**Observed/code inspection**

- `identity.purge_sessions` is registered as a job handler but no code enqueues it.
- Expired sessions are removed only when that exact token is presented to `resolve_principal()`.
- `login_attempts` rows are cleared only when the same key attempts a login after expiry.
- The worker does not register `identity.purge_sessions` or `agent.run_due_schedules`; those handlers
  live in the API process and are never scheduled there.

**Root cause**

- Cleanup handlers exist without a scheduler/job that invokes them.
- Retention is not part of the maintenance run.

**Framework-level fix**

- Enqueue session/login-attempt cleanup from the scheduler or include it in the maintenance retention
  job.
- Register the same handlers in the worker if the worker is the execution plane.
- Add a test with an expired session/attempt and assert cleanup after the scheduled interval.

---

## 3. What passed

The same whitebox stack also confirmed these boundaries behave correctly:

- personal knowledge search/list is scoped to the owner;
- workspace read/write/delete is owner-scoped and path traversal is rejected;
- conversation/run/approval reads are owner-scoped (except the agent-definition reads in WB-06);
- notification list is user-scoped;
- device list/commands are user/grant-scoped;
- `dev.write` and `dev.exec` share the workspace after the previous host-network fix;
- backup `restore-live` restored the database and removed post-backup state;
- worker heartbeat and `noop` job processing worked;
- public health/`livez` and admin audit endpoints returned expected status codes for the tested cases.

These should be kept as regression tests while the findings above are fixed.

---

## 4. Recommended fix order

The coupling-ordered execution plan is in
[`VIRA_SERVER_WHITEBOX_FIX_PLAN.md`](VIRA_SERVER_WHITEBOX_FIX_PLAN.md). It is intentionally sorted by
blast radius and coupling, not severity, so isolated route/DTO fixes land before identity and
data-lifecycle changes.

The only exceptions are the two critical identity findings:

1. **WB-02** — add last-admin protection first. It is a local identity-service guard and blocks the
   "delete last admin, reopen setup" takeover.
2. **WB-01** — stop user-ID reuse, then centralize account deletion and cascades. This is the widest
   change and must be one coordinated identity-lifecycle change, not scattered `DELETE` statements.

All other findings follow the coupling order in the fix plan.

---

## 5. Suggested regression tests (framework level)

- `test_user_delete_cascades_all_owned_rows_and_never_reuses_identity`
- `test_last_admin_cannot_delete_demote_or_disable_self`
- `test_self_grant_cannot_bypass_ask_policy`
- `test_organization_knowledge_requires_verified_membership_for_read_write_promote`
- `test_mcp_env_is_redacted_for_non_admin`
- `test_agent_definition_and_prompt_history_are_owner_scoped`
- `test_household_guest_cannot_grant_admin`
- `test_organization_member_list_requires_membership`
- `test_client_model_selection_requires_admin_or_is_per_user`
- `test_compat_admin_routes_match_canonical_authorization`
- `test_public_health_is_minimal_and_metrics_require_admin`
- `test_all_error_classes_use_one_envelope_and_correlation_id`
- `test_app_v1_rate_limit_is_enforced_but_static_app_is_exempt`
- `test_trusted_proxy_headers_are_ignored_from_untrusted_peers`
- `test_logging_flags_control_json_and_access_logs`
- `test_config_reference_examples_load`
- `test_backup_uses_configured_database_backend`
- `test_create_responses_return_persisted_timestamps`

---

## 6. Reproduction artifacts

- Running stack: `vira-wb-server` on `127.0.0.1:18091` (fresh `vira-wb-*` volumes)
- Limit/proxy probe: `vira-wb-limit` on `127.0.0.1:18094`
- Logging probe: `vira-wb-json` on `127.0.0.1:18093`
- Last-admin probe: `vira-wb-admin` on `127.0.0.1:18095`
- SQLite evidence: `/data/vira-server.sqlite3` inside `vira-wb-server`
- Probe scripts and raw outputs: `/tmp/vira-tester/`

No server source files were modified during this audit.
